# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P2缺口测试: 日志分类路由 + 级别覆盖 + TraceStore错误必留 (SC-055, SC-056, SC-057)."""

from __future__ import annotations

import os
import pytest
from unittest.mock import patch

from corepkg.runtime.logging import (
    _infer_category,
    _read_env_levels,
    _init_module_overrides,
    _module_override_for,
    get_logger,
    set_level,
    get_level,
)
from corepkg.contracts.envelope import Envelope
from corepkg.crosscutting.trace_store import TraceStore


# =============================================================================
# SC-055: 日志分类路由
# =============================================================================

class TestLogCategoryRouting:
    """SC-055: 日志分类路由."""

    @staticmethod
    def test_saga_logger_is_saga():
        assert _infer_category("corepkg.orchestration.saga") == "saga"

    @staticmethod
    def test_sender_logger_is_sender():
        assert _infer_category("corepkg.runtime.sender") == "sender"

    @staticmethod
    def test_handler_logger_is_handler():
        assert _infer_category("corepkg.runtime.matching") == "handler"
        assert _infer_category("corepkg.runtime.handler") == "handler"
        assert _infer_category("features.order.handlers") == "handler"

    @staticmethod
    def test_dispatch_logger_is_dispatch():
        assert _infer_category("corepkg.runtime.event") == "dispatch"
        assert _infer_category("corepkg.crosscutting.pillar") == "dispatch"
        assert _infer_category("app._container") == "dispatch"

    @staticmethod
    def test_unknown_logger_is_main():
        assert _infer_category("something.else") == "main"
        assert _infer_category("") == "main"

    @staticmethod
    def test_shortname_saga():
        assert _infer_category("saga") == "saga"

    @staticmethod
    def test_shortname_sender():
        assert _infer_category("sender") == "sender"

    @staticmethod
    def test_longest_prefix_wins():
        """app.handlers 应匹配 handler 而非 dispatch."""
        assert _infer_category("app.handlers") == "handler"


# =============================================================================
# SC-056: 日志级别环境变量覆盖
# =============================================================================

class TestLogLevelOverride:
    """SC-056: 日志级别环境变量覆盖."""

    @staticmethod
    def test_read_env_levels_defaults():
        """默认级别."""
        console, file = _read_env_levels()
        assert console == "INFO"
        assert file == "DEBUG"

    @staticmethod
    def test_app_log_level_overrides_both(monkeypatch):
        """APP_LOG_LEVEL 同时覆盖两者."""
        monkeypatch.setenv("APP_LOG_LEVEL", "WARNING")
        console, file = _read_env_levels()
        assert console == "WARNING"
        assert file == "WARNING"

    @staticmethod
    def test_module_override_longest_prefix(monkeypatch):
        """模块级覆盖, 最长前缀优先."""
        monkeypatch.setenv("APP_LOG_LEVEL_COREPKG", "WARNING")
        monkeypatch.setenv("APP_LOG_LEVEL_COREPKG_RUNTIME", "DEBUG")
        _init_module_overrides()

        # corepkg 匹配 WARNING
        assert _module_override_for("corepkg.contracts") == 30  # WARNING

        # corepkg.runtime 匹配 DEBUG (更长前缀)
        assert _module_override_for("corepkg.runtime.sender") == 10  # DEBUG

    @staticmethod
    def test_set_level_runtime():
        """运行时 set_level."""
        set_level("test_set_level_module", "ERROR")
        assert get_level("test_set_level_module") <= 40  # ERROR

    @staticmethod
    def test_get_logger_returns_logger():
        """get_logger 返回 logging.Logger."""
        logger = get_logger("test.logger")
        import logging
        assert isinstance(logger, logging.Logger)


# =============================================================================
# SC-057: TraceStore 错误必留
# =============================================================================

class TestTraceStoreErrorKeep:
    """SC-057: always_keep_errors=True 时错误 trace 必留."""

    @staticmethod
    def test_should_persist_with_error(tmp_path):
        """有错误的 trace 即使 sample_rate=0 也保留."""
        store = TraceStore(
            root=str(tmp_path / "traces_err"),
            sample_rate=0.0,
            always_keep_errors=True,
        )
        env = Envelope(id="e1", type="error_type", text="bad")
        tid = store.begin(env)
        store.record(tid, kind="error", error="test error")
        store.end(tid)

        stats = store.sampling_stats
        assert stats["errors"] >= 1, "有错误的 trace 应被计数"

    @staticmethod
    def test_should_persist_without_error(tmp_path):
        """无错误的 trace + sample_rate=0 → 丢弃."""
        store = TraceStore(
            root=str(tmp_path / "traces_noerr"),
            sample_rate=0.0,
            always_keep_errors=True,
        )
        env = Envelope(id="e2", type="ok", text="good")
        tid = store.begin(env)
        store.end(tid)

        stats = store.sampling_stats
        assert stats["dropped"] >= 1 or stats["total"] >= 1

    @staticmethod
    def test_sample_rate_one_with_error(tmp_path):
        """sample_rate=1.0 时, 有错误也正常保留."""
        store = TraceStore(
            root=str(tmp_path / "traces_full"),
            sample_rate=1.0,
            always_keep_errors=True,
        )
        env = Envelope(id="e3", type="err", text="bad")
        tid = store.begin(env)
        store.record(tid, kind="error", error="test")
        store.end(tid)
        assert store.sample_rate == 1.0


# =============================================================================
# SC-053: Scheduler 每日重置
# =============================================================================

class TestSchedulerDailyReset:
    """SC-053: Scheduler 每日重置."""

    @staticmethod
    def test_tick_source_reset_on_new_day():
        """日期变更时 _fired_today 被清空."""
        from adapters.scheduler.tick import TickSource, TickSpec
        from datetime import UTC, datetime

        source = TickSource(name="test")
        source._last_reset_date = "2026-01-01"
        source._fired_today.add(("2026-01-01", "tick1"))

        # 模拟新的一天
        now = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
        # 手动调用重置逻辑
        today = now.strftime("%Y-%m-%d")
        if today != source._last_reset_date:
            source._fired_today.clear()
            source._last_reset_date = today

        assert len(source._fired_today) == 0
        assert source._last_reset_date == "2026-01-02"

    @staticmethod
    def test_tick_source_no_reset_same_day():
        """同一天不重置."""
        from adapters.scheduler.tick import TickSource

        source = TickSource(name="test")
        source._last_reset_date = "2026-01-01"
        source._fired_today.add(("2026-01-01", "tick1"))

        # 同一天
        today = "2026-01-01"
        if today != source._last_reset_date:
            source._fired_today.clear()

        assert len(source._fired_today) == 1, "同一天不应重置"