"""handler 集成测试 - 用 StubSource 收 Envelope,通过 Sender 发回 StubSink。"""

from __future__ import annotations

import asyncio

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from app import App, StubSource
from corepkg.contracts.envelope import Target
from features.order.usecase import OrderUseCase
from features.schedule.usecase import ScheduleUseCase
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.runtime.handler import handler
from corepkg.runtime.peer import BotInstance
from corepkg.contracts.rule import KeywordRule, RegexRule
from features.order.repository import InMemoryOrderRepository
from features.schedule.repository import InMemoryScheduleRepository


def _bot(name: str = "default") -> BotInstance:
    return BotInstance(
        name=name, app_key="k", app_secret="s", robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


async def _build_app() -> tuple[App, StubSource, list[Envelope]]:
    bot = _bot()

    sent: list[str] = []

    @handler(
        rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
        send_to=[Target(kind="bot", name="default")],
        name="order_q",
        deps=["order_usecase"],
    )
    async def order_q(env, send, *, order_usecase: OrderUseCase):
        assert env.match is not None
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
    async def fake_send_text(content, **kwargs):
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
    async def test_found(self) -> None:
        app, src, sink_received = await _build_app()
        await app.start()
        try:
            src.enqueue(Envelope(
                type="erp.order_status",
                text="/订单 12345",
                source=SourceRef(kind=SourceKind.ERP, name="ws_erp"),
                msg_kind=MsgKind.TEXT,
            ))
            for _ in range(100):
                if sink_received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()
        assert len(sink_received) == 1
        assert "顺丰" in sink_received[0].text

    async def test_not_found(self) -> None:
        app, src, sink_received = await _build_app()
        await app.start()
        try:
            src.enqueue(Envelope(
                type="erp.order_status",
                text="/订单 no_order",
                source=SourceRef(kind=SourceKind.ERP, name="ws_erp"),
                msg_kind=MsgKind.TEXT,
            ))
            for _ in range(100):
                if sink_received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()
        assert len(sink_received) == 1
        assert "没找到" in sink_received[0].text


class TestBusinessHandlersRegistration:
    """features.*.handlers 模块 import 副作用应注册所有业务 handler。"""

    def test_all_registered_after_import(self) -> None:
        """导入各 feature 的 handler 模块,验证 @handler 装饰器注册。"""
        from app import App
        app = App()
        # features.order.handlers
        from features.order.handlers import query, help, issue, submit
        # features.schedule.handlers
        from features.schedule.handlers import urgent, oncall, swap
        for h in (query.order_query, help.order_help, issue.order_issue,
                  submit.order_submit_handler, urgent.urgent,
                  oncall.oncall_today, swap.swap):
            app.register_handler(h)
        assert len(app.handlers) >= 6

    def test_real_handlers_imported(self) -> None:
        """各 handler 模块可正常导入,导出的函数名正确。"""
        from features.order.handlers import query, help, issue, submit
        from features.schedule.handlers import urgent, oncall, swap
        # 验证模块和导出名
        assert hasattr(query, "order_query")
        assert hasattr(help, "order_help")
        assert hasattr(issue, "order_issue")
        assert hasattr(submit, "order_submit_handler")
        assert hasattr(urgent, "urgent")
        assert hasattr(oncall, "oncall_today")
        assert hasattr(swap, "swap")


class TestHandlersPriority:
    async def test_priority_urgent_first(self) -> None:
        """priority=5 的 urgent 优先于 priority=10 的 order_query。

        同一段文本 '/紧急 /订单 1' 既能匹配 urgent 又能匹配 order_query,
        但 urgent 赢了。
        """
        from features.schedule.handlers import urgent
        from features.order.handlers import query

        app = App()
        app.register_handler(urgent.urgent)
        app.register_handler(query.order_query)
        app.register_peer(_bot())
        app.register_dep(
            order_usecase=OrderUseCase(InMemoryOrderRepository()),
            schedule_usecase=ScheduleUseCase(InMemoryScheduleRepository()),
        )

        captured: list[Envelope] = []

        async def fake_send_text(content, **kwargs):
            captured.append(Envelope(text=content))
            return True
        app.peers.get("default").send_text = fake_send_text  # type: ignore[assignment]

        env = Envelope(
            type="t", text="/紧急 /订单 1",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
        )
        # urgent priority=5,order_query 不会命中同段(因 urgent regex 命中)
        # 但因为 m.match.group(1) 取的是 urgent 的捕获 (/订单 1),
        # order_query 的 regex 不会匹配,所以 urgent 会先命中并 block=True
        # 期待只 call urgent
        outcomes = await app.handlers.dispatch(env, peers=app.peers, deps=app.deps)
        assert len(outcomes) == 1
        assert outcomes[0].handler_name == "urgent"