# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""compensation_order 工具函数单元测试."""

from __future__ import annotations

from typing import Any

from corepkg.contracts.envelope import Envelope
from corepkg.orchestration import Step, StepStatus
from corepkg.orchestration.compensation import compensation_order
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_len,
)


def _noop(env: Envelope) -> None:
    del env


def _compensate(env: Envelope, result: Any) -> None:
    del env, result


def _step(name: str, status: StepStatus) -> Step:
    return Step(name=name, topic=None, run=_noop, compensate=_compensate, status=status)


class _TestCompensationOrder:
    @staticmethod
    def test_empty_steps_returns_empty_list() -> None:
        result = compensation_order(())
        expect_len(result, 0, "empty steps returns empty list")

    @staticmethod
    def test_only_done_steps_returned() -> None:
        s1 = _step("s1", StepStatus.DONE)
        s2 = _step("s2", StepStatus.PENDING)
        s3 = _step("s3", StepStatus.FAILED)
        result = compensation_order((s1, s2, s3))
        expect_len(result, 1, "only done step returned")
        expect_equal(result[0].name, "s1", "returned step is s1")

    @staticmethod
    def test_returns_in_reverse_order() -> None:
        s1 = _step("s1", StepStatus.DONE)
        s2 = _step("s2", StepStatus.DONE)
        s3 = _step("s3", StepStatus.DONE)
        result = compensation_order((s1, s2, s3))
        expect_equal(result[0].name, "s3", "first in reverse is s3")
        expect_equal(result[1].name, "s2", "second in reverse is s2")
        expect_equal(result[2].name, "s1", "third in reverse is s1")

    @staticmethod
    def test_mixed_statuses_returns_only_done_in_reverse() -> None:
        s1 = _step("s1", StepStatus.DONE)
        s2 = _step("s2", StepStatus.RUNNING)
        s3 = _step("s3", StepStatus.DONE)
        s4 = _step("s4", StepStatus.PENDING)
        s5 = _step("s5", StepStatus.DONE)
        result = compensation_order((s1, s2, s3, s4, s5))
        expect_len(result, 3, "three done steps returned")
        expect_equal(result[0].name, "s5", "s5 first (last done in original)")
        expect_equal(result[1].name, "s3", "s3 second")
        expect_equal(result[2].name, "s1", "s1 last (first done in original)")

    @staticmethod
    def test_all_failed_returns_empty() -> None:
        s1 = _step("s1", StepStatus.FAILED)
        s2 = _step("s2", StepStatus.COMPENSATE_FAILED)
        result = compensation_order((s1, s2))
        expect_len(result, 0, "all failed returns empty")

    @staticmethod
    def test_all_pending_returns_empty() -> None:
        s1 = _step("s1", StepStatus.PENDING)
        s2 = _step("s2", StepStatus.RUNNING)
        result = compensation_order((s1, s2))
        expect_len(result, 0, "all pending returns empty")

    @staticmethod
    def test_preserves_step_status_in_returned_list() -> None:
        s1 = _step("s1", StepStatus.DONE)
        s2 = _step("s2", StepStatus.DONE)
        result = compensation_order((s1, s2))
        expect_equal(result[0].status, StepStatus.DONE, "step statuses preserved")
        expect_equal(result[1].status, StepStatus.DONE, "step statuses preserved")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestCompensationOrder = _TestCompensationOrder
