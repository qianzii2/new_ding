# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""sender.apply_intents 审计分支测试.

不依赖完整 App 启动,直接构造 apply_intents 调用的最小输入,
验证 audit_log Intent 触发 AuditLogRaised 事件派发.
"""

from __future__ import annotations

import asyncio

from corepkg.contracts.intent import (
    AuditLogIntent,
    audit_log,
)
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import AuditLogRaised
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.sender import apply_intents


class _TestApplyIntentsAuditDispatch:
    @staticmethod
    async def test_audit_log_emits_event() -> None:
        bus = EventBus()
        await bus.start()
        received: list[AuditLogRaised] = []

        async def collect(event: AuditLogRaised) -> None:
            await asyncio.sleep(0)
            received.append(event)

        bus.subscribe(AuditLogRaised, collect)

        intents = [
            AuditLogIntent(
                payload={"action": "order.queried", "order_id": "123"},
                env_id="env_1",
                trace_id="trace_1",
            ),
        ]
        # 无 peer, 必然所有 intent 走 skipped 分支, audit_log 走事件分支
        result = await apply_intents(
            intents,
            peers=PeerRegistry(),
            bus=bus,
        )

        # 等待 fire-and-forget task 完成
        await asyncio.sleep(0.05)

        try:
            assert result.succeeded == 1
            assert len(received) == 1
            evt = received[0]
            assert evt.action == "order.queried"
            assert evt.payload["order_id"] == "123"
            assert evt.env_id == "env_1"
            assert evt.trace_id == "trace_1"
            assert evt.timestamp > 0
        finally:
            await bus.stop()

    @staticmethod
    async def test_audit_log_no_bus_logs_warning(caplog) -> None:
        # 没传 bus 时 sender 应打 warning
        intents = [
            AuditLogIntent(
                payload={"action": "x"},
                env_id="e",
                trace_id="t",
            ),
        ]

        with caplog.at_level("WARNING"):
            result = await apply_intents(
                intents,
                peers=PeerRegistry(),
                # bus 缺省
            )

        assert result.succeeded == 1
        # 至少有一条 "无 bus 配置" 警告
        assert any("无 bus 配置" in r.message or "audit_log" in r.message for r in caplog.records)

    @staticmethod
    async def test_audit_log_no_subscriber_logs_warning(caplog) -> None:
        # 传 bus 但无订阅者: sender 应打 "审计可观测性失效" 警告
        bus = EventBus()
        await bus.start()
        intents = [
            AuditLogIntent(
                payload={"action": "x"},
                env_id="e",
                trace_id="t",
            ),
        ]

        with caplog.at_level("WARNING"):
            result = await apply_intents(
                intents,
                peers=PeerRegistry(),
                bus=bus,
            )
            await asyncio.sleep(0.05)  # wait dispatch
        await bus.stop()

        assert result.succeeded == 1
        assert any("无任何订阅方" in r.message or "可观测性" in r.message for r in caplog.records)

    @staticmethod
    async def test_remember_removed_skipped_cleanly() -> None:
        """v0.9 移除 RememberIntent 后, AuditLogIntent 仍触发事件."""
        bus = EventBus()
        await bus.start()
        received: list[AuditLogRaised] = []

        async def collect(event: AuditLogRaised) -> None:
            await asyncio.sleep(0)
            received.append(event)

        bus.subscribe(AuditLogRaised, collect)

        # AuditLogIntent 仍应触发 AuditLogRaised
        intents: list[Any] = [
            AuditLogIntent(
                payload={"action": "test", "k": "v"},
                env_id="e",
                trace_id="t",
            ),
        ]
        result = await apply_intents(
            intents,
            peers=PeerRegistry(),
            bus=bus,
        )
        await asyncio.sleep(0.05)
        await bus.stop()

        assert result.succeeded == 1
        assert len(received) == 1
        assert received[0].action == "test"


class _TestAuditLogFactoryEmits:
    @staticmethod
    async def test_audit_log_factory_function() -> None:
        """audit_log(action, **fields) 工厂生成的 Intent 也能走通."""
        bus = EventBus()
        await bus.start()
        received: list[AuditLogRaised] = []

        async def collect(event: AuditLogRaised) -> None:
            await asyncio.sleep(0)
            received.append(event)

        bus.subscribe(AuditLogRaised, collect)

        intents = [
            audit_log("order.queried", order_id="12345", user_id="u1"),
        ]
        await apply_intents(
            intents,
            peers=PeerRegistry(),
            bus=bus,
        )
        await asyncio.sleep(0.05)
        await bus.stop()

        assert len(received) == 1
        assert received[0].payload["order_id"] == "12345"
        assert received[0].payload["user_id"] == "u1"
        assert received[0].action == "order.queried"


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestApplyIntentsAuditDispatch = _TestApplyIntentsAuditDispatch
TestAuditLogFactoryEmits = _TestAuditLogFactoryEmits


__all__ = [
    "TestApplyIntentsAuditDispatch",
    "TestAuditLogFactoryEmits",
]
