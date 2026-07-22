# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器实现 - 由 ``app.__init__`` 重新导出。"""

from __future__ import annotations

import asyncio
import importlib
import os
import signal
import sys
from typing import TYPE_CHECKING, Any

from app._msgspec_serializer import _dump
from corepkg.contracts.commands import (
    CommandBus,
    CommandRaised,
)
from corepkg.crosscutting.pillar import Container

# 条件导入 - 放在文件顶部以满足 Ruff RUF025 规则检查
from corepkg.crosscutting.pillars.otel_trace import (
    OTelTracePillar,
    bootstrap_telemetry,
)
from corepkg.crosscutting.pillars.rate_limit import (
    SlidingWindowRateLimiter as _DefaultRateLimiter,
)
from corepkg.crosscutting.pillars.topic_router import (
    TopicRouterPillar as _DefaultTopicRouter,
)
from corepkg.crosscutting.router import RegexClassifier
from corepkg.crosscutting.trace_store import TraceStore
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import (
    IntentRaised,
    MessageDelivered,
    PeerDied,
)
from corepkg.runtime.handler import HandlerSpec, spec_from
from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
)
from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.runtime.logging import get_logger
from corepkg.runtime.sender import (
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    RetryConfig,
    apply_intents,
)
from corepkg.runtime.trace import TraceContext

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import Intent
    from corepkg.runtime.source import Source

logger = get_logger(__name__)


