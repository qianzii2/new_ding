# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""日志高级特性测试 - 级别控制、分类、结构化异常.

PR-20 日志体系改进测试覆盖.
"""

from __future__ import annotations

import logging
import os
import random
import tempfile
from pathlib import Path

import pytest

from corepkg.runtime.logging import (
    get_logger,
    set_level,
    get_level,
    _infer_category,
    _parse_level,
)
from corepkg.runtime.trace import TraceContext


class TestLogLevel:
    """日志级别控制测试."""

    @staticmethod
    def test_parse_level_valid() -> None:
        assert _parse_level("DEBUG") == logging.DEBUG
        assert _parse_level("INFO") == logging.INFO
        assert _parse_level("WARNING") == logging.WARNING
        assert _parse_level("ERROR") == logging.ERROR
        assert _parse_level("CRITICAL") == logging.CRITICAL

    @staticmethod
    def test_parse_level_lowercase() -> None:
        assert _parse_level("debug") == logging.DEBUG
        assert _parse_level("info") == logging.INFO

    @staticmethod
    def test_parse_level_invalid_defaults_to_info() -> None:
        assert _parse_level("INVALID") == logging.INFO

    @staticmethod
    def test_get_level_returns_debug_for_new_logger() -> None:
        logger = get_logger("test_level_check")
        assert logger.level == logging.DEBUG

    @staticmethod
    def test_set_level_changes_handler_level() -> None:
        logger = get_logger("test_set_level")
        original_handlers = list(logger.handlers)
        set_level("test_set_level", "WARNING")
        try:
            for handler in logger.handlers:
                if isinstance(handler, logging.StreamHandler) and not isinstance(
                    handler, logging.FileHandler
                ):
                    assert handler.level == logging.WARNING
        finally:
            # 恢复原始级别
            for handler in logger.handlers:
                if hasattr(handler, "setLevel"):
                    for h in original_handlers:
                        if type(h) == type(handler):
                            handler.setLevel(h.level)
                            break


class TestLogCategory:
    """日志分类测试."""

    @staticmethod
    def test_infer_category_main() -> None:
        assert _infer_category("app") == "main"
        assert _infer_category("main") == "main"
        assert _infer_category("root") == "main"

    @staticmethod
    def test_infer_category_dispatch() -> None:
        assert _infer_category("corepkg.runtime.container") == "dispatch"
        assert _infer_category("app.dispatch") == "dispatch"
        assert _infer_category("dispatch_workflow") == "dispatch"

    @staticmethod
    def test_infer_category_handler() -> None:
        assert _infer_category("corepkg.runtime.handler") == "handler"
        assert _infer_category("corepkg.runtime.matching") == "handler"
        assert _infer_category("app.handlers") == "handler"

    @staticmethod
    def test_infer_category_saga() -> None:
        assert _infer_category("corepkg.orchestration.saga") == "saga"
        assert _infer_category("saga") == "saga"

    @staticmethod
    def test_infer_category_sender() -> None:
        assert _infer_category("corepkg.runtime.sender") == "sender"
        assert _infer_category("corepkg.runtime.sender.sender") == "sender"
        assert _infer_category("sender") == "sender"


class TestTraceIdInjection:
    """trace_id 注入测试."""

    @staticmethod
    def test_logger_includes_trace_id_in_message(capsys: pytest.CaptureFixture) -> None:
        """Logger 应该在日志消息中包含 trace_id."""
        logger = get_logger("test_trace_injection2")
        with TraceContext().use("test123"):
            logger.info("Test message")
        captured = capsys.readouterr()
        assert "test123" in captured.err or "[test123]" in captured.err

    @staticmethod
    def test_trace_id_default_minus(capsys: pytest.CaptureFixture) -> None:
        """未设置 trace_id 时应使用 '-'."""
        logger = get_logger("test_trace_default2")
        logger.info("Test without context")
        captured = capsys.readouterr()
        assert "-" in captured.err

    @staticmethod
    def test_trace_context_works() -> None:
        """验证 TraceContext 功能正常."""
        from corepkg.runtime.trace import current_trace_id
        with TraceContext().use("abc123"):
            assert current_trace_id() == "abc123"


class TestStructuredException:
    """结构化异常测试."""

    @staticmethod
    def test_exception_log_contains_exc_info(capsys: pytest.CaptureFixture) -> None:
        """异常日志应包含 exc_type 和 exc_msg."""
        logger = get_logger("test_exception2")
        try:
            raise ValueError("test error message")
        except ValueError:
            logger.exception("An error occurred")

        captured = capsys.readouterr()
        assert "ValueError" in captured.err
        assert "test error message" in captured.err


class TestLoggerSingleton:
    """Logger 单例测试."""

    @staticmethod
    def test_same_name_returns_same_logger() -> None:
        logger1 = get_logger("test_singleton")
        logger2 = get_logger("test_singleton")
        assert logger1 is logger2

    @staticmethod
    def test_different_names_return_different_loggers() -> None:
        logger1 = get_logger("test_name1")
        logger2 = get_logger("test_name2")
        assert logger1 is not logger2


class TestLoggerHandlers:
    """Logger Handler 测试."""

    @staticmethod
    def test_logger_has_console_handler() -> None:
        logger = get_logger("test_console_handler")
        has_stream_handler = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
            for h in logger.handlers
        )
        assert has_stream_handler, "Logger should have console handler"

    @staticmethod
    def test_logger_has_file_handler() -> None:
        logger = get_logger("test_file_handler")
        has_file_handler = any(isinstance(h, logging.FileHandler) for h in logger.handlers)
        assert has_file_handler, "Logger should have file handler"

    @staticmethod
    def test_logger_propagate_is_false() -> None:
        logger = get_logger("test_propagate")
        assert logger.propagate is False


class TestModuleLevelOverride:
    """模块级别覆盖测试."""

    @staticmethod
    def test_env_var_module_override(monkeypatch: pytest.MonkeyPatch) -> None:
        """环境变量可以设置模块级别覆盖."""
        # 设置环境变量
        monkeypatch.setenv("APP_LOG_LEVEL_corepkg_sender", "DEBUG")

        # 重新初始化模块 (清除缓存)
        import corepkg.runtime.logging

        corepkg.runtime.logging._MODULE_LEVEL_OVERRIDES = {}
        corepkg.runtime.logging._init_module_overrides()

        assert corepkg.runtime.logging._MODULE_LEVEL_OVERRIDES.get("corepkg.sender") == logging.DEBUG


# pytest.ini python_classes 要求顶层 Test 前缀
TestLogLevel = TestLogLevel
TestLogCategory = TestLogCategory
TestTraceIdInjection = TestTraceIdInjection
TestStructuredException = TestStructuredException
TestLoggerSingleton = TestLoggerSingleton
TestLoggerHandlers = TestLoggerHandlers
TestModuleLevelOverride = TestModuleLevelOverride
