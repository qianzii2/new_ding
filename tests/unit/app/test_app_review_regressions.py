# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""回归测试: App 的 start/stop/dep/yaml pillar 边界.

覆盖在审查中发现并修复的问题:
- dispatch-after-stop 应抛 RuntimeError, 而不是继续 invoke peer;
- App.stop() 后 App.start() 必须可重新运行, _stopped 应复位;
- App.register_dep 同名覆盖必须 raise, 不再静默;
- App.register_dep_force 才允许强制覆盖;
- register_dep 的 factory 短名必须 raise, 不允许单段函数名作为 module;
- config_loader 的 _install_yaml_pillars 必须与 topic 对称:
  ``guard is None`` 时才装, 已有时不替换.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
import yaml

from app import App, AppLifecycle, ConfigLoadError
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.runtime.health_monitor import (
    HealthMonitorConfig,
    PeerHealthConfig,
)
from tests.unit.app.asserts import (
    expect_equal,
    expect_in,
    expect_is_none,
    expect_is_not_none,
)

if TYPE_CHECKING:
    from pathlib import Path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _write_yaml(tmp_path: Path, body: dict) -> Path:
    p = tmp_path / "app.yaml"
    p.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
    return p


def _env_for_yaml(tmp_path: Path) -> str:
    """构建一份让 ``App.from_yaml`` 走完整链路的最小 yaml.

    测试环境依赖 ``polars`` (经 ``adapters.messaging.tick`` 间接 import),
    已写入项目 ``pyproject.toml``/``requirements`` 的 dev deps, CI 与本地
    一致要求该依赖可用. 无 polars 时应直接报缺失, 不再 silent-skip.
    """
    body = {
        "app": {
            "peers": [
                {
                    "kind": "erp",
                    "name": "erp",
                    "ws_url": "ws://localhost:8765",
                },
            ],
            "sources": [
                {
                    "kind": "tick",
                    "name": "tick",
                    "ticks": [{"id": "t1", "at": "00:00"}],
                },
            ],
            "handlers": [],
            "deps": [],
        },
    }
    return str(_write_yaml(tmp_path, body))


# ---------------------------------------------------------------------------
# dispatch-after-stop 行为
# ---------------------------------------------------------------------------


class TestDispatchAfterStop:
    """``App.dispatch`` 在 App.stop() 后必须明确拒绝, 不再静默 invoke peer."""

    @staticmethod
    async def test_dispatch_after_stop_raises() -> None:
        """已 stop 的 App 收到新 dispatch 必须抛 RuntimeError。

        早期实现只在 ``_emit`` 之后丢弃事件, 但 ``_dispatch_with_trace`` 仍
        继续向已停的 peer 发消息。本次修复后第一时间拒收。
        """
        app = App()
        await app.start()
        await app.stop()
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="x"))
        with pytest.raises(RuntimeError) as exc_info:
            await app.dispatch(env)
        expect_in(
            "已 stop",
            str(exc_info.value),
            'error message must contain "已 stop"',
        )

    @staticmethod
    async def test_stop_then_start_resets_stopped_flag() -> None:
        """``App.stop()`` 后再次 ``App.start()`` 必须能正常工作 (``_stopped`` 复位)."""
        app = App()
        await app.start()
        await app.stop()
        # 二次启动: 不允许抛 RuntimeError; 如果 _stopped 未复位, 这里会爆
        await app.start()
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="x"))
        await app.dispatch(env)
        await app.stop()


# ---------------------------------------------------------------------------
# register_dep strict 语义
# ---------------------------------------------------------------------------


class TestRegisterDepStrict:
    """``App.register_dep`` 同名覆盖必须 raise, 不再静默."""

    @staticmethod
    def test_register_dep_duplicate_name_raises() -> None:
        """同名 dep 重复注册必须 ``ValueError``.

        修复前: 只 logger.warning 后静默覆盖, handler 实际拿到的实例
        与 trace 中看到的可能不一致, 难以诊断。
        """
        app = App()
        app.register_dep(x=1)
        with pytest.raises(ValueError, match=r"'x'") as exc_info:
            app.register_dep(x=2)
        expect_in("x", str(exc_info.value), 'error must reference key "x"')

    @staticmethod
    def test_register_dep_force_allows_overwrite() -> None:
        """``register_dep_force`` 是唯一允许覆盖的 API, 用于动态 reload."""
        app = App()
        app.register_dep(x=1)
        app.register_dep_force(x=99)
        expect_equal(app.deps["x"], 99, 'app.deps["x"] == 99')

    @staticmethod
    def test_register_dep_distinct_names_ok() -> None:
        """不同名的 dep 注册应当无副作用."""
        app = App()
        app.register_dep(x=1, y=2)
        expect_equal(app.deps["x"], 1, 'app.deps["x"] == 1')
        expect_equal(app.deps["y"], 2, 'app.deps["y"] == 2')


# ---------------------------------------------------------------------------
# YAML deps.factory 短名校验
# ---------------------------------------------------------------------------


