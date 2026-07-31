# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MemorySagaStore - 进程内 dict 实现(PR-14 测试用)..

非持久化;进程重启即清空.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from adapters.workflows.protocol import (  # ruff:ignore[unused-import] - runtime protocol check
        SagaStore,
    )


class _MemorySagaStore:
    """基于内存 dict 的 Saga 存储(非持久化).."""

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """保存 Saga 状态..

        Args:
            saga_id: Saga ID.
            workflow_name: 工作流名称.
            steps: Saga 步骤列表.
        """
        self._items[saga_id] = {
            "saga_id": saga_id,
            "workflow_name": workflow_name,
            "steps": steps,
        }

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """获取 Saga 状态..

        Args:
            saga_id: Saga ID.

        Returns:
            dict[str, Any] | None: Saga 状态字典,不存在返回 None.
        """
        return self._items.get(saga_id)

    async def list_by_status(self, status: str) -> list[str]:
        """返回当前最末 step status == status 的 saga_id 列表..

        Args:
            status: 要匹配的状态.

        Returns:
            list[str]: 匹配的 saga_id 列表.
        """
        out: list[str] = []
        for sid, item in self._items.items():
            steps = item.get("steps") or []
            if not steps:
                continue
            if steps[-1].get("status") == status:
                out.append(sid)
        return out


MemorySagaStore = _MemorySagaStore


__all__ = ["MemorySagaStore"]
