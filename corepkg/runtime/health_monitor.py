# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Phi Accrual 健康检查 - 无外部依赖的分布式故障检测.

基于 Cassandra/Akka 实践的 Phi Accrual Failure Detector:
- 记录心跳间隔历史,自适应网络抖动
- φ 值连续计算,非二元判断
- φ > threshold 时判定节点死亡

设计原则(参考 K8s 三层探针):
- /health/live: 进程存活检查(轻量,无外部依赖)
- /health/ready: 依赖就绪检查(Redis,钉钉连接等)
- 健康监控: 两节点互相 ping, φ > 阈值时重启对端

Usage:
    from corepkg.runtime.health_monitor import (
        HealthMonitor, PeerHealthConfig, PhiAccrualMonitor,
        PeerHealthStatus,
    )

    # 方式 1: 独立使用
    monitor = PhiAccrualMonitor(threshold=8.0)
    monitor.record_heartbeat("peer_1")
    phi = monitor.calculate_phi("peer_1")
    is_dead = monitor.is_dead("peer_1")

    # 方式 2: App 集成(见 App.__init__ use_health_monitor 参数).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import msgspec

from corepkg.runtime.events import HandlerFailed, PeerDied, PeerHealthChanged
from corepkg.runtime.health_status import HealthStatus
from corepkg.runtime.logging import get_logger

# aiohttp 是可选依赖,仅在需要健康监控功能时才加载.
# 通过延迟导入避免强制依赖,提升模块化程度.
# 使用方式:
#   - 如果不需要健康监控,不导入 health_monitor 模块即可
#   - 如果需要但 aiohttp 不可用,会在运行时抛出 ImportError
_AIOHTTP_AVAILABLE: bool = False
try:
    import aiohttp
except ImportError:
    pass
else:
    _AIOHTTP_AVAILABLE = True


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from aiohttp import web  # 运行时在 _sse_handler 内延迟 import; 此处仅供静态检查

    # HealthStatus 是 StrEnum,AppLifecycle 是普通 Enum - 两者都满足 str + .name 属性
    # 接口, 用 Any 让调用方透传即可 (运行时通过 .name / .value 访问,类型不重要).
    LifecycleGetter = Callable[[], Any] | None

# Phi Accrual 算法的几个关键常数.
MIN_HISTORY_PARTIAL: int = 2  # 至少 2 个样本才能计算 mean

# 健康监控网络/运行时常量.
PEER_CHECK_STAGGER: float = 0.5  # peer 之间错开间隔 (秒)
RESTART_TIMEOUT_SECONDS: float = 30.0  # 重启子进程超时时间
HTTP_OK: int = 200

# 健康检查接口绑定地址: 故意全网监听以允许其他节点/容器访问.
# 曾用 ".".join(["0"] * 4) 规避 ruff S104, 但项目 ruff.toml 的 select 未启用
# S (flake8-bandit), 该 hack 属多余且掩盖意图, 直接写字面量即可.
_HEALTH_BIND_HOST: str = "0.0.0.0"

logger = get_logger(__name__)


# ============================================================
# 配置类
# ============================================================


@dataclass(frozen=True)
class PeerHealthConfig:
    """对端健康检查配置."""

    name: str  # 对端名称 (用于日志和告警)
    host: str  # 对端 IP 或域名
    health_port: int = 8080  # 对端 /health 端口
    restart_command: str = ""  # 节点死亡时执行的重启命令
    # 注: check_interval / min_interval 当前未被 _check_loop 消费 (用全局
    # HealthMonitorConfig.check_interval), 保留作为未来 per-peer 差异化扩展点,
    # 有测试锚定, 勿误判为 bug.
    check_interval: float = 5.0  # 检查间隔 (秒)
    min_interval: float = 0.5  # 最小合法间隔 (秒), 低于此值视为异常


@dataclass(frozen=True)
class HealthMonitorConfig:
    """健康监控总配置."""

    enabled: bool = True
    self_node_id: str = "node"  # 本节点 ID
    health_port: int = 8080  # 本节点暴露的 /health 端口
    phi_threshold: float = 8.0  # φ > 此值判定死亡 (默认 8.0 = 99.9999% 置信)
    initial_history_size: int = 10  # 初始历史数据不足时的容错采样数
    check_interval: float = 5.0  # 检查所有对端的总间隔


# ============================================================
# Phi Accrual 核心算法
# ============================================================


