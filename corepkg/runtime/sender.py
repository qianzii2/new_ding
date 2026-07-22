# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender + SendResult + NotSupportedForErpError.

Sender 是每个 handler 调用一次 send 创建的内部对象,不持有外部状态.

设计要点:
- Sender.text/image/file 方法把 Intent 追加到 _recorded_intents
- 实际发送由 App.dispatch 在 collect_intents 后调用 apply_intents 完成
- handler 也可以选择 return [send_text(...)] 风格;两条路径合并到同一个 Intent 列表

resilience 支持:
- 每个 peer 独立持有 CircuitBreaker
- apply_intents 调用前检查熔断状态
- 发送失败自动重试(指数退避+jitter)
"""

from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import anyio
import msgspec

from corepkg.contracts.intent import Intent, send_file, send_image, send_text
from corepkg.runtime.logging import get_logger
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitOpenError,
    CircuitState,
    RetryConfig,
    with_retry,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from corepkg.contracts.envelope import Envelope, Target
    from corepkg.runtime.peer import PeerRegistry

logger = get_logger(__name__)


# ============================================================
# 熔断器管理器
# ============================================================


class _CircuitBreakerRegistry:
    """按 peer name 管理独立的熔断器.

    每个 peer 一个熔断器,避免某个 peer 故障影响其他 peer.
    默认配置:连续 5 次失败后熔断,30 秒后半开探测.
    """

    def __init__(self, config: CircuitBreakerConfig | None = None) -> None:
        self._config = config or CircuitBreakerConfig()
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(self, name: str) -> CircuitBreaker:
        """获取或创建指定 name 的熔断器.

        Args:
            name: peer 名称。

        Returns:
            CircuitBreaker: 对应 peer 的 CircuitBreaker(并发安全).
        """
        if name not in self._breakers:
            async with self._lock:
                # 双重检查:已有其他协程在锁内创建.
                if name not in self._breakers:
                    self._breakers[name] = CircuitBreaker(
                        config=self._config,
                        name=name,
                    )
        return self._breakers[name]

    def get_stats(self) -> dict[str, dict[str, Any]]:
        """获取所有熔断器状态.

        Returns:
            dict[str, dict[str, Any]]: 每个 peer 名称 -> 熔断器统计字典.
        """
        return {name: cb.get_stats() for name, cb in self._breakers.items()}

    def reset(self, name: str | None = None) -> None:
        """重置熔断器状态."""
        if name is None:
            for cb in self._breakers.values():
                cb.reset()
        elif name in self._breakers:
            self._breakers[name].reset()


# 全局默认重试配置
DEFAULT_RETRY_CONFIG = RetryConfig(
    max_attempts=3,
    base_delay=1.0,
    max_delay=30.0,
    backoff_factor=2.0,
    jitter=0.3,
)


# ============================================================
# 异常定义
# ============================================================


class NotSupportedForErpError(TypeError):
    """ErpTarget 上调用了 Bot 专属方法(at / is_at_all)."""


class IntentExecutionError(RuntimeError):
    """单条 Intent 执行失败；异常用于驱动重试与熔断。"""


@dataclass(frozen=True)
class DeliveryResult:
    """单条 Intent 的执行结果。"""

    intent: Intent
    success: bool
    error: str | None = None


@dataclass(frozen=True)
class SendResult:
    """汇总一次 fan-out 的发送结果，并保留逐 Intent 明细。"""

    succeeded: int = 0
    failed: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    deliveries: tuple[DeliveryResult, ...] = ()

    def merge(self, other: SendResult) -> SendResult:
        """合并另一个 SendResult.

        Args:
            other: 待合并的 SendResult。

        Returns:
            SendResult: 合并后的新 SendResult.
        """
        return SendResult(
            succeeded=self.succeeded + other.succeeded,
            failed=self.failed + other.failed,
            errors={**self.errors, **other.errors},
            deliveries=self.deliveries + other.deliveries,
        )


class _Sender:
    """Handler 调 send.text/file/... 把 Intent 追加到 _recorded_intents.

    注意:这里不再实际 fan-out;统一由 App.dispatch 在 collect_intents
    后调 apply_intents() 执行实际发送.
    """

    def __init__(
        self,
        *,
        handler_targets: Sequence[Target],
        env: Envelope,
        peers: PeerRegistry,
        allow_echo: bool = False,
    ) -> None:
        self._env = env
        self._peers = peers
        self._allow_echo = allow_echo
        self._targets = _resolve_targets(
            handler_targets=list(handler_targets),
            env=env,
            allow_echo=allow_echo,
        )
        self._recorded_intents: list[Intent] = []

    @property
    def targets(self) -> tuple[Target, ...]:
        """返回经过去重/echo 过滤后的目标列表."""
        return self._targets

    def intents(self) -> list[Intent]:
        """返回通过 send.* 调用累积的 Intent 列表(handler 内部读取用).

        Returns:
            list[Intent]: 累积 Intent 列表的浅拷贝.
        """
        return list(self._recorded_intents)

    # ----- 旧 API:把 send.* 翻译成 Intent 并累积(向后兼容)-------------

    def _record(self, intent: Intent) -> Intent:
        """把 Intent 注入 env_id + trace_id 并累积.

        使用 msgspec.structs.replace 替换 dataclasses.replace.

        Returns:
            已 stamp 的 Intent.
        """
        stamped = msgspec.structs.replace(
            intent,
            env_id=self._env.id or intent.env_id,
            trace_id=self._env.trace_id or intent.trace_id,
        )
        self._recorded_intents.append(stamped)
        return stamped

    async def text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
    ) -> SendResult:
        """记录一条文本发送 Intent(待 apply_intents 时实际发送).

        Args:
            content: 文本内容。
            at: @ 提及的手机号列表。
            is_at_all: 是否 @所有人。

        Returns:
            SendResult: 暂未发送的空 SendResult,代表"已入队".

        Raises:
            NotSupportedForErpError: 当目标含 ErpTarget 且使用 at/is_at_all 时.
        """
        if any(t.kind == "erp" for t in self._targets) and (at or is_at_all):
            msg = "at/is_at_all 仅支持 BotTarget,不能在含 ErpTarget 时调用"
            raise NotSupportedForErpError(msg)
        # 把一次 send.text() 翻译成多个 Intent(每个 target 一个)
        for t in self._targets:
            self._record(
                send_text(
                    content,
                    target=t,
                    at=at,
                    is_at_all=is_at_all,
                ),
            )
        # 返回空 SendResult 表示"已记录,等待 apply_intents 实际发送".
        return SendResult()

    async def image(self, path_or_url: str) -> SendResult:
        """记录一条图片发送 Intent(待 apply_intents 时实际发送).

        Args:
            path_or_url: 本地路径或图片 URL。

        Returns:
            SendResult: 暂未发送的空 SendResult,代表"已入队".
        """
        for t in self._targets:
            self._record(send_image(path_or_url, target=t))
        return SendResult()

    async def file(self, path: str) -> SendResult:
        """记录一条文件发送 Intent(待 apply_intents 时实际发送).

        Args:
            path: 本地文件路径。

        Returns:
            SendResult: 暂未发送的空 SendResult,代表"已入队".
        """
        for t in self._targets:
            self._record(send_file(path, target=t))
        return SendResult()

    # ----- 新 API:按 target 显式声明 Intent(给 D2 风格 handler)--------

    def send_text_to(
        self,
        target: Target,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
    ) -> Intent:
        """按 target 显式声明一条文本 Intent.

        Args:
            target: 显式目标。
            content: 文本内容。
            at: @ 提及的手机号列表。
            is_at_all: 是否 @所有人。

        Returns:
            Intent: 已 stamp 的 Intent.
        """
        intent = send_text(content, target=target, at=at, is_at_all=is_at_all)
        return self._record(intent)

    def send_image_to(self, target: Target, path_or_url: str) -> Intent:
        """按 target 显式声明一条图片 Intent.

        Args:
            target: 显式目标。
            path_or_url: 本地路径或图片 URL。

        Returns:
            Intent: 已 stamp 的 Intent.
        """
        intent = send_image(path_or_url, target=target)
        return self._record(intent)

    def send_file_to(self, target: Target, path: str) -> Intent:
        """按 target 显式声明一条文件 Intent.

        Args:
            target: 显式目标。
            path: 本地文件路径。

        Returns:
            Intent: 已 stamp 的 Intent.
        """
        intent = send_file(path, target=target)
        return self._record(intent)

    # ----- 内部 --------------------------------------------------------


def _maybe_await(value: Any) -> Any:
    """返回一个 coroutine,等待完 sync/async 值.

    ``peer.send_text`` 在生产里是 ``async def``,但测试 stub 经常用 sync ``def``.
    调用方统一写::

        ok = await _maybe_await(peer.send_text(...))

    sync 情况下,coroutine 立即返回 ``value``;async 情况下会传播到事件循环.

    Returns:
        可 await 的 coroutine 对象.
    """
    if inspect.isawaitable(value):

        async def _await_then() -> Any:
            return await value

        return _await_then()

    async def _return_value() -> Any:
        # 无 awaitable 的情况下,显式让出事件循环以保证 await 行为一致
        # (避免同步 peer.send_text 实现直接返回时上下文的奇怪之处).
        await asyncio.sleep(0)
        return value

    return _return_value()


def _resolve_targets(
    *,
    handler_targets: list[Target],
    env: Envelope,
    allow_echo: bool,
) -> tuple[Target, ...]:
    """合并 handler_targets U env.reply_to,去重(按 kind+name),过滤 echo.

    Returns:
        去重并过滤 echo 后的目标元组.
    """
    merged: list[Target] = list(handler_targets)
    if env.reply_to is not None:
        merged.append(env.reply_to)
    seen: set[tuple[str, str]] = set()
    out: list[Target] = []
    for t in merged:
        key = (t.kind, t.name)
        if key in seen:
            continue
        seen.add(key)
        if not allow_echo and env.source is not None and t.name == env.source.name:
            # 自发自收保护.
            logger.debug("skip echo target | name=%s | kind=%s", t.name, t.kind)
            continue
        out.append(t)
    return tuple(out)


# ---------------------------------------------------------------------------
# D2:把 Intent 列表实际 fan-out 到 Peer(给 Container/SendPillar 用)
# ---------------------------------------------------------------------------


def _kind_specific_kwargs(
    target: Target | None,
) -> dict[str, Any]:
    """根据 target.kind 拼出仅传 peer 支持的 kwargs.

    BotInstance 接受 ``window``,ErpInstance 接受 ``message_type``;混传会触发 TypeError.

    Returns:
        适配该 target 的 kwargs 字典.
    """
    if target is None:
        return {}
    if target.kind == "bot" and target.window is not None:
        return {"window": target.window}
    if target.kind == "erp" and target.message_type is not None:
        return {"message_type": target.message_type}
    return {}


async def _dispatch_intent(
    peer: Any,
    intent: Intent,
    target: Target | None,
) -> Any:
    """根据 intent.kind 分派到对应的 peer.* 发送方法.

    发送类 Intent (send_text/send_image/send_file) 交给 peer 执行；
    非发送类 Intent (audit_log/remember/raise_command) 不走 peer，
    通过 IntentRaised 事件通知订阅者处理。

    Returns:
        peer 返回值(bool 标志成功),发送类返回 True.
    """
    if intent.kind == "send_text":
        return await _do_send_text(peer, intent, target)
    if intent.kind == "send_image":
        return await _do_send_image(peer, intent, target)
    if intent.kind == "send_file":
        return await _do_send_file(peer, intent, target)
    # audit_log/remember 等非发送类 Intent 不走 peer，
    # 由 IntentRaised 事件订阅者处理。
    logger.debug("非发送类 intent 跳过 peer fan-out | kind=%s", intent.kind)
    return True


async def _handle_intent(peer: Any, intent: Intent, target_name: str) -> DeliveryResult:
    """执行单次发送；失败必须抛出，才能进入重试器。"""
    try:
        ok = await _dispatch_intent(peer, intent, intent.target)
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        raise IntentExecutionError(msg) from exc
    if not ok:
        msg = f"peer {target_name!r} 发送返回 False"
        raise IntentExecutionError(msg)
    return DeliveryResult(intent=intent, success=True)


async def _do_send_text(peer: Any, intent: Intent, target: Target | None) -> Any:
    kwargs = _kind_specific_kwargs(target)
    return await _maybe_await(
        peer.send_text(
            intent.payload.get("text", ""),
            at=intent.payload.get("at"),
            is_at_all=intent.payload.get("is_at_all", False),
            **kwargs,
        ),
    )


async def _do_send_image(peer: Any, intent: Intent, target: Target | None) -> Any:
    kwargs = _kind_specific_kwargs(target)
    return await peer.send_image(
        intent.payload.get("path_or_url", ""),
        **kwargs,
    )


async def _do_send_file(peer: Any, intent: Intent, target: Target | None) -> Any:
    kwargs = _kind_specific_kwargs(target)
    return await peer.send_file(
        intent.payload.get("path", ""),
        **kwargs,
    )


async def _run_with_retry(
    intent: Intent,
    *,
    target_name: str,
    peer: Any,
    breaker: CircuitBreaker,
    cfg: RetryConfig,
) -> DeliveryResult:
    """带重试和熔断地执行单条 Intent，并隔离最终失败。"""
    try:
        return await with_retry(
            lambda: _handle_intent(peer, intent, target_name),
            config=cfg,
            circuit_breaker=breaker,
        )
    except CircuitOpenError:
        logger.warning(
            "熔断打开,拒绝发送 | target=%s | breaker=%s",
            target_name,
            breaker.name,
        )
        return DeliveryResult(intent=intent, success=False, error="circuit_open")
    except Exception as exc:
        logger.error(
            "Intent 最终执行失败 | target=%s | kind=%s | %s: %s",
            target_name,
            intent.kind,
            type(exc).__name__,
            exc,
        )
        return DeliveryResult(
            intent=intent,
            success=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def _group_intents(
    intents: Sequence[Intent],
    default_targets: Sequence[Target],
) -> dict[tuple[str, tuple[str, str]], list[Intent]]:
    """按 (kind, target_key) 把 Intent 分组,每组一次 fan_out.

    Returns:
        桶 -> Intent 列表.
    """
    bucket: dict[tuple[str, tuple[str, str]], list[Intent]] = {}
    for intent in intents:
        target = intent.target
        if target is None:
            if not default_targets:
                logger.debug("intent 无 target 且无默认 target | kind=%s", intent.kind)
                continue
            target = default_targets[0]
        key = (intent.kind, (target.kind, target.name))
        bucket.setdefault(key, []).append(intent)
    return bucket


async def _fanout_group(
    group: list[Intent],
    *,
    target_name: str,
    peer: Any,
    breaker: CircuitBreaker,
    cfg: RetryConfig,
    use_anyio: bool,
) -> list[DeliveryResult]:
    """对一组 Intent 执行实际 fan-out。"""
    if use_anyio:
        results: list[DeliveryResult] = []

        async def _collect(intent: Intent) -> None:
            results.append(
                await _run_with_retry(
                    intent,
                    target_name=target_name,
                    peer=peer,
                    breaker=breaker,
                    cfg=cfg,
                ),
            )

        async with anyio.create_task_group() as tg:
            for intent in group:
                tg.start_soon(_collect, intent)
        return results
    return await asyncio.gather(
        *(
            _run_with_retry(
                intent,
                target_name=target_name,
                peer=peer,
                breaker=breaker,
                cfg=cfg,
            )
            for intent in group
        ),
    )


async def apply_intents(
    intents: Sequence[Intent],
    *,
    peers: PeerRegistry,
    default_targets: Sequence[Target] = (),
    use_anyio: bool = False,
    circuit_breakers: CircuitBreakerRegistry | None = None,
    retry_config: RetryConfig | None = None,
) -> SendResult:
    """执行 Intent 列表,合并所有 SendResult.

    Args:
        intents: 待执行的 Intent 序列。
        peers: 对端注册表。
        default_targets: Intent.target 为 None 时兜底目标序列。
        use_anyio: True 时用 anyio.create_task_group 并发。
        circuit_breakers: 每个 peer 的熔断器注册表。
        retry_config: 重试配置,默认 3 次指数退避。

    行为约定:
    - Intent.target 为 None 时使用 default_targets 第一个(若存在);
      正常路径下 matching._stamp 已经按 spec.send_to 注入 target,
      default_targets 仅作为逃逸兜底,实际不会触发.
    - 多个 Intent 共享同一个 peer 时,合并到一次 fan_out.
    - use_anyio=True 时同组 Intent 用 anyio.create_task_group 并发;
      use_anyio=False(默认)走 asyncio.gather.

    resilience 支持:
    - circuit_breakers: 每个 peer 的熔断器注册表
    - retry_config: 重试配置,默认 3 次指数退避

    Returns:
        SendResult: 合并后的 SendResult.
    """
    if not intents:
        return SendResult()

    breakers = circuit_breakers or CircuitBreakerRegistry()
    cfg = retry_config or DEFAULT_RETRY_CONFIG

    # 发送类 Intent 必须有 target；非发送类 (audit_log/remember) 由 IntentRaised 事件处理
    send_kinds = {"send_text", "send_image", "send_file"}
    unsupported = [
        intent
        for intent in intents
        if intent.kind in send_kinds and intent.target is None and not default_targets
    ]
    # 非发送类 intent (audit_log/remember) 视为成功，由 IntentRaised 事件订阅者处理
    non_send_kinds = {"audit_log", "remember", "raise_command"}
    non_send_intents = [
        intent for intent in intents if intent.kind in non_send_kinds and intent.target is None
    ]
    unsupported_deliveries = tuple(
        DeliveryResult(
            intent=intent,
            success=False,
            error=f"未安装 {intent.kind!r} Intent 执行器",
        )
        for intent in unsupported
    )
    non_send_deliveries = tuple(
        DeliveryResult(intent=intent, success=True) for intent in non_send_intents
    )
    merged = SendResult(
        succeeded=len(non_send_deliveries),
        failed=len(unsupported_deliveries),
        errors={
            f"intent:{index}": delivery.error or "unknown"
            for index, delivery in enumerate(unsupported_deliveries)
        },
        deliveries=unsupported_deliveries + non_send_deliveries,
    )
    bucket = _group_intents(intents, default_targets)
    for (_, target_key), group in bucket.items():
        target_name = target_key[1]
        try:
            peer = peers.get(target_name)
        except KeyError as exc:
            error = str(exc)
            deliveries = tuple(
                DeliveryResult(intent=intent, success=False, error=error) for intent in group
            )
            merged = merged.merge(
                SendResult(
                    failed=len(group),
                    errors={target_name: error},
                    deliveries=deliveries,
                ),
            )
            continue

        breaker = await breakers.get_or_create(target_name)
        results = await _fanout_group(
            group,
            target_name=target_name,
            peer=peer,
            breaker=breaker,
            cfg=cfg,
            use_anyio=use_anyio,
        )
        for delivery in results:
            if delivery.success:
                merged = merged.merge(SendResult(succeeded=1, deliveries=(delivery,)))
            else:
                error = delivery.error or "unknown"
                merged = merged.merge(
                    SendResult(
                        failed=1,
                        errors={target_name: error},
                        deliveries=(delivery,),
                    )
                )
    return merged


CircuitBreakerRegistry = _CircuitBreakerRegistry
Sender = _Sender


__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "CircuitState",
    "DeliveryResult",
    "IntentExecutionError",
    "NotSupportedForErpError",
    "RetryConfig",
    "SendResult",
    "Sender",
    "apply_intents",
]
