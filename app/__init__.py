"""App 容器 - 编排 source + peer + handler + deps。

阶段4:Container + EventBus + TraceStore 全部接入 dispatch 流程。
"""

from __future__ import annotations

import asyncio
import os
import signal
from typing import Any

import msgspec

from corepkg.contracts.commands import CommandBus
from corepkg.contracts.envelope import Envelope
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised, MessageDelivered
from corepkg.runtime.handler import HandlerSpec, spec_from
from corepkg.runtime.logging import get_logger
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import PeerRegistry
from corepkg.crosscutting.pillar import Container
from corepkg.runtime.source import Source
from corepkg.crosscutting.trace_store import TraceStore
from corepkg.contracts.intent import Intent

logger = get_logger(__name__)


class App:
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
        health_config: "HealthMonitorConfig | None" = None,
        health_peers: list["PeerHealthConfig"] | None = None,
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
            from corepkg.runtime.sender import (
                CircuitBreakerRegistry,
                CircuitBreakerConfig,
                RetryConfig,
            )
            self._circuit_breakers = CircuitBreakerRegistry(
                config=CircuitBreakerConfig(
                    failure_threshold=circuit_failure_threshold,
                    recovery_timeout=circuit_recovery_timeout,
                )
            )
            self._retry_config = RetryConfig(
                max_attempts=retry_max_attempts,
                base_delay=retry_base_delay,
            )
        # 健康监控
        self.use_health_monitor = use_health_monitor
        self._health_monitor: HealthMonitor | None = None
        if use_health_monitor:
            from corepkg.runtime.health_monitor import (
                HealthMonitor,
                HealthMonitorConfig,
                PeerHealthConfig,
                PeerDied,
            )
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
            from corepkg.crosscutting.router import RegexClassifier
            self.container.classifier = RegexClassifier(threshold=router_threshold)
        if use_topic_router:
            from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar as _DefaultTopicRouter
            self.container.install(topic=_DefaultTopicRouter())
        if use_rate_limit:
            from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter as _DefaultRateLimiter
            self.container.install(
                guard=_DefaultRateLimiter(max_per_minute=rate_limit_max_per_minute),
            )
        if use_otel_trace:
            from corepkg.crosscutting.pillars.otel_trace import (
                OTelTracePillar, bootstrap_telemetry,
            )
            # PR-18:显式在 App 构造期 bootstrap(传入 otlp_endpoint 时),
            # 替代旧 OTelTracePillar 在 __init__ 里偷偷设全局 provider 的副作用。
            if otlp_endpoint is not None or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1":
                bootstrap_telemetry(
                    service_name=otel_service_name,
                    otlp_endpoint=otlp_endpoint,
                )
            self.container.install(trace=OTelTracePillar(
                service_name=otel_service_name,
                otlp_endpoint=otlp_endpoint,
            ))
        if use_idempotency:
            from corepkg.runtime.idempotency import InMemoryIdempotencyCache
            self.idempotency_cache: InMemoryIdempotencyCache | None = (
                InMemoryIdempotencyCache()
            )
        else:
            self.idempotency_cache = None

    def register_source(self, source: Source) -> None:
        """注册 source;若 App.use_anyio=True,自动给支持 flag 的 source 注入。
        注意:StubSource/TickSource 在构造时就需要 flag,所以 App 也提供构造 helper。
        """
        self.sources.append(source)

    # ---- 兼容旧 API(redirect 到 container) ----------------------------

    def register_peer(self, peer: Any) -> None:
        self.peers.register(peer)

    def register_dep(self, **deps: Any) -> None:
        for k, v in deps.items():
            if k in self.deps:
                logger.warning("dep %s 被覆盖", k)
            self.deps[k] = v

    def register_handler(self, obj: Any) -> HandlerSpec:
        spec = spec_from(obj)
        self.handlers.add(obj)
        return spec

    def install_pillar(self, **kw: Any) -> None:
        """阶段4:装入自定义 pillar(trace / guard / audit 等)。"""
        self.container.install(**kw)

    def install_command(self, cmd_type: type, handler: Any) -> None:
        """PR-15:便捷 API — 注册 command handler。

        调用:
            app.install_command(CancelOrder, async def h(cmd): return [SendText("ok")])
        """
        if self._command_bus is None:
            from corepkg.contracts.commands import CommandBus
            self._command_bus = CommandBus()
        self._command_bus.subscribe(cmd_type, handler)

    # ---- 生命周期 ------------------------------------------------------

    async def _on_peer_dead(self, peer_name: str, peer_host: str) -> None:
        """对端节点死亡时的回调（供 HealthMonitor 调用）。"""
        logger.warning(
            "[App] peer dead callback | name=%s | host=%s",
            peer_name,
            peer_host,
        )
        # 发布事件，供订阅者（如告警系统）处理
        from corepkg.runtime.events import PeerDied
        from corepkg.runtime.health_monitor import HealthMonitorConfig, PeerHealthConfig
        # 获取该 peer 的配置
        if self._health_monitor is not None:
            status = self._health_monitor.get_peer_status(peer_name)
            if status is not None:
                config = self._health_monitor.config
                # 构造 PeerDied 事件
                event = PeerDied(
                    peer_name=peer_name,
                    peer_host=peer_host,
                    restart_command="",  # 重启命令已在 HealthMonitor 内部执行
                    phi=status.phi,
                )
                await self.bus.publish(event)

    async def _handle_peer_died_event(self, event: "PeerDied") -> None:
        """处理 PeerDied 事件（供 EventBus 订阅）。
        
        注意:此方法是扩展点。如需告警,在此方法中添加发送通知逻辑。
        当前仅记录日志,生产环境可能需要:
        - 发送告警到钉钉/邮件/Slack
        - 更新监控仪表盘
        - 触发自动故障转移
        """
        logger.info(
            "[App] handling PeerDied event | peer=%s | phi=%.2f",
            event.peer_name,
            event.phi,
        )

    async def start(self) -> None:
        # 启动健康监控
        if self._health_monitor is not None:
            await self._health_monitor.start()

        for src in self.sources:
            try:
                await src.start(self.dispatch)
            except Exception as exc:
                logger.error(
                    "source 启动失败 | name=%s | %s: %s",
                    getattr(src, "name", "?"), type(exc).__name__, exc,
                )
                raise

    async def stop(self) -> None:
        # 停止健康监控
        if self._health_monitor is not None:
            await self._health_monitor.stop()

        for src in self.sources:
            try:
                await src.stop()
            except Exception as exc:
                logger.warning(
                    "source 停止异常 | name=%s | %s: %s",
                    getattr(src, "name", "?"), type(exc).__name__, exc,
                )
        for name, peer in self.peers.all().items():
            try:
                await peer.stop()
            except Exception as exc:
                logger.warning(
                    "peer 停止异常 | name=%s | %s: %s",
                    name, type(exc).__name__, exc,
                )
        # 等/cancel 残余的 fire-and-forget task(dispatch 期间发出的 event)
        # 不强制 cancel:已经在跑的 event 跑完,没启动的就不再启动。
        if self._bg_tasks:
            pending = [t for t in self._bg_tasks if not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def run(self) -> None:
        """阻塞直到收到 SIGINT/SIGTERM。"""
        await self.start()
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                # Windows 不支持 SIGTERM,忽略
                logger.debug("signal %s 不支持,跳过", sig.name)
            except AttributeError:
                # 某些旧版 asyncio 可能没有 add_signal_handler
                logger.debug("add_signal_handler 不可用,跳过")
        try:
            await stop_event.wait()
        finally:
            await self.stop()

    # ---- 主流程:Container + EventBus + Trace 集成 --------------------

    async def dispatch(self, env: Envelope) -> None:
        if env.hop_count >= self.hop_limit:
            logger.warning(
                "envelope hop_count 超限,丢弃 | hop=%d | trace=%s",
                env.hop_count, env.trace_id,
            )
            return

        # 0. PR-7:幂等跳过(早于 trace,handler 不应重复执行)
        if self.idempotency_cache is not None and env.id:
            if self.idempotency_cache.is_seen(env.id):
                logger.info("idempotency skip | env_id=%s", env.id)
                return
            self.idempotency_cache.mark(env.id)

        # 1. trace begin(PR-6:优先 OTel,fallback TraceStore)
        trace_impl = self.container.trace or self.trace_store
        tid = trace_impl.begin(env)
        try:
            # 2. trace_id 上下文绑定(让日志带 trace)
            from corepkg.runtime.trace import TraceContext
            with TraceContext().use(tid):
                # 3. Guard pillar(可选)
                guard = self.container.guard
                if guard is not None:
                    ok, reason = guard.check(env)
                    if not ok:
                        logger.info("guard rejected | %s | reason=%s", tid, reason)
                        return

                # 4. 收集 Intent(D2 风格)
                intents = await self.handlers.collect_intents(
                    env, peers=self.peers, deps=self.deps,
                    topic_router=self.container.topic,
                    workflow=self.container.workflow,
                    classifier=self.container.classifier,
                    hop_limit=self.hop_limit,
                )
                trace_impl.record(tid, kind="intent", intent=_dump(intents))

                # 5. publish IntentRaised(给 audit 等订阅者)
                for intent in intents:
                    self._emit(IntentRaised(intent=intent, trace_id=tid))

                # RaiseCommand Intent 转 CommandBus
                from corepkg.contracts.commands import CommandRaised
                from corepkg.contracts.intent import Intent
                if self._command_bus is None:
                    from corepkg.contracts.commands import CommandBus
                    self._command_bus = CommandBus()
                bus_intents: list[Intent] = []
                for ri in intents:
                    if ri.kind != "raise_command":
                        continue
                    cmd = ri.payload.get("command") if ri.payload else None
                    if cmd is None:
                        continue
                    produced = await self._command_bus.dispatch(cmd)
                    if produced:
                        bus_intents.extend(produced)
                    self._emit(CommandRaised(
                        command_kind=getattr(cmd, "kind", type(cmd).__name__),
                        trace_id=tid,
                    ))
                intents = intents + bus_intents

                # 6. 实际 fan-out(PR-18:Intent 已在 matching._stamp 阶段注入
                # target=None 时的兜底 target,所以这里不再传 default_targets,
                # 避免错发到任意注册顺序的 handler 的 target。)
                from corepkg.runtime.sender import apply_intents
                result = await apply_intents(
                    intents,
                    peers=self.peers,
                    default_targets=(),
                    use_anyio=self.use_anyio,
                    # 阶段6:resilience
                    circuit_breakers=self._circuit_breakers,
                    retry_config=self._retry_config,
                )
                trace_impl.record(
                    tid, kind="send_result",
                    result={"succeeded": result.succeeded, "failed": result.failed,
                            "errors": result.errors},
                )

                # 7. publish MessageDelivered
                for intent in intents:
                    if intent.target is None:
                        continue
                    ok = intent.target.name not in result.errors
                    self._emit(MessageDelivered(
                        target_kind=intent.target.kind,
                        target_name=intent.target.name,
                        intent_kind=intent.kind,
                        success=ok,
                        trace_id=tid,
                    ))

                logger.debug(
                    "dispatch 结束 | type=%s | intents=%d | sent=%d | failed=%d",
                    env.type, len(intents), result.succeeded, result.failed,
                )
        finally:
            # PR-18:try/finally 保证 span/trace 必被关闭,
            # 即便 dispatch 内部抛异常也不会泄漏 OTel/TraceStore 句柄。
            trace_impl.end(tid)

    def _emit(self, event: Any) -> None:
        """包装 bus.dispatch,收集 background task 供 App.stop() 统一 cancel。

        EventBus.dispatch() 返回 create_task;若不持有,App.stop() 没法等/cancel,
        task 会在循环关闭时被丢弃,造成 event 实际未送达订阅者的"幽灵丢失"。
        """
        task = self.bus.dispatch(event)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    @classmethod
    def from_yaml(cls, path: str) -> "App":
        from app.config_loader import load_app_from_yaml
        return load_app_from_yaml(path)


def _dump(intents: list[Intent]) -> list[dict[str, Any]]:
    """PR-11:用 msgspec.to_builtins 替换 dataclasses.asdict,支持嵌套 msgspec.Struct。

    TracePillar.record(kind="intent", intent=[...]) 接收 list[dict],语义不变。
    """
    return [msgspec.to_builtins(i, enc_hook=_enc_hook) for i in intents]


# 递归深度计数器,跨调用保持状态
_depth_counter: dict[int, int] = {}


def _enc_hook(obj: Any) -> Any:
    """msgspec.to_builtins 兜底:对未知类型尝试 msgspec 编码,否则 raise。
    
    防御循环引用:通过 id(obj) 追踪已访问对象,超过 100 层递归抛出 RecursionError。
    """
    if not isinstance(obj, msgspec.Struct):
        raise NotImplementedError(f"无法编码类型: {type(obj).__name__}")
    
    # 用 id(obj) 作为 key 追踪访问路径中的对象
    obj_id = id(obj)
    # 计算当前递归深度(通过 _depth_counter 中存在的 key 数量估算)
    current_depth = len(_depth_counter)
    
    if obj_id in _depth_counter:
        raise RecursionError(
            f"检测到循环引用: {type(obj).__name__} 在路径中已出现。"
            "请检查 Intent/Envelope 结构是否存在对象环。"
        )
    
    if current_depth > 100:
        raise RecursionError(
            f"序列化深度超过 100 层,可能存在深层嵌套或循环引用。"
            f"最后处理类型: {type(obj).__name__}"
        )
    
    _depth_counter[obj_id] = current_depth + 1
    try:
        return msgspec.to_builtins(obj, enc_hook=_enc_hook)
    finally:
        # 清理计数,允许同对象在并行序列化中出现
        _depth_counter.pop(obj_id, None)


__all__ = ["App", "HandlerFailed", "IntentRaised", "MessageDelivered", "CommandRaised", "ConfigLoadError"]


# ---- 一站式重导出 -----------------------------------------------------------

from corepkg.contracts.envelope import (  # noqa: E402
    Envelope,
    MsgKind,
    SourceKind,
    SourceRef,
    Target,
)
from app.config_loader import ConfigLoadError  # noqa: E402, F401
from corepkg.runtime.handler import HandlerSpec, handler  # noqa: E402
from corepkg.contracts.intent import (  # noqa: E402
    AuditLog, Intent, Remember, SendFile, SendImage, SendText,
)
from corepkg.runtime.matching import HOP_LIMIT  # noqa: E402, F401
from corepkg.runtime.peer import Peer, PeerRegistry  # noqa: E402


def __getattr__(name: str):
    """延迟加载 Peer 实现，避免循环导入。"""
    if name in ("BotInstance", "ErpInstance", "DingtalkToken"):
        from corepkg.runtime import peer as _peer
        return getattr(_peer, name)
    raise AttributeError(f"module 'app' has no attribute {name!r}")
from corepkg.crosscutting.pillar import (  # noqa: E402
    AuditPillar, Container, DispatchPillar, GuardPillar, MatchPillar,
    SendPillar, TracePillar,
)
from corepkg.contracts.rule import (  # noqa: E402
    AllRule, AnyRule, KeywordRule, MsgKindRule, RegexRule, Rule, SourceRule, TypeRule,
)
from corepkg.runtime.sender import SendResult, Sender  # noqa: E402
from corepkg.runtime.source import Source, StubSink, StubSource  # noqa: E402
from corepkg.crosscutting.trace_store import DispatchTrace, TraceStore  # noqa: E402
from corepkg.contracts.commands import CommandRaised  # noqa: E402
