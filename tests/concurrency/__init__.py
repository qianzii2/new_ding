# tests/concurrency

"""并发 / 竞态 / 高并发场景的测试.

与 tests/unit/ 的区别:本目录关注 asyncio Task 之间的竞态、注册期与运行期交叠、
GC/TTL 边界等"难以稳定重现"的故障。这些用例:
- 默认被标记 @pytest.mark.concurrency
- 在 PR 门禁里跑;在 nightly job 里与 chaos/ 一起以更高并发重跑
- 失败时常 flaky,需要重放机制;若连续 3 次本地跑可复现,应转为单元测试

设计说明:``pytestmark`` 放在包级 ``__init__`` 而非每个测试模块,
原因是子包 ``tests/concurrency/corepkg/`` 中 8 个测试文件手工声明 marker
容易漏标(类似 contract 目录的教训)。即便子目录里某些文件自己再
``pytestmark = pytest.mark.concurrency``,pytest 会按"最近模块"去重,
不会重复计算 marker。
"""

from __future__ import annotations

import pytest

# 包级 marker：本目录所有测试默认标记为 concurrency，使 `pytest -m concurrency`
# 能正确筛选（曾只写 docstring 声称有 pytestmark、实际缺失，导致 -m 漏收）。
pytestmark = pytest.mark.concurrency

__all__: list[str] = []
