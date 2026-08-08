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
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import anyio
import msgspec

from corepkg._accel import get_orchestrator
from corepkg._utils import maybe_await
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    AnyIntent,
    AuditLogIntent,
    Intent,
    QueryReadStatusIntent,
    RememberIntent,
    SendCardIntent,
    SendDingIntent,
    SendFileIntent,
    SendImageIntent,
    SendTextIntent,
    query_read_status,
    send_card,
    send_ding,
    send_file,
    send_image,
    send_text,
    stamp_intent,
)
from corepkg.runtime.events import AuditLogRaised
from corepkg.runtime.logging import get_logger
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    CircuitOpenError,
    RetryConfig,
    with_retry,
)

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
    """单条 Intent 执行失败;异常用于驱动重试与熔断.."""


# 全局默认重试配置
# RetryConfig 的默认值与之完全一致，此常量仅作显式命名导出，
# 兼容公共 API。建议直接用 RetryConfig()。
DEFAULT_RETRY_CONFIG = RetryConfig()


@dataclass(frozen=True)
class DeliveryResult:
    """单条 Intent 的执行结果."""

    intent: AnyIntent
    success: bool
    error: str | None = None


@dataclass(frozen=True)
class SendResult:
    """汇总一次 fan-out 的发送结果,并保留逐 Intent 明细.."""

    succeeded: int = 0
    failed: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    deliveries: tuple[DeliveryResult, ...] = ()

    def merge(self, other: SendResult) -> SendResult:
        """合并另一个 SendResult.

        Args:
            other: 待合并的 SendResult.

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

    def _record(self, intent: AnyIntent) -> AnyIntent:
        """把 Intent 注入 env_id + trace_id 并累积.

        行为差异备忘: :func:`stamp_intent` 的语义是"上游空才回填, 已存在就保留";
        :meth:`_record` 历史上是 ``env.id or intent.env_id``, 即"上游优先, 空才回填".
        二者在 :class:`Sender` 的实际使用场景 (都是 ``send_text/image/file`` 工厂
        函数生成的全新 Intent, env_id/trace_id 为空字符串) 下完全等价, 因此
        :meth:`_record` 借用 :func:`stamp_intent` 的实现 + "无变化返回原对象" 优化.

        如果有调用方手动构造 Intent 并传进来 (目前没有), 注意 stamp_intent 会
        保留 Intent 原值, 与旧 ``or`` 行为不同. 但此类用法历史上不存在, 视为
        内部契约.

        Returns:
            已 stamp 的 Intent.
        """
        stamped: AnyIntent = stamp_intent(  # type: ignore[assignment]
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

        Args:
            content: 文本内容.
            at: @ 提及的手机号列表.
            is_at_all: 是否 @所有人.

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
            path_or_url: 本地路径或图片 URL.

        Returns:
            SendResult: 暂未发送的空 SendResult,代表"已入队".
        """
        for t in self._targets:
            self._record(send_image(path_or_url, target=t))
        return SendResult()

    async def file(self, path: str) -> SendResult:
        """记录一条文件发送 Intent(待 apply_intents 时实际发送).

        Args:
            path: 本地文件路径.

        Returns:
            SendResult: 暂未发送的空 SendResult,代表"已入队".
        """
        for t in self._targets:
            self._record(send_file(path, target=t))
        return SendResult()

    # ----- 内部 --------------------------------------------------------


