# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Concurrency tests for ``corepkg`` —— 跨模块并发的 corepkg 子目录.

镜像 ``tests/unit/core/`` 的纵向划分,按被测代码模块对齐:
- corepkg.runtime(EventBus / apply_intents): test_apply_intents_concurrency

新增:tests/concurrency/adapters/ 留给 adapters 层的并发场景(暂无文件)。
"""
