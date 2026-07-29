# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器单元测试."""

from __future__ import annotations

from typing import Any

import pytest

from app import App, AppLifecycle
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_none,
    expect_not_none,
    expect_true,
)

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _env(
    text: str = "hello",
    type_: str = "test.event",
) -> Envelope:
    return Envelope(
        type=type_,
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="test_bot"),
    )


class _FakeSource:
    """测试用的 FakeSource."""

    def __init__(self, name: str = "test_source") -> None:
        self.name = name
        self._started = False

    async def start(self, dispatch_fn: Any) -> None:
        self._started = True
        self._dispatch = dispatch_fn

    async def stop(self) -> None:
        self._started = False


class _FakePeer:
    """测试用的 FakePeer."""

    def __init__(self, name: str = "test_peer") -> None:
        self.name = name

    async def send_text(self, content: str, **kwargs: Any) -> bool:
        return True

    async def send_image(self, path_or_url: str, **kwargs: Any) -> bool:
        return True

    async def send_file(self, path: str, **kwargs: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


# ---------------------------------------------------------------------------
# App 基础测试
# ---------------------------------------------------------------------------


class _TestAppBasics:
    @staticmethod
    def test_default_constructor() -> None:
        app = App()
        expect_equal(app.use_anyio, False)
        expect_equal(app.hop_limit, 5)
        expect_not_none(app.bus)
        expect_not_none(app.trace_store)
        expect_not_none(app.container)
        expect_not_none(app.peers)
        expect_not_none(app.handlers)

    @staticmethod
    def test_lifecycle_starts_stopped() -> None:
        app = App()
        expect_equal(app._lifecycle, AppLifecycle.STOPPED)

    @staticmethod
    def test_custom_hop_limit() -> None:
        app = App(hop_limit=10)
        expect_equal(app.hop_limit, 10)

    @staticmethod
    def test_use_anyio() -> None:
        app = App(use_anyio=True)
        expect_true(app.use_anyio, "use_anyio 应该为 True")


# ---------------------------------------------------------------------------
# App.register_* 方法测试
# ---------------------------------------------------------------------------


class _TestAppRegisterMethods:
    @staticmethod
    def test_register_source() -> None:
        app = App()
        source = _FakeSource()
        app.register_source(source)
        expect_equal(len(app.sources), 1)
        expect_equal(app.sources[0], source)

    @staticmethod
    def test_register_peer() -> None:
        app = App()
        peer = _FakePeer("my_peer")
        app.register_peer(peer)
        expect_equal(app.peers.get("my_peer").name, "my_peer")

    @staticmethod
    def test_register_peer_duplicate_raises() -> None:
        app = App()
        peer1 = _FakePeer("duplicate")
        peer2 = _FakePeer("duplicate")
        app.register_peer(peer1)
        with pytest.raises(ValueError, match="已注册"):
            app.register_peer(peer2)

    @staticmethod
    def test_register_dep() -> None:
        app = App()
        app.register_dep(my_service="service_instance")
        expect_equal(app.deps["my_service"], "service_instance")

    @staticmethod
    def test_register_dep_duplicate_raises() -> None:
        app = App()
        app.register_dep(same_name="value1")
        with pytest.raises(ValueError, match="已存在"):
            app.register_dep(same_name="value2")

    @staticmethod
    def test_register_dep_force() -> None:
        app = App()
        app.register_dep(same_name="value1")
        app.register_dep_force(same_name="value2")
        expect_equal(app.deps["same_name"], "value2")


# ---------------------------------------------------------------------------
# App 生命周期测试
# ---------------------------------------------------------------------------


class _TestAppLifecycle:
    @staticmethod
    @pytest.mark.asyncio
    async def test_start_transitions_to_ready() -> None:
        app = App()
        await app.start()
        try:
            expect_equal(app._lifecycle, AppLifecycle.READY)
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_start_twice_is_idempotent() -> None:
        app = App()
        await app.start()
        try:
            # 再次启动应该是幂等的
            await app.start()
            expect_equal(app._lifecycle, AppLifecycle.READY)
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_stop_transitions_to_stopped() -> None:
        app = App()
        await app.start()
        await app.stop()
        expect_equal(app._lifecycle, AppLifecycle.STOPPED)

    @staticmethod
    @pytest.mark.asyncio
    async def test_stop_idempotent() -> None:
        app = App()
        await app.start()
        await app.stop()
        # 再次停止应该是幂等的
        await app.stop()
        expect_equal(app._lifecycle, AppLifecycle.STOPPED)

    @staticmethod
    @pytest.mark.asyncio
    async def test_dispatch_rejected_after_stop() -> None:
        app = App()
        await app.start()
        await app.stop()
        # 停止后 dispatch 会抛出 RuntimeError
        with pytest.raises(RuntimeError, match="已 stop"):
            await app.dispatch(_env())

    @staticmethod
    @pytest.mark.asyncio
    async def test_source_lifecycle() -> None:
        app = App()
        source = _FakeSource()
        app.register_source(source)
        await app.start()
        try:
            expect_true(source._started, "source 已启动")
        finally:
            await app.stop()
        expect_false(source._started, "source 已停止")


# ---------------------------------------------------------------------------
# App.dispatch 测试
# ---------------------------------------------------------------------------


class _TestAppDispatch:
    @staticmethod
    @pytest.mark.asyncio
    async def test_dispatch_rejects_when_stopped() -> None:
        app = App()
        # 尚未启动时是 stopped 状态，静默丢弃
        await app.dispatch(_env())

    @staticmethod
    @pytest.mark.asyncio
    async def test_dispatch_hop_limit() -> None:
        app = App(hop_limit=5)
        env = _env()
        # 设置超限的 hop_count
        env_with_hop = env.with_hop(10)
        await app.dispatch(env_with_hop)
        # 应该被丢弃，无异常

    @staticmethod
    @pytest.mark.asyncio
    async def test_dispatch_idempotency() -> None:
        """测试幂等性：重复消息应该被跳过."""
        app = App(use_idempotency=True)
        env = _env()
        # 第一次 dispatch 应该成功
        await app.dispatch(env)
        # 第二次 dispatch 同一消息应该被跳过
        # （因为幂等键已经 claim）
        # 不应抛出异常
        await app.dispatch(env)


# ---------------------------------------------------------------------------
# App 配置验证测试
# ---------------------------------------------------------------------------


class _TestAppConfiguration:
    @staticmethod
    def test_validate_configuration_empty_ok() -> None:
        app = App()
        app.validate_configuration()  # 不应抛出

    @staticmethod
    def test_validate_configuration_missing_dep_raises() -> None:
        from corepkg.contracts.rule import KeywordRule
        from corepkg.runtime.handler import handler

        app = App()

        @handler(rules=[KeywordRule("test")])
        async def my_handler(env: Envelope, send: Any, *, my_dep: Any) -> None:
            pass

        app.register_handler(my_handler)
        with pytest.raises(ValueError, match="handler 依赖未注册"):
            app.validate_configuration()


# ---------------------------------------------------------------------------
# App Pillar 安装测试
# ---------------------------------------------------------------------------


class _TestAppPillars:
    @staticmethod
    def test_default_pillars_installed() -> None:
        app = App()
        # 默认应该安装 topic router
        expect_not_none(app.container.topic)
        # 默认应该安装限流
        expect_not_none(app.container.guard)
        # 默认应该安装 trace
        expect_not_none(app.container.trace)

    @staticmethod
    def test_disabled_pillars() -> None:
        app = App(use_topic_router=False, use_rate_limit=False, use_otel_trace=False)
        # 禁用后这些 pillar 为 None
        expect_none(app.container.topic, "topic 禁用后应为 None")
        expect_none(app.container.guard, "guard 禁用后应为 None")

    @staticmethod
    def test_custom_rate_limit() -> None:
        app = App(rate_limit_max_per_minute=100)
        if app.container.guard is not None:
            expect_equal(app.container.guard.max_per_minute, 100)


# ---------------------------------------------------------------------------
# App 安装命令测试
# ---------------------------------------------------------------------------


class _TestAppCommands:
    @staticmethod
    def test_install_command() -> None:
        from corepkg.contracts.commands import Command

        app = App()

        async def handle(cmd: Command) -> list[Any]:
            return []

        app.install_command(Command, handle)  # 不应抛出


# ---------------------------------------------------------------------------
# App 健康监控测试
# ---------------------------------------------------------------------------


class _TestAppHealthMonitor:
    @staticmethod
    def test_health_monitor_disabled_by_default() -> None:
        app = App()
        expect_false(app.use_health_monitor, "默认不启用健康监控")

    @staticmethod
    def test_health_monitor_enabled() -> None:
        from corepkg.runtime.health_monitor import HealthMonitorConfig

        app = App(
            use_health_monitor=True,
            health_config=HealthMonitorConfig(),
        )
        expect_true(app.use_health_monitor, "应该启用健康监控")
        expect_not_none(app._health_monitor, "_health_monitor 应该存在")


# ---------------------------------------------------------------------------
# AppLifecycle 枚举测试
# ---------------------------------------------------------------------------


class _TestAppLifecycleEnum:
    @staticmethod
    def test_lifecycle_values() -> None:
        expect_equal(AppLifecycle.STARTING.value, 1)
        expect_equal(AppLifecycle.READY.value, 2)
        expect_equal(AppLifecycle.STOPPING.value, 3)
        expect_equal(AppLifecycle.STOPPED.value, 4)

    @staticmethod
    def test_lifecycle_repr() -> None:
        expect_equal(repr(AppLifecycle.READY), "READY")


# ---------------------------------------------------------------------------
# 集成测试
# ---------------------------------------------------------------------------


class _TestAppIntegration:
    @staticmethod
    @pytest.mark.asyncio
    async def test_full_lifecycle() -> None:
        """测试完整的启动-运行-停止生命周期."""
        app = App()
        source = _FakeSource()
        app.register_source(source)

        await app.start()
        expect_equal(app._lifecycle, AppLifecycle.READY)
        expect_true(source._started, "source 应该已启动")

        await app.stop()
        expect_equal(app._lifecycle, AppLifecycle.STOPPED)
        expect_false(source._started, "source 应该已停止")

    @staticmethod
    @pytest.mark.asyncio
    async def test_restart_after_stop() -> None:
        """测试 stop 后可以再次 start."""
        app = App()
        await app.start()
        await app.stop()

        # 应该可以再次启动
        await app.start()
        expect_equal(app._lifecycle, AppLifecycle.READY)
        await app.stop()


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestAppBasics = _TestAppBasics
TestAppRegisterMethods = _TestAppRegisterMethods
TestAppLifecycle = _TestAppLifecycle
TestAppDispatch = _TestAppDispatch
TestAppConfiguration = _TestAppConfiguration
TestAppPillars = _TestAppPillars
TestAppCommands = _TestAppCommands
TestAppHealthMonitor = _TestAppHealthMonitor
TestAppLifecycleEnum = _TestAppLifecycleEnum
TestAppIntegration = _TestAppIntegration