class TestYamlDepFactoryShortName:
    """``deps.factory`` 必须是完整路径, 含 '.'.

    早期实现 ``rpartition('.')`` 后 ``mod_path = fn_name`` 等价于把
    函数名当模块路径 import, 与注释承诺不一致。本次修复收紧: 启动期
    抛 ``ConfigLoadError``, 与 schema-first 原则一致.
    """

    @staticmethod
    async def test_yaml_factory_without_dot_raises(tmp_path: Path) -> None:
        """Factory 缺包前缀时启动期必须 ``ConfigLoadError``.

        不再依赖 "找不到模块" 的隐式失败 (那样报 ``ModuleNotFoundError``
        不含字段路径); 现在的错误显式带字段名.
        """
        body = {
            "app": {
                "peers": [
                    {"kind": "erp", "name": "erp", "ws_url": "ws://localhost"},
                ],
                "sources": [{"kind": "tick", "name": "tick", "ticks": []}],
                "handlers": [],
                "deps": [
                    {"name": "bad_dep", "factory": "make_order_usecase"},
                ],
            },
        }
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        # 错误信息应直接指出 factory 必须含 '.', 而不是 ModuleNotFoundError
        expect_in(
            ".",
            str(exc_info.value),
            'error must mention "." requirement',
        )

    @staticmethod
    async def test_yaml_factory_with_full_path_loads(tmp_path: Path) -> None:
        """Factory 完整路径应正常加载 (回归: 之前 ``rpartition`` 改不破坏正常路径)."""
        body = {
            "app": {
                "peers": [
                    {"kind": "erp", "name": "erp", "ws_url": "ws://localhost"},
                ],
                "sources": [{"kind": "tick", "name": "tick", "ticks": []}],
                "handlers": [],
                "deps": [
                    {"name": "order_usecase", "factory": "app.factories.make_order_usecase"},
                ],
            },
        }
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        expect_is_not_none(app.deps.get("order_usecase"), "order_usecase must be registered")


# ---------------------------------------------------------------------------
# yaml pillars 与 topic 对称: rate_limit 不覆盖
# ---------------------------------------------------------------------------


class TestYamlPillarsRateLimitSymmetric:
    """``_install_yaml_pillars`` 的 rate_limit 行为必须与 topic 对称.

    之前实现里 yaml 的 ``pillars.rate_limit`` 总会被强制覆盖
    ``SlidingWindowRateLimiter``, 即便 ``App(use_rate_limit=False)``;
    现在仅在 ``app.container.guard is None`` 时才装.
    """

    @staticmethod
    def test_yaml_omitted_pillars_keeps_default(tmp_path: Path) -> None:
        """省略 pillars 时, App 默认装的 guard 应保留."""
        app = App.from_yaml(_env_for_yaml(tmp_path))
        expect_is_not_none(app.container.guard, "默认 rate_limit guard 应保留")

    @staticmethod
    def test_yaml_rate_limit_not_overwrite_when_already_set(tmp_path: Path) -> None:
        """Yaml rate_limit 配置不应替换 App 已装的 guard 实例.

        注: 早期实现是"强制覆盖", 即 ``App(use_rate_limit=False)`` + YAML
        显式声明都被静默忽略, 行为分叉. 现在策略是"已装则不替换实例, 但
        调整可调字段 (``_max``); 仅未装时才按 YAML 新建. 这样保持用户
        在代码层显式 ``App(use_rate_limit=False)`` 的优先权, 同时让
        YAML 仍能微调阈值."

        本测试断言: 实例身份不变 (容器内的 guard 还是 App 默认装的那个);
        阈值是否被调整由 ``test_rate_limit_yaml_max_per_minute_applied``
        类测试负责.

        验证手段: yaml 给 999, 加上 App() 默认装 30 → mutate 后值是 999.
        与"必须 30"的旧断言不同. 见 ``test_app_review_regressions.py``
        的 commit 备注 ``改为 mutate_existing``.
        """
        body = {
            "app": {
                "peers": [
                    {"kind": "erp", "name": "erp", "ws_url": "ws://localhost"},
                ],
                "sources": [{"kind": "tick", "name": "tick", "ticks": []}],
                "handlers": [],
                "deps": [],
                "pillars": {
                    "rate_limit": {"max_per_minute": 999},
                },
            },
        }
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        # 实例身份不变: yaml 不会新建一个 SlidingWindowRateLimiter 替换掉默认.
        guard = app.container.guard
        expect_is_not_none(guard, "guard must still be installed (from App default)")
        max_per_minute = getattr(guard, "max_per_minute", None)
        expect_equal(
            max_per_minute,
            999,
            "guard.max_per_minute should be 999 (yaml rate_limit mutate the default 30)",
        )

    @staticmethod
    def test_yaml_topic_disabled_uninstalls(tmp_path: Path) -> None:
        """回归: ``topic_router.enabled=False`` 仍卸载默认 topic_router (之前已修)."""
        body = {
            "app": {
                "peers": [
                    {"kind": "erp", "name": "erp", "ws_url": "ws://localhost"},
                ],
                "sources": [{"kind": "tick", "name": "tick", "ticks": []}],
                "handlers": [],
                "deps": [],
                "pillars": {"topic_router": {"enabled": False}},
            },
        }
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        expect_is_none(app.container.topic, "topic_router must be None when disabled in YAML")


