# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP Client Source - 主动连接外部 ERP..

P1-B: build_erp_envelope 改用 corecore.ErpMessageParser (Rust) 解析 JSON 文本,
跳过 Python dict 逐字段读取, 1 次 FFI 拿到 type/text/sender 字段.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any, override

import websockets

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.reconnect import ReconnectFSM
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)

# P1-B: 懒加载 Rust parser
_erp_parser: Any = None


def _get_erp_parser() -> Any:
    """懒加载 corecore.ErpMessageParser."""
    global _erp_parser
    if _erp_parser is None:
        from corecore import ErpMessageParser
        _erp_parser = ErpMessageParser()
    return _erp_parser


def build_erp_envelope(
    source_name: str,
    source_kind: SourceKind,
    data: dict[str, Any],
) -> Envelope:
    """构建 ERP Envelope,ERP Client/Server 共用.

    P1-B: 优先用 Rust parser 从 data 提取 type/text/sender 字段;
    回退到纯 Python 路径.

    Args:
        source_name: source 名称.
        source_kind: source 类型.
        data: 原始消息 JSON dict.

    Returns:
        Envelope: 构造好的 Envelope.
    """
    # P1-B: 尝试用 Rust parser 提取字段
    try:
        parser = _get_erp_parser()
        parsed = parser.parse_dict(data)
        # Rust parser 返回 "erp.unknown" 表示未找到 type
        msg_type = parsed.type_ if parsed.type_ != "erp.unknown" else None
        text = parsed.text
        msg_type = msg_type or "erp.message"
        sender_name = parsed.sender_name
    except Exception:
        msg_type = str(data.get("type", ""))
        payload = data.get("payload") or {}
        if not isinstance(payload, dict):
            payload = {"value": payload}
        text = str(payload.get("content", "") or "")
        sender_name = str(payload.get("sender", "") or "") or None

    upstream = data.get("trace_id")
    return Envelope(
        id=new_envelope_id(),
        type=msg_type or "erp.message",
        source=SourceRef(kind=source_kind, name=source_name),
        msg_kind=MsgKind.TEXT,
        text=text,
        content=dict(data.get("payload") or {}),
        raw=data,
        sender_name=sender_name,
        trace_id=new_trace_id(),
        upstream_trace_id=str(upstream)[:12] if upstream else None,
        topic=topic_from_type(msg_type or "erp.message"),
    )


class _ErpClientSource(Source):
    """用 websockets.connect 主动连 ERP.ws_url 中的 host:port 决定连接..

    本地 name 注册时声明,作为受信任 source.name..

    - ``use_anyio=True`` 时把重连循环迁到 ReconnectFSM(支持指数退避 + jitter,
      sleep 用 anyio.sleep,可在 taskgroup 内被 cancel).
    - ``use_anyio=False``(默认)保持原 asyncio 行为.
    """

    def __init__(
        self,
        *,
        name: str,
        ws_url: str,
        reconnect_delay_s: float = 3.0,
        max_reconnect_delay_s: float = 60.0,
        use_anyio: bool = False,
    ) -> None:
        self.name = name
        self._ws_url = ws_url
        self._base_delay = reconnect_delay_s
        self._max_delay = max_reconnect_delay_s
        self._use_anyio = use_anyio
        self._dispatch: DispatchFn | None = None
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._delay = reconnect_delay_s
        self._fsm: ReconnectFSM | None = None

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        self._dispatch = dispatch
        self._running = True
        if self._use_anyio:
            self._fsm = ReconnectFSM(
                base_delay=self._base_delay,
                max_delay=self._max_delay,
            )
            self._fsm.set_anyio(flag=True)
            self._task = asyncio.create_task(self._loop_anyio())
        else:
            self._task = asyncio.create_task(self._loop())

    async def _loop_anyio(self) -> None:
        if self._fsm is None:
            msg = "_loop_anyio called before fsm initialization"
            raise RuntimeError(msg)
        await self._fsm.run(self._connect_fn, self._on_connected)

    async def _connect_fn(self) -> Any:
        return await websockets.connect(self._ws_url)

    async def _on_connected(self, ws: Any) -> None:
        """FSM 回调:连接成功后,循环收消息并 dispatch.."""
        logger.info("ERP 已连接 | name=%s url=%s", self.name, self._ws_url)
        async for raw in ws:
            if not self._running:
                break
            env = self._try_parse_and_build(raw)
            if env is not None and self._dispatch is not None:
                try:
                    await self._dispatch(env)
                except Exception as exc:
                    logger.warning(
                        "ERP 消息 dispatch 异常 | %s: %s",
                        type(exc).__name__,
                        exc,
                    )

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._run_once()
            except Exception as exc:
                logger.warning(
                    "ErpClientSource %s 异常 | %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
            if not self._running:
                break
            await asyncio.sleep(self._delay)
            self._delay = min(self._delay * 2, self._max_delay)

    async def _run_once(self) -> None:
        self._delay = self._base_delay
        async with websockets.connect(self._ws_url) as ws:
            logger.info("ERP 已连接 | name=%s url=%s", self.name, self._ws_url)
            async for raw in ws:
                if not self._running:
                    break
                env = self._try_parse_and_build(raw)
                if env is not None and self._dispatch is not None:
                    try:
                        await self._dispatch(env)
                    except Exception as exc:
                        logger.warning(
                            "ERP 消息 dispatch 异常 | %s: %s",
                            type(exc).__name__,
                            exc,
                        )

    def _try_parse_and_build(self, raw: str) -> Envelope | None:
        """尝试解析原始消息为 Envelope,失败返回 None."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        return self._build_envelope(data)

    def _build_envelope(self, data: dict[str, Any]) -> Envelope:
        return build_erp_envelope(self.name, SourceKind.ERP, data)

    @override
    async def stop(self) -> None:
        self._running = False
        if self._fsm is not None:
            self._fsm.stop()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        self._dispatch = None


ErpClientSource = _ErpClientSource


__all__ = ["ErpClientSource", "build_erp_envelope"]