class _App:
    """应用容器 - 编排 source + peer + handler + deps。"""

    def __init__(
        self,
        *,
        use_topic_router: bool = True,
        use_rate_limit: bool = True,
        rate_limit_max_per_minute: int = 30,
        use_otel_trace: bool = True,
        otel_service_name: str = "new_ding",
        otlp_endpoint: str | None = None,
        use_idempotency: bool = True,
        use_anyio: bool = False,
        use_router_hook: bool = False,  # 默认关闭,显式开启以启用 LLM 意图分类
        router_threshold: float = 0.7,
        # resilience 配置
        use_resilience: bool = True,
        circuit_failure_threshold: int = 5,
        circuit_recovery_timeout: float = 30.0,
        retry_max_attempts: int = 3,
        retry_base_delay: float = 1.0,
        # 健康监控配置
        use_health_monitor: bool = False,
        health_config: HealthMonitorConfig | None = None,
        health_peers: list[PeerHealthConfig] | None = None,
        # hop_limit:控制消息递归深度,防止循环路由
        hop_limit: int = 5,
    ) -> None:
        self.use_anyio = use_anyio
        self.hop_limit = hop_limit
        self.bus = EventBus()
        self.trace_store = TraceStore()
        self.container = Container(bus=self.bus)
        self.peers = self.container.peers
        self.sources: list[Source] = []
        self.handlers = self.container.handlers
        self.deps = self.container.deps
        self._command_bus: CommandBus | None = None
        # 后台 fire-and-forget task 集合(EventBus.dispatch 创建);
        # App.stop() 时统一 cancel,避免 task 跨生命周期泄漏。
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        # resilience 配置(即使 use_resilience=False 也初始化为 None)
        self.use_resilience = use_resilience
        self._circuit_breakers: CircuitBreakerRegistry | None = None
        self._retry_config: RetryConfig | None = None
        if use_resilience:
            self._circuit_breakers = CircuitBreakerRegistry(
                config=CircuitBreakerConfig(
                    failure_threshold=circuit_failure_threshold,
                    recovery_timeout=circuit_recovery_timeout,
                ),
            )
            self._retry_config = RetryConfig(
                max_attempts=retry_max_attempts,
                base_delay=retry_base_delay,
            )
        # 健康监控
        self.use_health_monitor = use_health_monitor
        self._health_monitor: HealthMonitor | None = None
        if use_health_monitor:
            config = health_config or HealthMonitorConfig()
            peer_configs = health_peers or []
            self._health_monitor = HealthMonitor(
                config=config,
                peers=peer_configs,
                on_dead=self._on_peer_dead,
            )
            # 订阅健康检查事件(EventBus.subscribe 不去重,
            # config_loader 不再重复订阅,见 _install_health_monitor 的
            # self.bus.subscriber_count(PeerDied) 检查)。
            self.bus.subscribe(PeerDied, self._handle_peer_died_event)
        if use_router_hook:
            self.container.classifier = RegexClassifier(threshold=router_threshold)
        if use_topic_router:
            self.container.install(topic=_DefaultTopicRouter())
        if use_rate_limit:
            self.container.install(
                guard=_DefaultRateLimiter(max_per_minute=rate_limit_max_per_minute),
            )
        if use_otel_trace:
            # 显式在 App 构造期 bootstrap(传入 otlp_endpoint 时),
            # 替代旧 OTelTracePillar 在 __init__ 里偷偷设全局 provider 的副作用。
            if otlp_endpoint is not None or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1":
                bootstrap_telemetry(
                    service_name=otel_service_name,
                    otlp_endpoint=otlp_endpoint,
                )
            self.container.install(
                trace=OTelTracePillar(
                    service_name=otel_service_name,
                    otlp_endpoint=otlp_endpoint,
                )
            )
        if use_idempotency:
            self.idempotency_cache: InMemoryIdempotencyCache | None = InMemoryIdempotencyCache()
        else:
            self.idempotency_cache = None

    def register_source(self, source: Source) -> None:
        """注册 source。.

        Args:
            source: 要注册的 Source 实例.
        """
        self.sources.append(source)

    # ---- 兼容旧 API(redirect 到 container) ----------------------------

    def register_peer(self, peer: Any) -> None:
        """注册 peer。.

        Args:
            peer: 要注册的 Peer 实例.
        """
        self.peers.register(peer)

    def register_dep(self, **deps: Any) -> None:
        """注册依赖。.

        Args:
            **deps: 依赖名到实例的映射.
        """
        for k, v in deps.items():
            if k in self.deps:
                logger.warning("dep %s 被覆盖", k)
            self.deps[k] = v

    def register_handler(self, obj: Any) -> HandlerSpec:
        """注册 handler。.

        Args:
            obj: handler 函数或类.

        Returns:
            HandlerSpec: handler 规范.
        """
        spec = spec_from(obj)
        self.handlers.add(obj)
        return spec

    def validate_configuration(self) -> None:
        """在启动前验证所有 handler 依赖均已注册。"""
        missing_by_handler = {
            spec.name: [name for name in spec.deps if name not in self.deps]
            for spec in self.handlers.specs()
            if any(name not in self.deps for name in spec.deps)
        }
        if missing_by_handler:
            details = "; ".join(
                f"{handler_name}: {', '.join(names)}"
                for handler_name, names in missing_by_handler.items()
            )
            msg = f"handler 依赖未注册: {details}"
            raise ValueError(msg)

    def install_pillar(self, **kw: Any) -> None:
        """装入自定义 pillar(trace / guard / audit 等)。."""
        self.container.install(**kw)

    def install_command(self, cmd_type: type, handler: Any) -> None:
        """便捷 API — 注册 command handler。.

        调用:
            app.install_command(CancelOrder, async def h(cmd): return [send_text("ok")])
        """
        if self._command_bus is None:
            self._command_bus = CommandBus()
        self._command_bus.subscribe(cmd_type, handler)

    # ---- 生命周期 ------------------------------------------------------

    async def _on_peer_dead(self, peer_name: str, peer_host: str) -> None:
        """对端节点死亡时的回调。.

        Args:
            peer_name: 对端名称.
            peer_host: 对端主机.
        """
        logger.warning(
            "[App] peer dead callback | name=%s | host=%s",
            peer_name,
            peer_host,
        )
        # Publish event for subscribers (e.g. alarm system)
        # Get the peer config
        if self._health_monitor is not None:
            status = self._health_monitor.get_peer_status(peer_name)
            if status is not None:
                # Construct PeerDied event
                event = PeerDied(
                    peer_name=peer_name,
                    peer_host=peer_host,
                    restart_command="",  # restart command already executed inside HealthMonitor
                    phi=status.phi,
                )
                await self.bus.publish(event)

    @staticmethod
    async def _handle_peer_died_event(event: PeerDied) -> None:
        """Handle PeerDied event (for EventBus subscription).

        Note: This is an extension point. Add notification logic here if needed.
        Currently only logs; production may need:
        - Send alerts to DingTalk/email/Slack
        - Update monitoring dashboard
        - Trigger automatic failover
        """
        logger.info(
            "[App] handling PeerDied event | peer=%s | phi=%.2f",
            event.peer_name,
            event.phi,
        )

    async def start(self) -> None:
        self.validate_configuration()
        monitor_started = False
        started_sources: list[Source] = []
        try:
            if self._health_monitor is not None:
                await self._health_monitor.start()
                monitor_started = True
            for source in self.sources:
                await source.start(self.dispatch)
                started_sources.append(source)
        except BaseException:
            logger.exception("App 启动失败，回滚已启动资源")
            for source in reversed(started_sources):
                try:
                    await source.stop()
                except Exception:
                    logger.exception(
                        "source rollback failed | name=%s",
                        getattr(source, "name", "?"),
                    )
            if monitor_started and self._health_monitor is not None:
                await self._health_monitor.stop()
            raise

    async def stop(self) -> None:
        # 停止健康监控
        if self._health_monitor is not None:
            await self._health_monitor.stop()

        for src in self.sources:
            try:
                await src.stop()
            except Exception:  # ruff:ignore[blind-except] - best-effort shutdown, suppress warning
                logger.warning(
                    "source stop error | name=%s",
                    getattr(src, "name", "?"),
                )
        for name, peer in self.peers.all().items():
            try:
                await peer.stop()
            except Exception:  # ruff:ignore[blind-except] - best-effort shutdown, suppress warning
                logger.warning(
                    "peer stop error | name=%s",
                    name,
                )
        # Wait/cancel remaining fire-and-forget tasks (events emitted during dispatch).
        # Do not force cancel: let running events finish, skip tasks that haven't started.
        if self._bg_tasks:
            pending = [t for t in self._bg_tasks if not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def run(self) -> None:
        """阻塞直到收到 SIGINT/SIGTERM。."""
        await self.start()
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                # Windows 不支持 SIGTERM,忽略
                logger.debug("signal %s 不支持,跳过", getattr(sig, "name", sig))
            except AttributeError:
                # 某些旧版 asyncio 可能没有 add_signal_handler
                logger.debug("add_signal_handler 不可用,跳过")
        try:
            await stop_event.wait()
        finally:
            await self.stop()

    # ---- 主流程:Container + EventBus + Trace 集成 --------------------

    async def dispatch(self, env: Envelope) -> None:
        """分发消息的核心方法."""
        # 0. hop limit 检查
        if env.hop_count >= self.hop_limit:
            logger.warning(
                "envelope hop_count 超限,丢弃 | hop=%d | trace=%s",
                env.hop_count,
                env.trace_id,
            )
            return

        idempotency_key = self._idempotency_key(env)
        if self.idempotency_cache is not None and idempotency_key:
            if not self.idempotency_cache.claim(idempotency_key):
                logger.info("idempotency skip | key=%s", idempotency_key)
                return

        tid = await self._begin_trace(env)
        try:
            await self._dispatch_with_trace(env, tid)
        except BaseException:
            if self.idempotency_cache is not None and idempotency_key:
                self.idempotency_cache.release(idempotency_key)
            raise
        else:
            if self.idempotency_cache is not None and idempotency_key:
                self.idempotency_cache.complete(idempotency_key)
        finally:
            self._end_trace(tid)

    @staticmethod
    def _idempotency_key(env: Envelope) -> str:
        """优先使用来源系统稳定消息 ID，缺失时回退到本地 Envelope ID。"""
        if env.source is not None and env.source_msg_id:
            return f"{env.source.kind}:{env.source.name}:{env.source_msg_id}"
        return env.id

    async def _begin_trace(self, env: Envelope) -> str:
        """启动追踪并返回 trace_id.

        Args:
            env: 消息信封.

        Returns:
            trace_id: 追踪 ID.
        """
        trace_impl = self.container.trace or self.trace_store
        return trace_impl.begin(env)

    def _end_trace(self, tid: str) -> None:
        """结束追踪.

        Args:
            tid: 追踪 ID.
        """
        trace_impl = self.container.trace or self.trace_store
        trace_impl.end(tid)

    async def _dispatch_with_trace(self, env: Envelope, tid: str) -> None:
        """在 trace 上下文中执行分发逻辑."""
        trace_impl = self.container.trace or self.trace_store
        with TraceContext().use(tid):
            # 1. Guard pillar(可选)
            if not self._check_guard(env, tid):
                return

            # 2. 收集 Intent
            intents = await self._collect_intents(env)
            trace_impl.record(tid, kind="intent", intent=_dump(intents))

            # 3. 发布 IntentRaised 事件
            self._emit_intent_raised_events(intents, tid)

            # 4. 处理 RaiseCommand Intent
            intents = await self._process_raise_commands(intents, tid)

            # 5. 实际 fan-out
            result = await self._apply_intents_and_record(intents, tid, trace_impl)

            # 6. 发布 MessageDelivered 事件
            self._emit_message_delivered_events(result, tid)

            logger.debug(
                "dispatch 结束 | type=%s | intents=%d | sent=%d | failed=%d",
                env.type,
                len(intents),
                result.succeeded,
                result.failed,
            )

    def _check_guard(self, env: Envelope, tid: str) -> bool:
        """检查 guard pillar,返回是否通过.

        Args:
            env: 消息信封.
            tid: 追踪 ID.

        Returns:
            是否通过 guard 检查.
        """
        guard = self.container.guard
        if guard is not None:
            ok, reason = guard.check(env)
            if not ok:
                logger.info("guard rejected | %s | reason=%s", tid, reason)
                return False
        return True

    async def _collect_intents(self, env: Envelope) -> list[Intent]:
        """收集所有匹配的 Intent.

        Args:
            env: 消息信封.

        Returns:
            匹配的 Intent 列表.
        """
        return await self.handlers.collect_intents(
            env,
            peers=self.peers,
            deps=self.deps,
            topic_router=self.container.topic,
            workflow=self.container.workflow,
            classifier=self.container.classifier,
            hop_limit=self.hop_limit,
        )

    def _emit_intent_raised_events(self, intents: list[Intent], tid: str) -> None:
        """发布 IntentRaised 事件."""
        for intent in intents:
            self._emit(IntentRaised(intent=intent, trace_id=tid))

    async def _process_raise_commands(self, intents: list[Intent], tid: str) -> list[Intent]:
        """处理 RaiseCommand Intent,转换为其他 Intent.

        Args:
            intents: Intent 列表.
            tid: 追踪 ID.

        Returns:
            扩展后的 Intent 列表(包含从 CommandBus 产生的额外 Intent).
        """
        if self._command_bus is None:
            self._command_bus = CommandBus()
        executable: list[Intent] = []
        for intent in intents:
            if intent.kind != "raise_command":
                executable.append(intent)
                continue
            cmd = intent.payload.get("command") if intent.payload else None
            if cmd is None:
                msg = "raise_command Intent 缺少 command"
                raise ValueError(msg)
            produced = await self._command_bus.dispatch(cmd)
            if produced:
                executable.extend(produced)
            self._emit(
                CommandRaised(
                    command_kind=getattr(cmd, "kind", type(cmd).__name__),
                    trace_id=tid,
                )
            )
        return executable

    async def _apply_intents_and_record(
        self, intents: list[Intent], tid: str, trace_impl: Any
    ) -> Any:
        """应用 Intent 并记录追踪.

        Args:
            intents: Intent 列表.
            tid: 追踪 ID.
            trace_impl: 追踪实现.

        Returns:
            应用结果.
        """
        sender_module = sys.modules.get("corepkg.runtime.sender")
        apply = getattr(sender_module, "apply_intents", apply_intents)
        result = await apply(
            intents,
            peers=self.peers,
            default_targets=(),
            use_anyio=self.use_anyio,
            circuit_breakers=self._circuit_breakers,
            retry_config=self._retry_config,
        )
        trace_impl.record(
            tid,
            kind="send_result",
            result={
                "succeeded": result.succeeded,
                "failed": result.failed,
                "errors": result.errors,
            },
        )
        return result

    def _emit_message_delivered_events(self, result: Any, tid: str) -> None:
        """按逐 Intent 执行明细发布 MessageDelivered 事件。"""
        for delivery in result.deliveries:
            intent = delivery.intent
            if intent.target is None:
                continue
            self._emit(
                MessageDelivered(
                    target_kind=intent.target.kind,
                    target_name=intent.target.name,
                    intent_kind=intent.kind,
                    intent_id=intent.env_id,
                    success=delivery.success,
                    error=delivery.error,
                    trace_id=tid,
                )
            )

    def _emit(self, event: Any) -> None:
        """包装 bus.dispatch,收集 background task 供 App.stop() 统一 cancel。.

        EventBus.dispatch() 返回 create_task;若不持有,App.stop() 没法等/cancel,
        task 会在循环关闭时被丢弃,造成 event 实际未送达订阅者的"幽灵丢失"。
        """
        task = self.bus.dispatch(event)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    @classmethod
    def from_yaml(cls, path: str) -> App:
        """从 YAML 配置文件加载 App。.

        Args:
            path: YAML 配置文件路径.

        Returns:
            App: 配置的 App 实例.
        """
        loader = importlib.import_module("app.config_loader")
        return loader.load_app_from_yaml(path)  # type: ignore[no-any-return]


App = _App


__all__ = ["App"]