def _resolve_targets(
    *,
    handler_targets: list[Target],
    env: Envelope,
    allow_echo: bool,
) -> tuple[Target, ...]:
    """合并 handler_targets U env.reply_to,去重(按 kind+name),过滤 echo.

    reply_to 优先: 当 (kind, name) 冲突时, 以 reply_to 的身份为准,
    但若 reply_to 的 window 为 None 则继承 handler_target 的 window.
    reply_to 排在前面, 作为 handler 返回值的默认回复目标.

    Returns:
        去重并过滤 echo 后的目标元组.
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
            # 自发自收保护.
            logger.debug("skip echo target | name=%s | kind=%s", t.name, t.kind)
            continue
        out.append(t)
    return tuple(out)


# ---------------------------------------------------------------------------
# D2: 把 Intent 列表实际 fan-out 到 Peer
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
    intent: AnyIntent,
    target: Target | None,
) -> Any:
    """根据 intent 类型分派到对应的 peer.* 发送方法.

    发送类 Intent (SendTextIntent/SendImageIntent/SendFileIntent/SendDingIntent/SendCardIntent)
    交给 peer 执行;
    非发送类 Intent (AuditLogIntent/RememberIntent/RaiseCommandIntent) 不走 peer,
    通过 IntentRaised 事件通知订阅者处理;
    查询类 Intent (QueryReadStatusIntent) 返回查询结果.

    Returns:
        peer 返回值(bool 标志成功),发送类返回 True.
    """
    if isinstance(intent, SendTextIntent):
        return await _do_send_text(peer, intent, target)
    if isinstance(intent, SendImageIntent):
        return await _do_send_image(peer, intent, target)
    if isinstance(intent, SendFileIntent):
        return await _do_send_file(peer, intent, target)
    if isinstance(intent, SendDingIntent):
        return await _do_send_ding(peer, intent)
    if isinstance(intent, SendCardIntent):
        return await _do_send_card(peer, intent, target)
    if isinstance(intent, QueryReadStatusIntent):
        return await _do_query_read_status(peer, intent, target)
    # AuditLogIntent/RememberIntent/RaiseCommandIntent 不走 peer,
    # 由 IntentRaised 事件订阅者处理.
    logger.debug("非发送类 intent 跳过 peer fan-out | kind=%s", intent.kind)
    return True


async def _handle_intent(peer: Any, intent: AnyIntent, target_name: str) -> DeliveryResult:
    """执行单次发送;失败必须抛出,才能进入重试器.

    Args:
        peer: 对端实例.
        intent: 待执行的 Intent.
        target_name: 目标名称.

    Returns:
        DeliveryResult: 执行结果.

    Raises:
        IntentExecutionError: 执行失败时抛出.
    """
    try:
        ok = await _dispatch_intent(peer, intent, intent.target)
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        raise IntentExecutionError(msg) from exc
    if not ok:
        msg = f"peer {target_name!r} 发送返回 False"
        raise IntentExecutionError(msg)
    return DeliveryResult(intent=intent, success=True)


async def _do_send_text(peer: Any, intent: SendTextIntent, target: Target | None) -> Any:
    """调度 send_text Intent.

    Args:
        peer: 对端实例.
        intent: SendTextIntent.
        target: 目标.

    Returns:
        Any: 发送结果.
    """
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.send_text(
            intent.text,
            at=intent.at,
            is_at_all=intent.is_at_all,
            **kwargs,
        ),
    )


async def _do_send_image(peer: Any, intent: SendImageIntent, target: Target | None) -> Any:
    """调度 send_image Intent.

    与 _do_send_text 对称地走 maybe_await: 生产侧的 BotInstance.send_image / ErpInstance.send_image
    是 async def, 但测试桩 / 内存 repo 经常用同步 def. 早期实现忘了 maybe_await, 调用方传同步
    peer 时 TypeError('object dict can't be used in await expression'), 现在与 text 路径对齐.

    Args:
        peer: 对端实例.
        intent: SendImageIntent.
        target: 目标.

    Returns:
        Any: 发送结果.
    """
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(peer.send_image(intent.path_or_url, **kwargs))


async def _do_send_file(peer: Any, intent: SendFileIntent, target: Target | None) -> Any:
    """调度 send_file Intent.

    同 _do_send_image: 必须 maybe_await, 详见 _do_send_text.

    Args:
        peer: 对端实例.
        intent: SendFileIntent.
        target: 目标.

    Returns:
        Any: 发送结果.
    """
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(peer.send_file(intent.path, **kwargs))


async def _do_send_ding(peer: Any, intent: SendDingIntent) -> Any:
    """调度 send_ding Intent.

    Args:
        peer: 对端实例.
        intent: SendDingIntent.

    Returns:
        Any: 发送结果 (ding_id 或 None).
    """
    return await maybe_await(
        peer.send_ding(
            intent.receivers,
            intent.content,
            remind_type=intent.remind_type,
            call_voice=intent.call_voice,
        ),
    )


async def _do_send_card(peer: Any, intent: SendCardIntent, target: Target | None) -> Any:
    """调度 send_card Intent.

    Args:
        peer: 对端实例.
        intent: SendCardIntent.
        target: 目标.

    Returns:
        Any: 发送结果 (card_instance_id 或 None).
    """
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.send_card(
            intent.template_id,
            intent.card_data,
            callback_type=intent.callback_type,
            callback_route_key=intent.callback_route_key,
            at_sender=intent.at_sender,
            at_all=intent.at_all,
            support_forward=intent.support_forward,
            **kwargs,
        ),
    )


async def _do_query_read_status(
    peer: Any,
    intent: QueryReadStatusIntent,
    target: Target | None,
) -> Any:
    """调度 query_read_status Intent.

    Args:
        peer: 对端实例.
        intent: QueryReadStatusIntent.
        target: 目标.

    Returns:
        Any: 查询结果 (ReadStatusResult 或 None).
    """
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.query_read_status(
            intent.process_query_key,
            **kwargs,
        ),
    )


async def _send_one_with_resilience(
    intent: AnyIntent,
    *,
    target_name: str,
    peer: Any,
    breaker: CircuitBreaker,
    cfg: RetryConfig,
) -> DeliveryResult:
    """带熔断+重试地执行单条 Intent; 隔离最终失败.

    熔断/重试由 :func:`corepkg.runtime.resilience.with_retry` 统一提供.
    之前实现的空壳 ``_run_with_retry`` 签名叫 "with retry" 但内部只调用一次
    就吞异常, ``cfg`` 形同虚设 -- 这是历史包袱, 现在真正接上 ``with_retry``.

    Args:
        intent: 待执行的 Intent.
        target_name: 目标名称 (用于日志和 breaker 名空间).
        peer: 对端实例.
        breaker: 对应 target 的熔断器 (与 retry 联动).
        cfg: 重试配置.

    Returns:
        DeliveryResult: 执行结果.
    """
    try:

        async def _do_send() -> DeliveryResult:
            return await _handle_intent(peer, intent, target_name)

        return await with_retry(_do_send, config=cfg, circuit_breaker=breaker)
    except CircuitOpenError:
        logger.warning(
            "CircuitBreaker 打开, 拒绝发送 | target=%s | breaker=%s",
            target_name,
            breaker.name,
        )
        return DeliveryResult(intent=intent, success=False, error="circuit_open")
    except IntentExecutionError as exc:
        logger.warning(
            "Intent 重试耗尽仍失败 | target=%s | kind=%s | error=%s",
            target_name,
            intent.kind,
            exc,
        )
        return DeliveryResult(intent=intent, success=False, error=str(exc))
    except Exception as exc:
        logger.exception(
            "Intent 异常且非 retryable | target=%s | kind=%s",
            target_name,
            intent.kind,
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
    """对一组 Intent 执行实际 fan-out.

    Args:
        group: Intent 列表.
        target_name: 目标名称.
        peer: 对端实例.
        breaker: 熔断器.
        cfg: 重试配置.
        use_anyio: 是否使用 anyio.

    Returns:
        list[DeliveryResult]: 执行结果列表.
    """
    if use_anyio:
        results: list[DeliveryResult] = []

        async def _collect(intent: AnyIntent) -> None:
            results.append(
                await _send_one_with_resilience(
                    intent,
                    target_name=target_name,
                    peer=peer,
                    breaker=breaker,
                    cfg=cfg,
                ),
            )

        async with anyio.create_task_group() as tg:
            for intent in group:
                tg.start_soon(_collect, intent)  # type: ignore[arg-type]
        return results
    return await asyncio.gather(
        *(
            _send_one_with_resilience(
                intent,  # type: ignore[arg-type]
                target_name=target_name,
                peer=peer,
                breaker=breaker,
                cfg=cfg,
            )
            for intent in group
        ),
    )


def _intent_to_dict(intent: AnyIntent) -> dict[str, Any]:
    """把 Intent 转成 dict (供 Rust orchestrator.plan() 使用)."""
    result: dict[str, Any] = {"kind": intent.kind}
    if intent.target is not None:
        result["target"] = intent.target.name
    return result


async def apply_intents(
    intents: Sequence[AnyIntent],
    *,
    peers: PeerRegistry,
    default_targets: Sequence[Target] = (),
    use_anyio: bool = False,
    circuit_breakers: CircuitBreakerRegistry | None = None,
    retry_config: RetryConfig | None = None,
    bus: EventBus | None = None,
) -> SendResult:
    """执行 Intent 列表,合并所有 SendResult.

    P0-B: 使用 corecore.IntentOrchestrator (Rust) 做分组编排,
    一次 FFI 拿到全部分组 + 熔断器状态, 减少 Python dict 分组 + 多次 FFI 开销.

    Args:
        intents: 待执行的 Intent 序列.
        peers: 对端注册表.
        default_targets: Intent.target 为 None 时兜底目标序列.
        use_anyio: True 时用 anyio.create_task_group 并发.
        circuit_breakers: 每个 peer 的熔断器注册表 (P0-B: 仍在用, Rust orchestrator 有独立追踪).
        retry_config: 重试配置,默认 3 次指数退避.
        bus: EventBus 实例; 若提供, audit_log Intent 会发布
            ``AuditLogRaised`` 事件供订阅方落盘. None 时 audit_log 仍
            计 succeeded=1 但不发事件 (向后兼容,日志告警).

    行为约定:
    - Intent.target 为 None 时使用 default_targets 第一个(若存在);
    - 多个 Intent 共享同一个 peer 时,合并到一次 fan_out.
    - use_anyio=True 时同组 Intent 用 anyio.create_task_group 并发.
    """
    if not intents:
        return SendResult()

    breakers = circuit_breakers or CircuitBreakerRegistry()
    cfg = retry_config or DEFAULT_RETRY_CONFIG

    # P0-B: 走 Rust Orchestrator 路径 (1 次 FFI)
    default_target_str = default_targets[0].name if default_targets else None
    intent_dicts = [_intent_to_dict(i) for i in intents]

    orch = get_orchestrator()
    plan = orch.plan(intent_dicts, default_target=default_target_str)

    merged = SendResult()

    # 非发送类 intent 行为约定:
    # - audit_log: 发布 AuditLogRaised 事件到 bus (若提供);否则记一条 warning
    #   (历史上是 silent drop,现在若无人订阅也算 succeeded 但记录告警)
    # - remember: 缓存写入由 handler/owner 侧自行处理, sender 不介入
    #
    # 注意: raise_command 不会进入 sender 路径, 由 app._container._process_raise_commands
    # 显式消费 (CommandBus.dispatch + CommandRaised 事件). 不要在这里加它.
    audit_count = 0
    remember_count = 0
    for idx in plan.skipped:
        intent = intents[idx]
        # 用 isinstance 做类型安全检查，不依赖字符串比较
        # 历史实现用 intent.kind == "audit_log" 字符串比较，
        # 若有人手动构造 kind 值错误的 Intent 会绕过审计逻辑。
        # isinstance 检查与 Rust orchestrator.plan() 的 intent_dicts["kind"]
        # 保持一致，是真正的类型契约。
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
                # dispatch() 返回 Task,Fire-and-forget;失败由 EventBus._safe 隔离.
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

    for _kind, target_name, idx_list in plan.grouped:
        # P0-B: Rust CB 状态检查 (1 次 FFI)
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

        # 关键修复: 必须用 registry 维护 per-peer 的 CB, 而不能每次 fanout 都新建.
        # 之前直接 ``CircuitBreaker(config=breakers._config, name=target_name)`` 在循环里
        # 每次都构造新实例, 重试过程中 record_success/record_failure 都丢失 (状态仅
        # 在本次 fanout 内部共享, 跨 dispatch 完全不保留). 真正的状态管理交给
        # Rust orchestrator (``orch.check_breaker`` / ``orch.record_*``), 这里 Python
        # 端用 registry 缓存的 CB 仅供 ``with_retry`` 的 circuit_breaker 参数消费 —
        # 它至少保证重试次数内的失败计数是累加的, 避免 "前 N 次失败但仍继续尝试"
        # 这种熔断器本应阻止的行为.
        #
        # 后续: 进一步删除了 sender._CircuitBreakerRegistry (Python dict 实现), 统一
        # 用 corepkg.runtime.resilience.CircuitBreakerRegistry (Rust 包装) —
        # "按 name 共享状态" 的语义全项目只有一处.
        breaker = breakers.get_or_create(target_name)

        results = await _fanout_group(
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


Sender = _Sender


__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "DeliveryResult",
    "IntentExecutionError",
    "NotSupportedForErpError",
    "RetryConfig",
    "SendResult",
    "Sender",
    "apply_intents",
]
