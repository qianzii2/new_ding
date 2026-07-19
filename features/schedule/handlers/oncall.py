"""/值班 — 今日值班。"""
from __future__ import annotations

from features.schedule.usecase import ScheduleUseCase
from features.shared import SendText, handler, RegexRule, Target


@handler(
    name="oncall_today",
    rules=[RegexRule(r"^/值班\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=40,
)
async def oncall_today(env, send, *, schedule_usecase: ScheduleUseCase):
    text = await schedule_usecase.today_oncall()
    # send_to 已在装饰器声明,SendText 不传 target 使用默认值
    return [SendText(text)]


__all__ = ["oncall_today"]