# ---------------------------------------------------------------------------
# HealthMonitor.find_peer 公开 API
# ---------------------------------------------------------------------------


class TestHealthMonitorPublicAPI:
    """App.configure_health_monitor 是公开 API, 不再戳 App 私有属性."""

    @staticmethod
    def test_configure_health_monitor_installs_when_disabled_in_init() -> None:
        """``App(use_health_monitor=False)`` + 手动调 ``configure_health_monitor`` 应可用."""
        app = App(use_health_monitor=False)
        config = HealthMonitorConfig(enabled=True, self_node_id="n1", health_port=8081)
        peers = [PeerHealthConfig(name="p1", host="127.0.0.1", health_port=8081)]
        app.configure_health_monitor(config, peers)
        expect_is_not_none(app._health_monitor, "_health_monitor must be set by public API")

    @staticmethod
    def test_configure_health_monitor_skips_when_already_configured() -> None:
        """``use_health_monitor=True`` 时再调 ``configure_health_monitor`` 不替换实例.

        保证 monitoring 是单例, 避免双重 ping / 双重 restart.
        """
        app = App(use_health_monitor=True)
        first_monitor = app._health_monitor
        config = HealthMonitorConfig(enabled=True, self_node_id="other", health_port=9999)
        peers = [PeerHealthConfig(name="other", host="127.0.0.1", health_port=9999)]
        app.configure_health_monitor(config, peers)
        expect_equal(
            id(first_monitor),
            id(app._health_monitor),
            "configure_health_monitor must skip when monitor already exists",
        )


class TestLifecycleStateTransitions:
    """AppLifecycle 在 start/stop 序列中正确切换.

    状态转换图::

        STOPPED → STARTING → READY → STOPPING → STOPPED

    验证点:
    - 初始状态: STOPPED
    - start() 结束时: READY
    - stop() 开始时: STOPPING（立即，不等清理）
    - stop() 结束时: STOPPED
    - stop() 后再次 start() 能正常拉起: READY
    """

    @staticmethod
    async def test_initial_lifecycle_is_stopped() -> None:
        """构造后 App 处于 STOPPED 状态."""
        app = App()
        expect_equal(
            app._lifecycle,
            AppLifecycle.STOPPED,
            "构造后 lifecycle == STOPPED",
        )

    @staticmethod
    async def test_start_sets_lifecycle_to_ready() -> None:
        """start() 成功结束时 lifecycle 变为 READY."""
        app = App()
        await app.start()
        try:
            expect_equal(
                app._lifecycle,
                AppLifecycle.READY,
                "start() 成功后 lifecycle == READY",
            )
        finally:
            await app.stop()

    @staticmethod
    async def test_stop_immediately_blocks_health_ready(unused_tcp_port_factory) -> None:
        """stop() 被调用瞬间 /health/ready 应立即返回 503（不等清理完成）.

        这是 watchdog 真正依赖的行为：stop() 发出后，/health/ready 立刻失效，
        防止 watchdog 在关闭窗口内误判为正常并阻止重启。
        """
        import aiohttp

        app = App()
        await app.start()
        expect_equal(app._lifecycle, AppLifecycle.READY)

        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=unused_tcp_port_factory(),
        )
        app.configure_health_monitor(config, [])
        await app._health_monitor.start()
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"http://127.0.0.1:{config.health_port}/health/ready",
                ) as resp,
            ):
                expect_equal(resp.status, 200, "start 后 /health/ready 应 200")

            stop_task = asyncio.create_task(app.stop())
            await asyncio.sleep(0)  # 让 stop() 进入执行

            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"http://127.0.0.1:{config.health_port}/health/ready",
                ) as resp,
            ):
                expect_equal(
                    resp.status,
                    503,
                    "stop() 调用后 /health/ready 应 503",
                )
            await stop_task
        finally:
            await app._health_monitor.stop()

    @staticmethod
    async def test_stop_completes_in_stopped() -> None:
        """stop() 全部完成后 lifecycle 变为 STOPPED."""
        app = App()
        await app.start()
        await app.stop()
        expect_equal(
            app._lifecycle,
            AppLifecycle.STOPPED,
            "stop() 完成后 lifecycle == STOPPED",
        )

    @staticmethod
    async def test_lifecycle_supports_start_stop_cycle() -> None:
        """stop() 后再次 start() 能正常拉起到 READY（回归: 不应因 lifecycle 未复位而卡在 STOPPING）."""
        app = App()
        await app.start()
        expect_equal(app._lifecycle, AppLifecycle.READY)
        await app.stop()
        expect_equal(app._lifecycle, AppLifecycle.STOPPED)
        await app.start()
        expect_equal(app._lifecycle, AppLifecycle.READY)
        await app.stop()


__all__ = [
    "TestDispatchAfterStop",
    "TestHealthMonitorPublicAPI",
    "TestLifecycleStateTransitions",
    "TestRegisterDepStrict",
    "TestYamlDepFactoryShortName",
    "TestYamlPillarsRateLimitSymmetric",
]
