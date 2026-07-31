# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP Server Source - FastAPI WebSocket 端点..

URL 路径 client_id 作为受信任 source.name(K-2 信任锚).
ERP payload 里的同名字段不采信.
"""

from __future__ import annotations

import asyncio
from typing import Any, override

import msgspec
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.websockets import WebSocketState

from corepkg.contracts.envelope import Envelope, SourceKind
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

from .erp_client import build_erp_envelope

logger = get_logger(__name__)


class _ErpServerSource(Source):
    """用 FastAPI 起 WS 端点 /ws/{client_id}.."""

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

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        self._dispatch = dispatch
        self._stop_event = asyncio.Event()

        app = FastAPI(title="App ERP WebSocket Server")

        @app.get("/health")
        async def health() -> dict[str, Any]:
            return {"status": "ok"}

        async def ws_handler(websocket: WebSocket, client_id: str) -> None:
            await websocket.accept()
            logger.info("ERP 接入 | client_id=%s", client_id)
            try:
                await self._ws_loop(websocket, client_id, dispatch)
            except WebSocketDisconnect:
                logger.info("ERP 断开 | client_id=%s", client_id)
            except Exception as exc:
                logger.warning(
                    "ERP 连接异常 | client_id=%s | %s: %s",
                    client_id,
                    type(exc).__name__,
                    exc,
                )

        app.websocket("/ws/{client_id}")(ws_handler)

        config = uvicorn.Config(
            app,
            host=self._host,
            port=self._port,
            log_level="warning",
        )
        self._server = uvicorn.Server(config)

        # 不阻塞:起一个后台 task 跑 serve,start() 立刻返回.
        # 等待 started 真为 True,让 caller 拿到可连接状态.
        self._task = asyncio.create_task(self._server.serve())
        for _ in range(200):
            if self._server.started:
                break
            await asyncio.sleep(0.05)

    async def _ws_loop(
        self,
        websocket: WebSocket,
        client_id: str,
        dispatch: DispatchFn,
    ) -> None:
        """WebSocket 消息循环."""
        while True:
            data = await websocket.receive_json()
            env = self._build_envelope(client_id, data)
            try:
                await dispatch(env)
            except Exception as exc:
                logger.warning(
                    "ERP 消息 dispatch 异常 | %s: %s",
                    type(exc).__name__,
                    exc,
                )
            try:
                if websocket.client_state == WebSocketState.CONNECTED:
                    await websocket.send_json({
                        "type": "ack",
                        "trace_id": env.trace_id,
                    })
            except (WebSocketDisconnect, RuntimeError) as exc:
                logger.debug(
                    "ERP ack 发送失败,即将断开 | client_id=%s | %s: %s",
                    client_id,
                    type(exc).__name__,
                    exc,
                )
                break

    @staticmethod
    def _build_envelope(client_id: str, data: dict[str, Any]) -> Envelope:
        env = build_erp_envelope(client_id, SourceKind.ERP, data)
        payload = data.get("payload") or {}
        sender_id = str(payload.get("sender_id", "") or "") or None
        if sender_id:
            return msgspec.structs.replace(env, sender_id=sender_id)
        return env

    @override
    async def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except TimeoutError:
                self._task.cancel()
            except Exception:
                logger.warning("ErpServerSource stop 异常", exc_info=True)
            self._task = None
        self._server = None
        self._dispatch = None
        self._stop_event = None


ErpServerSource = _ErpServerSource


__all__ = ["ErpServerSource"]
