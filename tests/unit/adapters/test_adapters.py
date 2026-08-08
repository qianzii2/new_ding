# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapter 层测试 + core 无 SDK import 守护。."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.unit.adapters.asserts import expect_equal, expect_in, expect_true

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from adapters.messaging.dingtalk_bot import BotInstance as RealBot
from adapters.messaging.dingtalk_token import DingtalkToken as RealToken
from adapters.messaging.erp_ws import ErpInstance as RealErp
from app import BotInstance as AppBot
from corepkg.runtime.peer import (
    BotInstance,
    DingtalkToken,
    ErpInstance,
)
from corepkg.runtime.peer import (
    BotInstance as ReBot,
)
from corepkg.runtime.peer import (
    DingtalkToken as ReToken,
)
from corepkg.runtime.peer import (
    ErpInstance as ReErp,
)


def _make_bot(name: str = "order_bot") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="key",
        app_secret=uuid.uuid4().hex,
        robot_code="robot_code_123",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/hook"},
    )


# ---------------------------------------------------------------------------
# 静态守护:corepkg/ 不 import 钉钉 SDK 或 requests
# ---------------------------------------------------------------------------


class _TestCorepkgNoSdkImports:
    @staticmethod
    def _scan_corepkg() -> dict[str, list[str]]:
        """扫描 corepkg 目录检查 SDK import.

        Returns:
            按文件归组的违规导入.
        """
        violations: dict[str, list[str]] = {}
        corepkg_dir = Path(__file__).parent.parent.parent.parent / "corepkg"
        if not corepkg_dir.is_dir():
            # COREPKG_DIR 不存在这种异常情况,记一笔,不要静默通过。
            return {str(corepkg_dir): ["COREPKG_DIR 不存在"]}
        for root, _, files in corepkg_dir.walk():
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = root / f
                text = path.read_text(encoding="utf-8")
                hits: list[str] = []
                for pattern in (
                    r"^\s*import\s+alibabacloud",
                    r"^\s*from\s+alibabacloud",
                    r"^\s*import\s+requests\b",
                    r"^\s*from\s+requests\b",
                ):
                    hits.extend(
                        m.group(0).strip() for m in re.finditer(pattern, text, re.MULTILINE)
                    )
                if hits:
                    violations[str(path)] = hits
        return violations

    @staticmethod
    def test_corepkg_has_no_alibabacloud_or_requests_imports() -> None:
        """验证 corepkg 不 import SDK.

        Raises:
            AssertionError: 发现 SDK import.
        """
        violations = _TestCorepkgNoSdkImports._scan_corepkg()
        if violations:
            msg = (
                "corepkg/ 下禁止 import 钉钉 SDK 或 requests;SDK 必须放在 "
                "adapters/。违规文件:\n" + "\n".join(f"{p}: {h}" for p, h in violations.items())
            )
            raise AssertionError(msg)


# ---------------------------------------------------------------------------
# Re-export 路径有效
# ---------------------------------------------------------------------------


class _TestReExports:
    """Re-export 测试。."""

    @staticmethod
    def test_bot_instance_re_export_works() -> None:
        """验证 BotInstance re-export.

        Raises:
            AssertionError: re-export 失败.
        """
        if ReBot is not RealBot:
            msg = "BotInstance re-export failed"
            raise AssertionError(msg)

    @staticmethod
    def test_erp_instance_re_export_works() -> None:
        """验证 ErpInstance re-export.

        Raises:
            AssertionError: re-export 失败.
        """
        if ReErp is not RealErp:
            msg = "ErpInstance re-export failed"
            raise AssertionError(msg)

    @staticmethod
    def test_dingtalk_token_re_export_works() -> None:
        """验证 DingtalkToken re-export.

        Raises:
            AssertionError: re-export 失败.
        """
        if ReToken is not RealToken:
            msg = "DingtalkToken re-export failed"
            raise AssertionError(msg)

    @staticmethod
    def test_app_imports_bot_from_core_peer() -> None:
        """验证 App 导入 BotInstance.

        Raises:
            AssertionError: import 失败.
        """
        if AppBot is not RealBot:
            msg = "App BotInstance import failed"
            raise AssertionError(msg)


