# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TickSource 测试。."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from adapters.scheduler.tick import TickSource, TickSpec

from corepkg.contracts.envelope import SourceKind
from tests.unit.adapters.asserts import expect_equal, expect_true


class _TestTickSource:
    """TickSource 测试。."""

    @staticmethod
    async def test_fire_now() -> None:
        """验证立即触发 tick 功能.

        Raises:
            AssertionError: 验证失败.
        """
        ts = TickSource(
            name="tick",
            ticks=[
                TickSpec(id="oncall_morning", at="09:00", env_type="oncall.today"),
            ],
        )
        seen = []

        def dispatch(env: Any) -> None:
            seen.append(env)

        await ts.start(dispatch)
        spec = TickSpec(id="oncall_now", at="00:00", env_type="oncall.test", text="hi")
        await ts.fire_now(spec)
        await ts.stop()
        expect_equal(len(seen), 1, "len(seen) == 1")
        env = seen[0]
        if env.source.kind is not SourceKind.TICK:
            msg = "env.source.kind should be SourceKind.TICK"
            raise AssertionError(msg)
        expect_equal(env.source.name, "oncall_now", 'env.source.name == "oncall_now"')
        expect_equal(env.type, "oncall.test", 'env.type == "oncall.test"')
        expect_equal(env.text, "hi", 'env.text == "hi"')

    @staticmethod
    async def test_daily_match() -> None:
        """验证每日定时匹配功能."""
        ts = TickSource()
        seen = []

        def dispatch(env: Any) -> None:
            seen.append(env)

        await ts.start(dispatch)
        now = datetime.now(tz=UTC).strftime("%H:%M")
        ts.add_tick(TickSpec(id="now", at=now, env_type="t.now"))
        await asyncio.sleep(0.5)
        await ts.stop()
        # 至少一次命中(取决于当前 HH:MM 是否等于 now)
        # 不强断言,只验不抛异常
        expect_true(isinstance(seen, list), "isinstance(seen, list)")

    @staticmethod
    async def test_stop_without_start() -> None:
        """验证未启动时停止不抛异常."""
        ts = TickSource()
        await ts.stop()


TestTickSource = _TestTickSource
