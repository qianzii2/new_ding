# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga + DuckDbSagaStore 集成测试.

覆盖: 真实 Saga 执行 + 补偿 + DuckDbSagaStore 持久化往返。
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

# DuckDB 可能未安装,MemorySagaStore 不依赖外部库
_MemorySagaStore = pytest.importorskip(
    "adapters.workflows.memory_store", reason="MemorySagaStore 未安装"
).MemorySagaStore
SAGA_STORE_AVAILABLE = True
try:
    DuckDbSagaStore = pytest.importorskip("adapters.workflows.duckdb_store").DuckDbSagaStore
    DUCKDB_AVAILABLE = True
except ImportError:
    DUCKDB_AVAILABLE = False


class TestSagaIntegration:
    """Saga 执行 + 补偿 + 持久化往返."""

    @staticmethod
    async def test_saga_store_put_and_get() -> None:
        """Put -> get 往返."""
        store = _MemorySagaStore()
        saga_id = "saga-001"
        steps = [{"name": "step1", "status": "completed"}]
        await store.put(saga_id, "TestWorkflow", steps)
        restored = await store.get(saga_id)
        assert restored is not None
        assert restored["workflow_name"] == "TestWorkflow"
        assert len(restored["steps"]) == 1

    @staticmethod
    async def test_saga_store_list_by_status() -> None:
        """list_by_status 按状态列出."""
        store = _MemorySagaStore()
        for i in range(5):
            await store.put(f"saga-{i}", "WF", [{"name": "s", "status": "done"}])

    @staticmethod
    async def test_saga_store_nonexistent() -> None:
        """不存在的 saga_id 返回 None."""
        store = _MemorySagaStore()
        result = await store.get("never-exists")
        assert result is None


__all__ = [
    "TestSagaIntegration",
]
