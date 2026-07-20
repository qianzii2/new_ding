# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""@handler decorator, HandlerSpec, and HandlerGroup.

handler supports two signatures:
1. Class form: ``class H: async def handle(self, env, send, *, dep1, dep2)``.
2. Function form: ``async def fn(env, send, *, dep1, dep2)``.

``env`` and ``send`` are positional; ``deps`` are injected via keyword-only.
"""

from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Self

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from corepkg.contracts.envelope import Envelope, SourceKind, Target
    from corepkg.contracts.rule import Rule
    from corepkg.runtime.sender import Sender, SendResult

logger = get_logger(__name__)


@dataclass(frozen=True)
class HandlerSpec:
    """Static description of a registered handler."""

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
    # Marks whether this handler triggers a Workflow execution.
    is_workflow: bool = False
    workflow_name: str | None = None


@dataclass(frozen=True)
class HandlerOutcome:
    """Result of attempting to dispatch a single envelope to a handler."""

    handler_name: str
    matched: bool
    error: BaseException | None
    send_result: SendResult | None


class HandlerConfigError(ValueError):
    """Raised when an ``@handler`` configuration is invalid.

    The ``code`` attribute carries a machine-readable reason (e.g. ``rules_empty``)
    while the message is human-friendly, keeping the runtime error surface
    informative without embedding f-strings into the raise statement.
    """

    def __init__(self, code: str) -> None:
        super().__init__(self._messages[code])
        self.code = code

    _messages: ClassVar[dict[str, str]] = {
        "rules_empty": "@handler rules cannot be empty",
        "workflow_block_must_be_true": (
            "is_workflow=True requires block=True (a workflow manages its own lifecycle)."
        ),
        "workflow_name_required": "is_workflow=True requires workflow_name to be set",
    }


class HandlerSignatureError(TypeError):
    """Raised when a handler function does not satisfy the decorator contract."""

    code: str
    context: dict[str, Any]

    def __new__(cls, code: str, **context: Any) -> Self:
        # Build without __init__ so we can attach ``code``/``context`` before
        # the message string is materialised in __init__.
        instance = super().__new__(cls)
        instance.code = code
        instance.context = context
        return instance

    def __init__(self, code: str, **context: Any) -> None:
        message = self._format(code, context)
        super().__init__(message)
        self.args = (message,)

    _messages: ClassVar[dict[str, str]] = {
        "missing_env_send": "handler {fn!r} signature requires at least (env, send, ...)",
        "first_param_env": "handler {fn!r} first parameter must be env or _env",
        "second_param_send": "handler {fn!r} second parameter must be send or _send",
        "missing_handle": "handler class {cls_arg!r} is missing the handle method",
        "deps_not_kwonly": (
            "handler {fn!r} declares deps {missing!r} but kw-only parameters are: {kw_only!r}"
        ),
    }

    def _format(self, code: str, context: dict[str, Any]) -> str:
        template = self._messages[code]
        try:
            return template.format(**context)
        except KeyError:
            return template


class HandlerDependencyError(KeyError):
    """Raised when the dispatcher is missing a dependency the handler declared."""

    def __init__(self, *, declared: list[str], available: list[str]) -> None:
        super().__init__(self._format(declared, available))
        self.declared = declared
        self.available = available

    @staticmethod
    def _format(declared: list[str], available: list[str]) -> str:
        decl_repr = repr(declared)
        avail_repr = repr(available)
        return f"handler dependency missing: {decl_repr}, deps registered: {avail_repr}"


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
    """Handler decorator used to register handlers.

    Args:
        name: handler 名称,None 时自动推导。
        rules: 匹配规则序列。
        send_to: 默认发送目标序列。
        sources: 允许的 source.kind 列表。
        source_names: 允许的 source.name 列表。
        deps: 依赖注入名称序列。
        priority: 优先级,默认 100。
        block: 是否阻塞后续 handler。
        allow_echo: 是否允许回声到原 source。
        is_workflow: 是否为工作流 handler。
        workflow_name: 工作流 handler 的 workflow 名称。

    Returns:
        Callable[[Any], Any]: A decorator that attaches ``__handler_spec__`` to
        the target class or function. The target itself is returned unchanged
        for ergonomics.

    Raises:
        HandlerConfigError: ``rules`` is empty, or ``is_workflow=True`` violates
            the invariants (block must be True, workflow_name must be provided).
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
        # Class form: ``handle`` is the entry point.  Use the original method's
        # signature (not the wrapper) so deps validation sees the real kwargs.
        cls = target
        missing_handle_code = "missing_handle"
        if not hasattr(cls, "handle"):
            raise HandlerSignatureError(missing_handle_code, cls_arg=cls)
        method = cls.handle
        if inspect.iscoroutinefunction(method):
            return _build_class_handler(cls, method)
        # Synchronous handle is also supported: wrap it into an awaitable.
        return _build_class_handler(cls, method, sync=True)
    if inspect.iscoroutinefunction(target):
        return target, False, inspect.signature(target)
    # Synchronous function form: wrap into an awaitable too.
    return _build_function_handler(target)