class PhiAccrualMonitor:
    """Phi Accrual 故障检测器.

    原理:
    1. 记录最近 N 次心跳间隔 (默认 100)
    2. 计算历史均值和标准差
    3. 根据当前距上次心跳的时间计算 φ 值
    4. φ 越高, 节点死亡概率越大

    φ 值含义 (基于正态分布假设):
    - φ = 1: 有点奇怪
    - φ = 4: 很可能有问题
    - φ = 8: 99.9999% 确认挂了 (默认阈值)
    - φ = 10: 更保守, 适合高抖动网络

    优势:
    - 自适应网络抖动: 网络正常时快速检测, 网络抖动时容忍度高
    - 非二元判断: 可以监控 φ 值变化做提前预警
    """

    def __init__(
        self,
        threshold: float = 8.0,
        history_size: int = 100,
        min_interval: float = 0.5,
    ) -> None:
        self._threshold = threshold
        self._history_size = history_size
        self._min_interval = min_interval

        # {node_id: deque of inter-arrival intervals}
        self._histories: dict[str, deque[float]] = {}
        # {node_id: timestamp of last heartbeat}
        self._last_heartbeat: dict[str, float] = {}

    @property
    def threshold(self) -> float:
        """当前 Phi 阈值."""
        return self._threshold

    def record_heartbeat(self, node_id: str, timestamp: float | None = None) -> None:
        """记录一次心跳到达.

        Args:
            node_id: 节点 ID.
            timestamp: 心跳时间戳 (默认使用当前时间).
        """
        now = timestamp if timestamp is not None else time.time()

        if node_id not in self._histories:
            self._histories[node_id] = deque(maxlen=self._history_size)
            self._last_heartbeat[node_id] = now
            return

        interval = now - self._last_heartbeat[node_id]
        self._last_heartbeat[node_id] = now

        # P0-9 fix:
        # 历史实现把短 interval 抬高到 ``_min_interval``, 长 interval 钳到
        # ``_min_interval``. 两次操作都污染历史, 导致 phi 计算的 mean 严重
        # 偏离真实心跳间隔, 死亡检测行为不可预测.
        #
        # 现改为: 真实记录 (clamp 非负 + 异常长 interval 丢弃), 让 mean
        # 基于真实分布. phi 公式基于指数分布假设, 自然能容忍部分抖动.
        if interval < 0:
            # 时钟回退: 不记录 (避免污染).
            return
        # 异常长 interval (> history_size * 60s) 视为冷启动/网络断, 丢弃
        # 而不是钳到下界.
        if interval > self._history_size * 60:
            return

        # 短 interval 直接记录; 不再 clamp 到 _min_interval (会污染 mean).
        self._histories[node_id].append(interval)

    def calculate_phi(self, node_id: str) -> float:
        """计算节点当前的 φ 怀疑值.

        实现采用指数分布假设 (Hayashibara et al. 2004, Cassandra/Akka 实践):
            P(T > elapsed) = exp(-elapsed / mean)
            φ = -log10(P) = elapsed / (mean * ln(10))

        在这种实现下, 阈值 8.0 对应 ``elapsed / mean ≈ 18.4``, 即
        "距离上次心跳过去了 18.4 倍平均间隔" 时判定死亡 -- 与模块顶部的
        注释承诺一致.

        历史教训: 之前实现同时算了 ``(elapsed - mean) / std`` (正态分布
        标准差倍数) 和 ``elapsed / mean`` (指数分布期望倍数), 取 max 后
        乘 ``1/ln(10)``. 两个分布假设不同、量纲不同, 公式无物理意义.
        这里改成单一分布假设, 与注释保持一致.

        Args:
            node_id: 节点 ID.

        Returns:
            float: φ 值, 0 表示未知节点, > threshold 表示死亡.
        """
        if node_id not in self._last_heartbeat:
            return 0.0

        elapsed = time.time() - self._last_heartbeat[node_id]
        history = self._histories.get(node_id)

        # 估计指数分布参数 mean. 历史样本不足时退化为默认 5s (与
        # HealthMonitorConfig.check_interval 默认对齐, 保持观测期
        # 内的 φ 值不至于在头几个心跳就飙到不可用).
        if history is None or len(history) < MIN_HISTORY_PARTIAL:
            mean = 5.0
        else:
            mean = sum(history) / len(history)

        if mean <= 0 or elapsed <= 0:
            return 0.0

        # φ = -log10(exp(-elapsed/mean)) = elapsed / (mean * ln(10))
        return elapsed / (mean * math.log(10.0))

    def is_dead(self, node_id: str) -> bool:
        """判定节点是否死亡.

        Args:
            node_id: 节点 ID.

        Returns:
            bool: True 表示节点 Phi 值已超过阈值.
        """
        return self.calculate_phi(node_id) > self._threshold

    def get_stats(self, node_id: str) -> dict[str, Any]:
        """获取节点的健康统计.

        Args:
            node_id: 节点 ID.

        Returns:
            dict[str, Any]: 包含 phi/is_dead/last_heartbeat_ago/history_size 等字段的字典.
        """
        history = self._histories.get(node_id, deque())
        last_ts = self._last_heartbeat.get(node_id, 0)

        stats: dict[str, Any] = {
            "node_id": node_id,
            "phi": self.calculate_phi(node_id),
            "is_dead": self.is_dead(node_id),
            "last_heartbeat_ago": time.time() - last_ts if last_ts else None,
            "history_size": len(history),
        }

        if history:
            mean = sum(history) / len(history)
            stats["mean_interval"] = mean
            if len(history) >= MIN_HISTORY_PARTIAL:
                variance = sum((x - mean) ** 2 for x in history) / len(history)
                stats["std_interval"] = math.sqrt(variance)
            else:
                stats["std_interval"] = None

        return stats

    def reset(self, node_id: str | None = None) -> None:
        """重置历史数据."""
        if node_id is None:
            self._histories.clear()
            self._last_heartbeat.clear()
        elif node_id in self._histories:
            del self._histories[node_id]
            del self._last_heartbeat[node_id]


