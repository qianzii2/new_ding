# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TraceContext 测试：ContextVar 绑定/重置/嵌套/异常恢复.

覆盖应测项: E25-E27

测试策略:
- 纯逻辑测试，基于 ContextVar
- 正向断言：绑定/读取/重置正确
- 反向断言：未绑定时返回 "-"，嵌套不互相干扰
- 异常恢复：退出上下文后值恢复
"""

from __future__ import annotations

import pytest

from corepkg.runtime.trace import (
    TraceContext,
    current_trace_id,
    reset_trace_id,
    set_trace_id,
)


class TestTraceContextUse:
    """TraceContext.use() — 上下文管理器."""

    @staticmethod
    def test_use_sets_trace_id() -> None:
        """进入上下文后 current_trace_id() 返回绑定值."""
        assert current_trace_id() == "-", "初始应为 '-'"
        with TraceContext.use("trace-abc"):
            assert current_trace_id() == "trace-abc"
        # 退出后恢复
        assert current_trace_id() == "-", "退出后应恢复为 '-'"

    @staticmethod
    def test_use_restores_after_exception() -> None:
        """上下文内抛异常，退出后仍恢复原值."""
        try:
            with TraceContext.use("trace-err"):
                assert current_trace_id() == "trace-err"
                raise ValueError("boom")
        except ValueError:
            pass
        assert current_trace_id() == "-", "异常退出后应恢复为 '-'"

    @staticmethod
    def test_use_nested() -> None:
        """嵌套 use 不互相干扰."""
        with TraceContext.use("outer"):
            assert current_trace_id() == "outer"
            with TraceContext.use("inner"):
                assert current_trace_id() == "inner"
            assert current_trace_id() == "outer", "内层退出后应恢复外层"
        assert current_trace_id() == "-"

    @staticmethod
    def test_use_on_empty_context() -> None:
        """空上下文上 use 后恢复."""
        with TraceContext.use("t1"):
            pass
        assert current_trace_id() == "-", "退出后应恢复为 '-'"


class TestSetResetTraceId:
    """set_trace_id / reset_trace_id — 显式 set/reset."""

    @staticmethod
    def test_set_and_reset() -> None:
        """set 后 current_trace_id 返回新值，reset 后恢复."""
        token = set_trace_id("manual-trace")
        assert current_trace_id() == "manual-trace"
        reset_trace_id(token)
        assert current_trace_id() == "-"

    @staticmethod
    def test_reset_used_token_noop() -> None:
        """reset 已使用过的 token 不抛异常."""
        token = set_trace_id("t1")
        reset_trace_id(token)
        reset_trace_id(token)  # 不应抛异常

    @staticmethod
    def test_reset_invalid_token_raises_type_error() -> None:
        """reset 非 Token 类型抛 TypeError."""
        with pytest.raises(TypeError, match="expected an instance of Token"):
            reset_trace_id(object())  # type: ignore[arg-type]

    @staticmethod
    def test_set_empty_string() -> None:
        """set 空字符串."""
        token = set_trace_id("")
        assert current_trace_id() == ""
        reset_trace_id(token)


class TestCurrentTraceId:
    """current_trace_id() — 默认值."""

    @staticmethod
    def test_default_is_dash() -> None:
        """未绑定时返回 '-'."""
        assert current_trace_id() == "-"

    @staticmethod
    def test_current_is_not_empty_string() -> None:
        """未绑定时不是空字符串."""
        assert current_trace_id() != "", "默认值应为 '-' 而非 ''"


class TestTraceContextEdgeCases:
    """TraceContext 边界情况."""

    @staticmethod
    def test_use_with_special_chars() -> None:
        """trace_id 含特殊字符."""
        with TraceContext.use("trace/with:special=chars&query"):
            assert current_trace_id() == "trace/with:special=chars&query"

    @staticmethod
    def test_use_with_unicode() -> None:
        """trace_id 含中文."""
        with TraceContext.use("追踪-订单-12345"):
            assert current_trace_id() == "追踪-订单-12345"

    @staticmethod
    def test_use_with_very_long_id() -> None:
        """超长 trace_id."""
        long_id = "x" * 1000
        with TraceContext.use(long_id):
            assert current_trace_id() == long_id


__all__ = [
    "TestCurrentTraceId",
    "TestSetResetTraceId",
    "TestTraceContextEdgeCases",
    "TestTraceContextUse",
]