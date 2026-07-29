# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapter Protocol 集成测试.

覆盖: SagaStore / Storage / Cache / MessageChannel 与真实实现的协议一致性。
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


class TestSagaStoreProtocol:
    """SagaStore Protocol 集成契约."""

    @staticmethod
    async def test_memory_saga_store_implements_protocol() -> None:
        """MemorySagaStore 应实现 SagaStore Protocol."""
        pytest.importorskip("adapters.workflows.memory_store", reason="memory_store 未安装")
        from adapters.workflows.memory_store import MemorySagaStore

        store = MemorySagaStore()
        # Protocol 行为: put / get / list_by_status
        assert hasattr(store, "put"), "应实现 put"
        assert hasattr(store, "get"), "应实现 get"
        assert hasattr(store, "list_by_status"), "应实现 list_by_status"

    @staticmethod
    async def test_duckdb_saga_store_if_available() -> None:
        """DuckDbSagaStore (如已安装) 应同样实现协议."""
        try:
            from adapters.workflows.duckdb_store import DuckDbSagaStore
        except ImportError:
            pytest.skip("duckdb_store 未安装")
        store = DuckDbSagaStore(":memory:")
        assert hasattr(store, "put"), "应实现 put"
        assert hasattr(store, "get"), "应实现 get"


class TestStorageProtocol:
    """Storage Adapter 集成契约."""

    @staticmethod
    def test_storage_module_importable() -> None:
        """Storage module 应可导入."""
        try:
            from adapters.storage import Storage

            assert Storage is not None, "Storage 不应为 None"
        except ImportError:
            pytest.skip("storage adapter 未安装")


class TestCacheProtocol:
    """Cache Adapter 集成契约."""

    @staticmethod
    def test_cache_module_importable() -> None:
        """Cache module 应可导入."""
        try:
            from adapters.cache import Cache

            assert Cache is not None, "Cache 不应为 None"
        except ImportError:
            pytest.skip("cache adapter 未安装")


class TestMessageChannelProtocol:
    """MessageChannel Adapter 集成契约."""

    @staticmethod
    def test_message_channel_module_importable() -> None:
        """MessageChannel module 应可导入."""
        try:
            from adapters.messaging import MessageChannel

            assert MessageChannel is not None, "MessageChannel 不应为 None"
        except ImportError:
            pytest.skip("messaging adapter 未安装")


__all__ = [
    "TestCacheProtocol",
    "TestMessageChannelProtocol",
    "TestSagaStoreProtocol",
    "TestStorageProtocol",
]
