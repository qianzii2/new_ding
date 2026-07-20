# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Access Token 管理 - SDK 边界。.

PR-3:从 core/peer.py 搬出。所有 alibabacloud_dingtalk / alibabacloud_tea_* import 限定在本包。
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from alibabacloud_dingtalk.oauth2_1_0 import models as oauth2_models
from alibabacloud_dingtalk.oauth2_1_0.client import Client as OAuth2Client
from alibabacloud_tea_openapi import models as open_api_models

__message_channel__: bool = False  # Token 不是 MessageChannel


class _DingtalkToken:
    """Access Token 管理,带线程安全与指数退避."""

    def __init__(self, *, app_key: str, app_secret: str, early_expire_s: int = 200) -> None:
        self._app_key = app_key
        self._app_secret = app_secret
        self._early_expire_s = early_expire_s
        self._token: str | None = None
        self._expire_at: int = 0
        self._lock = threading.Lock()
        self._sdk_config = open_api_models.Config()
        self._sdk_config.protocol = "https"
        self._sdk_config.region_id = "central"
        self._oauth_client = OAuth2Client(self._sdk_config)

    @property
    def access_token(self) -> str:
        """获取当前的 Access Token,必要时自动刷新.

        Returns:
            str: 有效的 Access Token.
        """
        now = int(time.time())
        if self._expire_at <= now:
            with self._lock:
                if self._expire_at <= now:
                    self._refresh(now)
        return self._token or ""

    def _refresh(self, now: int) -> None:
        max_retries = 3
        base_delay = 1.0
        for attempt in range(1, max_retries + 1):
            try:
                req = oauth2_models.GetAccessTokenRequest(
                    app_key=self._app_key,
                    app_secret=self._app_secret,
                )
                resp = self._oauth_client.get_access_token(req)
            except Exception:
                if attempt < max_retries:
                    time.sleep(base_delay * (2 ** (attempt - 1)))
                else:
                    raise
            else:
                expire_s = int(resp.body.expire_in)
                self._token = resp.body.access_token
                self._expire_at = now + expire_s - self._early_expire_s
                return


DingtalkToken = _DingtalkToken


__all__ = ["DingtalkToken"]


_ = TYPE_CHECKING
