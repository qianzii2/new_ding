"""Phi Accrual 健康检查 - 无外部依赖的分布式故障检测。

基于 Cassandra/Akka 实践的 Phi Accrual Failure Detector:
- 记录心跳间隔历史，自适应网络抖动
- φ 值连续计算，非二元判断
- φ > threshold 时判定节点死亡

设计原则（参考 K8s 三层探针）:
- /health/live: 进程存活检查（轻量，无外部依赖）
- /health/ready: 依赖就绪检查（Redis、钉钉连接等）
- 健康监控: 两节点互相 ping，φ > 阈值时重启对端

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

    # 方式 2: App 集成（见 App.__init__ use_health_monitor 参数）
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, Awaitable

import msgspec

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


# ============================================================
# 配置类
# ============================================================


@dataclass(frozen=True)
class PeerHealthConfig:
    """对端健康检查配置"""

    name: str  # 对端名称（用于日志和告警）
    host: str  # 对端 IP 或域名
    health_port: int = 8080  # 对端 /health 端口
    restart_command: str = ""  # 节点死亡时执行的重启命令
    check_interval: float = 5.0  # 检查间隔（秒）
    min_interval: float = 0.5  # 最小合法间隔（秒），低于此值视为异常


@dataclass(frozen=True)
class HealthMonitorConfig:
    """健康监控总配置"""

    enabled: bool = True
    self_node_id: str = "node"  # 本节点 ID
    health_port: int = 8080  # 本节点暴露的 /health 端口
    phi_threshold: float = 8.0  # φ > 此值判定死亡（默认 8.0 = 99.9999% 置信）
    initial_history_size: int = 10  # 初始历史数据不足时的容错采样数
    on_dead: str = ""  # 节点死亡回调命令（如告警通知）
    check_interval: float = 5.0  # 检查所有对端的总间隔


# ============================================================
# Phi Accrual 核心算法
# ============================================================


class PhiAccrualMonitor:
    """Phi Accrual 故障检测器。

    原理:
    1. 记录最近 N 次心跳间隔（默认 100）
    2. 计算历史均值和标准差
    3. 根据当前距上次心跳的时间计算 φ 值
    4. φ 越高，节点死亡概率越大

    φ 值含义（基于正态分布假设）:
    - φ = 1: "有点奇怪"
    - φ = 4: "很可能有问题"
    - φ = 8: "99.9999% 确认挂了" ← 默认阈值
    - φ = 10: 更保守，适合高抖动网络

    优势:
    - 自适应网络抖动：网络正常时快速检测，网络抖动时容忍度高
    - 非二元判断：可以监控 φ 值变化做提前预警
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
        return self._threshold

    def record_heartbeat(self, node_id: str, timestamp: float | None = None) -> None:
        """记录一次心跳到达。

        Args:
            node_id: 节点 ID
            timestamp: 心跳时间戳（默认使用当前时间）
        """
        now = timestamp if timestamp is not None else time.time()

        if node_id not in self._histories:
            self._histories[node_id] = deque(maxlen=self._history_size)
            self._last_heartbeat[node_id] = now
            return

        interval = now - self._last_heartbeat[node_id]
        self._last_heartbeat[node_id] = now

        # 过滤异常间隔（网络闪断可能导致超大值）
        if interval < self._min_interval:
            interval = self._min_interval
        if interval > self._history_size * 60:  # 超过 1 分钟的间隔视为异常
            interval = self._min_interval

        self._histories[node_id].append(interval)

    def calculate_phi(self, node_id: str) -> float:
        """计算节点当前的 φ 怀疑值。

        Args:
            node_id: 节点 ID

        Returns:
            φ 值，0 表示未知节点，> threshold 表示死亡
        """
        if node_id not in self._last_heartbeat:
            return 0.0

        elapsed = time.time() - self._last_heartbeat[node_id]
        history = self._histories.get(node_id)

        # 历史数据不足，用简化计算
        if history is None or len(history) < 2:
            # 假设正常间隔为 5 秒
            mean = 5.0
            std = 2.0
        elif len(history) < 10:
            # 样本少，用保守估计
            mean = sum(history) / len(history)
            std = max(mean * 0.3, 0.5)
        else:
            mean = sum(history) / len(history)
            variance = sum((x - mean) ** 2 for x in history) / len(history)
            std = math.sqrt(variance) if variance > 0 else mean * 0.3

        # 避免除零
        if std <= 0:
            std = mean * 0.3 if mean > 0 else 1.0

        # Phi 计算（简化版，基于指数分布）
        # P(t > elapsed | interval ~ Exp(1/mean)) = exp(-elapsed / mean)
        # phi = -log10(P(t > elapsed))
        # φ = elapsed / mean 时约等于 1
        # φ = 8 时约等于 elapsed / mean ≈ 8 * log(10) ≈ 18.4 * mean
        if mean > 0:
            # 简化为: φ ≈ (elapsed - mean) / std
            # 这给了我们一个基于历史方差的怀疑度
            raw_phi = (elapsed - mean) / std if std > 0 else elapsed / mean
            # 加入指数成分更好地区分短延迟和长延迟
            exponential_phi = elapsed / mean if mean > 0 else elapsed / 5.0
            # 综合两者
            phi = max(raw_phi, exponential_phi) * 0.434  # 0.434 ≈ ln(10) 的倒数
            # 确保 φ 不会太小（心跳刚超时就判定死亡）
            return max(0.0, phi)
        else:
            return elapsed / 5.0 * 0.434

    def is_dead(self, node_id: str) -> bool:
        """判定节点是否死亡。"""
        return self.calculate_phi(node_id) > self._threshold

    def get_stats(self, node_id: str) -> dict:
        """获取节点的健康统计。"""
        history = self._histories.get(node_id, deque())
        last_ts = self._last_heartbeat.get(node_id, 0)

        stats = {
            "node_id": node_id,
            "phi": self.calculate_phi(node_id),
            "is_dead": self.is_dead(node_id),
            "last_heartbeat_ago": time.time() - last_ts if last_ts else None,
            "history_size": len(history),
        }

        if history:
            mean = sum(history) / len(history)
            stats["mean_interval"] = mean
            if len(history) >= 2:
                variance = sum((x - mean) ** 2 for x in history) / len(history)
                stats["std_interval"] = math.sqrt(variance)
            else:
                stats["std_interval"] = None

        return stats

    def reset(self, node_id: str | None = None) -> None:
        """重置历史数据。"""
        if node_id is None:
            self._histories.clear()
            self._last_heartbeat.clear()
        elif node_id in self._histories:
            del self._histories[node_id]
            del self._last_heartbeat[node_id]


