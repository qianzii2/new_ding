# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender + SendResult + 核心异常定义.

职责:
- ``Sender``: handler 内部调用 send.text/image/file 记录 Intent
- ``apply_intents``: 将 Intent 列表 fan-out 到 peer
- 类型/异常定义: ``SendResult``, ``DeliveryResult``, ``IntentExecutionError``

编排逻辑实装在 ``corepkg.runtime._orchestration``:
- ``_group_intents`` / ``_fanout_group`` / ``_send_one_with_resilience``
- ``_intent_to_dict`` / ``_handle_intent``

A.2 重构:
- 31 个 ``_do_xxx`` handler 已搬到 ``corepkg.runtime._intent_handlers``,
  通过 ``@register(XxxIntent)`` 注册到 ``dispatch_intent`` 分发表.
- ``apply_intents`` 通过 ``dispatch_intent`` 按 type(intent) 路由.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from corepkg._accel import get_orchestrator
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    AuditLogIntent,
    Intent,
    RememberIntent,
    send_file,
    send_image,
    send_text,
    stamp_intent,
)
from corepkg.runtime.events import AuditLogRaised
from corepkg.runtime.logging import get_logger
from corepkg.runtime.resilience import (
    CircuitBreakerRegistry,
    RetryConfig,
    with_retry,
)

DEFAULT_RETRY_CONFIG = RetryConfig()

# 触发 _intent_handlers 中所有 @register(...) 装饰器执行
from corepkg.runtime import _intent_handlers  # noqa: F401  (side-effect import)

from . import _orchestration as _orch

# 从 _intent_handlers 导出: dispatch_intent + _do_xxx (供测试和内部使用)
from corepkg.runtime._intent_registry import dispatch_intent
from corepkg.runtime import _intent_handlers as _handlers

# _dispatch_intent 是 dispatch_intent 的薄 wrapper, 签名与 _handle_intent 一致
async def _dispatch_intent(
    peer: Any,
    intent: Intent,
    target: Target | None,
) -> Any:
    """根据 intent 类型分派到对应的 peer.* 发送方法.

    内部通过 dispatch_intent (dict-based) 查找 type(intent) 对应的 _do_xxx.
    """
    return await dispatch_intent(peer, intent, target)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.event import EventBus
    from corepkg.runtime.peer import PeerRegistry

logger = get_logger(__name__)


# ============================================================
# 异常定义
# ============================================================


class NotSupportedForErpError(TypeError):
    """ErpTarget 上调用了 Bot 专属方法(at / is_at_all)."""


class IntentExecutionError(RuntimeError):
    """单条 Intent 执行失败;异常用于驱动重试与熔断."""


# ============================================================
# 类型定义
# ============================================================


@dataclass(frozen=True)
class DeliveryResult:
    """单条 Intent 的执行结果."""

    intent: Intent
    success: bool
    error: str | None = None


@dataclass(frozen=True)
class SendResult:
    """汇总一次 fan-out 的发送结果,并保留逐 Intent 明细."""

    succeeded: int = 0
    failed: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    deliveries: tuple[DeliveryResult, ...] = ()
    # PR #3 Option A: 内部累积列表,用于 merge 时的 O(1) append
    # _pending 是实现细节,不在公开 API 暴露; 初始化为 None 表示"无累积".
    # merge() 检测到 _pending 非空时把 deliveries 合并进去,避免 tuple concat.
    _pending: tuple[DeliveryResult, ...] | None = field(default=None, repr=False)

    def merge(self, other: SendResult) -> SendResult:
        """合并另一个 SendResult.

        PR #3 Option A 优化: 若 self._pending 非空,先把 _pending 与 self.deliveries
        合并到列表,再做 tuple concat. 这样多轮 merge 只产生 O(N) tuple 操作,
        而不是 O(N²) 的逐轮 concat.

        不破坏 frozen=True 语义: _pending 是私有字段,外部不可见;dataclass.__repr__
        已通过 repr=False 隐藏; 公开 API (succeeded/failed/errors/deliveries) 完全不变.
        """
        # 合并 pending (如果有) 与当前 deliveries
        if self._pending is not None:
            # 把 pending + deliveries 合并到列表,避免 tuple concat
            accumulated: list[DeliveryResult] = list(self._pending)
            accumulated.extend(self.deliveries)
        else:
            accumulated = list(self.deliveries)
        accumulated.extend(other.deliveries)

        # 合并 errors dict: other 覆盖 self (与原实现 {**self, **other} 语义一致)
        merged_errors = dict(self.errors)
        merged_errors.update(other.errors)

        # 最终 tuple: 只 concat 这一次 (N 轮 merge 只产生 1 次 O(N) tuple 构造)
        merged_deliveries = tuple(accumulated)

        return SendResult(
            succeeded=self.succeeded + other.succeeded,
            failed=self.failed + other.failed,
            errors=merged_errors,
            deliveries=merged_deliveries,
            # 继续携带 pending 让后续 merge 复用列表累积逻辑
            _pending=merged_deliveries,
        )


