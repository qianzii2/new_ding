# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ID 生成工具单元测试."""

from __future__ import annotations

from corepkg.runtime.ids import (
    ENVELOPE_ID_LENGTH,
    TRACE_ID_LENGTH,
    new_envelope_id,
    new_trace_id,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_len,
)


class _TestEnvelopeId:
    @staticmethod
    def test_envelope_id_length() -> None:
        id_ = new_envelope_id()
        expect_len(id_, ENVELOPE_ID_LENGTH, "envelope id has correct length")
        expect_equal(len(id_), 12, "envelope id is 12 chars")

    @staticmethod
    def test_envelope_id_is_hex() -> None:
        id_ = new_envelope_id()
        int(id_, 16)

    @staticmethod
    def test_envelope_ids_are_unique() -> None:
        ids = {new_envelope_id() for _ in range(1000)}
        expect_equal(len(ids), 1000, "1000 generated ids are all unique")


class _TestTraceId:
    @staticmethod
    def test_trace_id_length() -> None:
        id_ = new_trace_id()
        expect_len(id_, TRACE_ID_LENGTH, "trace id has correct length")
        expect_equal(len(id_), 12, "trace id is 12 chars")

    @staticmethod
    def test_trace_id_is_hex() -> None:
        id_ = new_trace_id()
        int(id_, 16)

    @staticmethod
    def test_trace_ids_are_unique() -> None:
        ids = {new_trace_id() for _ in range(1000)}
        expect_equal(len(ids), 1000, "1000 generated trace ids are all unique")


class _TestIdConstants:
    @staticmethod
    def test_id_length_constants_are_12() -> None:
        expect_equal(ENVELOPE_ID_LENGTH, 12, "ENVELOPE_ID_LENGTH == 12")
        expect_equal(TRACE_ID_LENGTH, 12, "TRACE_ID_LENGTH == 12")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestEnvelopeId = _TestEnvelopeId
TestTraceId = _TestTraceId
TestIdConstants = _TestIdConstants
