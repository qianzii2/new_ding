# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaNotifier — Saga 生命周期通知器.

订阅 EventBus 中的 SagaCompleted 事件，发送通知:
- 钉钉群消息
- 企业微信
- 邮件
- 自定义回调

示例::

    notifier = SagaNotifier(
        bus=my_event_bus,
        bot=dingtalk_bot,
        channel="saga-alerts",
    )

    # 订阅通知
    notifier.subscribe()

    # 取消订阅
    notifier.unsubscribe()

    # 或使用上下文管理器
    async with SagaNotifier(bus, bot) as n:
        await saga.run(env)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.orchestration.saga import SagaCompleted, SagaStatus
from corepkg.runtime.event import EventBus, Subscription
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from adapters.messaging import BotInstance

logger = get_logger(__name__)


class SagaNotifier:
    """Saga 生命周期通知器.

    订阅 EventBus 的 SagaCompleted 事件，根据状态发送通知.

    示例::

        notifier = SagaNotifier(
            bus=event_bus,
            bot=dingtalk_bot,
            channel="saga-alerts",
        )
        notifier.subscribe()

        # 不再需要时取消订阅
        notifier.unsubscribe()
    """

    def __init__(
        self,
        bus: EventBus,
        bot: BotInstance,
        *,
        channel: str = "default",
        notify_on: tuple[SagaStatus, ...] | None = None,
        notify_text: str = "🔔 Saga {saga_id} [{workflow_name}] {status}",
    ) -> None:
        """Initialize SagaNotifier.

        Args:
            bus: EventBus 实例.
            bot: BotInstance 用于发送消息.
            channel: 通知渠道 (对应 bot.conversation_windows 的 key).
            notify_on: 要通知的状态列表, None 表示全部. 接受 ``SagaStatus`` enum
                (StrEnum); 兼容传字符串写法但内部归一为 enum.
            notify_text: 通知模板, 支持 {saga_id}, {workflow_name}, {status}, {emoji}.
        """
        self._bus = bus
        self._bot = bot
        self._channel = channel
        # 把传入的 ``notify_on`` 归一为 ``SagaStatus`` tuple. 接受 str 写法
        # (如 ``"failed"``) 是为了兼容遗留脚本 -- 实际类型安全路径是传 enum.
        self._notify_on: tuple[SagaStatus, ...] | None = (
            tuple(SagaStatus(s) for s in notify_on) if notify_on else None
        )
        self._notify_text = notify_text
        self._sub: Subscription | None = None

    @property
    def channel(self) -> str:
        """通知渠道名称."""
        return self._channel

    def subscribe(self) -> None:
        """订阅 SagaCompleted 事件."""
        if self._sub is not None:
            logger.warning("SagaNotifier 已订阅,先取消再订阅")
            self.unsubscribe()

        self._sub = self._bus.subscribe(SagaCompleted, self._on_event)
        logger.info("SagaNotifier 已订阅 | channel=%s", self._channel)

    def unsubscribe(self) -> None:
        """取消订阅."""
        if self._sub is not None:
            self._sub.unsubscribe()
            self._sub = None
            logger.info("SagaNotifier 已取消订阅")

    async def __aenter__(self) -> SagaNotifier:
        """异步上下文管理器入口."""
        self.subscribe()
        return self

    async def __aexit__(self, *_: object) -> None:
        """异步上下文管理器退出."""
        self.unsubscribe()

    async def _on_event(self, event: SagaCompleted) -> None:
        """处理来自 EventBus 的事件回调."""
        await self.notify(event)

    async def notify(self, event: SagaCompleted) -> None:
        """根据配置判断是否发送通知.

        Args:
            event: Saga 完成事件.
        """
        # 检查是否需要通知
        if self._notify_on is not None and event.status not in self._notify_on:
            return

        try:
            text = self._format_message(event)
            await self._send_notification(text, event)
        except Exception:
            logger.exception("Saga 通知发送失败 | saga=%s", event.saga_id)

    def _format_message(self, event: SagaCompleted) -> str:
        """格式化通知消息.

        Args:
            event: Saga 完成事件.

        Returns:
            str: 格式化后的消息.
        """
        # 状态 emoji 映射.
        # 注意 ``SagaStatus`` 是 StrEnum (value == name 小写字符串), 故
        # ``event.status.value == event.status`` -- ``status_emoji`` 字典
        # 直接以 enum 本身为 key 更类型安全; 这里保留 ``.value`` 是为了
        # 与序列化/日志中的字面量约定保持一致, 实际比较走 enum.__eq__.
        status_emoji = {
            SagaStatus.DONE: "✅",
            SagaStatus.FAILED: "❌",
            SagaStatus.COMPENSATED: "↩️",
            SagaStatus.COMPENSATE_FAILED: "⚠️",
        }
        emoji = status_emoji.get(event.status, "📋")

        # ``{emoji}`` 已经在 format_map 里被替换, 不需要额外 .replace.
        # 之前 line 163 的 ``message.replace("{emoji}", emoji)`` 是历史死代码 --
        # ``format_map`` 已覆盖全部占位符, 再次 replace 永远 noop.
        message = self._notify_text.format_map({
            "saga_id": event.saga_id,
            "workflow_name": event.workflow_name,
            "status": event.status,
            "emoji": emoji,
        })

        # 添加 trace_id (如果有)
        if event.trace_id:
            message = f"{message}\n\n📎 trace_id: `{event.trace_id}`"

        return message

    async def _send_notification(self, text: str, event: SagaCompleted) -> None:
        """发送通知.

        Args:
            text: 通知文本.
            event: 原始事件.
        """
        await self._bot.send_text(text, conversation_window=self._channel)
        logger.debug(
            "Saga 通知已发送 | saga=%s | status=%s",
            event.saga_id,
            event.status,
        )