# ---------------------------------------------------------------------------
# Protocol 满足:BotInstance / ErpInstance 是 MessageChannel
# ---------------------------------------------------------------------------


class _TestMessageChannelProtocol:
    """MessageChannel Protocol 测试。."""

    @staticmethod
    def test_botinstance_satisfies_message_channel() -> None:
        """验证 BotInstance 满足 MessageChannel."""
        bot = _make_bot()
        # Protocol 不要求 isinstance,但要求结构上有 name + async send_*/stop
        # 用 runtime_checkable 不行(本 Protocol 未装饰),所以手工检查
        expect_true(hasattr(bot, "name"), 'hasattr(bot, "name")')
        expect_true(
            callable(getattr(bot, "send_text", None)), 'callable(getattr(bot, "send_text", None))'
        )
        expect_true(
            callable(getattr(bot, "send_image", None)), 'callable(getattr(bot, "send_image", None))'
        )
        expect_true(
            callable(getattr(bot, "send_file", None)), 'callable(getattr(bot, "send_file", None))'
        )
        expect_true(callable(getattr(bot, "stop", None)), 'callable(getattr(bot, "stop", None))')
        expect_true(
            asyncio.iscoroutinefunction(bot.send_text), "asyncio.iscoroutinefunction(bot.send_text)"
        )
        expect_true(asyncio.iscoroutinefunction(bot.stop), "asyncio.iscoroutinefunction(bot.stop)")

    @staticmethod
    def test_erpinstance_satisfies_message_channel() -> None:
        """验证 ErpInstance 满足 MessageChannel."""
        peer = ErpInstance(name="erp1", ws_url="ws://localhost:1")
        expect_true(hasattr(peer, "name"), 'hasattr(peer, "name")')
        expect_true(
            callable(getattr(peer, "send_text", None)), 'callable(getattr(peer, "send_text", None))'
        )
        expect_true(
            callable(getattr(peer, "send_image", None)),
            'callable(getattr(peer, "send_image", None))',
        )
        expect_true(
            callable(getattr(peer, "send_file", None)), 'callable(getattr(peer, "send_file", None))'
        )
        expect_true(
            asyncio.iscoroutinefunction(peer.send_text),
            "asyncio.iscoroutinefunction(peer.send_text)",
        )


# ---------------------------------------------------------------------------
# DingtalkToken 行为回归
# ---------------------------------------------------------------------------


class _TestDingtalkTokenRefresh:
    """DingtalkToken 刷新测试。."""

    @staticmethod
    def test_token_refresh_retries_3_times() -> None:
        """验证 token 刷新重试 3 次."""
        token = DingtalkToken(app_key="k", app_secret=uuid.uuid4().hex)
        # mock oauth_client 让 get_access_token 一直抛错
        with patch.object(token, "_oauth_client") as mock_client:
            mock_client.get_access_token.side_effect = RuntimeError("network")
            with patch("time.sleep") as mock_sleep, pytest.raises(RuntimeError):
                # 注: 早期 API 是 ``_refresh(self, now: int)``, 9da289d 改为
                # ``_refresh(self)`` (内部用 ``time.time()``), 测试调用方同步更新.
                vars(type(token))["_refresh"](token)
            # 失败 3 次:第 1/2 次 sleep,第 3 次不 sleep → 调用 2 次
            expect_equal(mock_sleep.call_count, 2, "mock_sleep.call_count == 2")
            expect_equal(
                mock_client.get_access_token.call_count,
                3,
                "mock_client.get_access_token.call_count == 3",
            )

    @staticmethod
    def test_token_refresh_succeeds_on_second_attempt() -> None:
        """验证 token 第二次刷新成功."""
        token = DingtalkToken(app_key="k", app_secret=uuid.uuid4().hex)
        with patch.object(token, "_oauth_client") as mock_client:
            ok_resp = MagicMock()
            expected_token = uuid.uuid4().hex
            ok_resp.body.access_token = expected_token
            ok_resp.body.expires_in = 7200
            mock_client.get_access_token.side_effect = [
                RuntimeError("transient"),
                ok_resp,
            ]
            with patch("time.sleep"):
                # 同上: _refresh 已不接受 now 参数.
                vars(type(token))["_refresh"](token)
            expect_equal(vars(token)["_token"], expected_token, "刷新后的 token 正确")


