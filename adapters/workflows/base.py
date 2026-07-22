# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaStore Protocol (PR-14).

Saga 运行期持久化每一步状态(供恢复 / 审计)。
接口足够简单,后端可以换 SQLite / Redis / PG。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class SagaStore(Protocol):
    """Saga step 状态存储."""

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """Store saga state."""
        ...

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """Retrieve saga state."""
        ...

    async def list_by_status(self, status: str) -> list[str]:
        """List saga IDs by status."""
        ...


__all__ = ["SagaStore"]


# 避免引入在未使用路径时不影响 import 速度;显式标记供 mypy 看
_ = Any
_ = Protocol
