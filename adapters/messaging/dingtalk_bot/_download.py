# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_download.py - Download Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

import pathlib
from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    RobotMessageFileDownloadHeaders,
    RobotMessageFileDownloadRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _DownloadCapabilityMixin:
    """download_file 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any
    _enable_file_download: bool
    _download_dir: str

    async def download_file(
        self,
        message_id: str,
        *,
        save_path: str | None = None,
    ) -> bytes | None:
        """下载消息中的文件/图片.

        Args:
            message_id: 消息 ID.
            save_path: 可选的本地保存路径.

        Returns:
            bytes | None: 文件内容或 None (失败时).
        """
        if not self._enable_file_download:
            logger.debug("bot=%s 文件下载功能未启用", self.name)
            return None
        try:
            headers = RobotMessageFileDownloadHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = RobotMessageFileDownloadRequest(
                download_code=message_id,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.robot_message_file_download_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body and resp.body.data:
                content = resp.body.data
                if save_path:
                    pathlib.Path(save_path).write_bytes(content)
                    logger.info(
                        "download_file 成功并保存 | bot=%s | path=%s | size=%d",
                        self.name,
                        save_path,
                        len(content),
                    )
                return content
            return None
        except Exception as exc:
            logger.warning(
                "download_file 失败 | bot=%s | message_id=%s | %s: %s",
                self.name,
                message_id,
                type(exc).__name__,
                exc,
            )
            return None


__all__ = ["_DownloadCapabilityMixin"]
