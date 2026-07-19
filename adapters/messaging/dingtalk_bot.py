"""钉钉 Bot - SDK 边界。

PR-3:从 platform.runtime.peer 搬出。BotInstance 实现 core.ports.MessageChannel Protocol。
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import requests
from alibabacloud_dingtalk.robot_1_0.client import Client as RobotClient
from alibabacloud_dingtalk.robot_1_0.models import (
    OrgGroupSendHeaders, OrgGroupSendRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger
from corepkg.runtime.trace import current_trace_id

from .dingtalk_token import DingtalkToken

logger = get_logger(__name__)
__message_channel__: bool = True


def _file_kind(path: str) -> str:
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    if ext in ("jpg", "jpeg", "png", "gif", "bmp", "webp"):
        return "image"
    if ext in ("mp3", "wav", "ogg", "flac", "m4a", "aac"):
        return "voice"
    if ext in ("mp4", "avi", "mov", "mkv", "flv", "webm"):
        return "video"
    return "file"


class BotInstance:
    """钉钉 Bot:OAuth2 + Robot + Webhook 通道。

    通过 platform.runtime.peer re-export,保持向后兼容。
    """

    name: str = ""

    def __init__(
        self,
        *,
        name: str,
        app_key: str,
        app_secret: str,
        robot_code: str,
        conversation_windows: dict[str, str],
        webhooks: dict[str, str],
        retry_gap_s: int = 5,
        default_window: str | None = None,
    ) -> None:
        self.name = name
        self._robot_code = robot_code
        self._windows = conversation_windows
        self._webhooks = webhooks
        self._retry_gap_s = retry_gap_s
        if default_window is not None:
            if default_window not in conversation_windows or default_window not in webhooks:
                raise ValueError(
                    f"bot={name} default_window={default_window!r} 不在 "
                    f"conversation_windows 或 webhooks 里",
                )
            self._default_window: str = default_window
        else:
            if not conversation_windows or not webhooks:
                raise ValueError(f"bot={name} 至少需要一个 window/webhook")
            keys = list(conversation_windows.keys())
            self._default_window = keys[0]
        self._token = DingtalkToken(app_key=app_key, app_secret=app_secret)
        self._session = requests.Session()
        self._robot_client = RobotClient(self._token._sdk_config)

    def _resolve_window(self, window: str | None) -> str:
        chosen = window if window is not None else self._default_window
        if chosen not in self._windows:
            raise KeyError(f"bot={self.name} 未知 window={chosen!r}")
        if chosen not in self._webhooks:
            raise KeyError(f"bot={self.name} 未知 window={chosen!r} (无 webhook)")
        return chosen

    async def stop(self) -> None:
        """关闭底层 HTTP Session。

        PR-18:_session = requests.Session() 在 __init__ 创建,若 App.stop 不显式关闭,
        进程退出前会一直挂着,造成资源泄漏 + 连接不释放。
        """
        try:
            self._session.close()
        except Exception as exc:
            logger.debug("bot=%s session close 异常 | %s", self.name, exc)

    async def send_text(self, content: str, *,
                        at: list[str] | None = None,
                        is_at_all: bool = False,
                        window: str | None = None) -> bool:
        return await asyncio.to_thread(
            self._send_text_sync, content, at, is_at_all, window,
        )

    def _send_text_sync(self, content: str, at: list[str] | None,
                        is_at_all: bool, window: str | None) -> bool:
        req_id = current_trace_id()
        if not self._webhooks:
            logger.error("[%s] bot=%s 无 webhook 通道,无法发带@消息", req_id, self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError as exc:
            logger.error("[%s] bot=%s %s", req_id, self.name, exc)
            return False
        webhook = self._webhooks[resolved]

        if len(content) > 2048:
            content = content[:2048]

        body: dict[str, Any] = {"msgtype": "text", "text": {"content": content}}
        if is_at_all:
            body["at"] = {"isAtAll": True}
        elif at:
            body["at"] = {"atMobiles": list(at)}

        try:
            resp = self._session.post(webhook, json=body, timeout=10)
            resp.raise_for_status()
            return True
        except Exception as exc:
            logger.warning(
                "[%s] webhook 发送失败 | bot=%s window=%s | %s: %s",
                req_id, self.name, resolved, type(exc).__name__, exc,
            )
            return False

    async def send_image(self, path_or_url: str, *,
                         window: str | None = None) -> bool:
        return await asyncio.to_thread(self._send_image_sync, path_or_url, window)

    def _send_image_sync(self, path_or_url: str, window: str | None) -> bool:
        if not self._windows:
            logger.error("bot=%s 无 SDK 通道,无法发图片", self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError as exc:
            logger.error("bot=%s %s", self.name, exc)
            return False
        open_id = self._windows[resolved]
        if os.path.isabs(path_or_url):
            media_id = self._upload_file(path_or_url, _file_kind(path_or_url))
            if not media_id:
                return False
            photo_url = media_id
        else:
            photo_url = path_or_url
        return self._org_group_send(open_id, "sampleImageMsg",
                                    json.dumps({"photoURL": photo_url}))

    async def send_file(self, path: str, *, window: str | None = None) -> bool:
        return await asyncio.to_thread(self._send_file_sync, path, window)

    def _send_file_sync(self, path: str, window: str | None) -> bool:
        if not self._windows:
            logger.error("bot=%s 无 SDK 通道,无法发文件", self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError as exc:
            logger.error("bot=%s %s", self.name, exc)
            return False
        open_id = self._windows[resolved]
        if not os.path.isabs(path):
            raise ValueError(f"file 类型必须是本地路径: {path}")
        media_id = self._upload_file(path, _file_kind(path))
        if not media_id:
            return False
        return self._org_group_send(
            open_id,
            "sampleFile",
            json.dumps({
                "mediaId": media_id,
                "fileName": os.path.basename(path),
                "fileType": os.path.splitext(path)[1].lstrip(".") or "file",
            }),
        )

    # -- 内部 ---------------------------------------------------------------

    def _upload_file(self, path: str, kind: str) -> str | None:
        try:
            url = "https://oapi.dingtalk.com/media/upload"
            body = {"type": kind}
            params = {"access_token": self._token.access_token}
            with open(path, "rb") as f:
                files = {"media": f}
                resp = self._session.post(url, data=body, files=files,
                                          params=params, timeout=30)
            resp.raise_for_status()
            return resp.json().get("media_id")
        except Exception as exc:
            logger.warning("upload_file 失败 | %s: %s", type(exc).__name__, exc)
            return None

    def _org_group_send(self, open_id: str, msg_key: str, msg_param: str) -> bool:
        try:
            headers = OrgGroupSendHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = OrgGroupSendRequest(
                msg_param=msg_param,
                msg_key=msg_key,
                open_conversation_id=open_id,
                robot_code=self._robot_code,
            )
            self._robot_client.org_group_send_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "org_group_send 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False


__all__ = ["BotInstance"]
