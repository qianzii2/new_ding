# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Stream Source.

把 dingtalk_stream SDK 包成 Source,callback 内部构造 Envelope.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
import time
from typing import Any, override

import dingtalk_stream
from dingtalk_stream import CallbackHandler

from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef, Target
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)

# 时间戳位数阈值
_TIMESTAMP_DIGITS_SECONDS: int = 10
_TIMESTAMP_DIGITS_MILLIS: int = 13
_TIMESTAMP_DIGITS_MICROS: int = 16
_MSG_DELAY_THRESHOLD: float = 30.0


class _DingtalkStreamSource(Source):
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
    ) -> None:
        self.name = name
        self._app_key = app_key
        self._app_secret = app_secret
        self._queue: asyncio.Queue[dict[str, Any]] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._consumer_task: asyncio.Task[None] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._client: Any = None
        # 卡片回调处理器注册表
        self._card_callback_registry: dict[str, Any] = {}

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        self._queue = asyncio.Queue(maxsize=1024)
        self._loop = asyncio.get_running_loop()
        self._consumer_task = asyncio.create_task(self._consume(dispatch))
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_client,
            daemon=True,
            name=f"DingtalkStream-{self.name}",
        )
        self._thread.start()

    async def _consume(self, dispatch: DispatchFn) -> None:
        """消费队列消息.

        Raises:
            RuntimeError: 如果在 start() 前调用.
        """
        if self._queue is None:
            msg = "_consume called before start()"
            raise RuntimeError(msg)
        while not self._stop_event.is_set():
            try:
                raw = await asyncio.wait_for(self._queue.get(), timeout=0.1)
            except TimeoutError:
                continue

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
        # P1-B: 走 Rust parser 路径 (dict 直传, 无需 JSON 化)
        msgtype = raw.get("msgtype", "")
        text = ""
        content_obj = raw.get("text") or {}
        if isinstance(content_obj, dict):
            text = (content_obj.get("content") or "").strip()
        # 群聊 @机器人 会带 "@机器人名 " 前缀，去掉后 handler 正则才能匹配
        text = re.sub(r"^@\S+\s+", "", text)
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
            meta=SemanticMeta(topic=topic_from_type("dingtalk.message")),
            reply_to=reply_to,
        )

    def _run_client(self) -> None:
        """在独立线程跑 DingTalkStreamClient."""
        try:
            credential = dingtalk_stream.Credential(self._app_key, self._app_secret)
            client = dingtalk_stream.DingTalkStreamClient(credential)
        except Exception:
            logger.exception("DingtalkStream %s 初始化异常", self.name)
            self._stop_event.set()
            return
        self._client = client
        loop = self._loop
        queue = self._queue
        if loop is None or queue is None:
            return

        # 注入 DingtalkStreamClient 到 BotInstance（在事件循环线程中执行）
        try:
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(self._inject_client_to_bot(client))
            )
        except Exception as exc:
            logger.warning(
                "DingtalkStream %s 注入 client 到 BotInstance 失败 | %s",
                self.name,
                exc,
            )

        try:
            adapter = CallbackAdapter(self.name, loop, queue, self._stop_event)
            client.register_callback_handler(
                dingtalk_stream.chatbot.ChatbotMessage.TOPIC,
                adapter,
            )
            client.start_forever()
        except Exception:
            logger.exception("DingtalkStream %s 线程异常", self.name)
            self._stop_event.set()

    async def _inject_client_to_bot(self, client: Any) -> None:
        """将 DingtalkStreamClient 注入到对应的 BotInstance.

        Args:
            client: DingTalkStreamClient 实例.
        """
        # 延迟一点等待 BotInstance 完全初始化
        await asyncio.sleep(0.1)

        # 动态导入避免循环依赖
        from corepkg.runtime.peer import BotInstanceRegistry

        bot = BotInstanceRegistry.instance().get(self.name)
        if bot is not None:
            bot.set_dingtalk_stream_client(client)
            logger.info("DingtalkStreamClient 已注入到 BotInstance | bot=%s", self.name)
        else:
            logger.debug("未找到对应的 BotInstance | bot=%s", self.name)

    @override
    async def stop(self) -> None:
        self._stop_event.set()
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._consumer_task
            self._consumer_task = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._client = None
        self._queue = None
        self._loop = None


class CallbackAdapter(CallbackHandler):
    """dingtalk_stream SDK callback adapter.

    SDK 调用 process(payload) 返回 (status, message),我们把 payload
    投到 asyncio Queue 让消费者的协程构造 Envelope.
    """

    def __init__(
        self,
        bot_name: str,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[dict[str, Any]] | None,
        stop_event: threading.Event,
    ) -> None:
        super().__init__()
        self._bot_name = bot_name
        self._loop = loop
        self._queue = queue
        self._stop_event = stop_event

    @override
    async def process(self, message: Any) -> tuple[int, str]:  # type: ignore[bad-override]
        """处理钉钉回调消息.

        Args:
            message: 回调消息.

        Returns:
            tuple[int, str]: (status_code, message) 元组.
        """
        payload = message
        try:
            ack_ok = dingtalk_stream.AckMessage.STATUS_OK, "OK"
            ack_bad = dingtalk_stream.AckMessage.STATUS_SYSTEM_EXCEPTION, "internal error"
        except (AttributeError, ImportError):
            ack_ok = (200, "OK")
            ack_bad = (500, "internal error")

        if self._stop_event.is_set() or self._queue is None or self._loop is None:
            return ack_bad
        data = getattr(payload, "data", None)
        if not isinstance(data, dict):
            return ack_bad

        msg_time: float | None = None
        create_at = data.get("createAt", 0)
        ts = int(create_at) if create_at else 0
        if ts > 0:
            digits = len(str(ts))
            if digits <= _TIMESTAMP_DIGITS_SECONDS:
                msg_time = float(ts)
            elif digits <= _TIMESTAMP_DIGITS_MILLIS:
                msg_time = ts / 1000
            elif digits <= _TIMESTAMP_DIGITS_MICROS:
                msg_time = ts / 1_000_000
            else:
                msg_time = ts / 1_000_000_000
        if msg_time is not None and time.time() - msg_time > _MSG_DELAY_THRESHOLD:
            return ack_bad

        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, dict(data))
        except RuntimeError as exc:
            logger.warning(
                "CallbackAdapter[%s] 投递队列失败,事件循环可能已关闭 | %s",
                self._bot_name,
                exc,
            )
            return ack_bad
        return ack_ok


def _msg_kind(s: str) -> MsgKind:
    try:
        return MsgKind(s)
    except ValueError:
        return MsgKind.UNKNOWN


DingtalkStreamSource = _DingtalkStreamSource


__all__ = ["DingtalkStreamSource"]
