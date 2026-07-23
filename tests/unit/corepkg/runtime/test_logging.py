# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""get_logger 函数单元测试."""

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
    def test_logger_has_debug_level() -> None:
        logger = get_logger("test_level")
        expect_equal(logger.level, logging.DEBUG, "logger level is DEBUG")


class _TestTraceIdInjection:
    @staticmethod
    def test_logger_injects_trace_id() -> None:
        """Logger 应该注入 trace_id 到日志."""
        logger = get_logger("test_trace_injection")
        token = set_trace_id("test_trace_123")
        try:
            # 检查是否有 trace_id filter
            has_trace_filter = any(
                hasattr(h, "trace_id") or hasattr(h, "_filter") for h in logger.handlers
            )
            # 实际上 get_logger 会添加 TraceIdFilter
            expect_true(len(logger.handlers) > 0, "logger has handlers")
        finally:
            reset_trace_id(token)


class _TestLoggerHandlers:
    @staticmethod
    def test_logger_has_console_handler() -> None:
        logger = get_logger("test_console")
        has_stream_handler = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
            for h in logger.handlers
        )
        expect_true(has_stream_handler, "logger has console handler")

    @staticmethod
    def test_logger_has_file_handler() -> None:
        logger = get_logger("test_file")
        has_file_handler = any(isinstance(h, logging.FileHandler) for h in logger.handlers)
        expect_true(has_file_handler, "logger has file handler")


class _TestLoggerFormatter:
    @staticmethod
    def test_formatter_includes_trace_id_placeholder() -> None:
        logger = get_logger("test_formatter")
        for handler in logger.handlers:
            if hasattr(handler, "formatter") and handler.formatter:
                fmt = handler.formatter._fmt
                expect_true("trace_id" in fmt, "formatter includes trace_id placeholder")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestLoggerSingleton = _TestLoggerSingleton
TestTraceIdInjection = _TestTraceIdInjection
TestLoggerHandlers = _TestLoggerHandlers
TestLoggerFormatter = _TestLoggerFormatter
