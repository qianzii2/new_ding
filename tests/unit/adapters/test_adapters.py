"""Adapter 层测试 + core 无 SDK import 守护。"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from corepkg.runtime.peer import BotInstance, DingtalkToken, ErpInstance, PeerRegistry
from corepkg.runtime.ports import MessageChannel


def _make_bot(name: str = "order_bot") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="key",
        app_secret="secret",
        robot_code="robot_code_123",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/hook"},
    )


# ---------------------------------------------------------------------------
# 静态守护:corepkg/ 不 import 钉钉 SDK 或 requests
# ---------------------------------------------------------------------------

class TestCorepkgNoSdkImports:
    """PR-18:路径从旧 ``core/`` 改为 ``corepkg/``(历史目录已迁移)。

    旧实现扫描 ``<repo>/tests/core``,目录根本不存在,测试 vacuously 通过,
    没有任何守护作用。改扫 ``<repo>/corepkg``,覆盖真正的核心代码。
    """

    COREPKG_DIR = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
        "corepkg",
    )

    def _scan_corepkg(self) -> dict[str, list[str]]:
        violations: dict[str, list[str]] = {}
        if not os.path.isdir(self.COREPKG_DIR):
            # COREPKG_DIR 不存在这种异常情况,记一笔,不要静默通过。
            return {self.COREPKG_DIR: ["COREPKG_DIR 不存在"]}
        for root, _, files in os.walk(self.COREPKG_DIR):
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(root, f)
                with open(path, "r", encoding="utf-8") as fp:
                    text = fp.read()
                hits: list[str] = []
                for pattern in (
                    r"^\s*import\s+alibabacloud",
                    r"^\s*from\s+alibabacloud",
                    r"^\s*import\s+requests\b",
                    r"^\s*from\s+requests\b",
                ):
                    for m in re.finditer(pattern, text, re.MULTILINE):
                        hits.append(m.group(0).strip())
                if hits:
                    violations[path] = hits
        return violations

    def test_corepkg_has_no_alibabacloud_or_requests_imports(self) -> None:
        violations = self._scan_corepkg()
        assert not violations, (
            "corepkg/ 下禁止 import 钉钉 SDK 或 requests;SDK 必须放在 "
            "adapters/。违规文件:\n"
            + "\n".join(f"{p}: {h}" for p, h in violations.items())
        )


# ---------------------------------------------------------------------------
# Re-export 路径有效
# ---------------------------------------------------------------------------

class TestReExports:
    def test_bot_instance_re_export_works(self) -> None:
        from corepkg.runtime.peer import BotInstance as ReBot
        from adapters.messaging.dingtalk_bot import BotInstance as RealBot
        assert ReBot is RealBot

    def test_erp_instance_re_export_works(self) -> None:
        from corepkg.runtime.peer import ErpInstance as ReErp
        from adapters.messaging.erp_ws import ErpInstance as RealErp
        assert ReErp is RealErp

    def test_dingtalk_token_re_export_works(self) -> None:
        from corepkg.runtime.peer import DingtalkToken as ReToken
        from adapters.messaging.dingtalk_token import DingtalkToken as RealToken
        assert ReToken is RealToken

    def test_app_imports_bot_from_core_peer(self) -> None:
        from app import BotInstance as AppBot
        from adapters.messaging.dingtalk_bot import BotInstance as RealBot
        assert AppBot is RealBot


# ---------------------------------------------------------------------------
# Protocol 满足:BotInstance / ErpInstance 是 MessageChannel
# ---------------------------------------------------------------------------

class TestMessageChannelProtocol:
    def test_botinstance_satisfies_message_channel(self) -> None:
        bot = _make_bot()
        # Protocol 不要求 isinstance,但要求结构上有 name + async send_*/stop
        # 用 runtime_checkable 不行(本 Protocol 未装饰),所以手工检查
        assert hasattr(bot, "name")
        assert callable(getattr(bot, "send_text", None))
        assert callable(getattr(bot, "send_image", None))
        assert callable(getattr(bot, "send_file", None))
        assert callable(getattr(bot, "stop", None))
        assert asyncio.iscoroutinefunction(bot.send_text)
        assert asyncio.iscoroutinefunction(bot.stop)

    def test_erpinstance_satisfies_message_channel(self) -> None:
        peer = ErpInstance(name="erp1", ws_url="ws://localhost:1")
        assert hasattr(peer, "name")
        assert callable(getattr(peer, "send_text", None))
        assert callable(getattr(peer, "send_image", None))
        assert callable(getattr(peer, "send_file", None))
        assert asyncio.iscoroutinefunction(peer.send_text)


# ---------------------------------------------------------------------------
# DingtalkToken 行为回归
# ---------------------------------------------------------------------------

class TestDingtalkTokenRefresh:
    def test_token_refresh_retries_3_times(self) -> None:
        token = DingtalkToken(app_key="k", app_secret="s")
        # mock oauth_client 让 get_access_token 一直抛错
        with patch.object(token, "_oauth_client") as mock_client:
            mock_client.get_access_token.side_effect = RuntimeError("network")
            with patch("time.sleep") as mock_sleep:
                with pytest.raises(RuntimeError):
                    token._refresh(0)
            # 失败 3 次:第 1/2 次 sleep,第 3 次不 sleep → 调用 2 次
            assert mock_sleep.call_count == 2
            assert mock_client.get_access_token.call_count == 3

    def test_token_refresh_succeeds_on_second_attempt(self) -> None:
        token = DingtalkToken(app_key="k", app_secret="s")
        with patch.object(token, "_oauth_client") as mock_client:
            ok_resp = MagicMock()
            ok_resp.body.access_token = "abc"
            ok_resp.body.expires_in = 7200
            mock_client.get_access_token.side_effect = [
                RuntimeError("transient"), ok_resp,
            ]
            with patch("time.sleep"):
                token._refresh(0)
            assert token._token == "abc"


# ---------------------------------------------------------------------------
# BotInstance webhook 发送行为
# ---------------------------------------------------------------------------

class TestBotWebhook:
    def test_send_text_uses_webhook(self) -> None:
        bot = _make_bot()
        with patch.object(bot, "_session") as mock_session:
            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_session.post.return_value = mock_resp
            ok = asyncio.run(bot.send_text("hi"))
            assert ok is True
            mock_session.post.assert_called_once()
            call_url = mock_session.post.call_args.args[0]
            assert "https://example.com/hook" == call_url

    def test_send_text_returns_false_when_no_webhook(self) -> None:
        bot = _make_bot()
        bot._webhooks = {}  # 模拟初始化后清空
        assert asyncio.run(bot.send_text("hi")) is False

    def test_default_window_validation_fails(self) -> None:
        with pytest.raises(ValueError):
            BotInstance(
                name="bad", app_key="k", app_secret="s", robot_code="r",
                conversation_windows={"a": "x"},
                webhooks={"a": "url"},
                default_window="missing",
            )


# ---------------------------------------------------------------------------
# ErpInstance 行为
# ---------------------------------------------------------------------------

class TestErpInstance:
    async def test_send_text_skipped_when_disconnected(self) -> None:
        peer = ErpInstance(name="erp1", ws_url="ws://example/x")
        # 没有 connect() → _ws is None
        assert await peer.send_text("hi") is False

    async def test_send_text_payload_format(self) -> None:
        # 用 dummy ws mock 验证 payload 结构
        peer = ErpInstance(name="erp1", ws_url="ws://example/x")
        sent: list[str] = []

        class DummyWs:
            async def send(self, data: str) -> None:
                sent.append(data)

        peer._ws = DummyWs()
        ok = await peer.send_text("hello", message_type="erp.reply")
        assert ok is True
        assert len(sent) == 1
        data = json.loads(sent[0])
        assert data["type"] == "erp.reply"
        assert data["payload"]["content"] == "hello"
        assert data["payload"]["from"] == "erp1"
        assert data["source"] == "app"

    async def test_send_image_falls_back_to_text(self) -> None:
        peer = ErpInstance(name="erp1", ws_url="ws://example/x")

        class DummyWs:
            def __init__(self) -> None:
                self.sent: list[str] = []
            async def send(self, data: str) -> None:
                self.sent.append(data)

        ws = DummyWs()
        peer._ws = ws
        ok = await peer.send_image("/path/x.png")
        assert ok is True
        assert "[image]" in json.loads(ws.sent[0])["payload"]["content"]


__all__ = [
    "TestCoreNoSdkImports",
    "TestReExports",
    "TestMessageChannelProtocol",
    "TestDingtalkTokenRefresh",
    "TestBotWebhook",
    "TestErpInstance",
]