def _build_function_handler(
    target: Callable[..., Any],
) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    """Wrap a sync ``target`` into an awaitable so ``call_handler`` can ``await`` it.

    Returns:
        Tuple of (awaitable wrapper, is-class-form flag, original signature).
    """

    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        result = target(*args, **kwargs)
        # Yield once so callers can still treat this as a coroutine, even when the
        # underlying sync target returns immediately.
        await asyncio.sleep(0)
        return result

    wrapped.__handler_owner__ = target  # type: ignore[attr-defined]
    wrapped.__wrapped_sync__ = True  # type: ignore[attr-defined]
    return wrapped, False, inspect.signature(target)


def _build_class_handler(
    cls: Any,
    method: Any,
    *,
    sync: bool = False,
) -> tuple[Callable[..., Awaitable[Any]], bool, inspect.Signature]:
    """Resolve the class-form ``handle`` into an awaitable bound callable.

    Supports both ``@staticmethod`` and instance methods, and both sync and
    async ``handle`` bodies.

    Returns:
        Tuple of (bound awaitable, class-form flag, signature without self).
    """
    # ``getattr_static`` distinguishes staticmethods from instance methods.
    raw_attr = inspect.getattr_static(cls, "handle")
    actually_static = isinstance(raw_attr, staticmethod)
    underlying = raw_attr.__func__ if actually_static else method
    method_sig = inspect.signature(underlying)
    params = list(method_sig.parameters.values())

    if actually_static:
        if sync:

            async def bound_static_sync(
                _self: Any,
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                result = underlying(env, send, **kwargs)
                # Force this to behave like an awaitable even when the underlying
                # method is synchronous, so dispatchers can uniformly ``await``.
                await asyncio.sleep(0)
                return result

            bound: Callable[..., Awaitable[Any]] = bound_static_sync
        else:

            async def bound_static_async(
                _self: Any,
                env: Envelope,
                send: Sender,
                **kwargs: Any,
            ) -> Any:
                return await underlying(env, send, **kwargs)

            bound = bound_static_async
    elif sync:

        async def bound_inst_sync(
            self: Any,
            env: Envelope,
            send: Sender,
            **kwargs: Any,
        ) -> Any:
            result = underlying(self, env, send, **kwargs)
            # Force this to behave like an awaitable even when the underlying
            # method is synchronous, so dispatchers can uniformly ``await``.
            await asyncio.sleep(0)
            return result

        bound = bound_inst_sync
        params = params[1:]
    else:

        async def bound_inst_async(
            self: Any,
            env: Envelope,
            send: Sender,
            **kwargs: Any,
        ) -> Any:
            return await underlying(self, env, send, **kwargs)

        bound = bound_inst_async
        params = params[1:]

    bound.__handler_owner__ = cls  # type: ignore[attr-defined]
    method_sig_no_self = inspect.Signature(  # type: ignore[call-arg]
        parameters=params,
        return_annotation=method_sig.return_annotation,
    )
    return bound, True, method_sig_no_self


def validate_signature(
    fn: Callable[..., Any],
    sig: inspect.Signature,
    *,
    deps: Sequence[str],
) -> None:
    """Validate that ``fn`` matches the handler contract.

    Args:
        fn: 待校验的 handler 可调用对象。
        sig: ``fn`` 的 inspect.Signature。
        deps: 期望的依赖注入名称序列。

    The first parameter must be named ``env`` or ``_env``; the second must be
    ``send`` or ``_send``.  Every entry in ``deps`` must appear as a
    keyword-only parameter so the dispatcher can inject them at call time.

    Raises:
        HandlerSignatureError: signature violates the contract.
    """
    missing_env_send_code = "missing_env_send"
    first_param_env_code = "first_param_env"
    second_param_send_code = "second_param_send"
    deps_not_kwonly_code = "deps_not_kwonly"
    params = list(sig.parameters.values())
    # A handler must declare at least (env, send) before any kw-only deps.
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
    """Return the ``HandlerSpec`` previously attached via the ``@handler`` decorator.

    Args:
        obj: 期望带 ``__handler_spec__`` 属性的对象。

    Returns:
        HandlerSpec: 注册时附加的 HandlerSpec。

    Raises:
        HandlerNotRegisteredError: ``obj`` was not registered with ``@handler``.
    """
    spec = getattr(obj, "__handler_spec__", None)
    if spec is None:
        not_registered_msg = f"{obj!r} was not registered with @handler"
        raise HandlerNotRegisteredError(not_registered_msg)
    return spec  # type: ignore[return-value]


class HandlerNotRegisteredError(TypeError):
    """Raised by ``spec_from`` when the input object is not a registered handler."""


async def call_handler(
    fn: Callable[..., Awaitable[Any]],
    *,
    env: Envelope,
    send: Sender,
    deps: Mapping[str, Any],
    declared_deps: Sequence[str],
) -> Any:
    """Invoke ``fn`` injecting only the keys it declared from ``deps``.

    Args:
        fn: handler 可调用对象。
        env: 当前 Envelope。
        send: 当前 Sender。
        deps: 已注册的依赖映射。
        declared_deps: ``fn`` 声明的依赖名称序列。

    Returns:
        Any: Whatever the handler ``fn`` returns (typically ``None`` or an Intent).

    Raises:
        HandlerDependencyError: any declared dep is missing from ``deps``.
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
    "spec_from",
    "validate_signature",
]
