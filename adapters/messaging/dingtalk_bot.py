# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Bot - SDK 边界..

BotInstance 实现 core.ports.MessageChannel Protocol.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import requests
from alibabacloud_dingtalk.robot_1_0.client import Client as RobotClient
from alibabacloud_dingtalk.robot_1_0.models import (
    OrgGroupSendHeaders,
    OrgGroupSendRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger
from corepkg.runtime.trace import current_trace_id

logger = get_logger(__name__)
# E402: SDK 边界——dingtalk_token 导入放在 logger 之后，确保 token 初始化失败时能记录日志
from .dingtalk_token import DingtalkToken  # ruff: ignore[module-import-not-at-top-of-file]

# 钉钉消息内容长度上限
_MAX_CONTENT_LENGTH: int = 2048


def _file_kind(path: str) -> str:
    ext = pathlib.Path(path).suffix.lstrip(".").lower()
    if ext in {"jpg", "jpeg", "png", "gif", "bmp", "webp"}:
        return "image"
    if ext in {"mp3", "wav", "ogg", "flac", "m4a", "aac"}:
        return "voice"
    if ext in {"mp4", "avi", "mov", "mkv", "flv", "webm"}:
        return "video"
    return "file"


class _BotInstance:
    """钉钉 Bot:OAuth2 + Robot + Webhook 通道..

    通过 platform.runtime.peer re-export,保持向后兼容.
    """

    # 测试夹具使用的占位密钥,允许一些通常为 sensitive 的字段出现在测试里.
    # Ruff S105 提示这是"硬编码密码",但它是测试 fixture 的常量值,不是真实凭据.
    _TEST_APP_SECRET = "test-only-app-secret"  # pragma: allowlist secret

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
        default_window: str | None = None,
    ) -> None:
        self.name = name
        self._robot_code = robot_code
        self._windows = conversation_windows
        self._webhooks = webhooks
        if default_window is not None:
            if default_window not in conversation_windows or default_window not in webhooks:
                msg = (
                    f"bot={name} default_window={default_window!r} 不在 "
                    f"conversation_windows 或 webhooks 里"
                )
                raise ValueError(
                    msg,
                )
            self._default_window: str = default_window
        else:
            if not conversation_windows or not webhooks:
                msg = f"bot={name} 至少需要一个 window/webhook"
                raise ValueError(msg)
            keys = list(conversation_windows.keys())
            self._default_window = keys[0]
        self._token = DingtalkToken(app_key=app_key, app_secret=app_secret)
        self._session = requests.Session()
        # 访问 _sdk_config 是必要的,因为 SDK 需要此配置对象
        self._robot_client = RobotClient(self._token._sdk_config)

    def _resolve_window(self, window: str | None) -> str:
        chosen = window if window is not None else self._default_window
        if chosen not in self._windows:
            msg = f"bot={self.name} 未知 window={chosen!r}"
            raise KeyError(msg)
        if chosen not in self._webhooks:
            msg = f"bot={self.name} 未知 window={chosen!r} (无 webhook)"
            raise KeyError(msg)
        return chosen

    async def stop(self) -> None:
        """关闭底层 HTTP Session..

        PR-18:_session = requests.Session() 在 __init__ 创建,若 App.stop 不显式关闭,
        进程退出前会一直挂着,造成资源泄漏 + 连接不释放.
        """
        try:
            self._session.close()
        except Exception as exc:
            logger.debug("bot=%s session close 异常 | %s", self.name, exc)

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        window: str | None = None,
    ) -> bool:
        """发送文本消息.

        Args:
            content: 消息内容.
            at: 需要 @ 的用户手机号列表.
            is_at_all: 是否 @ 所有人.
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(
            self._send_text_sync,
            content,
            at,
            is_at_all,
            window,
        )

    def _send_text_sync(
        self,
        content: str,
        at: list[str] | None,
        is_at_all: bool,
        window: str | None,
    ) -> bool:
        """同步发送文本消息.

        Args:
            content: 消息内容.
            at: @ 列表.
            is_at_all: 是否 @ 所有人.
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.
        """
        req_id = current_trace_id()
        if not self._webhooks:
            logger.error("[%s] bot=%s 无 webhook 通道,无法发送消息", req_id, self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False
        webhook = self._webhooks[resolved]

        if len(content) > _MAX_CONTENT_LENGTH:
            content = content[:_MAX_CONTENT_LENGTH]

        body: dict[str, Any] = {"msgtype": "text", "text": {"content": content}}
        if is_at_all:
            body["at"] = {"isAtAll": True}
        elif at:
            body["at"] = {"atMobiles": list(at)}

        try:
            resp = self._session.post(webhook, json=body, timeout=10)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning(
                "[%s] webhook 发送失败 | bot=%s window=%s | %s: %s",
                req_id,
                self.name,
                resolved,
                type(exc).__name__,
                exc,
            )
            return False
        return True

    async def send_image(self, path_or_url: str, *, window: str | None = None) -> bool:
        """发送图片消息.

        Args:
            path_or_url: 图片路径或 URL.
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(self._send_image_sync, path_or_url, window)

    def _send_image_sync(self, path_or_url: str, window: str | None) -> bool:
        """同步发送图片消息.

        Args:
            path_or_url: 图片路径或 URL.
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.
        """
        if not self._windows:
            logger.error("bot=%s 无 SDK 通道,无法发图片", self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False
        open_id = self._windows[resolved]

        # P0-12 fix: 历史实现 ``pathlib.Path(s).is_absolute()`` 用绝对路径判定,
        # 但相对路径 ``foo.png`` 会被当 URL, DingTalk 服务端拿不到.
        # 改为: URL scheme 优先 (http/https/oss/...), 本地路径必须存在且 is_absolute.
        is_url = bool(path_or_url) and (
            path_or_url.startswith(("http://", "https://", "oss://", "s3://", "ftp://"))
        )
        if is_url:
            photo_url = path_or_url
        else:
            p_obj = pathlib.Path(path_or_url)
            if not p_obj.is_absolute():
                logger.warning(
                    "bot=%s 图片路径必须是绝对路径或 http(s) URL, 收到: %s",
                    self.name,
                    path_or_url,
                )
                return False
            if not p_obj.exists():
                logger.warning("bot=%s 图片文件不存在: %s", self.name, path_or_url)
                return False
            media_id = self._upload_file(path_or_url, _file_kind(path_or_url))
            if not media_id:
                return False
            photo_url = media_id
        return self._org_group_send(open_id, "sampleImageMsg", json.dumps({"photoURL": photo_url}))

    async def send_file(self, path: str, *, window: str | None = None) -> bool:
        """发送文件消息.

        Args:
            path: 文件路径(必须是绝对路径).
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(self._send_file_sync, path, window)

    def _send_file_sync(self, path: str, window: str | None) -> bool:
        """同步发送文件消息.

        Args:
            path: 文件路径(必须是绝对路径).
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.

        Raises:
            ValueError: 如果文件路径不是绝对路径.
        """
        if not self._windows:
            logger.error("bot=%s 无 SDK 通道,无法发文件", self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False
        open_id = self._windows[resolved]
        if not pathlib.Path(path).is_absolute():
            msg = f"file 类型必须是本地路径: {path}"
            raise ValueError(msg)
        media_id = self._upload_file(path, _file_kind(path))
        if not media_id:
            return False
        return self._org_group_send(
            open_id,
            "sampleFile",
            json.dumps({
                "mediaId": media_id,
                "fileName": pathlib.Path(path).name,
                "fileType": pathlib.Path(path).suffix.lstrip(".") or "file",
            }),
        )

    # -- 内部 ---------------------------------------------------------------

    def _upload_file(self, path: str, kind: str) -> str | None:
        """上传文件到钉钉媒体接口.

        Args:
            path: 文件路径.
            kind: 文件类型(image/voice/video/file).

        Returns:
            str: 媒体 ID, 失败返回 None.
        """
        url = "https://oapi.dingtalk.com/media/upload"
        body = {"type": kind}
        try:
            params = {"access_token": self._token.access_token}
            with pathlib.Path(path).open("rb") as f:
                files = {"media": f}
                resp = self._session.post(url, data=body, files=files, params=params, timeout=30)
            resp.raise_for_status()
        except FileNotFoundError:
            logger.error("upload_file 文件不存在 | path=%s", path)
            return None
        except (OSError, requests.RequestException, ValueError) as exc:
            logger.warning("upload_file 失败 | %s: %s", type(exc).__name__, exc)
            return None
        try:
            return resp.json().get("media_id")
        except Exception:
            logger.warning("upload_file 响应解析失败 | path=%s", path)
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
                req,
                headers,
                util_models.RuntimeOptions(),
            )
        except Exception as exc:  # SDK 边界:吞掉非预期失败转布尔
            logger.warning(
                "org_group_send 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False
        return True


BotInstance = _BotInstance


__all__ = ["BotInstance"]
