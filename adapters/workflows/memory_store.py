# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MemorySagaStore - 进程内 dict 实现(PR-14 测试用).

非持久化;进程重启即清空.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from corepkg.orchestration.saga import SagaStatus

if TYPE_CHECKING:
    from adapters.workflows.base import (  # ruff:ignore[unused-import] - runtime protocol check
        SagaStore,
    )

# 状态常量(派生自 :class:`SagaStatus`, 避免与 orchestrator 出现字面量分叉).
_RUNNING_STATUS = SagaStatus.RUNNING.value
_FAILED_STATUSES = frozenset((
    SagaStatus.FAILED.value,
    SagaStatus.COMPENSATED.value,
    SagaStatus.COMPENSATE_FAILED.value,
))


class _MemorySagaStore:
    """基于内存 dict 的 Saga 存储(非持久化)."""

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """保存 Saga 状态.

        Args:
            saga_id: Saga ID.
            workflow_name: 工作流名称.
            steps: Saga 步骤列表.
        """
        self._items[saga_id] = {
            "saga_id": saga_id,
            "workflow_name": workflow_name,
            "steps": steps,
            "updated_at": time.time(),
        }

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """获取 Saga 状态.

        Args:
            saga_id: Saga ID.

        Returns:
            dict[str, Any] | None: Saga 状态字典,不存在返回 None.
        """
        return self._items.get(saga_id)

    async def clear(self) -> None:
        """清除所有 Saga 状态 (测试用)."""
        self._items.clear()

    async def list_by_status(self, status: str) -> list[str]:
        """返回当前最末 step status == status 的 saga_id 列表.

        返回顺序按 updated_at DESC（最新优先）。
        """
        matched: list[tuple[float, str]] = []
        for sid, item in self._items.items():
            steps = item.get("steps") or []
            if not steps:
                continue
            if steps[-1].get("status") == status:
                ts = item.get("updated_at", 0.0)
                matched.append((ts, sid))
        # Sort by updated_at DESC
        matched.sort(key=lambda x: x[0], reverse=True)
        return [sid for _, sid in matched]

    async def list_running(self) -> list[str]:
        """List saga IDs that are currently running."""
        return await self.list_by_status(_RUNNING_STATUS)

    async def list_failed(self) -> list[str]:
        """List saga IDs that have failed (any failure status), sorted by updated_at DESC."""
        matched: list[tuple[float, str]] = []
        for sid, item in self._items.items():
            steps = item.get("steps") or []
            if not steps:
                continue
            if steps[-1].get("status") in _FAILED_STATUSES:
                ts = item.get("updated_at", 0.0)
                matched.append((ts, sid))
        matched.sort(key=lambda x: x[0], reverse=True)
        return [sid for _, sid in matched]

    async def delete(self, saga_id: str) -> bool:
        """Delete saga state.

        Args:
            saga_id: Saga ID.

        Returns:
            bool: True if deleted, False if not found.
        """
        if saga_id in self._items:
            del self._items[saga_id]
            return True
        return False

    async def exists(self, saga_id: str) -> bool:
        """Check if saga exists.

        Args:
            saga_id: Saga ID.

        Returns:
            bool: True if exists, False otherwise.
        """
        return saga_id in self._items

    async def list_by_workflow(self, workflow_name: str) -> list[str]:
        """List saga IDs by workflow name.

        Args:
            workflow_name: 工作流名称.

        Returns:
            list[str]: 该工作流的 saga_id 列表 (按 updated_at DESC).
        """
        items = [
            (sid, item.get("updated_at", 0))
            for sid, item in self._items.items()
            if item.get("workflow_name") == workflow_name
        ]
        items.sort(key=lambda x: x[1], reverse=True)
        return [sid for sid, _ in items]

    async def list_by_workflow_and_status(
        self,
        workflow_name: str,
        status: str,
    ) -> list[str]:
        """List saga IDs by workflow name AND last step status.

        Single-pass equivalent of list_by_workflow + status_filter.

        Args:
            workflow_name: 工作流名称.
            status: 要匹配的最后 step 状态.

        Returns:
            list[str]: 匹配的 saga_id 列表 (按 updated_at DESC).
        """
        items = [
            (sid, item.get("updated_at", 0))
            for sid, item in self._items.items()
            if item.get("workflow_name") == workflow_name
            and (item.get("steps") or [{}])[-1].get("status") == status
        ]
        items.sort(key=lambda x: x[1], reverse=True)
        return [sid for sid, _ in items]

    async def list_by_time_range(
        self,
        start: float,
        end: float,
        *,
        workflow_name: str | None = None,
        status: str | None = None,
    ) -> list[str]:
        """List saga IDs within a time range (by updated_at BETWEEN start AND end).

        Args:
            start: 起始 UNIX 时间戳 (包含).
            end: 结束 UNIX 时间戳 (包含).
            workflow_name: 可选，限定工作流名称.
            status: 可选，限定最后 step 状态.

        Returns:
            list[str]: 匹配的 saga_id 列表 (按 updated_at ASC).
        """
        items = [
            (sid, item.get("updated_at", 0))
            for sid, item in self._items.items()
            if start <= item.get("updated_at", 0) <= end
            and (workflow_name is None or item.get("workflow_name") == workflow_name)
            and (status is None or (item.get("steps") or [{}])[-1].get("status") == status)
        ]
        items.sort(key=lambda x: x[1])
        return [sid for sid, _ in items]

    async def list_recent(self, limit: int = 100) -> list[str]:
        """List recent saga IDs (by updated_at DESC).

        Args:
            limit: 返回数量上限.

        Returns:
            list[str]: 最近的 saga_id 列表.
        """
        items = [(sid, item.get("updated_at", 0)) for sid, item in self._items.items()]
        items.sort(key=lambda x: x[1], reverse=True)
        return [sid for sid, _ in items[:limit]]

    async def cleanup(self, max_age_seconds: int) -> int:
        """Remove sagas older than max_age_seconds.

        Args:
            max_age_seconds: 最大保留时间(秒).

        Returns:
            int: 删除的 saga 数量.
        """
        cutoff = time.time() - max_age_seconds
        to_delete = [sid for sid, item in self._items.items() if item.get("updated_at", 0) < cutoff]
        for sid in to_delete:
            del self._items[sid]
        return len(to_delete)


MemorySagaStore = _MemorySagaStore


__all__ = ["MemorySagaStore"]
