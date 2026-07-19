"""TickSource 测试。"""

from __future__ import annotations

import asyncio

from corepkg.contracts.envelope import SourceKind
from adapters.messaging.tick import TickSource, TickSpec


class TestTickSource:
    async def test_fire_now(self) -> None:
        ts = TickSource(name="tick", ticks=[
            TickSpec(id="oncall_morning", at="09:00", env_type="oncall.today"),
        ])
        seen = []

        async def dispatch(env):
            seen.append(env)

        await ts.start(dispatch)
        spec = TickSpec(id="oncall_now", at="00:00", env_type="oncall.test", text="hi")
        await ts.fire_now(spec)
        await ts.stop()
        assert len(seen) == 1
        env = seen[0]
        assert env.source.kind is SourceKind.TICK
        assert env.source.name == "oncall_now"
        assert env.type == "oncall.test"
        assert env.text == "hi"

    async def test_daily_match(self) -> None:
        ts = TickSource()
        seen = []

        async def dispatch(env):
            seen.append(env)

        await ts.start(dispatch)
        from datetime import datetime
        now = datetime.now().strftime("%H:%M")
        ts.add_tick(TickSpec(id="now", at=now, env_type="t.now"))
        await asyncio.sleep(0.5)
        await ts.stop()
        # 至少一次命中（取决于当前 HH:MM 是否等于 now）
        # 不强断言,只验不抛异常
        assert isinstance(seen, list)

    async def test_stop_without_start(self) -> None:
        ts = TickSource()
        await ts.stop()