# ============================================================
# Sender
# ============================================================


class Sender:
    """Handler 内部调用 send.text/image/file 记录 Intent.

    实际发送由 App.dispatch 在 collect_intents 后调用 apply_intents 完成.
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
        """返回通过 send.* 调用累积的 Intent 列表(handler 内部读取用)."""
        return list(self._recorded_intents)

    # ----- 发送方法 -------------------------------------------------

    def _record(self, intent: Intent) -> Intent:
        """把 Intent 注入 env_id + trace_id 并累积."""
        stamped: Intent = stamp_intent(  # type: ignore[assignment]
            intent,
            env_id=self._env.id,
            trace_id=self._env.trace_id,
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

        Raises:
            NotSupportedForErpError: 当目标含 ErpTarget 且使用 at/is_at_all 时.
        """
        if any(t.kind == "erp" for t in self._targets) and (at or is_at_all):
            msg = "at/is_at_all 仅支持 BotTarget,不能在含 ErpTarget 时调用"
            raise NotSupportedForErpError(msg)
        for t in self._targets:
            self._record(send_text(content, target=t, at=at, is_at_all=is_at_all))
        return SendResult()

    async def image(self, path_or_url: str) -> SendResult:
        """记录一条图片发送 Intent(待 apply_intents 时实际发送)."""
        for t in self._targets:
            self._record(send_image(path_or_url, target=t))
        return SendResult()

    async def file(self, path: str) -> SendResult:
        """记录一条文件发送 Intent(待 apply_intents 时实际发送)."""
        for t in self._targets:
            self._record(send_file(path, target=t))
        return SendResult()


# ============================================================
# 内部工具
# ============================================================


def _resolve_targets(
    *,
    handler_targets: list[Target],
    env: Envelope,
    allow_echo: bool,
) -> tuple[Target, ...]:
    """合并 handler_targets U env.reply_to,去重(按 kind+name),过滤 echo.

    reply_to 优先: 当 (kind, name) 冲突时, 以 reply_to 的身份为准,
    但若 reply_to 的 window 为 None 则继承 handler_target 的 window.
    """
    by_key: dict[tuple[str, str], Target] = {}
    if env.reply_to is not None:
        rt = env.reply_to
        by_key[(rt.kind, rt.name)] = rt
    for t in handler_targets:
        key = (t.kind, t.name)
        if key in by_key:
            existing = by_key[key]
            merged_window = (
                existing.window if existing.window is not None else t.window
            )
            by_key[key] = Target(
                kind=existing.kind,
                name=existing.name,
                window=merged_window,
                message_type=existing.message_type,
            )
        else:
            by_key[key] = t
    out: list[Target] = []
    for t in by_key.values():
        if not allow_echo and env.source is not None and t.name == env.source.name:
            logger.debug("skip echo target | name=%s | kind=%s", t.name, t.kind)
            continue
        out.append(t)
    return tuple(out)


# ============================================================
# apply_intents
# ============================================================


