# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaStore 持久化测试."""

from __future__ import annotations

import gc
import tempfile
from pathlib import Path

import pytest

from adapters.workflows import DuckDbSagaStore, MemorySagaStore, SagaStore
from tests.unit.adapters.asserts import expect_equal, expect_is_none, expect_true


class _TestStoreProtocolConformance:
    """SagaStore Protocol 一致性测试."""

    @staticmethod
    def test_memory_implements_protocol() -> None:
        """验证 MemorySagaStore 实现 SagaStore."""
        expect_true(
            isinstance(MemorySagaStore(), SagaStore), "isinstance(MemorySagaStore(), SagaStore)"
        )

    @staticmethod
    def test_duckdb_implements_protocol() -> None:
        """验证 DuckDbSagaStore 实现 SagaStore."""
        with tempfile.TemporaryDirectory() as tmp:
            store = DuckDbSagaStore(Path(tmp) / "s.db")
            expect_true(isinstance(store, SagaStore), "isinstance(store, SagaStore)")
            store.close()


class _TestMemorySagaStore:
    """MemorySagaStore 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_put_and_get_roundtrip() -> None:
        """验证 put/get 往返.

        Raises:
            AssertionError: 验证失败.
        """
        store = MemorySagaStore()
        await store.put("s1", "wf_x", [{"name": "a", "status": "done", "error": None}])
        item = await store.get("s1")
        if item is None:
            msg = "item should not be None"
            raise AssertionError(msg)
        expect_equal(item["workflow_name"], "wf_x", 'item["workflow_name"] == "wf_x"')
        expect_equal(item["steps"][0]["name"], "a", 'item["steps"][0]["name"] == "a"')

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_by_status() -> None:
        """验证按状态列表."""
        store = MemorySagaStore()
        await store.put("s1", "wf", [{"name": "a", "status": "done"}])
        await store.put("s2", "wf", [{"name": "a", "status": "failed"}])
        done = await store.list_by_status("done")
        expect_equal(done, ["s1"], 'done == ["s1"]')

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_missing_returns_none() -> None:
        """验证获取不存在的返回 None."""
        store = MemorySagaStore()
        expect_is_none(await store.get("nope"), 'await store.get("nope") is None')


class _TestDuckDbSagaStore:
    """DuckDbSagaStore 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_roundtrip_persist_and_recover() -> None:
        """验证持久化和恢复往返.

        Raises:
            AssertionError: 验证失败.
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "saga.db"
            store = DuckDbSagaStore(db)
            await store.put(
                "s1",
                "wf_duckdb",
                [{"name": "a", "status": "done", "error": None}],
            )
            del store
            gc.collect()
            store2 = DuckDbSagaStore(db)
            item = await store2.get("s1")
            if item is None:
                msg = "item should not be None"
                raise AssertionError(msg)
            expect_equal(item["workflow_name"], "wf_duckdb", 'item["workflow_name"] == "wf_duckdb"')
            expect_equal(item["steps"][0]["status"], "done", 'item["steps"][0]["status"] == "done"')
            store2.close()
            del store2
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_overwrite() -> None:
        """验证覆盖写入."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            await store.put("s", "wf", [{"name": "a", "status": "pending"}])
            await store.put("s", "wf", [{"name": "a", "status": "done"}])
            item = await store.get("s")
            expect_equal(item["steps"][0]["status"], "done", 'item["steps"][0]["status"] == "done"')
            store.close()
            del store
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_by_status() -> None:
        """验证按状态列表."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            await store.put("s1", "wf", [{"name": "a", "status": "done"}])
            await store.put("s2", "wf", [{"name": "a", "status": "failed"}])
            done = await store.list_by_status("done")
            expect_equal(done, ["s1"], 'done == ["s1"]')
            store.close()
            del store
            gc.collect()


TestMemorySagaStore = _TestMemorySagaStore
TestDuckDbSagaStore = _TestDuckDbSagaStore
TestStoreProtocolConformance = _TestStoreProtocolConformance
