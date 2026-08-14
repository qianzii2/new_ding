# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SendResult.merge 行为与性能基准测试.

验证:
- 行为等价: deliveries / succeeded / failed / errors 合并结果不变
- 多轮 merge 不产生重复累积 (曾因 _pending 优化引入 2^n-1 膨胀 bug, 现已移除)

注意: 早期的 "Option A (列表累积)" 优化已被移除 —— 它以正确性换取微乎其微的
性能收益 (deliveries 规模 = fan-out 的 intent 数). 保留本基准以锁定当前简单
tuple 拼接实现的行为, 防止再次"优化"回归.
"""

from __future__ import annotations

import random
import time
from typing import Any

import pytest

from corepkg.runtime.sender import DeliveryResult, SendResult


def _make_intent(id: int) -> dict[str, Any]:
    """构造 mock Intent dict (足够让 DeliveryResult 创建)."""
    return {"kind": "send_text", f"id_{id}": True}


def _make_delivery(idx: int) -> DeliveryResult:
    return DeliveryResult(intent=_make_intent(idx), success=(idx % 2 == 0), error=None if (idx % 2 == 0) else "mock_error")


# ---- 行为验证 ----------------------------------------------------


def test_merge_behavior_equivalent() -> None:
    """Option A merge 行为与原 tuple concat 一致: succeeded/failed/errors/deliveries."""
    sr1 = SendResult(succeeded=2, failed=1, errors={"bot1": "e1"}, deliveries=( _make_delivery(0), _make_delivery(1),))
    sr2 = SendResult(succeeded=3, failed=0, errors={"bot2": "e2"}, deliveries=(_make_delivery(2), _make_delivery(3), _make_delivery(4)))

    merged = sr1.merge(sr2)

    assert merged.succeeded == 5, "succeeded 应相加"
    assert merged.failed == 1, "failed 应相加"
    assert merged.errors == {"bot1": "e1", "bot2": "e2"}, "errors 应合并 (other 覆盖 self)"
    assert len(merged.deliveries) == 5, "deliveries 应包含 5 条"
    assert merged.deliveries == ( _make_delivery(0), _make_delivery(1), _make_delivery(2), _make_delivery(3), _make_delivery(4),), "deliveries 顺序应一致"


def test_merge_multiple_rounds() -> None:
    """多轮 merge: N × SendResult(1 delivery) 合并."""
    # 模拟 apply_intents 场景: 每条 intent 单独 SendResult
    results = [SendResult(succeeded=1, deliveries=( _make_delivery(i),)) for i in range(50)]

    merged = SendResult()
    for r in results:
        merged = merged.merge(r)

    assert merged.succeeded == 50
    assert len(merged.deliveries) == 50


# ---- 性能基准 ----------------------------------------------------


@pytest.mark.benchmark
def test_merge_benchmark_10_intents(benchmark: Any) -> None:
    """10 intent × 1 delivery each: 感受不到差异,但跑通."""
    rng = random.Random(11111)
    results = [SendResult(succeeded=1, deliveries=(_make_delivery(rng.randint(0, 1000)),)) for _ in range(10)]

    def run() -> SendResult:
        m = SendResult()
        for r in results:
            m = m.merge(r)
        return m

    result = benchmark(run)
    assert result.succeeded == 10
    assert len(result.deliveries) == 10


@pytest.mark.benchmark
def test_merge_benchmark_100_intents(benchmark: Any) -> None:
    """100 intent × 1 delivery each: Option A 优势开始显现."""
    rng = random.Random(22222)
    results = [SendResult(succeeded=1, deliveries=(_make_delivery(rng.randint(0, 10000)),)) for _ in range(100)]

    def run() -> SendResult:
        m = SendResult()
        for r in results:
            m = m.merge(r)
        return m

    result = benchmark(run)
    assert result.succeeded == 100
    assert len(result.deliveries) == 100


@pytest.mark.benchmark
def test_merge_benchmark_1000_intents(benchmark: Any) -> None:
    """1000 intent × 1 delivery each: 原 O(N²) tuple concat 在此规模明显慢."""
    rng = random.Random(33333)
    results = [SendResult(succeeded=1, deliveries=(_make_delivery(rng.randint(0, 100000)),)) for _ in range(1000)]

    def run() -> SendResult:
        m = SendResult()
        for r in results:
            m = m.merge(r)
        return m

    result = benchmark(run)
    assert result.succeeded == 1000
    assert len(result.deliveries) == 1000


# ---- 回归: 现有单元测试兼容 ----------------------------------------


def test_send_result_merge_original_behavior() -> None:
    """验证 SendResult.merge 与历史行为完全兼容 (delivery 内容验证)."""
    d1 = DeliveryResult(intent={"kind": "send_text"}, success=True, error=None)
    d2 = DeliveryResult(intent={"kind": "send_image"}, success=False, error="timeout")

    sr1 = SendResult(succeeded=1, failed=0, deliveries=(d1,))
    sr2 = SendResult(succeeded=0, failed=1, errors={"bot1": "timeout"}, deliveries=(d2,))

    merged = sr1.merge(sr2)

    assert merged.succeeded == 1
    assert merged.failed == 1
    assert merged.errors == {"bot1": "timeout"}
    assert merged.deliveries == (d1, d2)
    # frozen=True dataclass: deliveries 是 tuple,不能原地修改
    assert isinstance(merged.deliveries, tuple)


__all__ = []
