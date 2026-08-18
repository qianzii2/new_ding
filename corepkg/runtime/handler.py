# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""@handler 装饰器,HandlerSpec 与 HandlerGroup..

handler 支持两种签名形式:
1. 类形式:``class H: async def handle(self, env, send, *, dep1, dep2)``.
2. 函数形式:``async def fn(env, send, *, dep1, dep2)``.

``env`` 和 ``send`` 为位置参数;``deps`` 通过关键字专用参数注入.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Self

import anyio

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from corepkg.contracts.envelope import Envelope, SourceKind, Target
    from corepkg.contracts.rule import Rule
    from corepkg.runtime.sender import Sender, SendResult

logger = get_logger(__name__)


@dataclass(frozen=True)
class HandlerSpec:
    """已注册 handler 的静态描述."""

    name: str
    # 返回类型为 Any: handler 可返回 None / Intent / list[Intent] / tuple[Intent, ...]
    # 运行时在 matching.py 的 _collect_intents_from_result 中统一处理
    fn: Callable[..., Awaitable[Any]]
    rules: tuple[Rule, ...]
    sources: frozenset[SourceKind] | None
    source_names: frozenset[str] | None
    send_to: tuple[Target, ...]
    deps: tuple[str, ...]
    priority: int
    block: bool
    allow_echo: bool = False
    # 标记该 handler 是否触发 Workflow 执行.
    is_workflow: bool = False
    workflow_name: str | None = None


@dataclass(frozen=True)
class HandlerOutcome:
    """将单个 envelope 投递给 handler 的尝试结果.."""

    handler_name: str
    matched: bool
    error: BaseException | None
    send_result: SendResult | None


class HandlerConfigError(ValueError):
    """``@handler`` 配置无效时抛出..

    ``code`` 属性承载机器可读的原因(如 ``rules_empty``),
    而 message 为人类可读的说明,使运行时错误信息直观,
    无需在 raise 语句中嵌入 f-string.
    """

    def __init__(self, code: str) -> None:
        super().__init__(self._messages[code])
        self.code = code

    _messages: ClassVar[dict[str, str]] = {
        "rules_empty": "@handler 规则不能为空",
        "workflow_block_must_be_true": "is_workflow=True 要求 block=True(工作流自行管理生命周期)",
        "workflow_name_required": "is_workflow=True 要求设置 workflow_name",
    }


class HandlerSignatureError(TypeError):
    """handler 函数不符合装饰器契约时抛出.."""

    code: str
    context: dict[str, Any]

    def __new__(cls, code: str, **context: Any) -> Self:
        # 绕过 __init__,先挂载 code/context,再在 __init__ 里生成 message.
        instance = super().__new__(cls)
        instance.code = code
        instance.context = context
        return instance

    def __init__(self, code: str, **context: Any) -> None:
        message = self._format(code, context)
        super().__init__(message)
        self.args = (message,)

    _messages: ClassVar[dict[str, str]] = {
        "missing_env_send": "handler {fn!r} 签名至少需要 (env, send, ...)",
        "first_param_env": "handler {fn!r} 第一个参数必须是 env 或 _env",
        "second_param_send": "handler {fn!r} 第二个参数必须是 send 或 _send",
        "missing_handle": "handler 类 {cls_arg!r} 缺少 handle 方法",
        "class_not_noarg_constructible": (
            "handler 类 {cls_arg!r} 必须支持无参构造 (cls()); 依赖请经 handle 的 "
            "kw-only 参数注入, 而非 __init__ 参数. 构造失败: {error}"
        ),
        "deps_not_kwonly": "handler {fn!r} 声明了依赖 {missing!r},但关键字专用参数为: {kw_only!r}",
        "deps_mismatch": (
            "handler {fn!r} 声明的 deps={declared!r} 与签名推导的 {inferred!r} 不一致;"
            "请移除 deps 参数,仅使用关键字专用参数"
        ),
    }

    def _format(self, code: str, context: dict[str, Any]) -> str:
        template = self._messages[code]
        try:
            return template.format(**context)
        except KeyError:
            return template


