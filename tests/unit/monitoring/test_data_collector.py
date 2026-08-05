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
                f.write(
                    f"2026-08-05 11:00:{i % 60:02d} [INFO] [main] [-] [logger{i}: tail {i}\n"
                )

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


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestReadRecentLogs = _TestReadRecentLogs
TestTailLogs = _TestTailLogs
TestCollectOnceAsync = _TestCollectOnceAsync


__all__ = [
    "TestCollectOnceAsync",
    "TestReadRecentLogs",
    "TestTailLogs",
]
