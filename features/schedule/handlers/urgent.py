"""/紧急 <描述> — priority 最高。"""
from __future__ import annotations

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import SendText
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler

from features.schedule.usecase import ScheduleUseCase


@handler(
    name="urgent",
    rules=[RegexRule(r"^/紧急\s+(.+)$")],
    # PR-18:必须显式声明 send_to,否则 matching._stamp 在 target=None 时会
    # 拿不到兜底 target,导致 urgent 消息错发到其他 handler 的 peer。
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=5,
)
async def urgent(env, send, *, schedule_usecase: ScheduleUseCase):
    assert env.match is not None
    desc = env.match.group(1).strip()
    text = await schedule_usecase.urgent_broadcast(desc)
    # target 由装饰器 send_to 提供,SendText 不重复指定
    return [SendText(text)]


__all__ = ["urgent"]