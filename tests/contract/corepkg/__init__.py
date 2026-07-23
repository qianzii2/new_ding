# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Contract tests for ``corepkg`` —— 跨模块契约的 corepkg 子目录.

镜像 ``tests/unit/core/`` 的纵向划分,按被测代码模块对齐:
- corepkg.contracts(Envelope / Intent): test_envelope_contract, test_intent_contract
- corepkg.crosscutting(Protocol runtimecheck): test_protocol_runtimecheck

跨领域契约(同时覆盖 corepkg + app)留在 tests/contract/ 顶层:test_public_api_surface。
"""
