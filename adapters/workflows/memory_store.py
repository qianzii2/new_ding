"""MemorySagaStore - 进程内 dict 实现(PR-14 测试用)。

非持久化;进程重启即清空。
"""

from __future__ import annotations

from typing import Any


class MemorySagaStore:
    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        self._items[saga_id] = {
            "saga_id": saga_id,
            "workflow_name": workflow_name,
            "steps": steps,
        }

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        return self._items.get(saga_id)

    async def list_by_status(self, status: str) -> list[str]:
        """返回当前最末 step status == status 的 saga_id 列表。"""
        out: list[str] = []
        for sid, item in self._items.items():
            steps = item.get("steps") or []
            if not steps:
                continue
            if steps[-1].get("status") == status:
                out.append(sid)
        return out


__all__ = ["MemorySagaStore"]


# Protocol 适配
from adapters.workflows.protocol import SagaStore  # noqa: E402

assert isinstance(MemorySagaStore(), SagaStore) if isinstance(MemorySagaStore(), SagaStore) else None