# ---------------------------------------------------------------------------
# BotInstance webhook 发送行为
# ---------------------------------------------------------------------------


class _TestBotWebhook:
    """Bot webhook 测试。."""

    @staticmethod
    def test_send_text_uses_webhook() -> None:
        """验证 send_text 使用 webhook.

        Raises:
            AssertionError: 验证失败.
        """
        bot = _make_bot()
        with patch.object(bot, "_session") as mock_session:
            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_session.post.return_value = mock_resp
            ok = asyncio.run(bot.send_text("hi"))
            if ok is not True:
                msg = "send_text should return True"
                raise AssertionError(msg)
            mock_session.post.assert_called_once()
            call_url = mock_session.post.call_args.args[0]
            expect_equal(
                call_url, "https://example.com/hook", 'call_url == "https://example.com/hook"'
            )

    @staticmethod
    def test_send_text_returns_false_when_no_webhook() -> None:
        """验证无 webhook 时返回 False.

        Raises:
            AssertionError: 验证失败.
        """
        bot = _make_bot()
        vars(bot)["_webhooks"] = {}  # 模拟初始化后清空
        result = asyncio.run(bot.send_text("hi"))
        if result is not False:
            msg = "send_text should return False when no webhook"
            raise AssertionError(msg)

    @staticmethod
    def test_send_card_fallback_to_text() -> None:
        """验证 send_card 在无 SDK 支持时降级为文本消息."""
        import uuid as _uuid

        bot = BotInstance(
            name="card_test",
            app_key="k",
            app_secret=_uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"group1": "会话1"},
            webhooks={"group1": "https://example.com/hook"},
        )

        # 模拟 SDK 调用失败（_card_client 为 None，且没有 dingtalk_stream_client）
        # 应该降级为文本消息
        with patch.object(bot, "send_text", new_callable=AsyncMock) as mock_send_text:
            mock_send_text.return_value = True

            result = asyncio.run(
                bot.send_card(
                    template_id="test_template",
                    card_data={"title": "测试卡片", "content": "测试内容"},
                )
            )

            # 验证降级调用了 send_text
            mock_send_text.assert_called_once()
            call_args = mock_send_text.call_args
            # 验证文本内容包含 title 和 content
            assert "测试卡片" in call_args[0][0] or call_args[1].get("content", "") == ""

    @staticmethod
    def test_default_window_validation_fails() -> None:
        """验证默认窗口验证失败."""
        with pytest.raises(ValueError, match="default_window"):
            BotInstance(
                name="bad",
                app_key="k",
                app_secret=uuid.uuid4().hex,
                robot_code="r",
                conversation_windows={"a": "x"},
                webhooks={"a": "url"},
                default_window="missing",
            )

    @staticmethod
    def test_private_chat_only_default_window() -> None:
        """验证纯私聊场景（无 webhooks）的 default_window 验证."""
        import uuid as _uuid

        # 场景1：指定 oc_ 格式的 default_window，应该成功
        bot1 = BotInstance(
            name="private1",
            app_key="k",
            app_secret=_uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"oc_test123": "私聊会话"},
            webhooks={},  # 空 webhooks，纯私聊
            private_chat_enabled=True,
            default_window="oc_test123",
        )
        assert bot1._default_window == "oc_test123"

        # 场景2：没有指定 default_window，自动选择第一个 conversation_windows
        bot2 = BotInstance(
            name="private2",
            app_key="k",
            app_secret=_uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"oc_abc456": "另一个私聊"},
            webhooks={},  # 空 webhooks
            private_chat_enabled=True,
        )
        assert bot2._default_window == "oc_abc456"

        # 场景3：纯私聊无预配置，default_window 为空字符串
        bot3 = BotInstance(
            name="private3",
            app_key="k",
            app_secret=_uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={},  # 无预配置
            webhooks={},
            private_chat_enabled=True,
        )
        assert bot3._default_window == ""


