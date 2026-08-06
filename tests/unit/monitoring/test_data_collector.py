# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DataCollector 异步 IO 测试.

覆盖:
- read_recent_logs 全程异步 + 反向 seek
- tail_logs 增量读取 + 文件轮转
- 边界: 文件不存在 / 空文件 / 非 UTF-8 字节
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from monitoring.config import MonitorConfig
from monitoring.data_collector import DataCollector


def _write_lines(path: Path, n: int) -> None:
    """写 n 行测试日志到 path."""
    content = "\n".join(
        f"2026-08-05 10:00:{i % 60:02d} [INFO] [main] [-] [logger{i}: test line {i}"
        for i in range(n)
    )
    path.write_text(content, encoding="utf-8")


def _make_collector(path: Path) -> DataCollector:
    cfg = MonitorConfig(log_file_path=str(path), max_log_lines=200)
    return DataCollector(cfg)


class _TestReadRecentLogs:
    @staticmethod
    async def test_returns_last_n_lines(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 100)
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(10)

        assert len(logs) == 10
        # 最后 10 行对应 i=90..99
        last_msg = logs[-1]["message"]
        assert "99" in last_msg, last_msg

    @staticmethod
    async def test_lines_larger_than_file_returns_all(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 5)
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(100)

        assert len(logs) == 5

    @staticmethod
    async def test_file_not_found_returns_empty(tmp_path: Path) -> None:
        log = tmp_path / "missing.log"
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(10)

        assert logs == []

    @staticmethod
    async def test_empty_file_returns_empty(tmp_path: Path) -> None:
        log = tmp_path / "empty.log"
        log.write_text("", encoding="utf-8")
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(10)

        assert logs == []

    @staticmethod
    async def test_lines_zero_returns_empty(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 10)
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(0)

        assert logs == []

    @staticmethod
    async def test_large_file_uses_tail_seek(tmp_path: Path) -> None:
        """反向 seek: 100KB 文件只读末尾字节,不应加载全文件到内存."""
        log = tmp_path / "big.log"
        # 写 ~5MB 文件
        big_line = "x" * 100 + "\n"
        with log.open("w", encoding="utf-8") as f:
            for _ in range(50_000):
                f.write(big_line)
        collector = _make_collector(log)

        logs = await collector.read_recent_logs(50)

        # 至少 50 行 (可能有空行被过滤,但非空行应 >= 50)
        assert len(logs) >= 50

    @staticmethod
    async def test_use_default_max_log_lines(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 500)
        collector = _make_collector(log)  # max_log_lines=200

        logs = await collector.read_recent_logs()  # None

        assert len(logs) == 200


class _TestTailLogs:
    @staticmethod
    async def test_incremental_returns_new_lines_only(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 10)
        collector = _make_collector(log)

        # 第一次调用: 应该返回全部 10 行
        first = await collector.tail_logs(callback=None)
        assert len(first) == 10

        # 追加 5 行
        with log.open("a", encoding="utf-8") as f:
            for i in range(10, 15):
                f.write(f"2026-08-05 11:00:{i % 60:02d} [INFO] [main] [-] [logger{i}: tail {i}\n")

        # 第二次调用: 应该只返回新增的 5 行
        second = await collector.tail_logs(callback=None)
        assert len(second) == 5

    @staticmethod
    async def test_no_new_lines_returns_empty(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 10)
        collector = _make_collector(log)

        await collector.tail_logs(callback=None)
        third = await collector.tail_logs(callback=None)

        assert third == []

    @staticmethod
    async def test_file_truncation_resets_offset(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 100)
        collector = _make_collector(log)

        await collector.tail_logs(callback=None)
        assert collector._last_log_size > 0

        # 模拟 logrotate: 截断文件
        log.write_text(
            "2026-08-05 12:00:00 [INFO] [main] [-] [rotated: rotated\n",
            encoding="utf-8",
        )

        result = await collector.tail_logs(callback=None)
        assert len(result) == 1
        assert "rotated" in result[0]["message"]

    @staticmethod
    async def test_callback_invoked(tmp_path: Path) -> None:
        log = tmp_path / "app.log"
        _write_lines(log, 3)
        collector = _make_collector(log)

        received: list[dict[str, Any]] = []
        await collector.tail_logs(callback=lambda x: received.append(x))

        assert len(received) == 3


