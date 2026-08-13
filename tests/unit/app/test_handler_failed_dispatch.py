# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""回归测试:HandlerFailed 事件类型必须匹配.

HandlerFailed / IntentRaised / MessageDelivered 事件类现已移至 corepkg.runtime.events,
matching.py 不再从 app 导入,彻底避免循环依赖。
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any, Never

import pytest

import app as app_module
import corepkg.runtime.sender as sender_module
from app import App
from corepkg.contracts.commands import CancelOrder
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, audit_log, raise_command
from corepkg.contracts.rule import RegexRule
from corepkg.runtime import matching
from corepkg.runtime.events import HandlerFailed
from corepkg.runtime.handler import handler
from corepkg.runtime.sender import SendResult
from tests.unit.app.asserts import expect_equal, expect_in, expect_not_in, expect_true

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")


class _TestHandlerFailedDispatch:
    """HandlerFailed 事件分发回归测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_app_subscribes_to_handler_failed() -> None:
        """验证 EventBus 发布的 HandlerFailed 能被同类型订阅者接收."""
        seen: list[HandlerFailed] = []

        app = App()
        app.bus.subscribe(HandlerFailed, seen.append)
        await app.bus.publish(HandlerFailed(handler_name="x", error="x"))
        expect_equal(len(seen), 1, "len(seen) == 1")
        expect_true(isinstance(seen[0], HandlerFailed), "isinstance(seen[0], HandlerFailed)")

    @staticmethod
    @pytest.mark.asyncio
    async def test_matching_dispatches_handler_failed() -> None:
        """验证 handler 异常会通过事件总线派发 HandlerFailed."""
        seen: list[HandlerFailed] = []

        @handler(rules=[RegexRule("boom")], block=True)
        async def failing_handler(env: Envelope, send: Any) -> Never:
            await asyncio.sleep(0)
            del env, send
            msg = "boom"
            raise RuntimeError(msg)

        app = App()
        await app.bus.start()
        app.bus.subscribe(HandlerFailed, seen.append)
        app.register_handler(failing_handler)
        env = Envelope(text="boom", source=SourceRef(kind=SourceKind.DINGTALK, name="x"))
        await app.handlers.collect_intents(
            env,
            peers=app.peers,
            deps=app.deps,
        )
        # dispatch 是 fire-and-forget,给 event loop tick 让其跑完
        await asyncio.sleep(0.05)
        await app.bus.stop()
        # 守护核心 invariant:HandlerFailed 必须送达订阅者
        expect_equal(len(seen), 1, f"HandlerFailed 未送达订阅者,seen={seen}")
        expect_equal(
            seen[0].handler_name,
            failing_handler.__name__,
            "seen[0].handler_name == failing_handler.__name__",
        )
        expect_in("RuntimeError", seen[0].error, '"RuntimeError" in seen[0].error')

    @staticmethod
    @pytest.mark.asyncio
    async def test_command_handler_intents_merged_into_apply() -> None:
        """验证 CommandBus 返回的 Intent 汇入 App.dispatch 派发阶段."""
        app = App()
        # handler 返回 AuditLog Intent(被 apply_intents 走的审计通道)

        async def cancel_handler(cmd: CancelOrder) -> list[Intent]:
            await asyncio.sleep(0)
            return [audit_log("order_cancelled", order_id=cmd.order_id)]

        app.install_command(CancelOrder, cancel_handler)

        @handler(rules=[RegexRule(r".*")], block=True)
        async def h(env: Envelope, send: Any) -> list[Intent]:
            await asyncio.sleep(0)
            del env, send
            return [raise_command(CancelOrder(order_id="O1"))]

        app.register_handler(h)
        env = Envelope(text="hi", source=SourceRef(kind=SourceKind.DINGTALK, name="bot"))
        # mock apply_intents 直接捕获列表,跳过真实副作用。
        captured: dict[str, Any] = {}

        async def fake_apply(intents: list[Intent], **kw: Any) -> SendResult:
            await asyncio.sleep(0)
            del kw
            captured["intents"] = list(intents)
            return SendResult(succeeded=len(intents), failed=0, errors={})

        await app.start()
        # 替换运行时模块中的 apply_intents
        original_apply = sender_module.apply_intents
        sender_module.apply_intents = fake_apply
        # app 模块中也有引用,同步替换

        original_app_apply = getattr(app_module, "apply_intents", None)
        app_module.apply_intents = fake_apply
        try:
            await app.dispatch(env)
        finally:
            sender_module.apply_intents = original_apply
            if original_app_apply is not None:
                app_module.apply_intents = original_app_apply
            elif hasattr(app_module, "apply_intents"):
                del app_module.apply_intents
        await app.stop()

        kinds = [i.kind for i in captured.get("intents", [])]
        expect_in("audit_log", kinds, f"audit_log 未汇入 apply_intents,kinds={kinds}")
        expect_not_in("raise_command", kinds, f"raise_command 应在展开后被消费,kinds={kinds}")

    @staticmethod
    def test_matching_does_not_import_handler_failed_from_app() -> None:
        """验证 matching.py 不从 app 导入 HandlerFailed."""
        src = inspect.getsource(matching)
        expect_not_in("from app import", src, "matching.py 不应从 app 导入任何符号")
        expect_not_in("import app", src, "matching.py 不应导入 app 模块")


TestHandlerFailedDispatch = _TestHandlerFailedDispatch
