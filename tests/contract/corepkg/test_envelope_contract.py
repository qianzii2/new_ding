# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 的运行时契约边界检查.

msgspec.Struct 不在构造期严格校验 frozen 语义(已知限制),其保护
由静态类型检查(pyright / pyrefly)提供。本文件确认:

- frozen 行为在运行时被强制(``AttributeError: immutable``)
- ``with_hop`` 返回新实例而非原地修改

属于 contract 目录的 corepkg 子目录——按被测代码模块划分,镜像 unit/core/contracts/。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope
from tests.contract.asserts import expect_equal

pytestmark = pytest.mark.contract


class TestFrozenBoundary:
    @staticmethod
    def test_envelope_rejects_attribute_assignment() -> None:
        env = Envelope(type="x", text="abc")
        with pytest.raises(AttributeError, match="immutable"):
            env.text = "y"  # type: ignore[misc]

    @staticmethod
    def test_envelope_with_hop_returns_new_instance() -> None:
        env = Envelope(type="x")
        env2 = env.with_hop(3)
        expect_equal(env.hop_count, 0, "原 Envelope hop_count == 0")
        expect_equal(env2.hop_count, 3, "新 Envelope hop_count == 3")


__all__ = ["TestFrozenBoundary"]