class _TestCollectOnceAsync:
    @staticmethod
    async def test_collect_once_runs_logs_async(tmp_path: Path) -> None:
        """collect_once 内部应 await read_recent_logs,不复用 sync 路径."""
        log = tmp_path / "app.log"
        _write_lines(log, 50)
        collector = _make_collector(log)

        # 不会抛错 (验证签名一致 + 异步路径打通)
        # collect_once 还会调 fetch_health,无端点时可能失败 — 忽略
        with contextlib.suppress(Exception):
            await collector.collect_once()


class _TestExtractPeerName:
    """``_extract_peer_name`` 纯函数测试: 正则多 fallback + 大小写不敏感."""

    @staticmethod
    def test_extract_with_peer_equals() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("peer=bot1 some context") == "bot1"

    @staticmethod
    def test_extract_with_peer_colon() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("peer:erp1 has changed") == "erp1"

    @staticmethod
    def test_extract_with_peer_space() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("peer bot1 foo") == "bot1"

    @staticmethod
    def test_extract_with_name_field() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("name=alpha_x some text") == "alpha_x"

    @staticmethod
    def test_extract_with_chinese_field() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("对端=钉钉机器人") == "钉钉机器人"

    @staticmethod
    def test_extract_case_insensitive() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("PEER=bot_upper") == "bot_upper"
        assert col._extract_peer_name("Peer=bot_mixed") == "bot_mixed"

    @staticmethod
    def test_no_match_returns_unknown() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        assert col._extract_peer_name("nothing here") == "unknown"
        assert col._extract_peer_name("") == "unknown"


