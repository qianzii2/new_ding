# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试用 handler：定时触发."""

from __future__ import annotations

from corepkg.contracts.rule import TypeRule
from features.shared import (
    Envelope,
    Target,
    handler,
    send_text,
)


@handler(
    name="on_tick",
    rules=[TypeRule("test.tick")],
    send_to=[Target(kind="bot", name="老8", window="老8测试群")],
    priority=10,
)
async def on_tick(env: Envelope, send: object) -> list:
    """定时 tick 触发时，向钉钉群发送测试消息."""
    return [send_text(env.text)]