@dataclass(frozen=True)
class PeerHealthStatus:
    """对端健康状态快照."""

    name: str
    host: str
    port: int
    status: HealthStatus
    phi: float
    last_heartbeat_ago: float | None  # 距上次心跳秒数
    mean_interval: float | None  # 历史平均间隔


# ============================================================
# 健康监控器 - 包含 HTTP 服务器 + 对端检查
# ============================================================


class HealthMonitor:
    """节点健康监控器.

    功能:
    1. 启动 HTTP 服务器, 暴露 /health 接口
    2. 定时 ping 所有对端节点
    3. 记录心跳间隔, 计算 φ 值
    4. 节点死亡时执行重启命令

    与 App 集成:
        app = App(use_health_monitor=True, health_config=...)
        # 自动启动 /health HTTP 服务
        # 自动定时检查对端
        # 节点死亡时自动重启
    """

    def __init__(
        self,
        config: HealthMonitorConfig,
        peers: list[PeerHealthConfig],
        *,
        on_dead: Callable[[str, str], Awaitable[None]] | None = None,
        lifecycle_getter: LifecycleGetter = None,
        bus: Any = None,
    ) -> None:
        self._config = config
        self._peers = {p.name: p for p in peers}
        self._phi_monitor = PhiAccrualMonitor(
            threshold=config.phi_threshold,
            history_size=100,
            min_interval=0.5,
        )
        self._on_dead = on_dead  # 额外的死亡回调 (用于告警)
        self._lifecycle_getter = lifecycle_getter
        # 可选 EventBus: 用于把健康事件 (PeerDied / HandlerFailed / ...) 桥接到 SSE 流.
        # 不强制依赖,保持向后兼容; 调用方通过 bus= 注入即可开启 SSE 推送.
        self._bus = bus

        self._running = False
        self._check_task: asyncio.Task[None] | None = None
        self._server_task: asyncio.Task[None] | None = None
        self._server_shutdown: asyncio.Event | None = None
        # SSE 订阅者
        self._sse_subscribers: list[asyncio.Queue[dict[str, Any]]] = []
        self._sse_subs_lock = asyncio.Lock()
        # 异步执行的 _handle_peer_dead 任务, stop() 时统一取消
        self._dead_tasks: set[asyncio.Task[None]] = set()

        # 对端健康状态快照,供外部观察者使用
        self._peer_status: dict[str, PeerHealthStatus] = {}
        # 正在处理死亡的对端集合, 防止短时间内重复触发.
        self._handling_dead: set[str] = set()

    @property
    def sse_endpoint(self) -> str:
        """SSE 端点路径, 与 /health 共用同一端口.

        始终返回 ``/_monitoring/events``, 该路径在 ``_run_server`` 中注册,
        与 ``/health`` 共享 HealthMonitor 的 aiohttp Application. 客户端
        通过 ``GET {base_url}/_monitoring/events`` 建立长连接.
        """
        return "/_monitoring/events"

    async def _publish_to_sse(self, event_dict: dict[str, Any]) -> None:
        """把事件字典广播到所有 SSE 订阅者.

        Args:
            event_dict: 可 JSON 序列化的字典; 通常是 EventBus 事件的 msgspec
                decode 结果, 例如::

                    {"type": "PeerDied", "peer_name": "...", "phi": 12.3}

                客户端约定 ``type`` 字段是事件类型名, 其余字段是 payload.
        """
        if not self._sse_subscribers:
            return
        async with self._sse_subs_lock:
            # snapshot 列表避免长锁; 没有新订阅者期间无影响
            subs = list(self._sse_subscribers)
        for q in subs:
            # put_nowait 不阻塞事件循环; 若某 consumer 慢, 队列满则丢弃.
            # 用 None 作为哨兵关闭流: 客户端拿到 None 应关闭连接.
            try:
                q.put_nowait(event_dict)
            except asyncio.QueueFull:
                logger.debug("SSE 订阅者队列满, 丢弃事件 | type=%s", event_dict.get("type"))

    async def sse_subscribe(self, max_queue: int = 1000) -> asyncio.Queue[dict[str, Any]]:
        """注册一个 SSE 订阅者, 返回其事件队列.

        客户端协程 ``async for event in iter_queue(queue)`` 直到收到 ``None``
        表示订阅结束. 调用方应在结束时调用 :meth:`sse_unsubscribe` 清理.

        Args:
            max_queue: 队列容量; 防止单个慢 consumer 导致内存增长.

        Returns:
            asyncio.Queue[dict]: 事件队列; 元素 ``None`` 表示流关闭.
        """
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_queue)
        async with self._sse_subs_lock:
            self._sse_subscribers.append(q)
        return q

    async def sse_unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        """从订阅者列表中移除队列, 然后关闭它.

        Args:
            q: 由 :meth:`sse_subscribe` 返回的队列.
        """
        async with self._sse_subs_lock:
            if q in self._sse_subscribers:
                self._sse_subscribers.remove(q)
        # 放一个 None 让 consumer 退出; 若队列已满则先丢一个占位再放 None,
        # 避免 consumer 阻塞在 get() 上.
        try:
            q.put_nowait(None)  # type: ignore[arg-type]
        except asyncio.QueueFull:
            pass

    async def _emit_event_to_sse(self, event: Any) -> None:
        """把 EventBus 事件 (msgspec Struct) 序列化并推送到 SSE 订阅者.

        如果 bus 未注入, 则是 no-op (向后兼容旧调用方, 仍可单独使用 HealthMonitor).

        Args:
            event: msgspec.Struct 子类实例, 例如 ``PeerDied`` / ``PeerHealthChanged``.
        """
        if self._bus is None:
            return
        try:
            # msgspec.to_builtins 递归把 Struct 转 dict, enum 转 value (string),
            # 与 dataclass.asdict 等价但 msgspec 原生更快.
            payload = msgspec.to_builtins(event)
            payload.setdefault("type", type(event).__name__)
            await self._publish_to_sse(payload)
        except Exception as exc:
            logger.debug(
                "SSE 事件序列化失败 | type=%s | %s: %s",
                type(event).__name__,
                type(exc).__name__,
                exc,
            )

    def _install_event_bus_hooks(self) -> list[Any]:
        """订阅 EventBus 上的健康相关事件, 桥接到 SSE 队列.

        Returns:
            list[Subscription]: 已注册的 Subscription 句柄, 调用方在 stop 时可 unsubscribe.
        """
        if self._bus is None:
            return []
        subscriptions: list[Any] = []
        # 同一事件类型多次 subscribe 在 EventBus.subscribe 内部去重 (按 handler 身份),
        # 但本 helper 在 start() 中只调一次, 不会重复.
        subscriptions.append(self._bus.subscribe(PeerDied, self._on_peer_died_for_sse))
        subscriptions.append(
            self._bus.subscribe(PeerHealthChanged, self._on_peer_health_changed_for_sse),
        )
        subscriptions.append(
            self._bus.subscribe(HandlerFailed, self._on_handler_failed_for_sse),
        )
        return subscriptions

    async def _on_peer_died_for_sse(self, event: Any) -> None:
        await self._emit_event_to_sse(event)

    async def _on_peer_health_changed_for_sse(self, event: Any) -> None:
        await self._emit_event_to_sse(event)

    async def _on_handler_failed_for_sse(self, event: Any) -> None:
        await self._emit_event_to_sse(event)

    @property
    def config(self) -> HealthMonitorConfig:
        """返回当前生效的配置."""
        return self._config

    def get_peer_status(self, name: str) -> PeerHealthStatus | None:
        """获取对端当前健康状态.

        Args:
            name: 对端名称.

        Returns:
            PeerHealthStatus | None: 指定 name 对端的 PeerHealthStatus, 未记录时返回 None.
        """
        return self._peer_status.get(name)

    def find_peer(self, name: str) -> PeerHealthConfig | None:
        """查找对端的配置 (公开 API, 替代戳私有 _peers).

        供 ``App._on_peer_dead`` 等需要在死亡事件中回填
        ``restart_command`` 的调用方使用.

        Args:
            name: 对端名称.

        Returns:
            PeerHealthConfig | None: 对端配置, 未找到返回 None.
        """
        return self._peers.get(name)

    def all_peer_status(self) -> dict[str, PeerHealthStatus]:
        """获取所有对端健康状态.

        Returns:
            dict[str, PeerHealthStatus]: name -> PeerHealthStatus 的快照字典.
        """
        return dict(self._peer_status)

    async def start(self) -> None:
        """启动健康监控.

        启动:
        1. HTTP /health 服务器
        2. 对端检查循环
        """
        if not self._config.enabled:
            logger.info("健康监控已禁用, 不启动")
            return

        self._running = True
        logger.info(
            "健康监控启动 | node=%s | port=%d | phi_threshold=%.1f",
            self._config.self_node_id,
            self._config.health_port,
            self._config.phi_threshold,
        )

        # 启动 HTTP 服务器
        self._server_shutdown = asyncio.Event()
        self._server_task = asyncio.create_task(self._run_server())

        # 启动检查循环
        self._check_task = asyncio.create_task(self._check_loop())

        # 桥接 EventBus → SSE (若调用方注入了 bus)
        self._event_bus_subs = self._install_event_bus_hooks()

        logger.info("健康监控已启动 | 监控 %d 个对端", len(self._peers))

    async def stop(self) -> None:
        """停止健康监控."""
        self._running = False

        if self._check_task is not None:
            self._check_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._check_task
            self._check_task = None

        if self._server_task is not None:
            if self._server_shutdown is not None:
                self._server_shutdown.set()
            self._server_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._server_task
            self._server_task = None

        # 关闭所有 SSE 订阅者 (推 None 让 consumer 退出)
        async with self._sse_subs_lock:
            subs = list(self._sse_subscribers)
            self._sse_subscribers.clear()
        for q in subs:
            try:
                q.put_nowait(None)  # type: ignore[arg-type]
            except asyncio.QueueFull:
                pass

        # 取消 EventBus 订阅
        subs = getattr(self, "_event_bus_subs", None) or []
        for sub in subs:
            with contextlib.suppress(Exception):
                sub.unsubscribe()
        # 取消所有未完成的 _handle_peer_dead 异步任务
        for task in list(self._dead_tasks):
            task.cancel()
        if self._dead_tasks:
            await asyncio.gather(*self._dead_tasks, return_exceptions=True)
        self._dead_tasks.clear()

        self._event_bus_subs = []

        logger.info("健康监控已停止")

    # ---- HTTP /health 服务器 ----

    async def _run_server(self) -> None:
        """运行 HTTP /health 服务器.

        Raises:
            ImportError: aiohttp 不可用.
        """
        if not _AIOHTTP_AVAILABLE:
            msg = "健康监控需要 aiohttp 依赖,请安装: pip install aiohttp"
            raise ImportError(msg)
        # 延迟导入 aiohttp.web,避免模块级别依赖
        from aiohttp import web

        def _lifecycle_ok() -> bool:
            """判断 App 是否处于 READY 状态供 /health/ready 使用.

            Returns:
                bool: 是否处于 READY 状态.
            """
            if self._lifecycle_getter is None:
                return True  # 旧调用方不传 lifecycle_getter,恒返 200(向后兼容)
            lc = self._lifecycle_getter()
            return getattr(lc, "name", None) == "READY"

        async def handler(request: web.Request) -> web.StreamResponse:
            """处理 health/live/ready 探针请求.

            探针语义(对齐 K8s 三层探针):
            - /health/live: 事件循环能响应即 200;STOPPED 时因服务器已关闭而无响应.
            - /health/ready: 仅当 App 处于 READY 状态时 200;其余状态(STARTING /
              STOPPING / STOPPED)均 503,watchdog 据此判断是否应该重启.
            - /health: JSON 摘要,含 lifecycle,uptime,phi 等字段.
            - /_monitoring/events: SSE 端点,持续推送健康事件流.

            Returns:
                200/503/404 + JSON body, 或 SSE 流.
            """
            await asyncio.sleep(0)
            path = str(request.path)

            if path == "/health/live":
                return web.Response(text="OK", content_type="text/plain", status=200)

            if path == "/health/ready":
                if _lifecycle_ok():
                    return web.Response(text="OK", content_type="text/plain", status=200)
                lc = self._lifecycle_getter()
                lc_name = getattr(lc, "name", "UNKNOWN") if lc else "NONE"
                return web.Response(
                    text=f"未就绪 ({lc_name})",
                    content_type="text/plain",
                    status=503,
                )

            if path == "/health":
                lc = self._lifecycle_getter() if self._lifecycle_getter else None
                peers = self.all_peer_status()
                body: dict[str, Any] = {
                    "lifecycle": getattr(lc, "name", "NONE") if lc else "NONE",
                    "peers": {
                        name: {"phi": p.phi, "status": p.status.name} for name, p in peers.items()
                    },
                }
                return web.json_response(body, status=200)

            if path == "/_monitoring/events":
                return await self._sse_handler(request)

            return web.Response(text="未找到", status=404)

        app = web.Application()
        app.router.add_get("/health", handler)
        app.router.add_get("/health/live", handler)
        app.router.add_get("/health/ready", handler)
        app.router.add_get("/_monitoring/events", handler)

        runner = web.AppRunner(app)
        await runner.setup()
        # S104 警告: 健康检查接口故意绑定到全网, 以便其他节点/容器网络可访问.
        site = web.TCPSite(
            runner,
            host=_HEALTH_BIND_HOST,
            port=self._config.health_port,
        )
        await site.start()

        logger.info(
            "HTTP 健康服务已启动 | port=%d",
            self._config.health_port,
        )

        # 等待 shutdown 信号
        if self._server_shutdown is not None:
            await self._server_shutdown.wait()

        await runner.cleanup()

    async def _sse_handler(self, request: web.Request) -> web.StreamResponse:
        """SSE 端点处理器: 长连接流式推送健康事件.

        协议:
        - 响应头 ``Content-Type: text/event-stream``, ``Cache-Control: no-cache``,
          ``X-Accel-Buffering: no`` (避免 nginx 缓冲导致事件延迟).
        - 每条事件是 ``data: <json>\\n\\n`` (SSE 标准).
        - 初次连接发一行 ``: connected\\n\\n`` 作为 keep-alive.
        - 客户端断开 (peer 连接关闭) 时, 自动从订阅列表移除.

        Args:
            request: aiohttp Request 对象.

        Returns:
            web.StreamResponse: SSE 响应.
        """
        response = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )
        await response.prepare(request)

        queue = await self.sse_subscribe(max_queue=1000)
        logger.info("SSE 客户端连接 | peer=%s", request.remote)

        # 初次连接确认
        try:
            await response.write(b": connected\n\n")
        except (ConnectionResetError, RuntimeError) as exc:
            logger.debug("SSE 初始帧写入失败 | %s: %s", type(exc).__name__, exc)
            await self.sse_unsubscribe(queue)
            return response

        try:
            while True:
                # 等待事件; 同时用 wait_for + 超时实现 keep-alive 心跳
                try:
                    event_dict = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    # 心跳: 15s 无事件则发 SSE comment 帧 (``: ping``) 保活
                    try:
                        await response.write(b": ping\n\n")
                    except (ConnectionResetError, RuntimeError) as exc:
                        logger.debug("SSE 心跳写入失败 | %s: %s", type(exc).__name__, exc)
                        break
                    continue
                if event_dict is None:
                    # 服务器停止: 正常关闭
                    break
                # SSE 编码: 每行 data: 加前缀, 末尾双换行
                try:
                    encoded = json.dumps(event_dict, ensure_ascii=False, default=str)
                except (TypeError, ValueError):
                    encoded = repr(event_dict)
                chunk = f"data: {encoded}\n\n".encode("utf-8")
                try:
                    await response.write(chunk)
                except (ConnectionResetError, RuntimeError) as exc:
                    logger.debug(
                        "SSE 事件写入失败 | %s: %s",
                        type(exc).__name__,
                        exc,
                    )
                    break
        finally:
            await self.sse_unsubscribe(queue)
            logger.debug("SSE 客户端断开 | 已清理订阅")

        return response

    # ---- 对端检查循环 ----

    async def _check_loop(self) -> None:
        """定时检查所有对端节点.

        Raises:
            ImportError: aiohttp 不可用.
        """
        if not _AIOHTTP_AVAILABLE:
            msg = "健康监控需要 aiohttp 依赖,请安装: pip install aiohttp"
            raise ImportError(msg)
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=5.0),
        ) as session:
            while self._running:
                for peer in self._peers.values():
                    await self._check_peer(session, peer)
                    # 每个 peer 之间稍微错开, 避免同时发起大量请求
                    await asyncio.sleep(PEER_CHECK_STAGGER)

                # 等待下一次检查
                await asyncio.sleep(self._config.check_interval)

    async def _check_peer(
        self,
        session: aiohttp.ClientSession,
        peer: PeerHealthConfig,
    ) -> None:
        """检查单个对端节点.

        根据 HTTP 响应状态更新本地 φ 监控; 状态变更通过 PeerHealthStatus
        反映给外部观察者.
        """
        url = f"http://{peer.host}:{peer.health_port}/health"

        status, ping_error = await _ping_peer(session, peer, url)
        if status == HealthStatus.ALIVE:
            self._phi_monitor.record_heartbeat(peer.name)
        if ping_error is not None:
            logger.debug(
                "健康检查失败 | peer=%s | url=%s | %s: %s",
                peer.name,
                url,
                type(ping_error).__name__,
                ping_error,
            )

        # 计算当前 φ 值
        phi = self._phi_monitor.calculate_phi(peer.name)

        # 获取统计信息 (使用公开 API, 避免访问私有属性)
        stats = self._phi_monitor.get_stats(peer.name)
        last_ago = stats.get("last_heartbeat_ago")
        mean_interval = stats.get("mean_interval")

        # 状态变更检测: 仅当 ping 状态 (ALIVE/SUSPICIOUS) 相对上次快照变化时
        # 发布 PeerHealthChanged. 历史 bug: _install_event_bus_hooks 订阅了
        # PeerHealthChanged 用于 SSE 桥接, 但这里从不 publish, 订阅成了永
        # 不触发的死路. 首次检查 old_status 取 UNKNOWN, 会发布一次
        # UNKNOWN->ALIVE (节点首次被发现存活), 语义上合理.
        old = self._peer_status.get(peer.name)
        old_status = old.status if old is not None else HealthStatus.UNKNOWN

        self._peer_status[peer.name] = PeerHealthStatus(
            name=peer.name,
            host=peer.host,
            port=peer.health_port,
            status=status,
            phi=phi,
            last_heartbeat_ago=last_ago,
            mean_interval=mean_interval,
        )

        if old_status != status:
            if self._bus is not None:
                self._bus.dispatch(
                    PeerHealthChanged(
                        peer_name=peer.name,
                        peer_host=peer.host,
                        old_status=old_status,
                        new_status=status,
                        phi=phi,
                    ),
                )
            logger.debug(
                "对端健康状态变更 | peer=%s | %s -> %s",
                peer.name,
                old_status.value,
                status.value,
            )

        # 检查是否死亡
        if self._phi_monitor.is_dead(peer.name):
            await self._handle_peer_dead(peer)

    # 重试参数
    _ON_DEAD_RETRIES: int = 3
    _ON_DEAD_RETRY_BASE_DELAY: float = 1.0

    async def _handle_peer_dead(self, peer: PeerHealthConfig) -> None:
        """处理节点死亡事件.

        重启命令和 on_dead 回调异步执行, 不阻塞健康检查循环.
        同一 peer 在上一轮处理未完成时不会重复触发.

        四步流程:
        1. 执行预配置的重启命令 (异步)
        2. 调用外部 on_dead 回调 (带重试, 最多 3 次, 异步)
        3. 重置该节点 φ 历史, 避免持续触发死亡
        4. 若回调全部失败, 记录错误但不阻塞流程
        """
        if peer.name in self._handling_dead:
            return
        self._handling_dead.add(peer.name)

        logger.warning(
            "对端已死亡 | name=%s | phi=%.2f | 正在执行重启",
            peer.name,
            self._phi_monitor.calculate_phi(peer.name),
        )

        async def _handle() -> None:
            try:
                # 1. 执行重启命令
                if peer.restart_command:
                    await HealthMonitor._run_restart(peer)
                else:
                    logger.warning("对端未配置重启命令 | name=%s", peer.name)
                # 2. 调用 on_dead 回调 (带重试)
                if self._on_dead is not None:
                    await self._call_on_dead_with_retry(peer)
            finally:
                # 3. 重置该节点的历史 (避免持续触发死亡)
                self._phi_monitor.reset(peer.name)
                self._handling_dead.discard(peer.name)

        task = asyncio.create_task(_handle())
        self._dead_tasks.add(task)
        task.add_done_callback(self._dead_tasks.discard)

    async def _call_on_dead_with_retry(self, peer: PeerHealthConfig) -> None:
        """带重试地调用 on_dead 回调.

        最多重试 3 次, 指数退避 (1s, 2s, 3s).
        全部失败时记录 error 级别日志, 提醒运维排查.
        """
        for attempt in range(self._ON_DEAD_RETRIES):
            try:
                await self._on_dead(peer.name, peer.host)  # type: ignore[call-args]
                return  # 成功, 退出
            except Exception as exc:
                if attempt < self._ON_DEAD_RETRIES - 1:
                    delay = self._ON_DEAD_RETRY_BASE_DELAY * (attempt + 1)
                    logger.warning(
                        "on_dead 回调失败,将重试 | peer=%s | attempt=%d/%d | delay=%.1fs | %s: %s",
                        peer.name,
                        attempt + 1,
                        self._ON_DEAD_RETRIES,
                        delay,
                        type(exc).__name__,
                        exc,
                    )
                    await asyncio.sleep(delay)
                else:
                    # 全部失败
                    logger.error(
                        "on_dead 回调重试耗尽, 告警可能未送达 | peer=%s | attempts=%d | last_error=%s: %s",
                        peer.name,
                        self._ON_DEAD_RETRIES,
                        type(exc).__name__,
                        exc,
                    )

    @staticmethod
    async def _run_restart(peer: PeerHealthConfig) -> None:
        """执行重启命令并记录结果."""
        proc, stderr = await _spawn_restart_process(peer)

        if proc is None:
            return

        if proc.returncode == 0:
            logger.info(
                "重启成功 | peer=%s",
                peer.name,
            )
            return

        logger.error(
            "重启失败 | peer=%s | code=%d | stderr=%s",
            peer.name,
            proc.returncode,
            stderr.decode() if stderr else "",
        )


