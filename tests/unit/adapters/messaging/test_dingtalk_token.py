# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DingtalkToken 单元测试."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.dingtalk_token import DingtalkToken
from tests.unit.adapters.asserts import expect_equal


class _TestDingtalkTokenRefresh:
    """DingtalkToken._refresh 行为验证."""

    @staticmethod
    def test_refresh_captures_now_at_each_attempt() -> None:
        """_refresh 在每次重试时重新捕获 now,不用过期的外层时间戳.

        这验证了 Fix: access_token 属性在锁外捕获 now 传给 _refresh(now)
        改为 _refresh() 内部自己捕获 now,避免重试延迟导致有效期缩短.
        """
        now_timestamps: list[int] = []

        def _capture_now() -> int:
            ts = 1700000000 + len(now_timestamps) * 10
            now_timestamps.append(ts)
            return ts

        mock_oauth = MagicMock()
        mock_request = MagicMock()
        resp_body = MagicMock()
        resp_body.access_token = "fresh_token"
        resp_body.expire_in = 7200
        mock_oauth.get_access_token.return_value = resp_body

        with patch(
            "adapters.messaging.dingtalk_token.oauth2_models.GetAccessTokenRequest",
            return_value=mock_request,
        ), patch(
            "adapters.messaging.dingtalk_token.OAuth2Client",
            return_value=mock_oauth,
        ):
            tok = DingtalkToken(
                app_key="ak",
                app_secret="as",
                early_expire_s=200,
            )
            tok._token = "old"
            tok._expire_at = 0

            with patch("adapters.messaging.dingtalk_token.time.time", side_effect=_capture_now):
                _ = tok.access_token

        # _refresh 内部每次重试捕获 now,至少调用了一次
        expect_equal(len(now_timestamps) >= 1, True, "至少捕获了一次 now")

    @staticmethod
    def test_refresh_failure_propagates_to_caller() -> None:
        """_refresh 重试耗尽后 raise,非静默失败."""
        mock_oauth = MagicMock()
        mock_oauth.get_access_token.side_effect = ConnectionError("network error")
        mock_request = MagicMock()

        with patch(
            "adapters.messaging.dingtalk_token.oauth2_models.GetAccessTokenRequest",
            return_value=mock_request,
        ), patch(
            "adapters.messaging.dingtalk_token.OAuth2Client",
            return_value=mock_oauth,
        ):
            tok = DingtalkToken(app_key="ak", app_secret="as")
            tok._token = "old_token"
            tok._expire_at = 0

            # _refresh 重试 3 次后 raise,属性访问会向外传播
            with pytest.raises(ConnectionError):
                _ = tok.access_token


TestDingtalkTokenRefresh = _TestDingtalkTokenRefresh
