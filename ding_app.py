# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DingApp - 轻量钉钉消息收发容器.

替代旧 ``app/_container.py`` 的 App 类, 只做钉钉消息收发.
规则在代码中通过 @handler 装饰器定义, 不写 YAML.

用法::

    from ding_app import DingApp
    from adapters.messaging import BotInstance, DingtalkStreamSource
    from my_handlers import order_query

    app = DingApp()
    app.register_peer(BotInstance(name="bot1", ...))
    app.register_source(DingtalkStreamSource(name="bot1", ...))
    app.register_handler(order_query)
    anyio.run(app.run)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import asyncio

from corepkg.crosscutting.pillar import Container
from corepkg.runtime.event import EventBus
from corepkg.runtime.logging import get_logger
from corepkg.runtime.resilience import CircuitBreakerRegistry
from corepkg.runtime.sender import apply_intents

if TYPE_CHECKING:
    from collections.abc import Sequence

    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.source import Source

logger = get_logger(__name__)


class DingApp:
    """轻量钉钉消息收发容器.

    只做: 注册 peer → 注册 source → 注册 handler → 启动事件循环.
    规则通过 @handler 装饰器在代码中定义, 不写 YAML.

    Args:
        hop_limit: 消息跳数上限, 防止循环路由.
        use_rate_limit: 是否启用限流 (默认开启).
        rate_limit_max_per_minute: 每分钟最大请求数.
    """

    def __init__(
        self,
        *,
        hop_limit: int = 5,
        use_rate_limit: bool = True,
        rate_limit_max_per_minute: int = 30,
    ) -> None:
        if hop_limit <= 0:
            raise ValueError(f"hop_limit must be > 0, got {hop_limit}")
        if rate_limit_max_per_minute <= 0:
            raise ValueError(f"rate_limit_max_per_minute must be > 0, got {rate_limit_max_per_minute}")
        self.hop_limit = hop_limit
        self.bus = EventBus()
        self.container = Container(bus=self.bus)
        self.peers = self.container.peers
        self.sources: list[Source] = []
        self.handlers = self.container.handlers
        self.deps = self.container.deps
        self._stopped = False
        self._circuit_breakers = CircuitBreakerRegistry()

        # 限流 guard
        if use_rate_limit:
            from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
            self.container.install(
                guard=SlidingWindowRateLimiter(max_per_minute=rate_limit_max_per_minute),
            )

    # ---- 注册 API ----

    def register_peer(self, peer: Any) -> None:
        """注册消息发送目标 (BotInstance)."""
        self.peers.register(peer)
        self.deps["bot"] = peer

    def register_source(self, source: Source) -> None:
        """注册消息来源 (DingtalkStreamSource)."""
        self.sources.append(source)

    def register_handler(self, obj: Any) -> None:
        """注册消息处理器 (带 @handler 装饰器的函数或类)."""
        self.handlers.add(obj)

    def register_dep(self, **kwargs: Any) -> None:
        """注册依赖注入 (handler 通过 kw-only 参数接收)."""
        self.deps.update(kwargs)

    # ---- 生命周期 ----

    async def run(self) -> None:
        """启动应用: 初始化 EventBus, 启动所有 Source, 进入事件循环."""
        self._stopped = False
        await self.bus.start()

        for source in self.sources:
            await source.start(self._dispatch_one)

        logger.info("DingApp 已启动 | sources=%d | handlers=%d",
                    len(self.sources), len(self.handlers))

        # 等待所有 source 停止 (或外部取消)
        try:
            while not self._stopped:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()

    async def stop(self) -> None:
        """停止应用: 关闭所有 Source, 停止 EventBus."""
        self._stopped = True
        for source in self.sources:
            await source.stop()
        await self.bus.stop()
        logger.info("DingApp 已停止")

    # ---- 内部 ----

    async def _dispatch_one(self, env: Envelope) -> None:
        """单条消息 dispatch: guard 检查 → 收集 intents → 执行发送."""
        # guard 检查
        guard = self.container.guard
        if guard is not None:
            ok, reason = await guard.check(env)
            if not ok:
                source_info = f"{env.source.kind.value}:{env.source.name}" if env.source else "unknown"
                logger.warning("guard rejected | trace_id=%s | reason=%s | source=%s", env.trace_id, reason, source_info)
                return

        # 收集 intents
        intents = await self.handlers.collect_intents(
            env,
            peers=self.peers,
            deps=self.deps,
            hop_limit=self.hop_limit,
        )

        if not intents:
            return

        # 执行发送
        await apply_intents(
            intents,
            peers=self.peers,
            circuit_breakers=self._circuit_breakers,
            retry_config=None,
            bus=self.bus,
        )