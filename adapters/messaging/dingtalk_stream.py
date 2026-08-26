# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Stream Source.

把 dingtalk_stream SDK 包成 Source,callback 内部构造 Envelope.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from typing import Any, override

import dingtalk_stream
from dingtalk_stream import CallbackHandler

from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef, Target
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)

_MSG_DELAY_THRESHOLD: float = 30.0


class DingtalkStreamSource(Source):
    """单 bot 实例一个 Source.

    DingTalkStreamClient 是同步阻塞 API,在独立线程跑,callback 内部
    把消息投递到 asyncio Queue,start() 的 task 负责从队列取出后构造 Envelope.
    """

    _TEST_APP_SECRET = "test-only-app-secret"  # pragma: allowlist secret

    def __init__(
        self,
        *,
        name: str,
        app_key: str,
        app_secret: str,
        shutdown_timeout: float = 10.0,
    ) -> None:
        self.name = name
        self._app_key = app_key
        self._app_secret = app_secret
        self._shutdown_timeout = shutdown_timeout
        self._queue: asyncio.Queue[dict[str, Any]] | None = None
        self._consumer_task: asyncio.Task[None] | None = None
        self._client_task: asyncio.Task[None] | None = None
        self._client: Any = None
        # 卡片回调处理器注册表
        self._card_callback_registry: dict[str, Any] = {}

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        self._queue = asyncio.Queue(maxsize=1024)
        self._consumer_task = asyncio.create_task(self._consume(dispatch))
        self._client_task = asyncio.create_task(self._run_client())

    async def _consume(self, dispatch: DispatchFn) -> None:
        if self._queue is None:
            msg = "_consume called before start()"
            raise RuntimeError(msg)
        while True:
            try:
                raw = await self._queue.get()
            except asyncio.CancelledError:
                break

            # 检查是否为卡片回调消息
            callback_route_key = raw.get("callbackRouteKey", "")
            if callback_route_key:
                await self._handle_card_callback(raw)
                continue

            env = self._build_envelope(raw)
            try:
                await dispatch(env)
            except Exception as exc:
                logger.warning("dispatch 异常, 已隔离 | %s: %s", type(exc).__name__, exc)

    async def _handle_card_callback(self, raw: dict[str, Any]) -> None:
        """处理卡片回调消息.

        Args:
            raw: 回调消息原始数据.
        """
        route_key = raw.get("callbackRouteKey", "")
        if not route_key:
            return

        handler = self._card_callback_registry.get(route_key)
        if not handler:
            logger.debug("未找到卡片回调处理器 | route_key=%s", route_key)
            return

        callback_data = {
            "card_instance_id": raw.get("outTrackId", ""),
            "callback_route_key": route_key,
            "action": (raw.get("action") or {}).get("text", ""),
            "user_id": raw.get("userId", ""),
            "user_name": raw.get("userName", ""),
            "data": raw.get("data", {}),
            "trace_id": raw.get("traceId", ""),
        }

        # 调用注册的处理器
        try:
            if asyncio.iscoroutinefunction(handler):
                await handler(callback_data)
            else:
                handler(callback_data)
        except Exception as exc:
            logger.warning(
                "卡片回调处理器执行失败 | route_key=%s | %s: %s",
                route_key,
                type(exc).__name__,
                exc,
            )

    def register_card_callback(self, route_key: str, handler: Any) -> None:
        """注册卡片回调处理器.

        Args:
            route_key: 回调路由 key.
            handler: 回调处理函数 (同步或异步).
        """
        self._card_callback_registry[route_key] = handler
        logger.info("注册卡片回调处理器 | bot=%s | route_key=%s", self.name, route_key)

    def _build_envelope(self, raw: dict[str, Any]) -> Envelope:
        msgtype = raw.get("msgtype", "")
        text = ""
        content_obj = raw.get("text") or {}
        if isinstance(content_obj, dict):
            text = (content_obj.get("content") or "").strip()
        # 群聊 @机器人 会带 "@机器人名 " 前缀，去掉后 handler 正则才能匹配
        # 注：钉钉 SDK 始终在 @机器人名 后加空格，此正则假设此行为
        text = re.sub(r"^@\S+\s+", "", text)
        # 兜底：空格被吃掉的情况（理论上不会发生，但防御性处理）
        text = re.sub(r"^@\S+", "", text) if text.startswith("@") else text
        kind = _msg_kind(msgtype)

        # 构造 reply_to: 复合编码会话信息, 让 BotInstance 能正确路由发送通道
        #   session:url|cid:conv_id  → 群聊 (sessionWebhook 优先, OrgGroupSend 后备)
        #   session:url|p2p:conv_id  → 私聊 (sessionWebhook 优先, PrivateChatSend 后备)
        #   cid:conv_id              → 群聊 (仅 OrgGroupSend)
        #   p2p:conv_id              → 私聊 (仅 PrivateChatSend)
        conv_id = raw.get("conversationId")
        conv_type = raw.get("conversationType", "")
        session_webhook = raw.get("sessionWebhook", "")

        if conv_type == "1" and conv_id:
            conv_prefix = "p2p"
        elif conv_type == "2" and conv_id:
            conv_prefix = "cid"
        else:
            conv_prefix = None

        if session_webhook and conv_prefix:
            window: str | None = f"session:{session_webhook}|{conv_prefix}:{conv_id}"
        elif conv_prefix and conv_id:
            window = f"{conv_prefix}:{conv_id}"
        else:
            window = conv_id
        reply_to = Target(
            kind="bot",
            name=self.name,
            window=window,
        )

        return Envelope(
            id=new_envelope_id(),
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name=self.name),
            msg_kind=kind,
            text=text,
            content=dict(raw.get("content") or {}),
            raw=raw,
            sender_name=raw.get("senderNick"),
            sender_id=raw.get("senderStaffId"),
            conversation_id=conv_id,
            source_msg_id=raw.get("msgId"),
            trace_id=new_trace_id(),
            meta=SemanticMeta(topic="dingtalk.message"),
            reply_to=reply_to,
        )

    async def _run_client(self) -> None:
        """异步运行 DingTalkStreamClient，可被 CancelledError 中断."""
        try:
            credential = dingtalk_stream.Credential(self._app_key, self._app_secret)
            client = dingtalk_stream.DingTalkStreamClient(credential)
        except Exception:
            logger.exception("DingtalkStream %s 初始化异常", self.name)
            return
        self._client = client
        queue = self._queue
        if queue is None:
            return

        adapter = _StreamAdapter(self.name, queue)
        client.register_callback_handler(
            dingtalk_stream.chatbot.ChatbotMessage.TOPIC,
            adapter,
        )
        try:
            await client.start()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("DingtalkStream %s 连接异常", self.name)

    @override
    async def stop(self) -> None:
        if self._client_task is not None:
            self._client_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(self._client_task, timeout=self._shutdown_timeout)
            self._client_task = None
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(self._consumer_task, timeout=self._shutdown_timeout)
            self._consumer_task = None
        self._client = None
        self._queue = None


