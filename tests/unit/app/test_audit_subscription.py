# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 启动时默认订阅 AuditFileSink 测试."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from app import App, AppConfig, AuditConfig
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import audit_log
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.events import AuditLogRaised
from corepkg.runtime.handler import handler


class _TestAppAuditSinkInstalled:
    @staticmethod
    def test_default_sink_subscribed(tmp_path: Path) -> None:
        audit_dir = str(tmp_path / "audit")
        cfg = AppConfig(audit=AuditConfig(enabled=True, sink_dir=audit_dir))
        app = App.from_config(cfg)

        # 验证 bus 上有 AuditLogRaised 订阅者
        assert app.bus.subscriber_count(AuditLogRaised) == 1
        assert app._audit_sink is not None

    @staticmethod
    def test_disabled_means_no_subscriber() -> None:
        cfg = AppConfig(audit=AuditConfig(enabled=False))
        app = App.from_config(cfg)

        assert app.bus.subscriber_count(AuditLogRaised) == 0
        assert app._audit_sink is None


class _TestAppAuditSinkEndToEnd:
    @staticmethod
    async def test_handler_audit_log_end_to_end(tmp_path: Path) -> None:
        """handler return [audit_log(...)] 后, 文件 sink 应写出对应记录."""
        audit_dir = str(tmp_path / "audit")
        cfg = AppConfig(audit=AuditConfig(enabled=True, sink_dir=audit_dir))
        app = App.from_config(cfg)

        @handler(rules=[RegexRule(r".*")], block=True, name="audit_test")
        async def audit_test_handler(env: Envelope, send: Any) -> list:
            await asyncio.sleep(0)
            del env, send
            return [audit_log("order.queried", order_id="99999")]

        app.register_handler(audit_test_handler)

        env = Envelope(
            type="dingtalk.message",
            text="查询订单 99999",
            source=SourceRef(kind=SourceKind.DINGTALK, name="test"),
        )

        await app.start()
        await app.dispatch(env)

        # 等待 fire-and-forget task 落到磁盘
        await asyncio.sleep(0.2)
        await app.stop()

        # 检查 sink 文件存在
        log_files = list(Path(audit_dir).glob("audit-*.jsonl"))
        assert len(log_files) >= 1

        content = log_files[0].read_text(encoding="utf-8")
        records = [json.loads(ln) for ln in content.strip().split("\n") if ln]
        assert any(
            r["action"] == "order.queried" and r["payload"]["order_id"] == "99999"
            for r in records
        )


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestAppAuditSinkInstalled = _TestAppAuditSinkInstalled
TestAppAuditSinkEndToEnd = _TestAppAuditSinkEndToEnd


__all__ = [
    "TestAppAuditSinkEndToEnd",
    "TestAppAuditSinkInstalled",
]