# -----------------------------------------------------------------------------
# 增强版: 支持多个通知渠道和条件过滤
# -----------------------------------------------------------------------------


class SagaAlertPolicy:
    """Saga 告警策略."""

    def __init__(
        self,
        *,
        failed_only: bool = False,
        long_running_threshold_seconds: float | None = None,
    ) -> None:
        """Initialize SagaAlertPolicy.

        Args:
            failed_only: 只在失败时通知.
            long_running_threshold_seconds: 超时阈值,超过则告警.
        """
        self.failed_only = failed_only
        self.long_running_threshold = long_running_threshold_seconds

    def should_notify(self, event: SagaCompleted) -> bool:
        """判断是否应触发通知.

        策略组合语义:
            - failed_only=True: 仅对 failed/compensate_failed 状态通知;其他状态返回 False
            - long_running_threshold=X: 仅当 duration >= X 时返回 True;无 duration 字段时返回 True
            - 两者可组合: failed_only=True 且 duration >= X 时才通知

        Args:
            event: Saga 完成事件.

        Returns:
            bool: True 表示应通知, False 表示跳过.
        """
        # failed_only 策略
        if self.failed_only and event.status not in (
            SagaStatus.FAILED,
            SagaStatus.COMPENSATE_FAILED,
        ):
            return False

        # 超时告警策略
        if self.long_running_threshold is not None:
            duration = getattr(event, "duration_seconds", None)
            if duration is None:
                # 没有 duration 字段时跳过超时判断
                pass
            elif duration < self.long_running_threshold:
                return False

        return True


class SagaNotifierGroup:
    """Saga 通知器组,支持多个策略.

    示例::

        group = SagaNotifierGroup(bus)

        # 添加不同策略的通知器
        group.add(
            SagaNotifier(bot1, notify_on=["failed", "compensate_failed"]),
            policy=SagaAlertPolicy(failed_only=True),
        )
        group.add(
            SagaNotifier(bot2, channel="ops"),
            policy=SagaAlertPolicy(long_running_threshold_seconds=300),
        )

        group.subscribe()
    """

    def __init__(self, bus: EventBus) -> None:
        """Initialize SagaNotifierGroup.

        Args:
            bus: EventBus 实例.
        """
        self._bus = bus
        self._notifiers: list[tuple[SagaNotifier, SagaAlertPolicy | None]] = []
        self._sub: Subscription | None = None

    def add(
        self,
        notifier: SagaNotifier,
        policy: SagaAlertPolicy | None = None,
    ) -> None:
        """添加通知器.

        Args:
            notifier: SagaNotifier 实例.
            policy: 告警策略 (可选,默认为 None=所有事件都通知).
        """
        if policy is None:
            logger.debug(
                "SagaNotifierGroup: notifier added without policy, "
                "will notify on all events | channel=%s",
                notifier.channel,
            )
        self._notifiers.append((notifier, policy))

    def subscribe(self) -> None:
        """订阅 SagaNotifierGroup.

        group 模式下 _dispatch 是唯一入口:不再单独触发 notifier.subscribe(),
        而是由 _dispatch 统一调用 notifier.notify()(policy=None 时也会调用,
        因此 notify_on 过滤在 group 模式下被 policy 完全替代)。
        """
        self._sub = self._bus.subscribe(SagaCompleted, self._dispatch)
        logger.info("SagaNotifierGroup 已订阅 | count=%d", len(self._notifiers))

    def unsubscribe(self) -> None:
        """取消所有订阅."""
        for notifier, _ in self._notifiers:
            notifier.unsubscribe()

        if self._sub is not None:
            self._sub.unsubscribe()
            self._sub = None

    async def __aenter__(self) -> SagaNotifierGroup:
        self.subscribe()
        return self

    async def __aexit__(self, *_: object) -> None:
        self.unsubscribe()

    async def _dispatch(self, event: SagaCompleted) -> None:
        """派发事件到所有符合条件的通知器.

        Args:
            event: Saga 完成事件.
        """
        for notifier, policy in self._notifiers:
            if policy is not None and not policy.should_notify(event):
                continue

            await notifier.notify(event)


__all__ = [
    "SagaAlertPolicy",
    "SagaNotifier",
    "SagaNotifierGroup",
]
