"""钉钉 Stream Source。

把 dingtalk_stream SDK 包成 Source,callback 内部构造 Envelope。
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)


class DingtalkStreamSource(Source):
    """单 bot 实例一个 Source。

    DingTalkStreamClient 是同步阻塞 API,在独立线程跑,callback 内部
    把消息投递到 asyncio Queue,start() 的 task 负责从队列取出后构造 Envelope。
    """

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

    async def start(self, dispatch: DispatchFn) -> None:
        self._queue = asyncio.Queue(maxsize=1024)
        self._loop = asyncio.get_running_loop()
        self._consumer_task = asyncio.create_task(self._consume(dispatch))
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_client, daemon=True, name=f"DingtalkStream-{self.name}",
        )
        self._thread.start()

    async def _consume(self, dispatch: DispatchFn) -> None:
        assert self._queue is not None
        while not self._stop_event.is_set():
            try:
                raw = await asyncio.wait_for(self._queue.get(), timeout=0.1)
            except asyncio.TimeoutError:
                continue
            env = self._build_envelope(raw)
            try:
                await dispatch(env)
            except Exception as exc:
                logger.debug("dispatch 异常，已隔离 | %s: %s", type(exc).__name__, exc)

    def _build_envelope(self, raw: dict[str, Any]) -> Envelope:
        msgtype = raw.get("msgtype", "")
        text = ""
        content_obj = raw.get("text") or {}
        if isinstance(content_obj, dict):
            text = (content_obj.get("content") or "").strip()
        kind = _msg_kind(msgtype)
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
            conversation_id=raw.get("conversationId"),
            source_msg_id=raw.get("msgId"),
            trace_id=new_trace_id(),
            topic=topic_from_type("dingtalk.message"),
        )

    def _run_client(self) -> None:
        """在独立线程跑 DingTalkStreamClient。"""
        try:
            import dingtalk_stream
            credential = dingtalk_stream.Credential(self._app_key, self._app_secret)
            client = dingtalk_stream.DingTalkStreamClient(credential)
            self._client = client
            adapter = _CallbackAdapter(self.name, self._loop, self._queue, self._stop_event)
            client.register_callback_handler(
                dingtalk_stream.chatbot.ChatbotMessage.TOPIC, adapter,
            )
            client.start_forever()
        except Exception:
            # 线程崩溃 → 设置 stop_event,让消费者退出
            self._stop_event.set()

    async def stop(self) -> None:
        self._stop_event.set()
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except (asyncio.CancelledError, Exception):
                pass
            self._consumer_task = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._client = None
        self._queue = None
        self._loop = None


class _CallbackAdapter:
    """dingtalk_stream SDK callback adapter。

    SDK 调用 process(payload) 返回 (status, message),我们把 payload
    投到 asyncio Queue 让消费者的协程构造 Envelope。
    """

    def __init__(
        self,
        bot_name: str,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[dict[str, Any]] | None,
        stop_event: threading.Event,
    ) -> None:
        self._bot_name = bot_name
        self._loop = loop
        self._queue = queue
        self._stop_event = stop_event

    def process(self, payload: Any) -> tuple[int, str]:
        try:
            import dingtalk_stream
            ack_ok = dingtalk_stream.AckMessage.STATUS_OK, "OK"
            ack_bad = dingtalk_stream.AckMessage.STATUS_SYSTEM_EXCEPTION, "internal error"
        except Exception:
            ack_ok = (200, "OK")
            ack_bad = (500, "internal error")

        if self._stop_event.is_set() or self._queue is None or self._loop is None:
            return ack_bad
        data = getattr(payload, "data", None)
        if not isinstance(data, dict):
            return ack_bad

        # 延迟检测
        create_at = data.get("createAt", 0)
        try:
            ts = int(create_at)
            if ts > 0:
                digits = len(str(ts))
                if digits <= 10:
                    msg_time = float(ts)
                elif digits <= 13:
                    msg_time = ts / 1000
                elif digits <= 16:
                    msg_time = ts / 1_000_000
                else:
                    msg_time = ts / 1_000_000_000
                if time.time() - msg_time > 30:
                    return ack_bad
        except (ValueError, TypeError, OSError, OverflowError):
            pass

        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, dict(data))
        except Exception:
            return ack_bad
        return ack_ok


def _msg_kind(s: str) -> MsgKind:
    try:
        return MsgKind(s)
    except ValueError:
        return MsgKind.UNKNOWN


__all__ = ["DingtalkStreamSource"]