class HandlerDependencyError(KeyError):
    """dispatcher 缺少 handler 声明的依赖时抛出.."""

    def __init__(self, *, declared: list[str], available: list[str]) -> None:
        super().__init__(self._format(declared, available))
        self.declared = declared
        self.available = available

    @staticmethod
    def _format(declared: list[str], available: list[str]) -> str:
        decl_repr = repr(declared)
        avail_repr = repr(available)
        return f"handler 依赖缺失: {decl_repr},已注册的依赖: {avail_repr}"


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
    """注册 handler 的装饰器..

    Args:
        name: handler 名称,None 时自动推导.
        rules: 匹配规则序列.
        send_to: 默认发送目标序列.
        sources: 允许的 source.kind 列表.
        source_names: 允许的 source.name 列表.
        deps: 依赖注入名称序列.
        priority: 优先级,默认 100.
        block: 是否阻塞后续 handler.
        allow_echo: 是否允许回声到原 source.
        is_workflow: 是否为工作流 handler.
        workflow_name: 工作流 handler 的 workflow 名称.

    Returns:
        装饰器将 ``__handler_spec__`` 附加到目标类或函数并原样返回.

    Raises:
        HandlerConfigError: ``rules`` 为空,或 ``is_workflow=True`` 违反约束
            (block 必须为 True,workflow_name 必须提供).
    """
    if not rules:
        rules_empty_code = "rules_empty"
        raise HandlerConfigError(rules_empty_code)
    if is_workflow:
        if not block:
            workflow_block_code = "workflow_block_must_be_true"
            raise HandlerConfigError(workflow_block_code)
        if not workflow_name:
            workflow_name_code = "workflow_name_required"
            raise HandlerConfigError(workflow_name_code)

    def decorator(target: Any) -> Any:
        resolved_name = name or _infer_name(target)
        fn, _, sig = _resolve_callable(target)
        inferred_deps = infer_dependencies(fn, sig)
        if deps and tuple(deps) != inferred_deps:
            msg = "deps_mismatch"
            raise HandlerSignatureError(
                msg,
                fn=fn,
                declared=tuple(deps),
                inferred=inferred_deps,
            )
        spec = HandlerSpec(
            name=resolved_name,
            fn=fn,
            rules=tuple(rules),
            sources=frozenset(sources) if sources is not None else None,
            source_names=frozenset(source_names) if source_names is not None else None,
            send_to=tuple(send_to),
            deps=inferred_deps,
            priority=priority,
            block=block,
            allow_echo=allow_echo,
            is_workflow=is_workflow,
            workflow_name=workflow_name,
        )
        target.__handler_spec__ = spec
        logger.debug(
            "handler registered | name=%s | rules=%s | sources=%s | priority=%d",
            spec.name,
            [type(r).__name__ for r in spec.rules],
            sorted(s.value for s in spec.sources) if spec.sources else None,
            spec.priority,
        )
        return target

    return decorator


def _infer_name(target: Any) -> str:
    return getattr(target, "__name__", type(target).__name__).lower()


def _resolve_callable(
    target: Any,
) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    if inspect.isclass(target):
        # 类形式:入口为 ``handle``。使用原始方法签名(而非包装器签名),
        # 这样 deps 校验能看到真实的 kwargs.
        cls = target
        missing_handle_code = "missing_handle"
        if not hasattr(cls, "handle"):
            raise HandlerSignatureError(missing_handle_code, cls_arg=cls)
        method = cls.handle
        if inspect.iscoroutinefunction(method):
            return _build_class_handler(cls)
        # 同步 handle 也支持:包装为 awaitable.
        return _build_class_handler(cls, sync=True)
    if inspect.iscoroutinefunction(target):
        return target, False, inspect.signature(target)
    # 同步函数形式:同样包装为 awaitable.
    return _build_function_handler(target)


def _build_function_handler(
    target: Callable[..., Any],
) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    """将同步 ``target`` 包装为 awaitable,使 ``call_handler`` 能 ``await`` 它..

    Returns:
        (awaitable 包装器, 是否类形式标志, 原始签名).
    """

    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        await anyio.sleep(0)
        return target(*args, **kwargs)

    wrapped.__handler_owner__ = target  # type: ignore[attr-defined]
    wrapped.__wrapped_sync__ = True  # type: ignore[attr-defined]
    return wrapped, False, inspect.signature(target)


