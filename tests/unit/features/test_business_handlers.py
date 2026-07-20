# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""handler 集成测试 - 用 StubSource 收 Envelope,通过 Sender 发回 StubSink。."""

from __future__ import annotations

import asyncio

import pytest

from tests.unit.features.ft_asserts import expect_equal, expect_in, expect_len_at_least, expect_true

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from app import App, StubSource
from corepkg.contracts.envelope import (
    Envelope,
    MsgKind,
    SourceKind,
    SourceRef,
    Target,
)
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler
from corepkg.runtime.peer import BotInstance
from features.order.handlers import help as order_help_mod
from features.order.handlers import issue as issue_mod
from features.order.handlers import query as query_mod
from features.order.handlers import submit as submit_mod
from features.order.repository import InMemoryOrderRepository
from features.order.usecase import OrderUseCase
from features.schedule.handlers import oncall as oncall_mod
from features.schedule.handlers import swap as swap_mod
from features.schedule.handlers import urgent as urgent_mod
from features.schedule.repository import InMemoryScheduleRepository
from features.schedule.usecase import ScheduleUseCase


def _bot(name: str = "default") -> BotInstance:
    """构造测试用 BotInstance.

    Args:
        name: peer name.

    Returns:
        BotInstance 配置好的测试实例.
    """
    test_app_key = "test-app-key-" + name
    test_app_secret = "test-app-secret-" + name  # pragma: allowlist secret
    test_robot_code = "test-robot-code-" + name
    return BotInstance(
        name=name,
        app_key=test_app_key,
        app_secret=test_app_secret,
        robot_code=test_robot_code,
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


def _build_app() -> tuple[App, StubSource, list[Envelope]]:
    """构造用于测试的 App + StubSource + 已收 envelope 列表.

    Returns:
        三元组: (App 实例, StubSource, 收集到的出站 Envelope 列表).
    """
    bot = _bot()

    sent: list[str] = []

    @handler(
        rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
        send_to=[Target(kind="bot", name="default")],
        name="order_q",
        deps=["order_usecase"],
    )
    async def order_q(env: Envelope, send: object, *, order_usecase: OrderUseCase) -> None:
        """测试用的 order_query handler.

        Args:
            env: 入站 envelope.
            send: sender 接口.
            order_usecase: 注入的 OrderUseCase.

        Raises:
            AssertionError: 当正则无匹配时.
        """
        if env.match is None:
            msg = "expected match"
            raise AssertionError(msg)
        r = await order_usecase.query(env.match.group(1), env.sender_name or "同学")
        sent.append(r.content)
        await send.text(r.content)

    app = App()
    app.register_handler(order_q)
    app.register_peer(bot)
    app.register_dep(
        order_usecase=OrderUseCase(InMemoryOrderRepository()),
        schedule_usecase=ScheduleUseCase(InMemoryScheduleRepository()),
    )
    src = StubSource("ws_erp")
    sink = src.attach_sink(Target(kind="bot", name="default"))
    app.register_source(src)

    # patch bot.send_text 把外发 envelope 投到 sink
    def fake_send_text(content: str, **_kwargs: object) -> bool:
        """替代 bot.send_text,记录出站 envelope.

        Args:
            content: 文本内容.
            **_kwargs: 兼容接口签名,未使用.

        Returns:
            始终 True.
        """
        outbound = Envelope(
            type="bot.send",
            text=content,
            source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
            reply_to=Target(kind="bot", name="default"),
        )
        sink.push(outbound)
        return True

    bot.send_text = fake_send_text  # type: ignore[assignment]

    return app, src, sink.received  # type: ignore[arg-type]


class TestOrderQueryHandler:
    """OrderQueryHandler 集成测试."""

    @staticmethod
    async def test_found() -> None:
        """订单存在时返回内容."""
        app, src, sink_received = _build_app()
        await app.start()
        try:
            src.enqueue(
                Envelope(
                    type="erp.order_status",
                    text="/订单 12345",
                    source=SourceRef(kind=SourceKind.ERP, name="ws_erp"),
                    msg_kind=MsgKind.TEXT,
                )
            )
            for _ in range(100):
                if sink_received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()
        expect_equal(len(sink_received), 1, "len(sink_received) == 1")
        expect_in("顺丰", sink_received[0].text, '"顺丰" in sink_received[0].text')

    @staticmethod
    async def test_not_found() -> None:
        """订单不存在时返回提示."""
        app, src, sink_received = _build_app()
        await app.start()
        try:
            src.enqueue(
                Envelope(
                    type="erp.order_status",
                    text="/订单 no_order",
                    source=SourceRef(kind=SourceKind.ERP, name="ws_erp"),
                    msg_kind=MsgKind.TEXT,
                )
            )
            for _ in range(100):
                if sink_received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()
        expect_equal(len(sink_received), 1, "len(sink_received) == 1")
        expect_in("没找到", sink_received[0].text, '"没找到" in sink_received[0].text')


class TestBusinessHandlersRegistration:
    """features.*.handlers 模块 import 副作用应注册所有业务 handler."""

    @staticmethod
    def test_all_registered_after_import() -> None:
        """导入各 feature 的 handler 模块,验证 @handler 装饰器注册."""
        app = App()
        for h in (
            query_mod.order_query,
            order_help_mod.order_help,
            issue_mod.order_issue,
            submit_mod.order_submit_handler,
            urgent_mod.urgent,
            oncall_mod.oncall_today,
            swap_mod.swap,
        ):
            app.register_handler(h)
        expect_len_at_least(app.handlers, 6)

    @staticmethod
    def test_real_handlers_imported() -> None:
        """各 handler 模块可正常导入,导出的函数名正确."""
        expect_true(hasattr(query_mod, "order_query"), 'hasattr(query_mod, "order_query")')
        expect_true(hasattr(order_help_mod, "order_help"), 'hasattr(order_help_mod, "order_help")')
        expect_true(hasattr(issue_mod, "order_issue"), 'hasattr(issue_mod, "order_issue")')
        expect_true(
            hasattr(submit_mod, "order_submit_handler"),
            'hasattr(submit_mod, "order_submit_handler")',
        )
        expect_true(hasattr(urgent_mod, "urgent"), 'hasattr(urgent_mod, "urgent")')
        expect_true(hasattr(oncall_mod, "oncall_today"), 'hasattr(oncall_mod, "oncall_today")')
        expect_true(hasattr(swap_mod, "swap"), 'hasattr(swap_mod, "swap")')


class TestHandlersPriority:
    """Handler 优先级测试."""

    @staticmethod
    async def test_priority_urgent_first() -> None:
        """Priority=5 的 urgent 优先于 priority=10 的 order_query.

        同一段文本 '/紧急 /订单 1' 既能匹配 urgent 又能匹配 order_query,
        但 urgent 赢了。
        """
        app = App()
        app.register_handler(urgent_mod.urgent)
        app.register_handler(query_mod.order_query)
        app.register_peer(_bot())
        app.register_dep(
            order_usecase=OrderUseCase(InMemoryOrderRepository()),
            schedule_usecase=ScheduleUseCase(InMemoryScheduleRepository()),
        )

        captured: list[Envelope] = []

        def fake_send_text(content: str, **_kwargs: object) -> bool:
            """替代 bot.send_text,捕获发送的 envelope.

            Args:
                content: 文本内容.
                **_kwargs: 兼容接口签名,未使用.

            Returns:
                始终 True.
            """
            captured.append(Envelope(text=content))
            return True

        app.peers.get("default").send_text = fake_send_text  # type: ignore[assignment]

        env = Envelope(
            type="t",
            text="/紧急 /订单 1",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
        )
        # urgent priority=5,order_query 不会命中同段(因 urgent regex 命中)
        # 但因为 m.match.group(1) 取的是 urgent 的捕获 (/订单 1),
        # order_query 的 regex 不会匹配,所以 urgent 会先命中并 block=True
        # 期待只 call urgent
        outcomes = await app.handlers.dispatch(env, peers=app.peers, deps=app.deps)
        expect_equal(len(outcomes), 1, "len(outcomes) == 1")
        expect_equal(outcomes[0].handler_name, "urgent", 'outcomes[0].handler_name == "urgent"')
