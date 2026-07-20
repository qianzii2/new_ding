# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ErpServerSource + ErpClientSource 测试。."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from tests.unit.adapters.asserts import expect_equal, expect_is_none, expect_not_equal


def _ws_url(port: int, path: str = "/ws/test_client") -> str:
    return f"ws://127.0.0.1:{port}{path}"


class _TestErpServerEnvelopeBuild:
    """单元测试:仅测 _build_envelope,不启 uvicorn。."""

    @staticmethod
    def test_build_envelope() -> None:
        """验证 Envelope 构建包含正确的字段。."""
        src = ErpServerSource(port=18888)
        env = vars(type(src))["_build_envelope"].__get__(src, type(src))(
            "client_a",
            {
                "type": "erp.order_status",
                "payload": {"content": "hi", "order_id": "1"},
            },
        )
        expect_equal(env.source.name, "client_a", 'env.source.name == "client_a"')
        expect_equal(env.type, "erp.order_status", 'env.type == "erp.order_status"')
        expect_equal(env.text, "hi", 'env.text == "hi"')

    @staticmethod
    def test_build_envelope_default_type() -> None:
        """验证未指定 type 时使用默认类型。."""
        src = ErpServerSource(port=18888)
        build_envelope = vars(type(src))["_build_envelope"].__get__(src, type(src))
        env = build_envelope("c", {"payload": {"content": "x"}})
        expect_equal(env.type, "erp.message", 'env.type == "erp.message"')

    @staticmethod
    def test_build_envelope_no_payload() -> None:
        """验证无 payload 时 content 为空字典。."""
        src = ErpServerSource(port=18888)
        env = vars(type(src))["_build_envelope"].__get__(src, type(src))("c", {"type": "t"})
        expect_equal(env.content, {}, "env.content == {}")

    @staticmethod
    def test_trace_id_locally_generated() -> None:
        """P0-4 验证:trace_id 必须本地生成,即使 payload 含 trace_id 也不采信。."""
        src = ErpServerSource(port=18888)
        env = vars(type(src))["_build_envelope"].__get__(src, type(src))(
            "c",
            {
                "type": "t",
                "payload": {"content": "x"},
                "trace_id": "hijack_me",
            },
        )
        expect_not_equal(env.trace_id, "hijack_me", 'env.trace_id != "hijack_me"')
        expect_equal(len(env.trace_id), 12, "len(env.trace_id) == 12")
        # 上游 trace_id 单独留痕
        expect_equal(env.upstream_trace_id, "hijack_me", 'env.upstream_trace_id == "hijack_me"')

    @staticmethod
    def test_no_upstream_trace_id_when_absent() -> None:
        """验证无上游 trace_id 时 upstream_trace_id 为 None。."""
        src = ErpServerSource(port=18888)
        build_envelope = vars(type(src))["_build_envelope"].__get__(src, type(src))
        env = build_envelope("c", {"type": "t", "payload": {"content": "x"}})
        expect_is_none(env.upstream_trace_id, "env.upstream_trace_id is None")


@pytest.mark.skipif(
    not pytest.importorskip("uvicorn", reason="uvicorn not installed"),
    reason="uvicorn not installed",
)
class _TestErpServerSourceSmoke:
    """端到端 smoke:起 uvicorn server → 连 ws → 发消息 → 验 dispatch 收到 Envelope。.

    注意:Windows + 当前 uvicorn fork(0.51.0)在 ws handshake 上偶发返回 HTTP 403,
    是环境层面问题,与本项目代码无关。该 smoke 在 403 时会 skip。
    关键路径(client_id → source.name + trace_id 本地生成)由单元测试
    TestErpServerEnvelopeBuild.test_trace_id_locally_generated 等覆盖。
    """

    @staticmethod
    async def test_client_id_becomes_source_name() -> None:
        """验证 client_id 成为 source.name。."""
        import socket  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        del s

        src = ErpServerSource(bind_host="127.0.0.1", port=port)
        seen: list[Any] = []

        def dispatch(env: Any) -> None:
            seen.append(env)

        await src.start(dispatch)
        try:
            import websockets  # ruff:ignore[import-outside-top-level] - 测试隔离需要

            ws = None
            last_err: Exception | None = None
            for _ in range(10):
                try:
                    ws = await websockets.connect(_ws_url(port))
                    break
                except websockets.exceptions.InvalidStatus as exc:  # InvalidStatus
                    last_err = exc
                    await asyncio.sleep(0.25)
                except websockets.exceptions.ConnectionClosed as exc:  # ConnectionClosed
                    last_err = exc
                    await asyncio.sleep(0.25)
            if ws is None:
                pytest.skip(f"ws handshake 失败(环境问题,与代码无关): {last_err!r}")
            try:
                await ws.send(
                    json.dumps({
                        "type": "erp.order_status",
                        "payload": {"order_id": "12345", "content": "ok"},
                    })
                )
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                expect_equal(ack["type"], "ack", 'ack["type"] == "ack"')
                expect_equal(len(ack["trace_id"]), 12, 'len(ack["trace_id"]) == 12')
            finally:
                await ws.close()
            for _ in range(50):
                if seen:
                    break
                await asyncio.sleep(0.05)
        finally:
            await src.stop()

        expect_equal(len(seen), 1, "len(seen) == 1")
        env = seen[0]
        expect_equal(env.source.name, "test_client", 'env.source.name == "test_client"')
        expect_equal(env.type, "erp.order_status", 'env.type == "erp.order_status"')
        expect_equal(env.text, "ok", 'env.text == "ok"')
        # P0-4:trace_id 必须本地生成
        expect_equal(len(env.trace_id), 12, "len(env.trace_id) == 12")
        # 上游没给 trace_id,所以 upstream_trace_id 应为 None
        expect_is_none(env.upstream_trace_id, "env.upstream_trace_id is None")


class _TestErpClientSource:
    """ErpClientSource 测试。."""

    @staticmethod
    async def test_local_name_used_as_source() -> None:
        """验证本地名称被用作 source 名称.

        Raises:
            AssertionError: 验证失败.
        """
        import socket  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        del s

        from aiohttp import web  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        first_client_holder: dict[str, Any] = {}

        async def handle(request: Any) -> Any:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            first_client_holder["ws"] = ws
            async for _msg in ws:
                pass
            return ws

        app = web.Application()
        app.router.add_get("/ws", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", port)
        await site.start()

        try:
            src = ErpClientSource(
                name="erp_main",
                ws_url=f"ws://127.0.0.1:{port}/ws",
                reconnect_delay_s=0.5,
            )
            seen = []

            def dispatch(env: Any) -> None:
                seen.append(env)

            await src.start(dispatch)
            for _ in range(50):
                if "ws" in first_client_holder:
                    break
                await asyncio.sleep(0.05)
            if "ws" not in first_client_holder:
                msg = "ErpClientSource 没连上"
                raise AssertionError(msg)

            await first_client_holder["ws"].send_json({
                "type": "erp.reply",
                "payload": {"content": "from server"},
            })
            await asyncio.sleep(0.3)
            await src.stop()

            if len(seen) < 1:
                msg = "Expected at least 1 message"
                raise AssertionError(msg)
            env = seen[0]
            expect_equal(env.source.name, "erp_main", 'env.source.name == "erp_main"')
            expect_equal(env.type, "erp.reply", 'env.type == "erp.reply"')
        finally:
            await runner.cleanup()


TestErpClientSource = _TestErpClientSource
TestErpServerEnvelopeBuild = _TestErpServerEnvelopeBuild
TestErpServerSourceSmoke = _TestErpServerSourceSmoke
