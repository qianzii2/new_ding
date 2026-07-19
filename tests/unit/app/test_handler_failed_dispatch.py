"""回归测试:HandlerFailed 事件类型必须匹配(PR-11~17 集成守护)。

HandlerFailed / IntentRaised / MessageDelivered 事件类现已移至 corepkg.runtime.events,
matching.py 不再从 app 导入,彻底避免循环依赖。
"""

from __future__ import annotations

import asyncio

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind
from corepkg.runtime.handler import handler
from corepkg.contracts.rule import RegexRule


class TestHandlerFailedDispatch:
    @pytest.mark.asyncio
    async def test_app_subscribes_to_handler_failed(self) -> None:
        # 单元:EventBus.subscribe(HandlerFailed, ...) 后 publish 同一类型应被收到
        from corepkg.runtime.events import HandlerFailed
        from app import App

        seen: list[HandlerFailed] = []

        app = App(use_anyio=False)
        app.bus.subscribe(HandlerFailed, lambda ev: seen.append(ev))
        await app.bus.publish(HandlerFailed(handler_name="x", error="x"))
        assert len(seen) == 1
        assert isinstance(seen[0], HandlerFailed)

    @pytest.mark.asyncio
    async def test_matching_dispatches_handler_failed(self) -> None:
        # 集成:handler 抛异常时,matching.py 通过 bus 派发 HandlerFailed
        from corepkg.runtime.events import HandlerFailed
        from app import App

        seen: list[HandlerFailed] = []

        @handler(rules=[RegexRule("boom")], block=True)
        async def failing_handler(env, send):
            raise RuntimeError("boom")

        app = App(use_anyio=False)
        app.bus.subscribe(HandlerFailed, lambda ev: seen.append(ev))
        app.register_handler(failing_handler)
        env = Envelope(text="boom", source=SourceRef(kind=SourceKind.DINGTALK, name="x"))
        await app.handlers.collect_intents(
            env, peers=app.peers, deps=app.deps,
        )
        # dispatch 是 fire-and-forget(Task),给 event loop tick 让其跑完
        await asyncio.sleep(0.05)
        # 守护核心 invariant:HandlerFailed 必须送达订阅者
        assert len(seen) == 1, f"HandlerFailed 未送达订阅者,seen={seen}"
        assert seen[0].handler_name == failing_handler.__name__
        assert "RuntimeError" in seen[0].error

    @pytest.mark.asyncio
    async def test_command_handler_intents_merged_into_apply(self) -> None:
        """PR-15 集成守护:CommandBus 返回的 Intent 必须汇入 App.dispatch 阶段 6 fan-out。"""
        from app import App
        from corepkg.contracts.commands import CancelOrder
        from corepkg.contracts.intent import AuditLog, RaiseCommand

        app = App()
        # handler 返回 AuditLog Intent(被 apply_intents 走的审计通道)
        async def cancel_handler(cmd: CancelOrder):
            return [AuditLog("order_cancelled", order_id=cmd.order_id)]

        app.install_command(CancelOrder, cancel_handler)

        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler as _handler
        @_handler(rules=[RegexRule(r".*")], block=True)
        async def h(env, send):
            return [RaiseCommand(CancelOrder(order_id="O1"))]

        app.register_handler(h)
        env = Envelope(text="hi", source=SourceRef(kind=SourceKind.DINGTALK, name="bot"))
        # mock apply_intents 直接捕获列表,跳过真实副作用。
        captured: dict = {}
        async def fake_apply(intents, **kw):
            captured["intents"] = list(intents)
            from corepkg.runtime.sender import SendResult
            return SendResult(succeeded=len(intents), failed=0, errors={})
        # 替换运行时模块中的 apply_intents
        import corepkg.runtime.sender as _sender_mod
        original_apply = _sender_mod.apply_intents
        _sender_mod.apply_intents = fake_apply
        # app 模块中也有引用,同步替换
        import app as app_module
        original_app_apply = getattr(app_module, "apply_intents", None)
        app_module.apply_intents = fake_apply
        try:
            await app.dispatch(env)
        finally:
            _sender_mod.apply_intents = original_apply
            if original_app_apply is not None:
                app_module.apply_intents = original_app_apply
            elif hasattr(app_module, "apply_intents"):
                delattr(app_module, "apply_intents")

        kinds = [i.kind for i in captured.get("intents", [])]
        assert "audit_log" in kinds, f"audit_log 未汇入 apply_intents,kinds={kinds}"
        assert "raise_command" in kinds, f"raise_command 应保留在列表,kinds={kinds}"

    def test_matching_does_not_import_handler_failed_from_app(self) -> None:
        """静态检查:matching.py 不应从 app 导入 HandlerFailed。"""
        import inspect
        from corepkg.runtime import matching

        src = inspect.getsource(matching)
        assert "from app import" not in src, (
            "matching.py 不应从 app 导入任何符号,避免循环依赖"
        )
        assert "import app" not in src, (
            "matching.py 不应导入 app 模块"
        )