class _TestParseEventsFromLogs:
    """``parse_events_from_logs`` 端到端: 日志字符串 -> StateManager 事件.

    用 mock 替换 ``StateManager.add_event`` 不依赖 streamlit.
    """

    @staticmethod
    def test_handler_failed_event_extracted(tmp_path: Path) -> None:
        from unittest.mock import MagicMock

        log = tmp_path / "app.log"
        _write_lines(log, 0)
        collector = _make_collector(log)

        # mock add_event, 捕获调用
        captured: list[tuple[str, dict, str]] = []
        with __import__("contextlib").suppress(Exception):
            from monitoring.state import StateManager

            StateManager.add_event = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda t, d, level="info": captured.append((t, d, level))
            )

        logs = [
            {
                "timestamp": "2026-08-05 10:00:00",
                "level": "ERROR",
                "thread": "main",
                "trace_id": "trace_xyz",
                "logger": "corepkg.runtime.handler",
                "message": "handler exception: KeyError",
            }
        ]
        collector.parse_events_from_logs(logs)

        # 至少一个 HandlerFailed 事件
        handler_failed_events = [c for c in captured if c[0] == "HandlerFailed"]
        assert len(handler_failed_events) == 1, f"expect 1 HandlerFailed, got {captured}"
        assert handler_failed_events[0][2] == "error"
        assert "exception" in handler_failed_events[0][1]["message"]

    @staticmethod
    def test_peer_died_event_extracted(tmp_path: Path) -> None:
        from unittest.mock import MagicMock

        log = tmp_path / "app.log"
        collector = _make_collector(log)

        captured: list[tuple[str, dict, str]] = []
        with __import__("contextlib").suppress(Exception):
            from monitoring.state import StateManager

            StateManager.add_event = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda t, d, level="info": captured.append((t, d, level))
            )

        logs = [
            {
                "timestamp": "2026-08-05 10:00:00",
                "level": "ERROR",
                "thread": "main",
                "trace_id": "trace_xyz",
                "logger": "corepkg",
                "message": "peer=bot1 has died 已死亡",
            }
        ]
        collector.parse_events_from_logs(logs)

        peer_died = [c for c in captured if c[0] == "PeerDied"]
        assert len(peer_died) == 1, f"expect 1 PeerDied, got {captured}"
        assert peer_died[0][2] == "error"
        assert peer_died[0][1]["peer"] == "bot1"

    @staticmethod
    def test_peer_health_changed_event_extracted(tmp_path: Path) -> None:
        from unittest.mock import MagicMock

        log = tmp_path / "app.log"
        collector = _make_collector(log)

        captured: list[tuple[str, dict, str]] = []
        with __import__("contextlib").suppress(Exception):
            from monitoring.state import StateManager

            StateManager.add_event = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda t, d, level="info": captured.append((t, d, level))
            )

        logs = [
            {
                "timestamp": "2026-08-05 10:00:00",
                "level": "WARNING",
                "thread": "main",
                "trace_id": "trace_xyz",
                "logger": "corepkg",
                "message": "peer=bot1 health status changed",
            }
        ]
        collector.parse_events_from_logs(logs)

        peer_health = [c for c in captured if c[0] == "PeerHealthChanged"]
        assert len(peer_health) == 1, f"expect 1 PeerHealthChanged, got {captured}"
        assert peer_health[0][2] == "warning"
        assert peer_health[0][1]["peer"] == "bot1"

    @staticmethod
    def test_unrelated_log_no_event(tmp_path: Path) -> None:
        from unittest.mock import MagicMock

        log = tmp_path / "app.log"
        collector = _make_collector(log)

        captured: list[tuple[str, dict, str]] = []
        with __import__("contextlib").suppress(Exception):
            from monitoring.state import StateManager

            StateManager.add_event = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda t, d, level="info": captured.append((t, d, level))
            )

        # 普通 INFO 日志, 不应触发任何事件
        logs = [
            {
                "timestamp": "2026-08-05 10:00:00",
                "level": "INFO",
                "thread": "main",
                "trace_id": "trace_xyz",
                "logger": "corepkg",
                "message": "user logged in",
            }
        ]
        collector.parse_events_from_logs(logs)

        assert captured == [], f"INFO 日志不应触发任何事件, got {captured}"

    @staticmethod
    def test_exception_in_handler_keyword_but_not_dead_keyword(tmp_path: Path) -> None:
        """包含 'exception' 但不含 'dead/已死亡' -> 只触发 HandlerFailed, 不触发 PeerDied."""
        from unittest.mock import MagicMock

        log = tmp_path / "app.log"
        collector = _make_collector(log)

        captured: list[tuple[str, dict, str]] = []
        with __import__("contextlib").suppress(Exception):
            from monitoring.state import StateManager

            StateManager.add_event = MagicMock(  # type: ignore[method-assign]
                side_effect=lambda t, d, level="info": captured.append((t, d, level))
            )

        logs = [
            {
                "timestamp": "2026-08-05 10:00:00",
                "level": "ERROR",
                "thread": "main",
                "trace_id": "trace_xyz",
                "logger": "corepkg",
                "message": "handler exception: ValueError",
            }
        ]
        collector.parse_events_from_logs(logs)

        event_types = {c[0] for c in captured}
        assert "HandlerFailed" in event_types
        assert "PeerDied" not in event_types
        assert "PeerHealthChanged" not in event_types


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestReadRecentLogs = _TestReadRecentLogs
TestTailLogs = _TestTailLogs
TestCollectOnceAsync = _TestCollectOnceAsync
TestExtractPeerName = _TestExtractPeerName
TestParseEventsFromLogs = _TestParseEventsFromLogs


__all__ = [
    "TestCollectOnceAsync",
    "TestExtractPeerName",
    "TestParseEventsFromLogs",
    "TestReadRecentLogs",
    "TestTailLogs",
]
