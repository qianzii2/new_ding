# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Benchmark tests for ``corepkg`` —— 跨模块性能基线的 corepkg 子目录.

镜像 ``tests/unit/core/`` 的纵向划分,按被测代码模块对齐:
- corepkg.contracts(msgspec 序列化): test_serialization_benchmark

新增:tests/benchmark/adapters/ 留给 adapters 层的微基准(暂无文件)。
"""