async def apply_intents(
    intents: Sequence[Intent],
    *,
    peers: PeerRegistry,
    default_targets: Sequence[Target] = (),
    use_anyio: bool = False,
    circuit_breakers: CircuitBreakerRegistry | None = None,
    retry_config: RetryConfig | None = None,
    bus: EventBus | None = None,
) -> SendResult:
    """执行 Intent 列表,合并所有 SendResult.

    Args:
        intents: 待执行的 Intent 序列.
        peers: 对端注册表.
        default_targets: Intent.target 为 None 时兜底目标序列.
        use_anyio: True 时用 anyio.create_task_group 并发.
        circuit_breakers: 每个 peer 的熔断器注册表.
        retry_config: 重试配置,默认 3 次指数退避.
        bus: EventBus 实例; 若提供, audit_log Intent 会发布
            ``AuditLogRaised`` 事件供订阅方落盘.

    行为约定:
    - Intent.target 为 None 时使用 default_targets 第一个(若存在);
    - 多个 Intent 共享同一个 peer 时,合并到一次 fan_out;
    - use_anyio=True 时同组 Intent 用 anyio.create_task_group 并发;
    - AuditLogIntent / RememberIntent 跳过 fan-out, 由本函数直接处理.
    """
    if not intents:
        return SendResult()

    breakers = circuit_breakers or CircuitBreakerRegistry()
    cfg = retry_config or DEFAULT_RETRY_CONFIG

    # 走 Rust Orchestrator 路径 (1 次 FFI): 分组 + 熔断状态
    default_target_str = default_targets[0].name if default_targets else None
    intent_dicts = [_orch._intent_to_dict(i) for i in intents]

    orch = get_orchestrator()
    plan = orch.plan(intent_dicts, default_target=default_target_str)

    merged = SendResult()

    # 处理非发送类 Intent (AuditLog / Remember), 跳过 fan-out
    audit_count = 0
    remember_count = 0
    for idx in plan.skipped:
        intent = intents[idx]
        if isinstance(intent, AuditLogIntent):
            audit_count += 1
            if bus is not None:
                event = AuditLogRaised(
                    action=str(intent.payload.get("action", "")),
                    payload=dict(intent.payload),
                    env_id=intent.env_id,
                    trace_id=intent.trace_id,
                    timestamp=time.time(),
                )
                bus.dispatch(event)
            else:
                logger.warning(
                    "audit_log 无 bus 配置,事件被丢弃 | action=%s | env_id=%s",
                    intent.payload.get("action", ""),
                    intent.env_id,
                )
            merged = merged.merge(SendResult(succeeded=1))
        elif isinstance(intent, RememberIntent):
            remember_count += 1
            merged = merged.merge(SendResult(succeeded=1))

    if audit_count > 0 and bus is not None and bus.subscriber_count(AuditLogRaised) == 0:
        logger.warning(
            "audit_log 事件无任何订阅方,审计可观测性失效 | count=%d",
            audit_count,
        )
    if remember_count > 0:
        logger.debug("remember Intent 跳过 fan-out | count=%d", remember_count)

    # fan-out 发送类 Intent
    for _kind, target_name, idx_list in plan.grouped:
        # Rust 熔断器状态检查
        breaker_ok, cb_state = orch.check_breaker(target_name)
        if not breaker_ok:
            logger.warning(
                "Rust 熔断打开,拒绝发送 | target=%s | state=%s",
                target_name,
                cb_state,
            )
            for idx in idx_list:
                delivery = DeliveryResult(
                    intent=intents[idx],
                    success=False,
                    error=f"circuit_{cb_state}",
                )
                merged = merged.merge(
                    SendResult(
                        failed=1,
                        errors={target_name: f"circuit_{cb_state}"},
                        deliveries=(delivery,),
                    ),
                )
            continue

        try:
            peer = peers.get(target_name)
        except KeyError as exc:
            error = str(exc)
            for idx in idx_list:
                delivery = DeliveryResult(intent=intents[idx], success=False, error=error)
                merged = merged.merge(
                    SendResult(failed=1, errors={target_name: error}, deliveries=(delivery,)),
                )
            continue

        # per-peer CircuitBreaker 由 registry 维护, 跨 dispatch 保留状态
        breaker = breakers.get_or_create(target_name)

        results = await _orch._fanout_group(
            [intents[idx] for idx in idx_list],
            target_name=target_name,
            peer=peer,
            breaker=breaker,
            cfg=cfg,
            use_anyio=use_anyio,
        )
        for delivery in results:
            if delivery.success:
                orch.record_success(target_name)
                merged = merged.merge(SendResult(succeeded=1, deliveries=(delivery,)))
            else:
                orch.record_failure(target_name)
                err = {target_name: delivery.error or "unknown"}
                merged = merged.merge(
                    SendResult(failed=1, errors=err, deliveries=(delivery,)),
                )

    return merged


# 兼容别名 (测试代码可能用 _Sender 而非 Sender)
_Sender = Sender

__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "CircuitBreakerRegistry",
    "DeliveryResult",
    "IntentExecutionError",
    "NotSupportedForErpError",
    "RetryConfig",
    "SendResult",
    "Sender",
    "apply_intents",
    "dispatch_intent",
    "_dispatch_intent",
]
