# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""窗口解析专项测试: _resolve_window / _parse_window."""

from __future__ import annotations

import pytest

from adapters.messaging.dingtalk_bot._base import _BotInstance


def _make_bot(**overrides: object) -> _BotInstance:
    kwargs = {
        "name": "test_bot",
        "app_key": "k",
        "app_secret": "s",
        "robot_code": "r",
        "conversation_windows": {"group1": "cid_aaa", "group2": "cid_bbb"},
        "webhooks": {"group1": "https://hook.example.com/g1", "group2": "https://hook.example.com/g2"},
    }
    kwargs.update(overrides)
    return _BotInstance(**kwargs)


class TestResolveWindow:
    """_resolve_window 解析."""

    def test_session_prefix_passthrough(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("session:https://s.example.com/w|cid:cid_aaa")
        assert result == "session:https://s.example.com/w|cid:cid_aaa"

    def test_cid_prefix_passthrough(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("cid:cid_abc")
        assert result == "cid:cid_abc"

    def test_p2p_prefix_passthrough(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("p2p:conv_abc")
        assert result == "p2p:conv_abc"

    def test_oc_prefix_passthrough(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("oc_xxx")
        assert result == "oc_xxx"

    def test_group_name_resolves(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("group1")
        assert result == "group1"

    def test_group_name_no_webhook_raises(self) -> None:
        bot = _make_bot(webhooks={})
        with pytest.raises(KeyError, match="无 webhook"):
            bot._resolve_window("group1")

    def test_reverse_lookup_conv_id(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window("cid_aaa")
        assert result == "group1"

    def test_unknown_window_raises(self) -> None:
        bot = _make_bot()
        with pytest.raises(KeyError, match="未知 window"):
            bot._resolve_window("unknown_group")

    def test_empty_window_raises(self) -> None:
        bot = _make_bot(private_chat_enabled=True)
        bot._default_window = ""
        with pytest.raises(KeyError, match="无可用的会话窗口"):
            bot._resolve_window(None)

    def test_none_uses_default(self) -> None:
        bot = _make_bot()
        result = bot._resolve_window(None)
        assert result == "group1"  # 第一个 key 作为默认


class TestParseWindow:
    """_parse_window 解析复合编码."""

    def test_session_with_cid_fallback(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window(
            "session:https://s.example.com/w|cid:cid_aaa"
        )
        assert ch == "session"
        assert conv == "https://s.example.com/w"
        assert fb_ch == "org_group"
        assert fb_id == "cid_aaa"

    def test_session_with_p2p_fallback(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window(
            "session:https://s.example.com/w|p2p:conv_abc"
        )
        assert ch == "session"
        assert fb_ch == "private"
        assert fb_id == "conv_abc"

    def test_session_no_fallback(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window(
            "session:https://s.example.com/w"
        )
        assert ch == "session"
        assert fb_ch is None
        assert fb_id is None

    def test_cid_standalone(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window("cid:cid_aaa")
        assert ch == "org_group"
        assert conv == "cid_aaa"
        assert fb_ch is None

    def test_p2p_standalone(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window("p2p:conv_abc")
        assert ch == "private"
        assert conv == "conv_abc"
        assert fb_ch is None

    def test_oc_standalone(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window("oc_xxx")
        assert ch == "private"
        assert conv == "oc_xxx"
        assert fb_ch is None

    def test_webhook_standalone(self) -> None:
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window("group1")
        assert ch == "webhook"
        assert conv == "group1"
        assert fb_ch is None

    def test_session_url_with_port(self) -> None:
        """session URL 含端口号不应被截断."""
        ch, conv, fb_ch, fb_id = _BotInstance._parse_window(
            "session:https://host:8080/webhook|cid:cid_aaa"
        )
        assert conv == "https://host:8080/webhook"
        assert "8080" in conv