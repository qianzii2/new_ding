# tests/contract

"""契约测试 — 关注跨边界的不变量.

涵盖:
- 公共 API 表面(README 列出的符号必须真实可导入) — ``test_public_api_surface``
- msgspec Struct / frozen + Literal 在运行时的边界行为 — ``corepkg/test_envelope_contract``
  + ``corepkg/test_intent_contract``
- ``@runtime_checkable`` Protocol 在实例层的实现校验 — ``corepkg/test_protocol_runtimecheck``

与 tests/unit/ 的区别:本目录的失败信号不是"逻辑错",而是"接口漂移 /
文档失同步 / Protocol 名义合规但实际不实现"。失败时意味着需要同步更新文档、
__all__ 或实现。

结构:
- 顶层:跨领域契约(同时覆盖 corepkg + app)—— ``test_public_api_surface``
- corepkg/:按被测代码模块划分的 corepkg 子契约 —— 镜像 ``tests/unit/core/``

设计说明:``pytestmark`` 放在包级 ``__init__`` 而非每个测试模块,
是因为 ``corepkg/`` 子目录中 9 个测试文件手工维护 marker 容易漏
(早期出现过漏标 -> ``pytest -m contract`` 实际少收 4 个用例)。
子包 ``tests/contract/corepkg/__init__.py`` 自身也再 declare 一遍
``pytest.mark.contract``,使``pytest -m contract`` 在任意子目录运行时
都生效;两处声明不会叠加, pytest 内部按"最近模块"去重。
"""

from __future__ import annotations

import pytest

# 包级 marker：本目录所有测试默认标记为 contract，使 `pytest -m contract`
# 能正确筛选（曾只写 docstring 声称有 pytestmark、实际缺失，导致 -m 漏收）。
pytestmark = pytest.mark.contract

__all__: list[str] = []
