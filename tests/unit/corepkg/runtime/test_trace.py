# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""trace_id contextvar 测试."""

from __future__ import annotations

import asyncio

from corepkg.runtime.trace import TraceContext, current_trace_id, reset_trace_id, set_trace_id
from tests.unit.corepkg.asserts import expect_equal


class TestTraceContext:
    """TraceContext 测试."""

    @staticmethod
    def test_default_dash() -> None:
        """验证默认 trace_id 为 dash."""
        expect_equal(current_trace_id(), "-", 'current_trace_id() == "-"')

    @staticmethod
    def test_use_block() -> None:
        """验证 use block."""
        ctx = TraceContext()
        with ctx.use("abc"):
            expect_equal(current_trace_id(), "abc", 'current_trace_id() == "abc"')
        expect_equal(current_trace_id(), "-", 'current_trace_id() == "-"')

    @staticmethod
    def test_nested() -> None:
        """验证嵌套."""
        ctx = TraceContext()
        with ctx.use("outer"):
            expect_equal(current_trace_id(), "outer", 'current_trace_id() == "outer"')
            with ctx.use("inner"):
                expect_equal(current_trace_id(), "inner", 'current_trace_id() == "inner"')
            expect_equal(current_trace_id(), "outer", 'current_trace_id() == "outer"')
        expect_equal(current_trace_id(), "-", 'current_trace_id() == "-"')

    @staticmethod
    def test_set_reset() -> None:
        """验证 set/reset."""
        tok = set_trace_id("xyz")
        try:
            expect_equal(current_trace_id(), "xyz", 'current_trace_id() == "xyz"')
        finally:
            reset_trace_id(tok)
        expect_equal(current_trace_id(), "-", 'current_trace_id() == "-"')

    @staticmethod
    async def test_async_propagation() -> None:
        """验证异步传播."""

        async def child() -> str:
            await asyncio.sleep(0)
            return current_trace_id()

        async def main() -> str:
            ctx = TraceContext()
            with ctx.use("trace1"):
                return await child()

        expect_equal(await main(), "trace1", 'asyncio.run(main()) == "trace1"')
