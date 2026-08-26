# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""日志系统测试: get_logger / set_level / 分类路由 / trace_id 注入."""

from __future__ import annotations

import logging

import pytest

from corepkg.runtime.logging import get_logger, get_level, set_level
from corepkg.runtime.trace import TraceContext


class TestGetLogger:
    """get_logger 基本行为."""

    def test_returns_logger(self) -> None:
        logger = get_logger("test_get_logger")
        assert isinstance(logger, logging.Logger)
        assert logger.name == "test_get_logger"

    def test_same_name_returns_same_instance(self) -> None:
        a = get_logger("test_same")
        b = get_logger("test_same")
        assert a is b
        c = get_logger("test_other")
        assert a is not c

    def test_child_logger_propagates(self) -> None:
        parent = get_logger("test_parent")
        child = get_logger("test_parent.child")
        assert child.propagate is True
        assert child.parent is parent


class TestSetLevel:
    """set_level 运行时调整."""

    def test_set_level_changes_effective(self) -> None:
        set_level("test_set_level_target", "DEBUG")
        assert get_level("test_set_level_target") == logging.DEBUG
        set_level("test_set_level_target", "WARNING")
        assert get_level("test_set_level_target") == logging.WARNING
        assert get_level("test_set_level_target") != logging.NOTSET

    def test_set_level_prefix_match(self) -> None:
        get_logger("test_prefix.a")
        get_logger("test_prefix.b")
        set_level("test_prefix", "ERROR")
        assert get_level("test_prefix.a") == logging.ERROR
        assert get_level("test_prefix.b") == logging.ERROR
        other = get_logger("test_other_prefix")
        assert get_level("test_other_prefix") != logging.ERROR


class TestTraceIdInjection:
    """trace_id 注入到日志."""

    def test_trace_id_in_log_record(self) -> None:
        logger = get_logger("test_trace_in_log")
        with TraceContext.use("trace-abc-123"):
            records: list[logging.LogRecord] = []

            class _CaptureHandler(logging.Handler):
                def emit(self, record: logging.LogRecord) -> None:
                    records.append(record)

            handler = _CaptureHandler()
            logger.addHandler(handler)
            try:
                logger.info("test message")
                assert len(records) == 1
                assert hasattr(records[0], "trace_id")
                assert records[0].trace_id == "trace-abc-123"
                assert records[0].trace_id != "-"
            finally:
                logger.removeHandler(handler)


class TestCategoryRouting:
    """分类日志路由."""

    def test_dispatch_category(self) -> None:
        from corepkg.runtime.logging import _infer_category
        assert _infer_category("corepkg.runtime.sender") == "sender"
        assert _infer_category("corepkg.runtime.matching") == "handler"
        assert _infer_category("corepkg.crosscutting") == "dispatch"
        assert _infer_category("unknown.module") == "main"
        assert _infer_category("corepkg.runtime.sender") != "handler"
        assert _infer_category("corepkg.runtime.matching") != "sender"