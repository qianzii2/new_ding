# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ScheduleUseCase - 应用层用例,与原 ``application/__init__.py`` 接口对齐.

签名(必须保持稳定):
    async def today_oncall() -> str
    async def swap(old, new, sender="同学") -> tuple[bool, str]
    async def urgent_broadcast(description: str) -> str
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from features.schedule.services import ScheduleService

if TYPE_CHECKING:
    from features.schedule.model import ScheduleRepository


class _ScheduleUseCase:
    """排班用例."""

    def __init__(self, repository: ScheduleRepository) -> None:
        self._repo = repository
        self._service = ScheduleService()

    async def today_oncall(self) -> str:
        """获取今日值班信息.

        Returns:
            str: 今日值班信息.
        """
        schedule = await self._repo.get_today()
        return self._service.format_oncall(schedule)

    async def swap(self, old: str, new: str, sender: str = "同学") -> tuple[bool, str]:
        """换班.

        Args:
            old: 原值班人.
            new: 新值班人.
            sender: 发送者.

        Returns:
            tuple[bool, str]: (是否成功, 消息).
        """
        valid, msg = self._service.validate_swap(old, new)
        if not valid:
            return False, f"@{sender} {msg}"

        success = await self._repo.swap(old_staff=old, new_staff=new)
        if success:
            return True, f"@{sender} 已将 {old} 调班为 {new}"
        return False, f"@{sender} 没在值班表里找到 {old}"

    async def urgent_broadcast(self, description: str) -> str:
        """紧急广播.

        Args:
            description: 紧急描述.

        Returns:
            str: 广播消息.
        """
        schedule = await self._repo.get_today()
        staff = "、".join(schedule.oncall_staff)
        return f"【紧急】{description}\n值班: {staff}"


ScheduleUseCase = _ScheduleUseCase


__all__ = ["ScheduleUseCase"]
