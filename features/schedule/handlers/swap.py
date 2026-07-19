"""/换班 <老> <新> — 调班。"""
from __future__ import annotations

from features.schedule.usecase import ScheduleUseCase
from features.shared import sender, SendText, handler, RegexRule, Target


@handler(
    name="swap",
    rules=[RegexRule(r"^/换班\s+(\S+)\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=50,
)
async def swap(env, send, *, schedule_usecase: ScheduleUseCase):
    assert env.match is not None
    old, new = env.match.group(1), env.match.group(2)
    _, msg = await schedule_usecase.swap(old, new, sender(env))
    return [SendText(msg)]


__all__ = ["swap"]