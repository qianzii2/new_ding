# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器实现, 由 ``app.__init__`` 重新导出.."""

from __future__ import annotations

import asyncio
import importlib
import os
import signal
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from app._msgspec_serializer import _dump
from corepkg.contracts.commands import (
    CommandBus,
    CommandRaised,
)
from corepkg.crosscutting.pillar import Container

# 条件导入, 放在文件顶部以满足 Ruff RUF025 规则检查
from corepkg.crosscutting.pillars.otel_trace import (
    OTelTracePillar,
    bootstrap_telemetry,
)
from corepkg.crosscutting.pillars.rate_limit import (
    SlidingWindowRateLimiter as _DefaultRateLimiter,
)
from corepkg.crosscutting.pillars.token_bucket import (
    TokenBucketRateLimiter as _TokenBucketRateLimiter,
)
from corepkg.crosscutting.pillars.topic_router import (
    TopicRouterPillar as _DefaultTopicRouter,
)
from corepkg.crosscutting.router import RegexClassifier
from corepkg.crosscutting.trace_store import TraceStore
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import (
    AuditLogRaised,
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
from corepkg.runtime.resilience import (
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    RetryConfig,
)
from corepkg.runtime.sender import apply_intents
from corepkg.runtime.trace import TraceContext

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.source import Source

from corepkg.contracts.intent import AnyIntent, Intent, RaiseCommandIntent, stamp_intent

logger = get_logger(__name__)


# =============================================================================
# AppConfig - 配置分组, 简化 App 构造函数
# =============================================================================


@dataclass
class PillarsConfig:
    """Pillar 相关配置分组."""

    use_topic_router: bool = True
    use_rate_limit: bool = True
    rate_limit_kind: str = "sliding_window"
    rate_limit_max_per_minute: int = 30
    use_otel_trace: bool = True
    otel_service_name: str = "new_ding"
    otlp_endpoint: str | None = None
    use_idempotency: bool = True
    use_router_hook: bool = False
    router_threshold: float = 0.7


@dataclass
class ResilienceConfig:
    """Resilience 相关配置分组."""

    enabled: bool = True
    circuit_failure_threshold: int = 5
    circuit_recovery_timeout: float = 30.0
    retry_max_attempts: int = 3
    retry_base_delay: float = 1.0


@dataclass
class LoggingConfig:
    """日志相关配置分组."""

    console_level: str = "INFO"
    file_level: str = "DEBUG"
    sample_rate: float = 1.0
    always_keep_errors: bool = True
    use_json_logging: bool = False


@dataclass
class HealthConfig:
    """健康监控相关配置."""

    enabled: bool = False
    config: HealthMonitorConfig | None = None
    peers: list[PeerHealthConfig] = field(default_factory=list)


@dataclass
class AuditConfig:
    """审计日志配置.

    - enabled=False: 不订阅 AuditLogRaised 事件 (audit_log 仍 succeeded=1
      但不会有任何落盘,仅 sender 路径会打 warning)
    - enabled=True: 默认装上 ``AuditFileSink``, 事件按日期切 JSONL 文件
    """

    enabled: bool = True
    sink_dir: str = "./logs/audit"


@dataclass
class AppConfig:
    """App 配置统一入口.

    使用示例::

        config = AppConfig(
            pillars=PillarsConfig(use_otel_trace=True, otlp_endpoint="http://otel:4317"),
            resilience=ResilienceConfig(retry_max_attempts=5),
            logging=LoggingConfig(console_level="DEBUG"),
            audit=AuditConfig(sink_dir="/var/log/new_ding/audit"),
        )
        app = App.from_config(config)

    所有字段都有默认值, App() 等价于 App(config=AppConfig()).
    """

    pillars: PillarsConfig = field(default_factory=PillarsConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    health: HealthConfig = field(default_factory=HealthConfig)
    audit: AuditConfig = field(default_factory=AuditConfig)

    use_anyio: bool = False
    hop_limit: int = 5


class AppLifecycle(Enum):
    STARTING = 1
    READY = 2
    STOPPING = 3
    STOPPED = 4

    def __repr__(self) -> str:
        return self.name


class _App:
    """应用容器, 编排 source + peer + handler + deps.."""

    def __init__(
        self,
        *,
        use_topic_router: bool = True,
        use_rate_limit: bool = True,
        rate_limit_kind: str = "sliding_window",
        rate_limit_max_per_minute: int = 30,
        use_otel_trace: bool = True,
        otel_service_name: str = "new_ding",
        otlp_endpoint: str | None = None,
        use_idempotency: bool = True,
        use_anyio: bool = False,
        use_router_hook: bool = False,  # 默认关闭, 显式开启以启用 LLM 意图分类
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
        # hop_limit: 控制消息递归深度, 防止循环路由
        hop_limit: int = 5,
        # 日志配置
        log_console_level: str = "INFO",
        log_file_level: str = "DEBUG",
        log_sample_rate: float = 1.0,
        log_always_keep_errors: bool = True,
        use_json_logging: bool = False,
        # 审计配置 (默认开启,JSONL 文件 sink 到 ./logs/audit)
        use_audit_sink: bool = True,
        audit_sink_dir: str = "./logs/audit",
    ) -> None:
        self.use_anyio = use_anyio
        self.hop_limit = hop_limit
        self.bus = EventBus()
        # 日志配置
        self._log_config = {
            "console_level": log_console_level,
            "file_level": log_file_level,
            "sample_rate": log_sample_rate,
            "always_keep_errors": log_always_keep_errors,
            "use_json_logging": use_json_logging,
        }
        # 采样配置传递给 TraceStore
        self.trace_store = TraceStore(
            sample_rate=log_sample_rate,
            always_keep_errors=log_always_keep_errors,
        )
        # 关键: 把 ``App._emit`` 注入 ``HandlerGroup``, 让 handler 抛错时
        # 发出的 ``HandlerFailed`` 事件**走 App 统一的任务生命周期跟踪**,
        # 而不是直接 ``bus.dispatch`` (那条路绕过 ``_stopped`` 守卫和
        # ``_bg_tasks`` 集合, stop 后仍能 ``asyncio.create_task`` 出来
        # fire-and-forget 事件, 触发 GC 警告 + 审计订阅方丢失告警).
        self.container = Container(bus=self.bus)
        # post-init: 把 ``App._emit`` 注入 ``HandlerGroup`` 走 :meth:`Container.set_dispatch_evt`
        # 的公开 API, 替代直接戳 ``handlers._dispatch_evt = ...`` 这种破窗写法.
        # 历史注记: 早期实现曾在 Container 上戳私有属性 ``container.classifier = ...``,
        # 导致后续 invariant / audit hook 失效; 现在统一走 Container 公开 API.
        self.container.set_dispatch_evt(self._emit)
        # 兼容 alias: 测试 / handler 代码库大量使用 ``app.peers`` / ``app.handlers`` /
        # ``app.deps`` 的短名; 真实组件归属在 :attr:`App.container`. 这三个 alias
        # 保留以避免破坏所有调用方, 但内部新代码应走 :attr:`App.container`.
        self.peers = self.container.peers
        self.sources: list[Source] = []
        self.handlers = self.container.handlers
        self.deps = self.container.deps
        self._command_bus: CommandBus | None = None
        # 后台 fire-and-forget task 集合 (EventBus.dispatch 创建);
        # App.stop() 时统一 cancel, 避免 task 跨生命周期泄漏.
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        # App.stop() 完成后置 True; 之后 _emit 直接丢弃, 防止 task 跨循环生命周期泄漏.
        # App.start() 会重新置回 False, 允许 stop -> start 循环.
        self._stopped: bool = False
        # 细粒度生命周期状态,供外部 watchdog 探测使用.
        self._lifecycle: AppLifecycle = AppLifecycle.STOPPED
        # resilience 配置 (即使 use_resilience=False 也初始化为 None)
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
                lifecycle_getter=lambda: self._lifecycle,
                bus=self.bus,  # 桥接 EventBus → SSE 端点
            )
            # 订阅健康检查事件 (EventBus.subscribe 不去重;
            # config_loader 不再重复订阅, 见 _install_health_monitor 的
            # self.bus.subscriber_count (PeerDied) 检查).
            self.bus.subscribe(PeerDied, self._handle_peer_died_event)
        if use_router_hook:
            # 走 install() 而不是直接 setattr; 白名单在 corepkg.crosscutting.pillar.Container
            # 显式列了 classifier (与 _ALLOWED_PILLARS 对齐), 任何后续 __setattr__ 上的
            # invariant / audit hook 在这里与业务方一致生效 -- 历史教训: 之前 setattr
            # container.classifier 是把 Container 自身当成了第一个破窗者, 与
            # ``install(_ALLOWED_PILLARS)`` 收紧动机背道而驰.
            self.container.install(
                classifier=RegexClassifier(threshold=router_threshold),
            )
        if use_topic_router:
            self.container.install(topic=_DefaultTopicRouter())
        if use_rate_limit:
            if rate_limit_kind == "token_bucket":
                self.container.install(
                    guard=_TokenBucketRateLimiter(rate=0.5, capacity=rate_limit_max_per_minute),
                )
            else:
                self.container.install(
                    guard=_DefaultRateLimiter(max_per_minute=rate_limit_max_per_minute),
                )
        if use_otel_trace:
            # 显式在 App 构造期 bootstrap (传入 otlp_endpoint 时),
            # 替代旧 OTelTracePillar 在 __init__ 里偷偷设全局 provider 的副作用.
            if otlp_endpoint is not None or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1":
                bootstrap_telemetry(
                    service_name=otel_service_name,
                    otlp_endpoint=otlp_endpoint,
                    sample_rate=log_sample_rate,
                )
            self.container.install(
                trace=OTelTracePillar(
                    service_name=otel_service_name,
                    otlp_endpoint=otlp_endpoint,
                    sample_rate=log_sample_rate,
                    always_keep_errors=log_always_keep_errors,
                ),
            )
        if use_idempotency:
            self.idempotency_cache: InMemoryIdempotencyCache | None = InMemoryIdempotencyCache()
        else:
            self.idempotency_cache = None

        # 审计 sink: 默认启用 JSONL 文件落盘
        # sink 在 App 整个生命周期常驻,无需 stop — aiofiles append-only,
        # 进程退出时关闭 OS fd 由 GC 兜底.
        self._audit_sink = None
        if use_audit_sink:
            # 延迟 import: 避免 audit 在所有路径上都强制 IO 依赖
            from adapters.audit.file_sink import AuditFileSink

            self._audit_sink = AuditFileSink(audit_sink_dir)
            self.bus.subscribe(AuditLogRaised, self._audit_sink.on_audit)
            logger.info("audit sink installed | dir=%s", audit_sink_dir)

    @classmethod
    def from_config(cls, config: AppConfig) -> _App:
        """从 AppConfig 创建 App.

        这是推荐的创建方式, 比直接传 20+ 参数更清晰::

            config = AppConfig(
                pillars=PillarsConfig(use_otel_trace=True, otlp_endpoint="http://otel:4317"),
                resilience=ResilienceConfig(retry_max_attempts=5),
            )
            app = App.from_config(config)

        Args:
            config: AppConfig 实例.

        Returns:
            App: 配置好的 App 实例.
        """
        pillars = config.pillars
        resilience = config.resilience
        logging = config.logging
        health = config.health
        audit = config.audit

        return cls(
            # Pillars
            use_topic_router=pillars.use_topic_router,
            use_rate_limit=pillars.use_rate_limit,
            rate_limit_kind=pillars.rate_limit_kind,
            rate_limit_max_per_minute=pillars.rate_limit_max_per_minute,
            use_otel_trace=pillars.use_otel_trace,
            otel_service_name=pillars.otel_service_name,
            otlp_endpoint=pillars.otlp_endpoint,
            use_idempotency=pillars.use_idempotency,
            use_router_hook=pillars.use_router_hook,
            router_threshold=pillars.router_threshold,
            # Resilience
            use_resilience=resilience.enabled,
            circuit_failure_threshold=resilience.circuit_failure_threshold,
            circuit_recovery_timeout=resilience.circuit_recovery_timeout,
            retry_max_attempts=resilience.retry_max_attempts,
            retry_base_delay=resilience.retry_base_delay,
            # Health
            use_health_monitor=health.enabled,
            health_config=health.config,
            health_peers=health.peers,
            # Audit
            use_audit_sink=audit.enabled,
            audit_sink_dir=audit.sink_dir,
            # Core
            use_anyio=config.use_anyio,
            hop_limit=config.hop_limit,
            # Logging
            log_console_level=logging.console_level,
            log_file_level=logging.file_level,
            log_sample_rate=logging.sample_rate,
            log_always_keep_errors=logging.always_keep_errors,
            use_json_logging=logging.use_json_logging,
        )

    def register_source(self, source: Source) -> None:
        """注册 source.

        Args:
            source: 要注册的 Source 实例.
        """
        self.sources.append(source)

    # ---- 兼容旧 API (redirect 到 container) ----------------------------

    def register_peer(self, peer: Any) -> None:
        """注册 peer.

        Args:
            peer: 要注册的 Peer 实例.
        """
        self.peers.register(peer)

    def register_dep(self, **deps: Any) -> None:
        """注册依赖.

        默认策略: ``name`` 已存在则 ``ValueError`` 启动期精确报错, 避免
        静默覆盖导致 handler 行为漂移.YAML / programmatic API 走同一条路径,
        行为不再分叉.

        Args:
            **deps: 依赖名到实例的映射.

        Raises:
            ValueError: 同名 dep 已存在.
        """
        for key, value in deps.items():
            if key in self.deps:
                msg = f"dep {key!r} 已存在; 覆盖需要显式调用 ``force=True``"
                raise ValueError(msg)
            self.deps[key] = value

    def register_dep_force(self, **deps: Any) -> None:
        """强制覆盖注册依赖.

        等价于先 ``del self.deps[name]`` 再 ``register_dep(name=...)``, 用于动态
        reload 或测试场景.生产路径应避免使用, 优先重构 YAML.

        Args:
            **deps: 依赖名到实例的映射.
        """
        for key, value in deps.items():
            self.deps[key] = value
        if deps:
            logger.warning("register_dep_force 覆盖了 %d 个依赖", len(deps))

    def register_handler(self, obj: Any) -> HandlerSpec:
        """注册 handler.

        Args:
            obj: handler 函数或类.

        Returns:
            HandlerSpec: handler 规范.
        """
        spec = spec_from(obj)
        self.handlers.add(obj)
        return spec

    def validate_configuration(self) -> None:
        """在启动前验证所有 handler 依赖均已注册.

        Raises:
            ValueError: 有 handler 声明了未注册的 dep.
        """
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
        """装入自定义 pillar (trace / guard / audit 等).."""
        self.container.install(**kw)

    def install_command(self, cmd_type: type, handler: Any) -> None:
        """便捷 API, 注册 command handler.

        调用示例(``YourCommand`` 是你继承 ``corepkg.contracts.commands.Command``
        的真实命令类型; ``corepkg`` 自带的 ``CancelOrder`` / ``SwapOnCall`` 仅
        作为 ``CommandBus`` 的骨架参考, 业务方通常在 ``features/`` 中定义自己的
        命令类型)::

            async def handle_cancel(cmd: YourCommand) -> list[Intent]:
                return [send_text("cancelled", ...)]


            app.install_command(YourCommand, handle_cancel)

        .. note::
            建议在 ``App.start()`` 之前调用. 在 App 已运行时调用时,
            新注册的 handler 只会处理之后收到的消息, 不会回溯已处理的消息.
        """
        # 运行时警告: 在 App 运行后调用时提示行为边界
        if self._lifecycle not in {AppLifecycle.STOPPED, AppLifecycle.STARTING}:
            logger.warning(
                "install_command 在 App 运行中调用 (lifecycle=%s); "
                "新 handler 只处理之后收到的消息, 不会回溯已处理的消息",
                self._lifecycle.name,
            )
        if self._command_bus is None:
            self._command_bus = CommandBus()
        self._command_bus.subscribe(cmd_type, handler)

    # ---- 健康监控 (设计缺位修复: 之前 config_loader 戳私有属性) ----

    def configure_health_monitor(
        self,
        config: HealthMonitorConfig,
        peers: list[PeerHealthConfig],
        lifecycle_getter: Callable[[], Any] | None = None,
    ) -> None:
        """运行时配置健康监控 (供 config_loader 调用, 替代戳私有属性).

        与 ``__init__`` 时 ``use_health_monitor=True`` 的区别:
        - 本方法允许 ``App.__init__`` 时 ``use_health_monitor=False``, 但 YAML
          显式启用监控;
        - 已经订阅过 ``PeerDied`` 则跳过, 避免重复订阅导致 handler 双触发.

        Args:
            config: 健康监控配置 (含 self_node_id / health_port / phi_threshold).
            peers: 对端列表.
            lifecycle_getter: 返回 App 当前 lifecycle 枚举值的无参回调,
                用于 /health/ready 探测; 缺省时该端点恒返 200(向后兼容).
        """
        if self._health_monitor is not None:
            # 已经在 __init__ 配置过 (use_health_monitor=True),
            # 跳过以保证监控器单例.
            return
        monitor = HealthMonitor(
            config=config,
            peers=peers,
            on_dead=self._on_peer_dead,
            lifecycle_getter=lifecycle_getter or (lambda: self._lifecycle),
            bus=self.bus,  # 桥接 EventBus → SSE 端点 (PR #2 monitoring SSE)
        )
        self._health_monitor = monitor
        if self.bus.subscriber_count(PeerDied) == 0:
            self.bus.subscribe(PeerDied, self._handle_peer_died_event)

    @property
    def event_stream_url(self) -> str | None:
        """SSE 事件流 URL, monitoring 客户端连接此端点消费结构化事件.

        Returns:
            str | None: 形如 ``http://0.0.0.0:8080/_monitoring/events``;
                健康监控未启用 (use_health_monitor=False) 时返回 ``None``.

        Notes:
            - URL 的 host 部分由 health_config.health_port 决定 (与 /health 同端口),
              实际部署时通过反向代理 (nginx/traefik) 暴露给 monitoring.
            - 默认端口是 8080, 与旧 /health 行为一致, 部署迁移零成本.
            - 历史日志 parse 路径仍可作为 fallback, 见
              :class:`monitoring.data_collector.DataCollector.consume_sse_events`.
        """
        if self._health_monitor is None:
            return None
        port = self._health_monitor.config.health_port
        return f"http://0.0.0.0:{port}{self._health_monitor.sse_endpoint}"

    # ---- 生命周期 ------------------------------------------------------

    async def start(self) -> None:
        """启动 App: 校验配置, 启动健康监控与所有 source.

        幂等: 已处于 READY 状态时直接返回, 避免重复启动副作用.
        ``App.stop()`` 后再次 ``start()`` 是被支持的, ``_stopped`` 和 ``_lifecycle``
        都会在 start 时被正确复位.

        Raises:
            RuntimeError: 启动过程中 source / health monitor 回滚也失败,
                引发嵌套故障; 这是 "启动失败 + rollback 也失败" 的兜底异常,
                比静默更利于诊断.
            BaseException: 启动失败时向上传播原始异常.
        """
        # 已在 READY 状态时直接返回, 避免重复启动
        if self._lifecycle == AppLifecycle.READY:
            logger.info("App 已在 READY 状态, 跳过 start")
            return

        self._stopped = False
        self._lifecycle = AppLifecycle.STARTING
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
            logger.exception("App 启动失败, 回滚已启动资源")
            failed_rollbacks: list[str] = []
            for source in reversed(started_sources):
                try:
                    await source.stop()
                except Exception:
                    logger.exception(
                        "source rollback failed | name=%s",
                        getattr(source, "name", "?"),
                    )
                    failed_rollbacks.append(getattr(source, "name", "?"))
            if monitor_started and self._health_monitor is not None:
                try:
                    await self._health_monitor.stop()
                except Exception:
                    logger.exception("health monitor rollback failed")
                    failed_rollbacks.append("health_monitor")
            if failed_rollbacks:
                msg = f"App 启动失败, 回滚过程也失败: {', '.join(failed_rollbacks)}"
                raise RuntimeError(msg) from None
            raise
        self._lifecycle = AppLifecycle.READY

    async def stop(self) -> None:
        """停止 App: 取消后台 task, 关停 source / peer / 健康监控.

        调用后 ``_stopped`` 置 True, ``dispatch`` 会拒收新 envelope.
        仍允许 ``start()`` 重新启动 (``_stopped`` 在 start 时复位).
        """
        # 标记已停止, _emit 之后再调用直接丢弃, 避免产生游离 task.
        self._stopped = True
        # STOPPING: stop() 被调用瞬间立即变 STOPPING(不等清理完成),
        # 让 watchdog /health/ready 立刻返回 503,避免探测窗口内的静默拒绝.
        self._lifecycle = AppLifecycle.STOPPING
        # 停止健康监控
        if self._health_monitor is not None:
            await self._health_monitor.stop()

        for src in self.sources:
            try:
                await src.stop()
            except Exception:
                logger.warning(
                    "source stop error | name=%s",
                    getattr(src, "name", "?"),
                )
        for name, peer in self.peers.all().items():
            try:
                await peer.stop()
            except Exception:
                logger.warning(
                    "peer stop error | name=%s",
                    name,
                )
        # 等待/取消剩余的 fire-and-forget task (dispatch 过程中产生的事件).
        # 不强制取消: 让运行中的事件自然结束, 跳过尚未启动的 task.
        if self._bg_tasks:
            pending = [t for t in self._bg_tasks if not t.done()]
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        # 全部清理完成后才标记 STOPPED,此时 /health/ready 仍可响应(事件循环还活着),
        # 但 watchdog 可通过 /health/live 判断进程是否还在.
        self._lifecycle = AppLifecycle.STOPPED

    async def run(self) -> None:
        """阻塞直到收到 SIGINT/SIGTERM.."""
        await self.start()
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                # Windows 不支持 add_signal_handler (SIGTERM);
                # POSIX 上若信号被禁用也会触发.
                # 注意: Windows 下 SIGTERM 等价于 no-op, 必须用 Ctrl-C 触停.
                logger.warning(
                    "signal %s 不支持, App.run() 无法被 SIGTERM 优雅终止; "
                    "请使用 SIGINT(Ctrl-C) 或直接 kill -SIGINT",
                    getattr(sig, "name", sig),
                )
            except AttributeError:
                logger.debug("add_signal_handler 不可用, 跳过")
        try:
            await stop_event.wait()
        finally:
            await self.stop()

    # ---- 主流程: Container + EventBus + Trace 集成 --------------------

    async def dispatch(self, env: Envelope) -> None:
        """分发消息的核心方法.

        Raises:
            RuntimeError: App 已 ``stop()``, 拒绝处理新 envelope.
                早期的实现上, ``_emit`` 之后丢弃事件, 但 ``dispatch`` 仍
                会执行整条 ``_dispatch_with_trace``, 继续向已关停的 peer
                发消息; 现在第一时间拒收, 行为更可控.
            BaseException: 处理过程中发生错误时.
        """
        if self._stopped:
            msg = (
                "App 已 stop, 拒绝 dispatch; 仍可调用 App.start() 重启."
                "若希望忽略已 stop 的派发, 请在调用方判断 app._stopped."
            )
            raise RuntimeError(msg)

        # 0. hop limit 检查
        if env.hop_count >= self.hop_limit:
            logger.warning(
                "envelope hop_count 超限, 丢弃 | hop=%d | trace=%s",
                env.hop_count,
                env.trace_id,
            )
            return

        idempotency_key = self._idempotency_key(env)
        if (
            self.idempotency_cache is not None
            and idempotency_key
            and not self.idempotency_cache.claim(idempotency_key)
        ):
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
        """生成幂等键.

        优先使用来源系统稳定消息 ID, 缺失时回退到本地 Envelope ID.

        Returns:
            str: 形如 ``{source.kind}:{source.name}:{source_msg_id}`` 或 ``env.id``.
        """
        if env.source is not None and env.source_msg_id:
            return f"{env.source.kind}:{env.source.name}:{env.source_msg_id}"
        return env.id

    async def _begin_trace(self, env: Envelope) -> str:
        """启动追踪并返回 trace_id.

        Args:
            env: 消息信封.

        Returns:
            trace_id: 追踪 ID. 永不为 None -- 实现方若返回 None, 退回到
            ``env.id`` (避免 TraceContext.use(None) 污染 ContextVar).
        """
        trace_impl = self.container.trace or self.trace_store
        tid = trace_impl.begin(env)
        if not tid:
            # 防御: 任何 trace 实现返回 falsy 都视为脏. 退到 env.id.
            tid = env.id
        return tid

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
            # 1. Guard pillar (可选)
            if not self._check_guard(env, tid):
                return

            # 2. 收集 Intent
            raw_intents = await self._collect_intents(env)
            trace_impl.record(tid, kind="intent", intent=_dump(raw_intents))

            # 3. 发布原始 Intent 的 IntentRaised 事件 (含 raise_command)
            self._emit_intent_raised_events(raw_intents, tid)

            # 4. 处理 RaiseCommand Intent → CommandBus → 产出额外 Intent
            intents, raised_intents = await self._process_raise_commands(
                raw_intents,
                tid,
                env_id=env.id,
            )
            # 4b. 同步发布 CommandBus 派生 Intent 的 IntentRaised,
            #     保持 "每个被 fan-out 的 Intent 都先经过 IntentRaised" 的语义.
            self._emit_intent_raised_events(raised_intents, tid)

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

    def _check_guard(self, env: Envelope, tid: str = "") -> bool:
        """检查 guard pillar, 返回是否通过.

        Args:
            env: 消息信封.
            tid: 追踪 ID, 用于日志关联 (允许空字符串, 表示无 trace 上下文).

        Returns:
            是否通过 guard 检查.
        """
        guard = self.container.guard
        if guard is not None:
            ok, reason = guard.check(env)
            if not ok:
                logger.info(
                    "guard rejected | trace_id=%s | reason=%s",
                    tid,
                    reason,
                )
                return False
        return True

    async def _collect_intents(self, env: Envelope) -> list[AnyIntent]:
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

    def _emit_intent_raised_events(self, intents: list[AnyIntent], tid: str) -> None:
        """发布 IntentRaised 事件."""
        for intent in intents:
            self._emit(IntentRaised(intent=intent, trace_id=tid))

    async def _process_raise_commands(
        self,
        intents: Sequence[Intent],
        tid: str,
        *,
        env_id: str,
    ) -> tuple[list[AnyIntent], list[AnyIntent]]:
        """处理 RaiseCommand Intent, 转换为其他 Intent.

        Args:
            intents: Intent 列表.
            tid: 追踪 ID.
            env_id: 上游 envelope.id, 用于给 CommandBus 派生的 Intent 注入 env_id.

        Returns:
            (executable, raised): 其中 ``executable`` 是要被 fan-out 的 Intent
            (原 non-raise_command + CommandBus 产出); ``raised`` 是 CommandBus
            派生出来的 Intent, 需要再走一遍 IntentRaised 发布, 保持事件对称性.

        Raises:
            ValueError: raise_command Intent 缺少 ``command`` 字段.
        """
        if self._command_bus is None:
            self._command_bus = CommandBus()
        executable: list[AnyIntent] = []
        raised: list[AnyIntent] = []
        for intent in intents:
            if intent.kind != "raise_command":
                executable.append(intent)  # type: ignore[arg-type]
                continue
            if not isinstance(intent, RaiseCommandIntent):
                continue
            cmd = intent.payload.get("command") if intent.payload else None
            if cmd is None:
                msg = "raise_command Intent 缺少 command"
                raise ValueError(msg)
            produced = await self._command_bus.dispatch(cmd)
            if produced:
                # 注: CommandBus 派生的 Intent 没有走 corepkg.runtime.matching 的 stamp 链路,
                #    stamp 只在 handler 链路 (spec_from -> collect_intents) 注入 env_id/trace_id.
                #    这里手工回填, 否则:
                #    - MessageDelivered.intent_id 是空串, 事件溯源无法关联 envelope
                #    - apply_intents 后续若按 env_id 排重, 会把派生 Intent 误判为新消息
                # frozen=True 不允许直接赋值, 用 msgspec.structs.replace 构造新实例.
                stamped: list[AnyIntent] = [  # type: ignore[assignment]
                    stamp_intent(p, env_id=env_id, trace_id=tid)
                    for p in produced  # type: ignore[misc]
                ]
                executable.extend(stamped)  # type: ignore[arg-type]
                raised.extend(stamped)  # type: ignore[arg-type]
            self._emit(
                CommandRaised(
                    command_kind=getattr(cmd, "kind", type(cmd).__name__),
                    trace_id=tid,
                ),
            )
        return executable, raised

    async def _apply_intents_and_record(
        self,
        intents: Sequence[AnyIntent],
        tid: str,
        trace_impl: Any,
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
        # 允许测试通过 ``corepkg.runtime.sender.apply_intents = fake`` 注入替身;
        # 拿不到模块或属性时退回默认实现, 不影响生产路径.
        #
        # 替身合约: 必须返回 ``SendResult`` 形态, 含 ``succeeded / failed / errors / deliveries``
        # 四个字段; 这是 ``_emit_message_delivered_events`` 消费的契约. 缺口任一字段
        # 会让 ``MessageDelivered`` 事件失语. 改动合约请同步更新 ``corepkg.runtime.sender``
        # 的 SentResult dataclass 与本注释.
        apply = getattr(sender_module, "apply_intents", apply_intents)
        result = await apply(
            intents,
            peers=self.peers,
            default_targets=(),
            use_anyio=self.use_anyio,
            circuit_breakers=self._circuit_breakers,
            retry_config=self._retry_config,
            bus=self.bus,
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
        """按逐 Intent 执行明细发布 MessageDelivered 事件.

        无 target 的 Intent (audit / remember / raise_command 等) 不发
        MessageDelivered, 因为该事件的 target_kind / target_name 字段
        是必填的; 这类非发送型 Intent 由 trace record 中的
        ``send_result`` + ``intent`` 记录兜底, 订阅方可在 trace 通道对账.
        """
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
                ),
            )

    def _emit(self, event: Any) -> None:
        """包装 bus.dispatch, 收集 background task 供 App.stop () 统一 cancel..

        EventBus.dispatch () 返回 create_task; 若不持有, App.stop () 没法等 / cancel,
        task 会在循环关闭时被丢弃, 造成 event 实际未送达订阅者的 "幽灵丢失".

        App.stop () 完成后 _stopped=True, 后续 _emit 直接丢弃 (防止停机后外部
        残留回调仍往已关闭总线塞 task, 造成循环关闭期 GC 警告).
        """
        if self._stopped:
            logger.debug(
                "drop event after stop | type=%s",
                getattr(event, "__class__", type(event)).__name__,
            )
            return
        task = self.bus.dispatch(event)
        self._bg_tasks.add(task)

        def _safe_discard(t: asyncio.Task[Any]) -> None:
            """Task 完成后安全移除, 即使 done_callback 本身抛异常也不蔓延."""
            try:
                self._bg_tasks.discard(t)
            except Exception:
                logger.debug("task cleanup discarded failed", exc_info=True)

        task.add_done_callback(_safe_discard)

    @classmethod
    def from_yaml(cls, path: str) -> App:
        """从 YAML 配置文件加载 App.

        Args:
            path: YAML 配置文件路径.

        Returns:
            App: 配置的 App 实例.
        """
        loader = importlib.import_module("app.config_loader")
        return loader.load_app_from_yaml(path)  # type: ignore[no-any-return]

    # ---- 健康监控内部回调 (保持私有) ----

    async def _on_peer_dead(self, peer_name: str, peer_host: str) -> None:
        """对端节点死亡时的回调.

        Args:
            peer_name: 对端名称.
            peer_host: 对端主机.
        """
        logger.warning(
            "[App] peer dead callback | name=%s | host=%s",
            peer_name,
            peer_host,
        )
        if self._health_monitor is not None:
            status = self._health_monitor.get_peer_status(peer_name)
            if status is not None:
                # 从 HealthMonitor 配置里回填 restart_command,
                # 避免订阅方拿到空串无法知道原本应该执行什么.
                peer_cfg = self._health_monitor.find_peer(peer_name)
                restart_command = peer_cfg.restart_command if peer_cfg else ""
                event = PeerDied(
                    peer_name=peer_name,
                    peer_host=peer_host,
                    restart_command=restart_command,
                    phi=status.phi,
                )
                await self.bus.publish(event)

    @staticmethod
    async def _handle_peer_died_event(event: PeerDied) -> None:
        """处理 PeerDied 事件 (EventBus 订阅回调).

        注: 这里是扩展点, 如需通知逻辑可在此添加.目前仅打日志;
        生产环境可能需要:
        - 推送告警到钉钉 / 邮件 / Slack
        - 更新监控面板
        - 触发自动故障切换
        """
        logger.info(
            "[App] handling PeerDied event | peer=%s | phi=%.2f",
            event.peer_name,
            event.phi,
        )


App = _App


__all__ = [
    "App",
    "AppConfig",
    "AppLifecycle",
    "AuditConfig",
    "HealthConfig",
    "LoggingConfig",
    "PillarsConfig",
    "ResilienceConfig",
]
