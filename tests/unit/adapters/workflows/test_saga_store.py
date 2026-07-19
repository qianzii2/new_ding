"""SagaStore 持久化测试(PR-14)。"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from adapters.workflows import MemorySagaStore, SqliteSagaStore
from adapters.workflows.protocol import SagaStore


class TestStoreProtocolConformance:
    def test_memory_implements_protocol(self) -> None:
        assert isinstance(MemorySagaStore(), SagaStore)

    def test_sqlite_implements_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteSagaStore(Path(tmp) / "s.db")
            assert isinstance(store, SagaStore)


class TestMemorySagaStore:
    @pytest.mark.asyncio
    async def test_put_and_get_roundtrip(self) -> None:
        store = MemorySagaStore()
        await store.put("s1", "wf_x", [{"name": "a", "status": "done", "error": None}])
        item = await store.get("s1")
        assert item is not None
        assert item["workflow_name"] == "wf_x"
        assert item["steps"][0]["name"] == "a"

    @pytest.mark.asyncio
    async def test_list_by_status(self) -> None:
        store = MemorySagaStore()
        await store.put("s1", "wf", [{"name": "a", "status": "done"}])
        await store.put("s2", "wf", [{"name": "a", "status": "failed"}])
        done = await store.list_by_status("done")
        assert done == ["s1"]

    @pytest.mark.asyncio
    async def test_get_missing_returns_none(self) -> None:
        store = MemorySagaStore()
        assert await store.get("nope") is None


class TestSqliteSagaStore:
    @pytest.mark.asyncio
    async def test_roundtrip_persist_and_recover(self) -> None:
        import gc
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "saga.db"
            store = SqliteSagaStore(db)
            await store.put(
                "s1", "wf_sqlite",
                [{"name": "a", "status": "done", "error": None}],
            )
            del store
            gc.collect()
            store2 = SqliteSagaStore(db)
            item = await store2.get("s1")
            assert item is not None
            assert item["workflow_name"] == "wf_sqlite"
            assert item["steps"][0]["status"] == "done"
            del store2
            gc.collect()

    @pytest.mark.asyncio
    async def test_overwrite(self) -> None:
        import gc
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = SqliteSagaStore(db)
            await store.put("s", "wf", [{"name": "a", "status": "pending"}])
            await store.put("s", "wf", [{"name": "a", "status": "done"}])
            item = await store.get("s")
            assert item["steps"][0]["status"] == "done"
            del store
            gc.collect()

    @pytest.mark.asyncio
    async def test_list_by_status(self) -> None:
        import gc
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = SqliteSagaStore(db)
            await store.put("s1", "wf", [{"name": "a", "status": "done"}])
            await store.put("s2", "wf", [{"name": "a", "status": "failed"}])
            done = await store.list_by_status("done")
            assert done == ["s1"]
            del store
            gc.collect()