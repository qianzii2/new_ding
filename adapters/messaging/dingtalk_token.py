# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Access Token 管理 - SDK 边界..

所有 alibabacloud_dingtalk / alibabacloud_tea_* import 限定在本包.
"""

from __future__ import annotations

import threading
import time

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)

# E402: SDK 边界——alibacloud 导入刻意放在 logger 之后，避免顶层导入失败时无法记录日志
from alibabacloud_dingtalk.oauth2_1_0 import (  # ruff: ignore[module-import-not-at-top-of-file]
    models as oauth2_models,
)
from alibabacloud_dingtalk.oauth2_1_0.client import (  # ruff: ignore[module-import-not-at-top-of-file]
    Client as OAuth2Client,
)
from alibabacloud_tea_openapi import (  # ruff: ignore[module-import-not-at-top-of-file]
    models as open_api_models,
)
from alibabacloud_tea_openapi.exceptions import (  # ruff: ignore[module-import-not-at-top-of-file]
    ClientException,
)


class DingtalkToken:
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
    def sdk_config(self) -> open_api_models.Config:
        """公开的 SDK 配置对象, 供 BotInstance 创建 RobotClient 等客户端."""
        return self._sdk_config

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
                    self._refresh()
        return self._token or ""

    def _refresh(self) -> None:
        max_retries = 3
        base_delay = 1.0
        for attempt in range(1, max_retries + 1):
            now = int(time.time())
            try:
                req = oauth2_models.GetAccessTokenRequest(
                    app_key=self._app_key,
                    app_secret=self._app_secret,
                )
                resp = self._oauth_client.get_access_token(req)
            except ClientException:
                # 客户端错误（无效 app_key/app_secret 等），重试无意义
                logger.exception(
                    "DingtalkToken 认证失败 (ClientException) | app_key=%s",
                    self._app_key,
                )
                raise
            except Exception:
                if attempt < max_retries:
                    time.sleep(base_delay * (2 ** (attempt - 1)))
                else:
                    logger.exception(
                        "DingtalkToken 刷新失败 | app_key=%s | 已重试 %d 次",
                        self._app_key,
                        max_retries,
                    )
                    raise
            else:
                expire_s = int(resp.body.expire_in)
                self._token = resp.body.access_token
                self._expire_at = now + expire_s - self._early_expire_s
                return


__all__ = ["DingtalkToken"]
