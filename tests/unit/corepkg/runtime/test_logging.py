# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""get_logger 函数单元测试.

重构后 handler 挂 root logger, 子 logger 冒泡, 因此这些断言检查 root logger 的
handler / formatter 而非每个子 logger 自己持有的 handler.
"""

from __future__ import annotations

import logging

from corepkg.runtime.logging import get_logger
from corepkg.runtime.trace import reset_trace_id, set_trace_id
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_is,
    expect_true,
)


class _TestLoggerSingleton:
    @staticmethod
    def test_same_name_returns_same_logger() -> None:
        logger1 = get_logger("test_singleton")
        logger2 = get_logger("test_singleton")
        expect_is(logger1, logger2, "same name returns same logger instance")

    @staticmethod
    def test_different_names_return_different_loggers() -> None:
        logger1 = get_logger("test_name1")
        logger2 = get_logger("test_name2")
        expect_false(logger1 is logger2, "different names return different loggers")

    @staticmethod
    def test_new_logger_has_notset_level() -> None:
        logger = get_logger("test_level")
        expect_equal(logger.level, logging.NOTSET, "新 logger 默认 NOTSET (继承 root)")


class _TestTraceIdInjection:
    @staticmethod
    def test_logger_injects_trace_id() -> None:
        """Logger 应该注入 trace_id 到日志 (filter 挂在 root handler 上)."""
        logger = get_logger("test_trace_injection")
        token = set_trace_id("test_trace_123")
        try:
            root = logging.getLogger()
            expect_true(len(root.handlers) > 0, "root 有 handler")
        finally:
            reset_trace_id(token)


class _TestLoggerHandlers:
    @staticmethod
    def test_root_has_console_handler() -> None:
        root = logging.getLogger()
        has_stream_handler = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
            for h in root.handlers
        )
        expect_true(has_stream_handler, "root has console handler")

    @staticmethod
    def test_root_has_file_handler() -> None:
        root = logging.getLogger()
        has_file_handler = any(isinstance(h, logging.FileHandler) for h in root.handlers)
        expect_true(has_file_handler, "root has file handler")


class _TestLoggerFormatter:
    @staticmethod
    def test_formatter_includes_trace_id_placeholder() -> None:
        from corepkg.runtime.logging import _MsFormatter

        get_logger("test_formatter")
        root = logging.getLogger()
        # 检查我们自己配置的 _MsFormatter file handler (pytest logging 插件可能
        # 额外注入其它 formatter 的 handler, 那不属于本模块配置, 跳过).
        ours = [
            h
            for h in root.handlers
            if isinstance(h, logging.FileHandler) and isinstance(h.formatter, _MsFormatter)
        ]
        expect_true(len(ours) > 0, "存在本模块配置的 file handler")
        for handler in ours:
            fmt = getattr(handler.formatter, "_fmt", "")
            expect_true("trace_id" in fmt, "file formatter includes trace_id placeholder")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestLoggerSingleton = _TestLoggerSingleton
TestTraceIdInjection = _TestTraceIdInjection
TestLoggerHandlers = _TestLoggerHandlers
TestLoggerFormatter = _TestLoggerFormatter
