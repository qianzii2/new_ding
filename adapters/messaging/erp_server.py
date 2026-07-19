"""ERP Server Source - FastAPI WebSocket 端点。

URL 路径 client_id 作为受信任 source.name(K-2 信任锚)。
ERP payload 里的同名字段不采信。
"""

from __future__ import annotations

import asyncio
from typing import Any

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)


class ErpServerSource(Source):
    """用 FastAPI 起 WS 端点 /ws/{client_id}。"""

    def __init__(
        self,
        *,
        bind_host: str = "0.0.0.0",
        port: int = 8765,
    ) -> None:
        self.name = f"erp-server:{port}"
        self._host = bind_host
        self._port = port
        self._dispatch: DispatchFn | None = None
        self._server: Any = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    async def start(self, dispatch: DispatchFn) -> None:
        import uvicorn
        from fastapi import FastAPI, WebSocket, WebSocketDisconnect

        self._dispatch = dispatch
        self._stop_event = asyncio.Event()

        app = FastAPI(title="App ERP WebSocket Server")

        @app.get("/health")
        async def health() -> dict[str, Any]:
            return {"status": "ok"}

        @app.websocket("/ws/{client_id}")
        async def ws_endpoint(websocket: WebSocket, client_id: str) -> None:
            await websocket.accept()
            logger.info("ERP 接入 | client_id=%s", client_id)
            try:
                while True:
                    data = await websocket.receive_json()
                    env = self._build_envelope(client_id, data)
                    try:
                        await dispatch(env)
                    except Exception as exc:
                        logger.warning(
                            "ERP 消息 dispatch 异常 | %s: %s",
                            type(exc).__name__, exc,
                        )
                    try:
                        await websocket.send_json({
                            "type": "ack",
                            "trace_id": env.trace_id,
                        })
                    except Exception:
                        break
            except WebSocketDisconnect:
                logger.info("ERP 断开 | client_id=%s", client_id)
            except Exception as exc:
                logger.warning(
                    "ERP 连接异常 | client_id=%s | %s: %s",
                    client_id, type(exc).__name__, exc,
                )

        config = uvicorn.Config(
            app, host=self._host, port=self._port, log_level="warning",
        )
        self._server = uvicorn.Server(config)

        # 不阻塞:起一个后台 task 跑 serve,start() 立刻返回。
        # 等待 started 真为 True,让 caller 拿到可连接状态。
        self._task = asyncio.create_task(self._server.serve())
        for _ in range(200):
            if self._server.started:
                break
            await asyncio.sleep(0.05)

    def _build_envelope(self, client_id: str, data: dict[str, Any]) -> Envelope:
        msg_type = str(data.get("type", ""))
        payload = data.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {"value": payload}
        text = str(payload.get("content", "") or "")
        # trace_id 永远本地生成,不采信上游 payload 里的同名字段(防打劫)
        local_trace = new_trace_id()
        upstream = data.get("trace_id")
        return Envelope(
            id=new_envelope_id(),
            type=msg_type or "erp.message",
            source=SourceRef(kind=SourceKind.ERP, name=client_id),
            msg_kind=MsgKind.TEXT,
            text=text,
            content=payload,
            raw=data,
            sender_name=str(payload.get("sender", "") or "") or None,
            sender_id=str(payload.get("sender_id", "") or "") or None,
            trace_id=local_trace,
            upstream_trace_id=str(upstream)[:12] if upstream else None,
            topic=topic_from_type(msg_type or "erp.message"),
        )

    async def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
            except Exception:
                pass
            self._task = None
        self._server = None
        self._dispatch = None
        self._stop_event = None


__all__ = ["ErpServerSource"]