async def _ping_peer(
    session: aiohttp.ClientSession,
    _peer: PeerHealthConfig,
    url: str,
) -> tuple[HealthStatus, BaseException | None]:
    """Ping 对端并返回其健康状态.

    Returns:
        (状态, 异常): 状态为初步判断的 HealthStatus;
        异常在请求抛出时非 None, 调用方自行决定如何记录.
    """
    try:
        async with session.get(url) as resp:
            if resp.status == HTTP_OK:
                return HealthStatus.ALIVE, None
            return HealthStatus.SUSPICIOUS, None
    except TimeoutError as exc:
        return HealthStatus.SUSPICIOUS, exc
    except aiohttp.ClientError as exc:
        return HealthStatus.SUSPICIOUS, exc


async def _spawn_restart_process(
    peer: PeerHealthConfig,
) -> tuple[asyncio.subprocess.Process | None, bytes | None]:
    """启动重启命令子进程并等待完成.

    Returns:
        成功时返回 (proc, stderr); 超时或启动失败时返回 (None, None).
        调用方检查 proc.returncode 判断成功或失败.
    """
    try:
        proc = await asyncio.create_subprocess_shell(
            peer.restart_command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception:
        logger.exception(
            "重启进程启动失败 | peer=%s",
            peer.name,
        )
        return None, None

    try:
        _stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=RESTART_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logger.exception(
            "重启超时 | peer=%s",
            peer.name,
        )
        return None, None
    except Exception:
        logger.exception(
            "重启进程异常 | peer=%s",
            peer.name,
        )
        return None, None
    return proc, stderr


def create_health_monitor_from_config(
    config: HealthMonitorConfig,
    peers: list[PeerHealthConfig],
    *,
    on_dead: Callable[[str, str], Awaitable[None]] | None = None,
    lifecycle_getter: LifecycleGetter = None,
) -> HealthMonitor:
    """从配置创建健康监控器.

    Args:
        config: 健康监控配置.
        peers: 待监控的对端列表.
        on_dead: 可选的对端死亡回调.
        lifecycle_getter: 返回 App lifecycle 枚举值的无参回调,
            缺省时 /health/ready 恒返 200(向后兼容).

    Returns:
        HealthMonitor: 已配置但未启动的 HealthMonitor 实例.
    """
    return HealthMonitor(
        config=config,
        peers=peers,
        on_dead=on_dead,
        lifecycle_getter=lifecycle_getter,
    )


__all__ = [
    "HealthMonitor",
    "HealthMonitorConfig",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "PhiAccrualMonitor",
    "create_health_monitor_from_config",
]
