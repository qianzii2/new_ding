# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""/紧急 <描述> - priority 最高."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler

if TYPE_CHECKING:
    from corepkg.runtime.sender import Sender
    from features.schedule.usecase import ScheduleUseCase


@handler(
    name="urgent",
    rules=[RegexRule(r"^/紧急\s+(.+)$")],
    # PR-18:必须显式声明 send_to,否则 matching._stamp 在 target=None 时会
    # 拿不到兜底 target,导致 urgent 消息错发到其他 handler 的 peer。
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=5,
)
async def urgent(
    env: Envelope,
    send: Sender,  # ruff:ignore[unused-function-argument]
    *,
    schedule_usecase: ScheduleUseCase,
) -> list[Intent]:
    """处理紧急广播.

    Args:
        env: Envelope.
        send: Sender (未使用).
        schedule_usecase: 排班用例.

    Returns:
        list[Intent]: 紧急广播消息.
    """
    if env.match is None:
        return [send_text("紧急广播失败, 请稍后重试")]
    desc = env.match.group(1).strip()
    text = await schedule_usecase.urgent_broadcast(desc)
    return [send_text(text)]


__all__ = ["urgent"]
