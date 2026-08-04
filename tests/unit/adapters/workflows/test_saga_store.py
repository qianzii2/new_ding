# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaStore 持久化测试."""

from __future__ import annotations

import gc
import tempfile
import time
from pathlib import Path

import pytest

from adapters.workflows import DuckDbSagaStore, MemorySagaStore, SagaStore
from adapters.workflows.history import SagaHistory
from adapters.workflows.notifier import SagaAlertPolicy
from corepkg.orchestration.saga import SagaCompleted, SagaStatus
from tests.unit.adapters.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_is_none,
    expect_true,
)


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

    @staticmethod
    @pytest.mark.asyncio
    async def test_delete_returns_true() -> None:
        """验证 delete() 删除存在记录返回 True.

        修复记录: PR-14 之前 delete() 因双重 fetchone() 永远返回 False。
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            await store.put("s1", "wf", [{"name": "a", "status": "done"}])
            result = await store.delete("s1")
            expect_true(result, "delete existing saga should return True")
            item = await store.get("s1")
            expect_is_none(item, "saga should be gone after delete")
            store.close()
            del store
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_delete_returns_false_when_missing() -> None:
        """验证 delete() 删除不存在记录返回 False."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            result = await store.delete("nope")
            expect_false(result, "delete missing saga should return False")
            store.close()
            del store
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_cleanup_returns_correct_count() -> None:
        """验证 cleanup() 返回正确的删除数量.

        修复记录: PR-14 之前 cleanup() 因双重 fetchone() 永远返回 0。
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            await store.put("s1", "wf", [{"name": "a", "status": "done"}])
            await store.put("s2", "wf", [{"name": "b", "status": "done"}])
            deleted = await store.cleanup(max_age_seconds=0)
            expect_equal(deleted, 2, "cleanup with max_age=0 should delete all sagas")
            remaining = await store.list_recent(limit=100)
            expect_equal(remaining, [], "no sagas should remain")
            store.close()
            del store
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_failed() -> None:
        """验证 list_failed() 返回失败状态的 saga.

        修复记录: PR-14 之前需全表扫描+反序列化;现在用 last_status 索引查询。
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            store = DuckDbSagaStore(db)
            await store.put("s1", "wf", [{"name": "a", "status": "done"}])
            await store.put("s2", "wf", [{"name": "b", "status": "failed"}])
            await store.put("s3", "wf", [{"name": "c", "status": "compensated"}])
            await store.put("s4", "wf", [{"name": "d", "status": "running"}])
            failed = await store.list_failed()
            expect_in("s2", failed, "s2 is failed")
            expect_in("s3", failed, "s3 is compensated")
            expect_false("s1" in failed, "s1 (done) should not be in failed list")
            expect_false("s4" in failed, "s4 (running) should not be in failed list")
            store.close()
            del store
            gc.collect()

    @staticmethod
    @pytest.mark.asyncio
    async def test_async_context_manager() -> None:
        """验证 DuckDbSagaStore 支持异步上下文管理器.

        修复记录: PR-14 新增 __aenter__/__aexit__。
        """
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "s.db"
            async with DuckDbSagaStore(db) as store:
                await store.put("s1", "wf", [{"name": "a", "status": "done"}])
                item = await store.get("s1")
                expect_true(item is not None, "saga should be stored inside context")
            # 上下文退出后连接应已关闭(不再手动 close)


TestMemorySagaStore = _TestMemorySagaStore
TestDuckDbSagaStore = _TestDuckDbSagaStore
TestStoreProtocolConformance = _TestStoreProtocolConformance


# -----------------------------------------------------------------------------
# SagaHistory 测试
# -----------------------------------------------------------------------------


