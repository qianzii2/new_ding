"""@handler 装饰器 + HandlerSpec + HandlerGroup。

handler 支持两类签名:
1. 类形式: `class H: async def handle(self, env, send, *, dep1, dep2): ...`
2. 函数形式: `async def fn(env, send, *, dep1, dep2): ...`

env 和 send 是位置参数,deps 通过 kw-only 注入。
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Sequence

from ..contracts.envelope import Envelope, SourceKind, Target
from ..contracts.rule import Rule
from .logging import get_logger
from .peer import PeerRegistry
from .sender import SendResult, Sender

logger = get_logger(__name__)


@dataclass(frozen=True)
class HandlerSpec:
    name: str
    fn: Callable[..., Awaitable[Any]]
    rules: tuple[Rule, ...]
    sources: frozenset[SourceKind] | None
    source_names: frozenset[str] | None
    send_to: tuple[Target, ...]
    deps: tuple[str, ...]
    priority: int
    block: bool
    allow_echo: bool = False
    # 标记此 handler 是否触发 workflow 执行。
    is_workflow: bool = False
    workflow_name: str | None = None


@dataclass(frozen=True)
class HandlerOutcome:
    handler_name: str
    matched: bool
    error: BaseException | None
    send_result: SendResult | None


def handler(
    *,
    name: str | None = None,
    rules: Sequence[Rule],
    send_to: Sequence[Target] = (),
    sources: Sequence[SourceKind] | None = None,
    source_names: Sequence[str] | None = None,
    deps: Sequence[str] = (),
    priority: int = 100,
    block: bool = True,
    allow_echo: bool = False,
    is_workflow: bool = False,
    workflow_name: str | None = None,
) -> Callable[[Any], Any]:
    """handler 装饰器。

    rules 必须非空(命中判据)。
    函数签名:
        类: `async def handle(self, env, send, *, dep1, dep2)`
        函数: `async def fn(env, send, *, dep1, dep2)`

    PR-14:``is_workflow=True`` 时,block 必须 True,workflow_name 必须提供。
    """
    if not rules:
        raise ValueError("@handler rules 不能为空")
    if is_workflow:
        if not block:
            raise ValueError("is_workflow=True 时 block 必须为 True(workflow 自带完整生命周期)")
        if not workflow_name:
            raise ValueError("is_workflow=True 时必须提供 workflow_name")

    def decorator(target: Any) -> Any:
        resolved_name = name or _infer_name(target)
        fn, _, sig = _resolve_callable(target)
        validate_signature(fn, sig, deps=deps)
        spec = HandlerSpec(
            name=resolved_name,
            fn=fn,
            rules=tuple(rules),
            sources=frozenset(sources) if sources is not None else None,
            source_names=frozenset(source_names) if source_names is not None else None,
            send_to=tuple(send_to),
            deps=tuple(deps),
            priority=priority,
            block=block,
            allow_echo=allow_echo,
            is_workflow=is_workflow,
            workflow_name=workflow_name,
        )
        setattr(target, "__handler_spec__", spec)
        logger.debug(
            "handler 注册 | name=%s | rules=%s | sources=%s | priority=%d",
            spec.name,
            [type(r).__name__ for r in spec.rules],
            sorted(s.value for s in spec.sources) if spec.sources else None,
            spec.priority,
        )
        return target

    return decorator


def _infer_name(target: Any) -> str:
    return getattr(target, "__name__", type(target).__name__).lower()


def _resolve_callable(target: Any) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    if inspect.isclass(target):
        # 类形式: handle 是 instance method,我们需要原 method 的签名,而不是 wrapper 的
        cls = target
        if not hasattr(cls, "handle"):
            raise TypeError(f"handler class {cls.__name__!r} 缺少 handle 方法")
        method = getattr(cls, "handle")
        if not inspect.iscoroutinefunction(method):
            raise TypeError(f"handler.handle 必须是 async def, got {method!r}")
        method_sig = inspect.signature(method)

        async def bound(self: Any, env: Envelope, send: Sender, **kwargs: Any) -> Any:
            return await method(self, env, send, **kwargs)

        bound.__handler_owner__ = cls  # type: ignore[attr-defined]
        # 用 method 原始签名做 validate(去掉 self)
        params = list(method_sig.parameters.values())[1:]
        method_sig_no_self = inspect.Signature(  # type: ignore[call-arg]
            parameters=params,
            return_annotation=method_sig.return_annotation,
        )
        return bound, True, method_sig_no_self
    if inspect.iscoroutinefunction(target):
        return target, False, inspect.signature(target)
    raise TypeError(f"handler target 必须是 async 函数或类, got {type(target)!r}")


def validate_signature(
    fn: Callable[..., Any],
    sig: inspect.Signature,
    *,
    deps: Sequence[str],
) -> None:
    """校验 handler 签名合法,deps 都在 kw-only 里。"""
    params = list(sig.parameters.values())
    # env, send 必填且为位置
    if len(params) < 2:
        raise TypeError(f"handler {fn!r} 签名至少需要 (env, send, ...)")
    p1, p2 = params[0], params[1]
    if p1.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD or p1.name != "env":
        raise TypeError(f"handler {fn!r} 第一个参数必须是 env")
    if p2.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD or p2.name != "send":
        raise TypeError(f"handler {fn!r} 第二个参数必须是 send")
    # deps 必须出现在 kw-only 参数里
    kw_only = {p.name for p in params if p.kind == inspect.Parameter.KEYWORD_ONLY}
    missing = [d for d in deps if d not in kw_only]
    if missing:
        raise TypeError(
            f"handler {fn!r} 声明了 deps {missing!r},"
            f"但函数 kw-only 参数里没有:{sorted(kw_only)}",
        )


def spec_from(obj: Any) -> HandlerSpec:
    spec = getattr(obj, "__handler_spec__", None)
    if spec is None:
        raise TypeError(f"{obj!r} 不是 @handler 注册的对象")
    return spec  # type: ignore[return-value]


async def call_handler(
    fn: Callable[..., Awaitable[Any]],
    *,
    env: Envelope,
    send: Sender,
    deps: Mapping[str, Any],
    declared_deps: Sequence[str],
) -> Any:
    """按声明的 deps 从 deps dict 注入 kw-only 参数。"""
    missing = [d for d in declared_deps if d not in deps]
    if missing:
        raise KeyError(f"handler 依赖缺失: {missing!r}, deps 注册了 {sorted(deps)}")
    kwargs = {d: deps[d] for d in declared_deps}
    return await fn(env, send, **kwargs)


__all__ = [
    "handler",
    "HandlerSpec",
    "HandlerOutcome",
    "spec_from",
    "call_handler",
    "validate_signature",
]
