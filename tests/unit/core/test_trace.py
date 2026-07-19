"""trace_id contextvar 测试。"""

from __future__ import annotations

import asyncio

from corepkg.runtime.trace import TraceContext, current_trace_id, reset_trace_id, set_trace_id


class TestTraceContext:
    def test_default_dash(self) -> None:
        assert current_trace_id() == "-"

    def test_use_block(self) -> None:
        ctx = TraceContext()
        with ctx.use("abc"):
            assert current_trace_id() == "abc"
        assert current_trace_id() == "-"

    def test_nested(self) -> None:
        ctx = TraceContext()
        with ctx.use("outer"):
            assert current_trace_id() == "outer"
            with ctx.use("inner"):
                assert current_trace_id() == "inner"
            assert current_trace_id() == "outer"
        assert current_trace_id() == "-"

    def test_set_reset(self) -> None:
        tok = set_trace_id("xyz")
        try:
            assert current_trace_id() == "xyz"
        finally:
            reset_trace_id(tok)
        assert current_trace_id() == "-"

    def test_async_propagation(self) -> None:
        async def child() -> str:
            return current_trace_id()

        async def main() -> str:
            ctx = TraceContext()
            with ctx.use("trace1"):
                return await asyncio.create_task(child())

        assert asyncio.run(main()) == "trace1"