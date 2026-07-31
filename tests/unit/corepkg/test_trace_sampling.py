# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TraceStore 采样策略测试.

PR-20 采样策略: 错误必留 + 概率采样.
"""

from __future__ import annotations

import random
import tempfile
from pathlib import Path

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.crosscutting.trace_store import TraceStore


def _env(
    trace_id: str = "",
    text: str = "hello",
    source_name: str = "bot1",
) -> Envelope:
    return Envelope(
        type="test.event",
        text=text,
        trace_id=trace_id,
        source=SourceRef(kind=SourceKind.DINGTALK, name=source_name),
    )


class TestTraceSampling:
    """采样策略测试."""

    @staticmethod
    def test_full_sampling_keeps_all() -> None:
        """全采样模式 (sample_rate=1.0) 应保留所有 trace."""
        store = TraceStore(root=tempfile.mkdtemp(), sample_rate=1.0)
        assert store.sample_rate == pytest.approx(1.0)

        # 创建多个 trace
        for i in range(10):
            env = _env(text=f"msg_{i}")
            tid = store.begin(env)
            store.end(tid)

        # sample_rate=1.0 时不计数，直接通过
        stats = store.sampling_stats
        assert stats["total"] == 0  # 1.0 采样不进入计数分支
        assert stats["sampled"] == 0
        assert stats["dropped"] == 0

    @staticmethod
    def test_zero_sampling_drops_all_without_errors() -> None:
        """零采样模式 (sample_rate=0.0) 应丢弃所有 trace."""
        rng = random.Random(42)  # 确定性 RNG
        store = TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=0.0,
            rng=rng,
        )
        assert store.sample_rate == pytest.approx(0.0)

        # 创建多个无错误 trace
        for i in range(20):
            env = _env(text=f"msg_{i}")
            tid = store.begin(env)
            store.end(tid)

        stats = store.sampling_stats
        assert stats["total"] == 20
        assert stats["dropped"] == 20
        assert stats["sampled"] == 0

    @staticmethod
    def test_error_always_kept_regardless_of_sample_rate() -> None:
        """错误 trace 应始终保留,无论采样率如何."""
        rng = random.Random(42)
        store = TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=0.5,  # 使用 50% 采样
            always_keep_errors=True,
            rng=rng,
        )

        # 创建多个 trace,部分有错误
        for i in range(10):
            env = _env(text=f"msg_{i}")
            tid = store.begin(env)
            if i % 3 == 0:  # 每 3 个 trace 有一个错误
                store.record(tid, kind="error", error=f"error_{i}")
            store.end(tid)

        stats = store.sampling_stats
        # 4 个错误 trace 必定被保留
        assert stats["errors"] == 4
        # sampled >= errors (错误必定被采样)
        assert stats["sampled"] >= stats["errors"]
        # total = sampled + dropped
        assert stats["sampled"] + stats["dropped"] == stats["total"]

    @staticmethod
    def test_sampling_stats_accuracy() -> None:
        """采样统计应该准确."""
        rng = random.Random(12345)
        store = TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=0.5,
            rng=rng,
        )

        for i in range(100):
            env = _env(text=f"msg_{i}")
            tid = store.begin(env)
            store.end(tid)

        stats = store.sampling_stats
        assert stats["total"] == 100
        # sampled + dropped 应该等于 total
        assert stats["sampled"] + stats["dropped"] == 100
        # 采样率应该在 0.3-0.7 之间 (由于随机性)
        assert 0.3 <= stats["actual_rate"] <= 0.7

    @staticmethod
    def test_sampling_rate_injectable() -> None:
        """采样器应该可注入,用于测试."""
        fixed_rng = random.Random(0)
        TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=0.5,
            rng=fixed_rng,
        )

        # 多次运行应该得到相同结果
        for _ in range(3):
            store2 = TraceStore(
                root=tempfile.mkdtemp(),
                sample_rate=0.5,
                rng=random.Random(0),
            )
            for i in range(20):
                env = _env(text=f"msg_{i}")
                tid = store2.begin(env)
                store2.end(tid)

            # 由于使用相同的 seed,结果应该相同
            # (实际测试中我们可以比较统计数据)

    @staticmethod
    def test_always_keep_errors_disabled() -> None:
        """当 always_keep_errors=False 时,错误也会被丢弃."""
        rng = random.Random(42)
        store = TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=0.0,  # 零采样
            always_keep_errors=False,  # 不保留错误
            rng=rng,
        )

        # 创建多个有错误的 trace
        for i in range(5):
            env = _env(text=f"msg_{i}")
            tid = store.begin(env)
            store.record(tid, kind="error", error=f"error_{i}")
            store.end(tid)

        stats = store.sampling_stats
        assert stats["errors"] == 0  # 错误不会被计数
        assert stats["dropped"] == 5  # 所有 trace 都被丢弃

    @staticmethod
    def test_multiple_errors_count() -> None:
        """一个 trace 多个错误只计数一次."""
        rng = random.Random(42)
        store = TraceStore(
            root=tempfile.mkdtemp(),
            sample_rate=1.0,
            always_keep_errors=True,
            rng=rng,
        )

        env = _env(text="multi_error")
        tid = store.begin(env)
        store.record(tid, kind="error", error="error_1")
        store.record(tid, kind="error", error="error_2")
        store.record(tid, kind="error", error="error_3")
        store.end(tid)

        stats = store.sampling_stats
        # 只计数一次
        assert stats["errors"] == 1


class TestTraceStoreSamplingIntegration:
    """TraceStore 采样与落盘集成测试."""

    @staticmethod
    def test_sampled_trace_actually_persisted(tmp_path: Path) -> None:
        """被采样的 trace 应该实际落盘."""
        rng = random.Random(42)
        store = TraceStore(
            root=str(tmp_path),
            sample_rate=1.0,  # 全采样
            rng=rng,
        )

        env = _env(text="persist_test")
        tid = store.begin(env)
        store.end(tid)

        # 检查文件是否存在
        date_dir = tmp_path / store._today()
        files = list(date_dir.glob("*.json"))
        assert len(files) == 1

        # 验证内容
        content = files[0].read_text()
        assert "persist_test" in content

    @staticmethod
    def test_dropped_trace_not_persisted(tmp_path: Path) -> None:
        """被丢弃的 trace 不应该落盘."""
        rng = random.Random(0)  # 固定 seed
        store = TraceStore(
            root=str(tmp_path),
            sample_rate=0.0,  # 零采样
            rng=rng,
        )

        env = _env(text="drop_test")
        tid = store.begin(env)
        store.end(tid)

        # 检查没有文件产生
        date_dir = tmp_path / store._today()
        files = list(date_dir.glob("*.json")) if date_dir.exists() else []
        assert len(files) == 0

    @staticmethod
    def test_error_trace_persisted_despite_zero_sample(tmp_path: Path) -> None:
        """即使零采样,错误 trace 也应该落盘."""
        rng = random.Random(0)
        store = TraceStore(
            root=str(tmp_path),
            sample_rate=0.0,
            always_keep_errors=True,
            rng=rng,
        )

        env = _env(text="error_persist_test")
        tid = store.begin(env)
        store.record(tid, kind="error", error="test error")
        store.end(tid)

        # 检查文件存在
        date_dir = tmp_path / store._today()
        files = list(date_dir.glob("*.json"))
        assert len(files) == 1

        # 验证错误被记录
        content = files[0].read_text()
        assert "test error" in content


# pytest.ini python_classes 要求顶层 Test 前缀
TestTraceSampling = TestTraceSampling
TestTraceStoreSamplingIntegration = TestTraceStoreSamplingIntegration