class _TestSagaHistory:
    """SagaHistory 查询测试."""

    _store: MemorySagaStore | None = None

    @staticmethod
    @pytest.fixture(autouse=True)
    async def _fresh_store():
        """每个测试前清空 MemorySagaStore."""
        # 清空全局 MemorySagaStore 状态
        if _TestSagaHistory._store is None:
            _TestSagaHistory._store = MemorySagaStore()
        await _TestSagaHistory._store.clear()

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_by_workflow_returns_newest_first() -> None:
        """验证 list_by_workflow 按最新优先返回.

        修复记录: PR-14 之前 saga_ids[-limit:] 取了最旧, 再 reversed() 变成正序(最旧→最新)。
        修复后 [:limit] 取最新, 直接返回最新优先(文档承诺的 updated_at DESC 语义)。

        注意: MemorySagaStore 依赖 time.time() 排序,需确保时间戳有差异。
        """
        store = _TestSagaHistory._store
        history = SagaHistory(store)

        # 每个 put 之间 sleep,确保 updated_at 有时间差
        await store.put("saga-1", "wf", [{"name": "a", "status": "done"}])
        time.sleep(0.01)
        await store.put("saga-2", "wf", [{"name": "b", "status": "done"}])
        time.sleep(0.01)
        await store.put("saga-3", "wf", [{"name": "c", "status": "done"}])

        records = await history.list_by_workflow("wf", limit=2)
        expect_equal(len(records), 2, "should return 2 records")
        # DESC: 最新(saga-3) 在前, 次新(saga-2) 在后
        expect_equal(records[0].saga_id, "saga-3", "first should be newest (saga-3)")
        expect_equal(records[1].saga_id, "saga-2", "second should be second-newest (saga-2)")

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_by_workflow_with_status_filter() -> None:
        """验证带状态过滤的查询."""
        store = _TestSagaHistory._store
        history = SagaHistory(store)

        await store.put("s1", "wf", [{"name": "a", "status": "done"}])
        await store.put("s2", "wf", [{"name": "b", "status": "failed"}])
        await store.put("s3", "wf", [{"name": "c", "status": "done"}])

        done = await history.list_by_workflow("wf", status_filter="done")
        expect_equal(len(done), 2, "should have 2 done sagas")
        for r in done:
            expect_equal(r.status, "done", f"{r.saga_id} status should be done")


# -----------------------------------------------------------------------------
# SagaAlertPolicy 测试
# -----------------------------------------------------------------------------


class _TestSagaAlertPolicy:
    """SagaAlertPolicy 策略过滤测试."""

    @staticmethod
    def test_failed_only_notify_on_failed() -> None:
        """验证 failed_only 策略对失败状态返回 True."""
        policy = SagaAlertPolicy(failed_only=True)
        event = SagaCompleted(
            saga_id="s1",
            workflow_name="wf",
            status=SagaStatus.FAILED.value,
            trace_id=None,
        )
        expect_true(policy.should_notify(event), "should notify on failed")

    @staticmethod
    def test_failed_only_skip_on_done() -> None:
        """验证 failed_only 策略对成功状态返回 False."""
        policy = SagaAlertPolicy(failed_only=True)
        event = SagaCompleted(
            saga_id="s1",
            workflow_name="wf",
            status=SagaStatus.DONE.value,
            trace_id=None,
        )
        expect_false(policy.should_notify(event), "should skip on done")

    @staticmethod
    def test_long_running_threshold_below() -> None:
        """验证超时阈值: 未超时返回 False."""
        policy = SagaAlertPolicy(long_running_threshold_seconds=300)

        class SlowEvent(SagaCompleted):
            duration_seconds: float = 60.0

        event = SlowEvent(
            saga_id="s1",
            workflow_name="wf",
            status=SagaStatus.DONE.value,
            trace_id=None,
        )
        expect_false(policy.should_notify(event), "should skip when under threshold")

    @staticmethod
    def test_long_running_threshold_above() -> None:
        """验证超时阈值: 超时返回 True."""
        policy = SagaAlertPolicy(long_running_threshold_seconds=300)

        class SlowEvent(SagaCompleted):
            duration_seconds: float = 400.0

        event = SlowEvent(
            saga_id="s1",
            workflow_name="wf",
            status=SagaStatus.DONE.value,
            trace_id=None,
        )
        expect_true(policy.should_notify(event), "should notify when over threshold")

    @staticmethod
    def test_combined_policy_both_fail() -> None:
        """验证 combined 策略: 非失败状态且未超时应返回 False."""
        policy = SagaAlertPolicy(failed_only=True, long_running_threshold_seconds=300)

        class FastEvent(SagaCompleted):
            duration_seconds: float = 60.0

        event = FastEvent(
            saga_id="s1",
            workflow_name="wf",
            status=SagaStatus.DONE.value,
            trace_id=None,
        )
        expect_false(policy.should_notify(event), "should skip when both conditions fail")


TestSagaHistory = _TestSagaHistory
TestSagaAlertPolicy = _TestSagaAlertPolicy