def _build_class_handler(
    cls: Any,
    *,
    sync: bool = False,
) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    """将类形式的 ``handle`` 解析为可绑定的 awaitable..

    支持 ``@staticmethod`` 和实例方法,同时支持同步和异步的 ``handle`` 方法体.

    实例方法形式在此处 ``cls()`` 无参实例化并闭包捕获 (装饰时创建、模块级单例),
    staticmethod 形式直接绑定 —— 闭包签名统一为 ``(env, send, **kwargs)``.
    handler 类依赖注入契约: 依赖经 ``handle`` 的 kw-only 参数注入, 故类必须无参
    构造; 历史 bug 曾因闭包首参是未绑定的 self 导致参数错位, 勿再引入.

    Returns:
        (绑定的 awaitable, 是否类形式标志, 去掉 self 的签名).
    """
    # ``getattr_static`` 区分 staticmethod 和实例方法.
    raw_attr = inspect.getattr_static(cls, "handle")
    actually_static = isinstance(raw_attr, staticmethod)
    underlying = raw_attr.__func__ if actually_static else raw_attr
    method_sig = inspect.signature(underlying)
    params = list(method_sig.parameters.values())

    if actually_static:
        if sync:

            async def bound_static_sync(
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                await anyio.sleep(0)
                return underlying(env, send, **kwargs)

            bound: Callable[..., Awaitable[Any]] = bound_static_sync
        else:

            async def bound_static_async(
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                return await underlying(env, send, **kwargs)

            bound = bound_static_async
    else:
        # 实例方法: 无参实例化并闭包捕获, 使闭包签名对齐 (env, send, **kwargs).
        # 无参构造是 handler 类的契约: 依赖经 handle 的 kw-only 注入, 而非 __init__.
        try:
            instance = cls()
        except TypeError as exc:
            # 仅捕获 TypeError (无参构造契约违反, 如 __init__ 需要参数);
            # 其它异常 (ConnectionError 等) 是真正的运行时错误, 让其自然传播,
            # 不要包装成"无参构造"误导.
            raise HandlerSignatureError(
                "class_not_noarg_constructible",
                cls_arg=cls.__name__,
                error=f"{type(exc).__name__}: {exc}",
            ) from exc
        if sync:

            async def bound_inst_sync(
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                await anyio.sleep(0)
                return underlying(instance, env, send, **kwargs)

            bound = bound_inst_sync
        else:

            async def bound_inst_async(
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                return await underlying(instance, env, send, **kwargs)

            bound = bound_inst_async
        params = params[1:]

    bound.__handler_owner__ = cls  # type: ignore[attr-defined]
    method_sig_no_self = inspect.Signature(  # type: ignore[call-arg]
        parameters=params,
        return_annotation=method_sig.return_annotation,
    )
    return bound, True, method_sig_no_self


def infer_dependencies(
    fn: Callable[..., Any],
    sig: inspect.Signature,
) -> tuple[str, ...]:
    """校验 handler 基础签名并从关键字专用参数推导依赖.

    Args:
        fn: 要检查的函数.
        sig: 函数签名.

    Returns:
        tuple[str, ...]: 依赖名称元组.
    """
    validate_signature(fn, sig, deps=())
    return tuple(
        p.name for p in sig.parameters.values() if p.kind == inspect.Parameter.KEYWORD_ONLY
    )


def validate_signature(
    fn: Callable[..., Any],
    sig: inspect.Signature,
    *,
    deps: Sequence[str],
) -> None:
    """校验 ``fn`` 是否符合 handler 契约.

    第一个参数必须命名为 ``env`` 或 ``_env``;第二个必须为 ``send`` 或 ``_send``.
    ``deps`` 中的每个名称必须以关键字专用参数形式出现,以便 dispatcher 在调用时注入.

    Args:
        fn: 要校验的函数.
        sig: 函数签名.
        deps: 依赖名称序列.

    Raises:
        HandlerSignatureError: 签名不符合契约.
    """
    missing_env_send_code = "missing_env_send"
    first_param_env_code = "first_param_env"
    second_param_send_code = "second_param_send"
    deps_not_kwonly_code = "deps_not_kwonly"
    params = list(sig.parameters.values())
    # handler 必须至少声明 (env, send) 在任何 kw-only deps 之前.
    min_params = 2
    if len(params) < min_params:
        raise HandlerSignatureError(missing_env_send_code, fn=fn)
    p1, p2 = params[0], params[1]
    if p1.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD or p1.name not in {"env", "_env"}:
        raise HandlerSignatureError(first_param_env_code, fn=fn)
    if p2.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD or p2.name not in {"send", "_send"}:
        raise HandlerSignatureError(second_param_send_code, fn=fn)
    kw_only = {p.name for p in params if p.kind == inspect.Parameter.KEYWORD_ONLY}
    missing = [d for d in deps if d not in kw_only]
    if missing:
        raise HandlerSignatureError(
            deps_not_kwonly_code,
            fn=fn,
            missing=missing,
            kw_only=sorted(kw_only),
        )


def spec_from(obj: Any) -> HandlerSpec:
    """返回通过 ``@handler`` 装饰器附加的 ``HandlerSpec``..

    Args:
        obj: 期望带 ``__handler_spec__`` 属性的对象.

    Returns:
        注册时附加的 HandlerSpec.

    Raises:
        HandlerNotRegisteredError: ``obj`` 未通过 ``@handler`` 注册.
    """
    spec = getattr(obj, "__handler_spec__", None)
    if spec is None:
        not_registered_msg = f"{obj!r} 未通过 @handler 注册"
        raise HandlerNotRegisteredError(not_registered_msg)
    return spec  # type: ignore[return-value]


class HandlerNotRegisteredError(TypeError):
    """``spec_from`` 输入对象不是已注册的 handler 时抛出.."""


async def call_handler(
    fn: Callable[..., Awaitable[Any]],
    *,
    env: Envelope,
    send: Sender,
    deps: Mapping[str, Any],
    declared_deps: Sequence[str],
) -> Any:
    """调用 ``fn``,仅注入其声明的依赖键..

    Args:
        fn: handler 可调用对象.
        env: 当前 Envelope.
        send: 当前 Sender.
        deps: 已注册的依赖映射.
        declared_deps: ``fn`` 声明的依赖名称序列.

    Returns:
        ``fn`` 的返回值(通常为 ``None`` 或 Intent).

    Raises:
        HandlerDependencyError: 任何声明的 dep 在 ``deps`` 中缺失.
    """
    missing = [d for d in declared_deps if d not in deps]
    if missing:
        raise HandlerDependencyError(declared=missing, available=sorted(deps))
    kwargs = {d: deps[d] for d in declared_deps}
    return await fn(env, send, **kwargs)


__all__ = [
    "HandlerOutcome",
    "HandlerSpec",
    "call_handler",
    "handler",
    "infer_dependencies",
    "spec_from",
    "validate_signature",
]
