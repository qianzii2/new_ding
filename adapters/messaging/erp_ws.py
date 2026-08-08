# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP WS Peer - 主动连接外部 ERP 发送消息..

从 platform.runtime.peer 搬出.ErpInstance 实现 core.ports.MessageChannel Protocol.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import websockets

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _ErpInstance:
    """Erp peer:用 ws client 发,收消息由 ErpClientSource 负责.."""

    name: str = ""

    def __init__(
        self,
        *,
        name: str,
        ws_url: str,
        default_message_type: str = "erp.reply",
    ) -> None:
        self.name = name
        self._ws_url = ws_url
        self._default_message_type = default_message_type
        self._ws: Any = None
        self._send_lock = asyncio.Lock()

    async def connect(self) -> None:
        """连接 ERP ws..

        警告:此方法仅用于单元测试 + 手工调试,生产代码不应调用.

        生产路径里,``ErpClientSource``(主动连)直接用 ``websockets.connect``
        自管理 ws 连接,绕开本实例;``ErpServerSource``(被动接)走 FastAPI 路由,
        也不会调用本方法.

        ErpInstance 作为 Peer 注册到 App.peers 后,需要外部显式调用 connect()
        并把 ws 句柄注入 _ws,否则 send_text 会因 _ws is None 返回 False.
        这就是为什么 config_loader 注册 erp peer 时不需要 .connect()
        --ERP 双向收发由对应的 ErpSource 接管.
        """
        try:
            self._ws = await websockets.connect(self._ws_url)
        except Exception as exc:
            logger.warning("erp=%s 连接失败 | %s: %s", self.name, type(exc).__name__, exc)
            raise

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        message_type: str | None = None,
    ) -> bool:
        """发送文本消息..

        Args:
            content: 消息内容.
            at: 未使用(保留接口兼容性).
            is_at_all: 未使用(保留接口兼容性).
            message_type: 消息类型.

        Returns:
            bool: 发送是否成功.
        """
        if self._ws is None:
            logger.warning("erp=%s 未连接", self.name)
            return False
        msg_type = message_type or self._default_message_type
        payload = {"content": content, "sender": self.name, "message_type": msg_type}
        async with self._send_lock:
            try:
                data = json.dumps({
                    "type": msg_type,
                    "payload": payload,
                    "source": "app",
                })
                send = getattr(self._ws, "send", None) or self._ws.do_send
                await send(data)
            except Exception as exc:
                logger.warning(
                    "erp 发送失败 | peer=%s | %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                return False
            return True

    async def send_image(self, path_or_url: str, *, message_type: str | None = None) -> bool:
        """发送图片.

        P0-11 fix: 历史实现把图片路径/URL 作为文本发送 ("[image] xxx"),
        上游若没有检测就会错误地把文本当成图片处理. 现显式抛出
        NotImplementedError, 让调用方立刻发现 ERP 通道暂未实现图片上传.
        业务侧应改用 ``send_text`` + 文本描述, 或扩展 ERP 协议.

        Raises:
            NotImplementedError: 始终. 表明 ERP WS 通道未实现二进制图片上传.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留为 bool 以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_image 未实现: ERP WebSocket 协议不支持二进制"
            "图片上传. 请改用 send_text 描述图片, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def send_file(self, path: str, *, message_type: str | None = None) -> bool:
        """发送文件.

        P0-11 fix: 历史实现把文件路径作为文本发送 ("[file] xxx"),
        静默吞掉语义. 现显式抛 NotImplementedError.

        Raises:
            NotImplementedError: 始终.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_file 未实现: ERP WebSocket 协议不支持二进制"
            "文件上传. 请改用 send_text 描述文件, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def send_ding(
        self,
        receivers: list[str],
        content: str,
        *,
        remind_type: int = 1,
        call_voice: bool = False,
    ) -> str | None:
        """发送 Ding 强提醒.

        ERP WebSocket 协议不支持 Ding 功能，直接返回 None。

        Returns:
            str | None: 始终返回 None，表示不支持.
        """
        logger.debug("ErpInstance.send_ding 未实现 | erp=%s", self.name)
        return None

    async def send_card(
        self,
        template_id: str,
        card_data: dict[str, Any],
        *,
        callback_type: str = "STREAM",
        callback_route_key: str = "",
        at_sender: bool = False,
        at_all: bool = False,
        support_forward: bool = True,
    ) -> str | None:
        """发送交互卡片.

        ERP WebSocket 协议不支持交互卡片，直接返回 None。

        Returns:
            str | None: 始终返回 None，表示不支持.
        """
        logger.debug("ErpInstance.send_card 未实现 | erp=%s", self.name)
        return None

    async def query_read_status(
        self,
        process_query_key: str,
        *,
        window: str | None = None,
    ) -> Any:
        """查询消息已读状态.

        ERP WebSocket 协议不支持已读查询，直接返回 None。

        Returns:
            None: 始终返回 None，表示不支持.
        """
        logger.debug("ErpInstance.query_read_status 未实现 | erp=%s", self.name)
        return None

    async def stop(self) -> None:
        """停止并关闭 WebSocket 连接.."""
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception as exc:
                logger.debug("erp=%s 关闭连接异常 | %s: %s", self.name, type(exc).__name__, exc)
            self._ws = None


ErpInstance = _ErpInstance


__all__ = ["ErpInstance"]
