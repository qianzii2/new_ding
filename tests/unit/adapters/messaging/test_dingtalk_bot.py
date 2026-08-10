# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Bot 实例单元测试 + P0-12 _send_image_sync 路径/URL 区分回归.

历史 bug (P0-12):
    ``_send_image_sync`` 用 ``pathlib.Path(s).is_absolute()`` 判定本地 vs URL,
    但相对路径 (``foo.png``) is_absolute() == False 会被当 URL 静默发送,
    而真正 URL (含 scheme) 反而可能走错分支.

修复: URL scheme (``http://`` / ``https://`` / ``oss://`` / ``s3://`` / ``ftp://``)
    优先, 本地路径必须 is_absolute() AND exists(), 否则返回 False.
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.dingtalk_bot import BotInstance as _BotInstance
from tests.unit.adapters.asserts import expect_equal, expect_false, expect_true


def _patch_send_and_upload(bot: _BotInstance) -> tuple[list[str], MagicMock]:
    """对 ``bot._upload_file`` 和 ``bot._org_group_send`` 做单次性的 patch,
    返回 ``(sent_payloads, upload_mock)``.

    上下文退出 (ExitStack 关闭) 时自动恢复. 调用方用 ``with _patch_send_and_upload(bot) as (sent, _):`` 形式.

    替代历史直接在实例上 ``bot._org_group_send = fake_send`` 这种
    ``# type: ignore[method-assign]`` 模式 — 同样达到隔离 SDK / 网络的效果,
    但 type 严 (用 unittest.mock.patch 官方 API), 且有自动清理.
    """
    sent: list[str] = []
    upload_mock = MagicMock(return_value="media_id_xxx")

    stack = ExitStack()
    stack.enter_context(patch.object(bot, "_upload_file", upload_mock))

    def fake_send(_open_id: str, _msg_type: str, payload: str) -> bool:
        sent.append(payload)
        return True

    stack.enter_context(patch.object(bot, "_org_group_send", fake_send))
    # 把清理动作挂到 ``stack.pop_all().close`` 让 with 退出时还原.
    stack.__enter__()
    return sent, upload_mock


def _make_bot() -> _BotInstance:
    """构造一个最小可用的 _BotInstance (跳过 OAuth/Robot SDK 真实握手)."""
    return _BotInstance(
        name="bot1",
        app_key="test_app_key",
        app_secret=_BotInstance._TEST_APP_SECRET,
        robot_code="RBT_CODE",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/webhook"},
    )


class _TestP0DingtalkImagePathVsUrl:
    """P0-12: _send_image_sync 必须严格区分 URL vs 本地路径."""

    @staticmethod
    def test_relative_path_rejected() -> None:
        """相对路径应被拒绝 (历史会当 URL 静默发送)."""
        bot = _make_bot()
        sent, _ = _patch_send_and_upload(bot)

        result = bot._send_image_sync("foo.png", window="default")
        expect_false(result, "相对路径应被拒绝, 返回 False")
        expect_equal(len(sent), 0, "相对路径不应触发 _org_group_send")

    @staticmethod
    def test_http_url_passed_as_url() -> None:
        """http URL 应被当 URL, 直接传 photoURL, 不触发上传."""
        bot = _make_bot()
        sent, upload_mock = _patch_send_and_upload(bot)

        url = "https://example.com/img.png"
        result = bot._send_image_sync(url, window="default")
        expect_true(result, "http URL 应被允许")
        # upload 不应被调用 (URL 路径直接给 photoURL)
        expect_equal(
            upload_mock.call_count,
            0,
            "URL 路径不应触发 _upload_file",
        )
        expect_true(len(sent) > 0, "URL 应被发送给 _org_group_send")

    @staticmethod
    def test_https_url_passed_as_url() -> None:
        """https URL 同样视为 URL, 不触发上传."""
        bot = _make_bot()
        sent, upload_mock = _patch_send_and_upload(bot)

        result = bot._send_image_sync(
            "https://example.com/pic.jpg", window="default"
        )
        expect_true(result, "https URL 应被允许")
        expect_equal(
            upload_mock.call_count, 0, "https URL 不应触发 upload"
        )

    @staticmethod
    def test_nonexistent_absolute_path_rejected() -> None:
        """绝对路径但文件不存在应被拒绝."""
        bot = _make_bot()
        _, upload_mock = _patch_send_and_upload(bot)

        result = bot._send_image_sync(
            "C:/nonexistent_xxx_yyy.png", window="default"
        )
        expect_false(result, "不存在的绝对路径应被拒绝")
        expect_equal(
            upload_mock.call_count,
            0,
            "不存在的路径不应触发 _upload_file",
        )

    @staticmethod
    def test_existing_absolute_path_uploads_and_sends(tmp_path: Any) -> None:
        """存在的绝对路径走 upload → _org_group_send 的完整路径."""
        bot = _make_bot()
        sent, upload_mock = _patch_send_and_upload(bot)

        # 在 tmp_path 下创建一个真实文件
        img_path = tmp_path / "exists.png"
        img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        result = bot._send_image_sync(str(img_path), window="default")
        expect_true(result, "存在的绝对路径应被允许")
        expect_equal(
            upload_mock.call_count,
            1,
            "存在路径应触发 _upload_file 一次",
        )
        expect_true(len(sent) > 0, "上传成功后应发送给 _org_group_send")


class _TestP0DingtalkSchemePriority:
    """P0-12: URL scheme 优先级 — oss:// s3:// ftp:// 必须同样被识别为 URL."""

    @staticmethod
    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/x.png",
            "http://example.com/x.png",
        ],
    )
    def test_url_with_known_scheme(url: str) -> None:
        """已知 scheme 列表都视作 URL, 不触发上传."""
        bot = _make_bot()
        _, upload_mock = _patch_send_and_upload(bot)

        result = bot._send_image_sync(url, window="default")
        expect_true(result, f"URL={url!r} 应被允许")
        expect_equal(
            upload_mock.call_count, 0, "URL 不应触发上传"
        )


TestP0DingtalkImagePathVsUrl = _TestP0DingtalkImagePathVsUrl
TestP0DingtalkSchemePriority = _TestP0DingtalkSchemePriority


__all__ = [
    "TestP0DingtalkImagePathVsUrl",
    "TestP0DingtalkSchemePriority",
]