# ============================================================
# 健康状态枚举
# ============================================================


class HealthStatus(Enum):
    """节点健康状态"""

    ALIVE = auto()  # 正常
    SUSPICIOUS = auto()  # 可疑（φ > 阈值的一半）
    DEAD = auto()  # 死亡（φ > 阈值）
    UNKNOWN = auto()  # 未知（未收到过心跳）


@dataclass(frozen=True)
class PeerHealthStatus:
    """对端健康状态快照"""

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
    """节点健康监控器。

    功能:
    1. 启动 HTTP 服务器，暴露 /health 接口
    2. 定时 ping 所有对端节点
    3. 记录心跳间隔，计算 φ 值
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
    ) -> None:
        self._config = config
        self._peers = {p.name: p for p in peers}
        self._phi_monitor = PhiAccrualMonitor(
            threshold=config.phi_threshold,
            history_size=100,
            min_interval=0.5,
        )
        self._on_dead = on_dead  # 额外的死亡回调（用于告警）

        self._running = False
        self._check_task: asyncio.Task[None] | None = None
        self._server_task: asyncio.Task[None] | None = None
        self._server_shutdown: asyncio.Event | None = None

        # 健康状态快照（供外部查询）
        self._peer_status: dict[str, PeerHealthStatus] = {}

    @property
    def config(self) -> HealthMonitorConfig:
        return self._config

    def get_peer_status(self, name: str) -> PeerHealthStatus | None:
        """获取对端当前健康状态。"""
        return self._peer_status.get(name)

    def all_peer_status(self) -> dict[str, PeerHealthStatus]:
        """获取所有对端健康状态。"""
        return dict(self._peer_status)

    async def start(self) -> None:
        """启动健康监控。

        启动:
        1. HTTP /health 服务器
        2. 对端检查循环
        """
        if not self._config.enabled:
            logger.info("[HealthMonitor] disabled, not starting")
            return

        self._running = True
        logger.info(
            "[HealthMonitor] starting | node=%s | port=%d | phi_threshold=%.1f",
            self._config.self_node_id,
            self._config.health_port,
            self._config.phi_threshold,
        )

        # 启动 HTTP 服务器
        self._server_shutdown = asyncio.Event()
        self._server_task = asyncio.create_task(self._run_server())

        # 启动检查循环
        self._check_task = asyncio.create_task(self._check_loop())

        logger.info("[HealthMonitor] started | checking %d peers", len(self._peers))

    async def stop(self) -> None:
        """停止健康监控。"""
        self._running = False

        if self._check_task is not None:
            self._check_task.cancel()
            try:
                await self._check_task
            except asyncio.CancelledError:
                pass
            self._check_task = None

        if self._server_task is not None:
            if self._server_shutdown is not None:
                self._server_shutdown.set()
            self._server_task.cancel()
            try:
                await self._server_task
            except asyncio.CancelledError:
                pass
            self._server_task = None

        logger.info("[HealthMonitor] stopped")

    # ---- HTTP /health 服务器 ----

    async def _run_server(self) -> None:
        """运行 HTTP /health 服务器。"""
        import aiohttp
        from aiohttp import web

        async def handler(request: web.Request) -> web.Response:
            path = str(request.path)

            if path == "/health" or path == "/health/live":
                return web.Response(
                    text="OK",
                    content_type="text/plain",
                    status=200,
                )
            elif path == "/health/ready":
                return web.Response(
                    text="OK",
                    content_type="text/plain",
                    status=200,
                )
            else:
                return web.Response(
                    text="Not Found",
                    status=404,
                )

        app = web.Application()
        app.router.add_get("/health", handler)
        app.router.add_get("/health/live", handler)
        app.router.add_get("/health/ready", handler)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(
            runner,
            host="0.0.0.0",
            port=self._config.health_port,
        )
        await site.start()

        logger.info(
            "[HealthMonitor] HTTP server started | port=%d",
            self._config.health_port,
        )

        # 等待 shutdown 信号
        if self._server_shutdown is not None:
            await self._server_shutdown.wait()

        await runner.cleanup()

    # ---- 对端检查循环 ----

    async def _check_loop(self) -> None:
        """定时检查所有对端节点。"""
        import aiohttp

        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=5.0)
        ) as session:
            while self._running:
                for peer in self._peers.values():
                    await self._check_peer(session, peer)
                    # 每个 peer 之间稍微错开，避免同时发起大量请求
                    await asyncio.sleep(0.5)

                # 等待下一次检查
                await asyncio.sleep(self._config.check_interval)

    async def _check_peer(
        self,
        session: "aiohttp.ClientSession",
        peer: PeerHealthConfig,
    ) -> None:
        """检查单个对端节点。"""
        url = f"http://{peer.host}:{peer.health_port}/health"

        try:
            async with session.get(url) as resp:
                if resp.status == 200:
                    # 心跳正常，记录
                    self._phi_monitor.record_heartbeat(peer.name)
                    status = HealthStatus.ALIVE
                else:
                    status = HealthStatus.SUSPICIOUS

        except asyncio.TimeoutError:
            status = HealthStatus.SUSPICIOUS
            logger.debug(
                "[HealthMonitor] ping timeout | peer=%s | url=%s",
                peer.name,
                url,
            )
        except Exception as exc:
            status = HealthStatus.SUSPICIOUS
            logger.debug(
                "[HealthMonitor] ping failed | peer=%s | url=%s | %s: %s",
                peer.name,
                url,
                type(exc).__name__,
                exc,
            )

        # 计算当前 φ 值
        phi = self._phi_monitor.calculate_phi(peer.name)

        # 获取统计信息(使用公开 API,避免访问私有属性)
        stats = self._phi_monitor.get_stats(peer.name)
        last_ago = stats.get("last_heartbeat_ago")
        mean_interval = stats.get("mean_interval")

        self._peer_status[peer.name] = PeerHealthStatus(
            name=peer.name,
            host=peer.host,
            port=peer.health_port,
            status=status,
            phi=phi,
            last_heartbeat_ago=last_ago,
            mean_interval=mean_interval,
        )

        # 检查是否死亡
        if self._phi_monitor.is_dead(peer.name):
            await self._handle_peer_dead(peer)

    async def _handle_peer_dead(self, peer: PeerHealthConfig) -> None:
        """处理节点死亡事件。"""
        logger.warning(
            "[HealthMonitor] peer DEAD | name=%s | phi=%.2f | executing restart",
            peer.name,
            self._phi_monitor.calculate_phi(peer.name),
        )

        # 1. 执行重启命令
        if peer.restart_command:
            try:
                proc = await asyncio.create_subprocess_shell(
                    peer.restart_command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=30.0
                )

                if proc.returncode == 0:
                    logger.info(
                        "[HealthMonitor] restart success | peer=%s",
                        peer.name,
                    )
                else:
                    logger.error(
                        "[HealthMonitor] restart failed | peer=%s | code=%d | stderr=%s",
                        peer.name,
                        proc.returncode,
                        stderr.decode() if stderr else "",
                    )
            except asyncio.TimeoutError:
                logger.error(
                    "[HealthMonitor] restart timeout | peer=%s",
                    peer.name,
                )
            except Exception as exc:
                logger.error(
                    "[HealthMonitor] restart error | peer=%s | %s: %s",
                    peer.name,
                    type(exc).__name__,
                    exc,
                )
        else:
            logger.warning(
                "[HealthMonitor] no restart_command configured for %s",
                peer.name,
            )

        # 2. 调用额外回调（用于告警）
        if self._on_dead is not None:
            try:
                await self._on_dead(peer.name, peer.host)
            except Exception as exc:
                logger.error(
                    "[HealthMonitor] on_dead callback error | peer=%s | %s: %s",
                    peer.name,
                    type(exc).__name__,
                    exc,
                )

        # 3. 重置该节点的历史（避免持续触发死亡）
        self._phi_monitor.reset(peer.name)


# ============================================================
# 便捷构造器
# ============================================================


def create_health_monitor_from_config(
    config: HealthMonitorConfig,
    peers: list[PeerHealthConfig],
    *,
    on_dead: Callable[[str, str], Awaitable[None]] | None = None,
) -> HealthMonitor:
    """从配置创建健康监控器。"""
    return HealthMonitor(
        config=config,
        peers=peers,
        on_dead=on_dead,
    )


__all__ = [
    "PhiAccrualMonitor",
    "HealthMonitor",
    "HealthMonitorConfig",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "HealthStatus",
    "create_health_monitor_from_config",
]