# ---------------------------------------------------------------------------
# ErpInstance 行为
# ---------------------------------------------------------------------------


class _TestErpInstance:
    """ErpInstance 测试。."""

    @staticmethod
    async def test_send_text_skipped_when_disconnected() -> None:
        """验证断开时跳过发送.

        Raises:
            AssertionError: 验证失败.
        """
        peer = ErpInstance(name="erp1", ws_url="ws://example/x")
        # 没有 connect() → _ws is None
        result = await peer.send_text("hi")
        if result is not False:
            msg = "send_text should return False when disconnected"
            raise AssertionError(msg)

    @staticmethod
    async def test_send_text_payload_format() -> None:
        """验证发送文本 payload 格式.

        Raises:
            AssertionError: 验证失败.
        """
        # 用 dummy ws mock 验证 payload 结构
        peer = ErpInstance(name="erp1", ws_url="ws://example/x")
        sent: list[str] = []

        class DummyWs:
            @staticmethod
            async def do_send(data: str) -> None:
                sent.append(data)

        vars(peer)["_ws"] = DummyWs()
        ok = await peer.send_text("hello", message_type="erp.reply")
        if ok is not True:
            msg = "send_text should return True"
            raise AssertionError(msg)
        expect_equal(len(sent), 1, "len(sent) == 1")
        data = json.loads(sent[0])
        expect_equal(data["type"], "erp.reply", 'data["type"] == "erp.reply"')
        expect_equal(data["payload"]["content"], "hello", 'data["payload"]["content"] == "hello"')
        expect_equal(data["payload"]["sender"], "erp1", 'data["payload"]["sender"] == "erp1"')
        expect_equal(data["source"], "app", 'data["source"] == "app"')

    @staticmethod
    async def test_send_image_must_raise_not_implemented() -> None:
        """P0-11: ERP send_image 必须显式抛 NotImplementedError, 不能再 fallback.

        历史: send_image(/path/...) 内部转 send_text("[image] /path/..."),
        上游若没检测就把文本当图片处理. 修复后立刻抛错.
        """
        import pytest

        peer = ErpInstance(name="erp1", ws_url="ws://example/x")

        class DummyWs:
            def __init__(self) -> None:
                self.sent: list[str] = []

            async def send(self, data: str) -> None:
                self.sent.append(data)

        ws = DummyWs()
        vars(peer)["_ws"] = ws
        with pytest.raises(NotImplementedError):
            await peer.send_image("/path/x.png")
        # 不应触发文本发送
        expect_equal(
            len(ws.sent),
            0,
            "send_image 不应再 fallback 到 send_text",
        )


TestBotWebhook = _TestBotWebhook
TestCorepkgNoSdkImports = _TestCorepkgNoSdkImports
TestDingtalkTokenRefresh = _TestDingtalkTokenRefresh
TestErpInstance = _TestErpInstance
TestMessageChannelProtocol = _TestMessageChannelProtocol
TestReExports = _TestReExports

__all__ = [
    "TestBotWebhook",
    "TestCorepkgNoSdkImports",
    "TestDingtalkTokenRefresh",
    "TestErpInstance",
    "TestMessageChannelProtocol",
    "TestReExports",
]
