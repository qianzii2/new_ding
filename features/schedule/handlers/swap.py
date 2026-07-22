# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""/换班 <老> <新> - 调班."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.intent import Intent, send_text
from features.shared import RegexRule, Target, handler, sender

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.sender import Sender
    from features.schedule.usecase import ScheduleUseCase


@handler(
    name="swap",
    rules=[RegexRule(r"^/换班\s+(\S+)\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=50,
)
async def swap(
    env: Envelope,
    send: Sender,  # ruff:ignore[unused-function-argument]
    *,
    schedule_usecase: ScheduleUseCase,
) -> list[Intent]:
    """处理换班请求.

    Args:
        env: Envelope.
        send: Sender (未使用).
        schedule_usecase: 排班用例.

    Returns:
        list[Intent]: 换班结果消息.
    """
    if env.match is None:
        return [send_text("换班失败, 请稍后重试")]
    old, new = env.match.group(1), env.match.group(2)
    _, msg = await schedule_usecase.swap(old, new, sender(env))
    return [send_text(msg)]


__all__ = ["swap"]
