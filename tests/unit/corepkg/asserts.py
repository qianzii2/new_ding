# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""核心单元测试共用的断言辅助函数."""

from __future__ import annotations

import importlib
from typing import Any

_helpers = importlib.import_module("tests.unit.core._asserts")

expect_all_in: Any = _helpers.expect_all_in
expect_approx: Any = _helpers.expect_approx
expect_contains: Any = _helpers.expect_contains
expect_equal: Any = _helpers.expect_equal
expect_false: Any = _helpers.expect_false
expect_ge: Any = _helpers.expect_ge
expect_gt: Any = _helpers.expect_gt
expect_in: Any = _helpers.expect_in
expect_is: Any = _helpers.expect_is
expect_is_not: Any = _helpers.expect_is_not
expect_isinstance: Any = _helpers.expect_isinstance
expect_le: Any = _helpers.expect_le
expect_len: Any = _helpers.expect_len
expect_lt: Any = _helpers.expect_lt
expect_none: Any = _helpers.expect_none
expect_not_equal: Any = _helpers.expect_not_equal
expect_not_in: Any = _helpers.expect_not_in
expect_not_none: Any = _helpers.expect_not_none
expect_raises: Any = _helpers.expect_raises
expect_seq_equal: Any = _helpers.expect_seq_equal
expect_subset: Any = _helpers.expect_subset
expect_true: Any = _helpers.expect_true

__all__ = [
    "expect_all_in",
    "expect_approx",
    "expect_contains",
    "expect_equal",
    "expect_false",
    "expect_ge",
    "expect_gt",
    "expect_in",
    "expect_is",
    "expect_is_not",
    "expect_isinstance",
    "expect_le",
    "expect_len",
    "expect_lt",
    "expect_none",
    "expect_not_equal",
    "expect_not_in",
    "expect_not_none",
    "expect_raises",
    "expect_seq_equal",
    "expect_subset",
    "expect_true",
]