class _StreamAdapter(CallbackHandler):
    """SDK 回调适配器 — 同事件循环，无需线程安全机制."""

    def __init__(
        self,
        bot_name: str,
        queue: asyncio.Queue[dict[str, Any]] | None,
    ) -> None:
        super().__init__()
        self._bot_name = bot_name
        self._queue = queue

    @override
    async def process(self, message: Any) -> tuple[int, str]:
        payload = message
        data = getattr(payload, "data", None)
        if not isinstance(data, dict):
            return (500, "internal error")

        msg_time = _parse_msg_time(data.get("createAt", 0))
        if msg_time is not None and time.time() - msg_time > _MSG_DELAY_THRESHOLD:
            return (500, "internal error")

        if self._queue is not None:
            try:
                self._queue.put_nowait(dict(data))
            except asyncio.QueueFull:
                return (500, "internal error")
        return (200, "OK")


def _msg_kind(s: str) -> MsgKind:
    try:
        return MsgKind(s)
    except ValueError:
        return MsgKind.UNKNOWN


def _parse_msg_time(create_at: int) -> float | None:
    """解析消息时间戳，与当前时间比较推断单位."""
    ts = int(create_at) if create_at else 0
    if ts <= 0:
        return None
    now = time.time()
    if ts > now * 1000:
        return ts / 1000
    if ts > now * 100:
        return float(ts)
    if ts > now / 10:
        return ts / 1_000_000
    return ts / 1_000_000_000


__all__ = ["DingtalkStreamSource"]
