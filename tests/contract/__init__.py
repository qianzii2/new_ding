# tests/contract

"""契约测试 — 关注跨边界的不变量.

涵盖:
- 公共 API 表面(README 列出的符号必须真实可导入) — ``test_public_api_surface``
- msgspec Struct / frozen + Literal 在运行时的边界行为 — ``corepkg/test_envelope_contract`` + ``corepkg/test_intent_contract``
- ``@runtime_checkable`` Protocol 在实例层的实现校验 — ``corepkg/test_protocol_runtimecheck``

与 tests/unit/ 的区别:本目录的失败信号不是"逻辑错",而是"接口漂移 /
文档失同步 / Protocol 名义合规但实际不实现"。失败时意味着需要同步更新文档、
__all__ 或实现。

结构:
- 顶层:跨领域契约(同时覆盖 corepkg + app)—— ``test_public_api_surface``
- corepkg/:按被测代码模块划分的 corepkg 子契约 —— 镜像 ``tests/unit/core/``
"""
