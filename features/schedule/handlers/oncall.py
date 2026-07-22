# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""/值班 - 今日值班."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.intent import Intent, send_text
from features.shared import RegexRule, Target, handler

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.sender import Sender
    from features.schedule.usecase import ScheduleUseCase


@handler(
    name="oncall_today",
    rules=[RegexRule(r"^/值班\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=40,
)
async def oncall_today(
    env: Envelope,  # ruff:ignore[unused-function-argument]
    send: Sender,  # ruff:ignore[unused-function-argument]
    *,
    schedule_usecase: ScheduleUseCase,
) -> list[Intent]:
    """获取今日值班信息.

    Args:
        env: Envelope (未使用).
        send: Sender (未使用).
        schedule_usecase: 排班用例.

    Returns:
        list[Intent]: 今日值班信息.
    """
    text = await schedule_usecase.today_oncall()
    return [send_text(text)]


__all__ = ["oncall_today"]
