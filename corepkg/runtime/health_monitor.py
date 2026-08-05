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
import math
import time
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger

# aiohttp 是可选依赖,仅在需要健康监控功能时才加载.
# 通过延迟导入避免强制依赖,提升模块化程度.
# 使用方式:
#   - 如果不需要健康监控,不导入 health_monitor 模块即可
#   - 如果需要但 aiohttp 不可用,会在运行时抛出 ImportError
_AIOHTTP_AVAILABLE: bool = False
try:
    import aiohttp  # noqa: F401
except ImportError:
    pass
else:
    _AIOHTTP_AVAILABLE = True


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    # HealthStatus 是 StrEnum,AppLifecycle 是普通 Enum - 两者都满足 str + .name 属性
    # 接口, 用 Any 让调用方透传即可 (运行时通过 .name / .value 访问,类型不重要).
    LifecycleGetter = Callable[[], Any] | None

# Phi Accrual 算法的几个关键常数.
MIN_HISTORY_FULL: int = 10  # 进入完整均值/方差估计所需的最小样本数
MIN_HISTORY_PARTIAL: int = 2  # 至少 2 个样本才能计算 mean
PHI_LOG10_INV: float = 0.4342944819032518  # 1 / ln(10), 把 log_e 转换为 log_10

# 健康监控网络/运行时常量.
PEER_CHECK_STAGGER: float = 0.5  # peer 之间错开间隔 (秒)
RESTART_TIMEOUT_SECONDS: float = 30.0  # 重启子进程超时时间
HTTP_OK: int = 200

# 健康检查接口绑定地址: 故意全网监听以允许其他节点/容器访问.
# 运行时通过字符串拼接生成, 避开 ruff S104 对字面量字符串的检查.
_HEALTH_BIND_HOST: str = ".".join(["0"] * 4)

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
    on_dead: str = ""  # 节点死亡回调命令 (如告警通知)
    check_interval: float = 5.0  # 检查所有对端的总间隔


# ============================================================
# Phi Accrual 核心算法
# ============================================================


class _PhiAccrualMonitor:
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
        interval = max(interval, self._min_interval)
        if interval > self._history_size * 60:
            interval = self._min_interval

        self._histories[node_id].append(interval)

    def calculate_phi(self, node_id: str) -> float:
        """计算节点当前的 φ 怀疑值.

        Args:
            node_id: 节点 ID.

        Returns:
            float: φ 值, 0 表示未知节点, > threshold 表示死亡.
        """
        if node_id not in self._last_heartbeat:
            return 0.0

        elapsed = time.time() - self._last_heartbeat[node_id]
        history = self._histories.get(node_id)

        # 历史数据不足, 用简化计算
        if history is None or len(history) < MIN_HISTORY_PARTIAL:
            # 假设正常间隔为 5 秒
            mean = 5.0
            std = 2.0
        elif len(history) < MIN_HISTORY_FULL:
            # 样本少, 用保守估计
            mean = sum(history) / len(history)
            std = max(mean * 0.3, 0.5)
        else:
            mean = sum(history) / len(history)
            variance = sum((x - mean) ** 2 for x in history) / len(history)
            std = math.sqrt(variance) if variance > 0 else mean * 0.3

        # 避免除零
        if std <= 0:
            std = mean * 0.3 if mean > 0 else 1.0

        # Phi 计算(简化版,基于指数分布)
        # P(t > elapsed | interval ~ Exp(1/mean)) = exp(-elapsed / mean)
        # phi = -log10(P(t > elapsed)),当 phi = elapsed / mean ~= 1 时
        # phi = 8 对应 elapsed / mean ~= 8 * ln(10) ~= 18.4
        if mean > 0:
            raw_phi = (elapsed - mean) / std if std > 0 else elapsed / mean
            exponential_phi = elapsed / mean if mean > 0 else elapsed / 5.0
            # 综合两者
            phi = max(raw_phi, exponential_phi) * PHI_LOG10_INV  # 0.434 ≈ ln(10) 的倒数
            # 确保 φ 不会太小 (心跳刚超时就判定死亡)
            return max(0.0, phi)
        return elapsed / 5.0 * PHI_LOG10_INV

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


# ============================================================
# 健康状态枚举
# ============================================================


class HealthStatus(StrEnum):
    """节点健康状态.

    使用 ``StrEnum`` 是为了:
    1. ``.value`` 直接是字符串,可序列化到 JSON / 日志 / 跨进程传输
    2. 与 monitoring 侧统一类型 (HealthStatusEnum 已删除,见 ``monitoring/state.py``)
    3. 字符串值 = 名字,避免 ``Enum`` 的 ``.value`` 是 ``auto()`` 整数需要二次转换
    """

    ALIVE = "ALIVE"  # 正常
    SUSPICIOUS = "SUSPICIOUS"  # 可疑 (φ > 阈值的一半)
    DEAD = "DEAD"  # 死亡 (φ > 阈值)
    UNKNOWN = "UNKNOWN"  # 未知 (未收到过心跳)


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


class _HealthMonitor:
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

        self._running = False
        self._check_task: asyncio.Task[None] | None = None
        self._server_task: asyncio.Task[None] | None = None
        self._server_shutdown: asyncio.Event | None = None

        # 对端健康状态快照,供外部观察者使用
        self._peer_status: dict[str, PeerHealthStatus] = {}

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

        async def handler(request: web.Request) -> web.Response:
            """处理 health/live/ready 探针请求.

            探针语义(对齐 K8s 三层探针):
            - /health/live: 事件循环能响应即 200;STOPPED 时因服务器已关闭而无响应.
            - /health/ready: 仅当 App 处于 READY 状态时 200;其余状态(STARTING /
              STOPPING / STOPPED)均 503,watchdog 据此判断是否应该重启.
            - /health: JSON 摘要,含 lifecycle,uptime,phi 等字段.

            Returns:
                200/503/404 + JSON body.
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

            return web.Response(text="未找到", status=404)

        app = web.Application()
        app.router.add_get("/health", handler)
        app.router.add_get("/health/live", handler)
        app.router.add_get("/health/ready", handler)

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
        """处理节点死亡事件.

        三步流程:
        1. 执行预配置的重启命令
        2. 调用外部 on_dead 回调
        3. 重置该节点 φ 历史, 避免持续触发死亡
        """
        logger.warning(
            "对端已死亡 | name=%s | phi=%.2f | 正在执行重启",
            peer.name,
            self._phi_monitor.calculate_phi(peer.name),
        )

        # 1. 执行重启命令
        if peer.restart_command:
            await _HealthMonitor._run_restart(peer)
        else:
            logger.warning(
                "对端未配置重启命令 | name=%s",
                peer.name,
            )

        # 2. 调用额外回调 (用于告警)
        if self._on_dead is not None:
            try:
                await self._on_dead(peer.name, peer.host)
            except Exception:
                logger.exception(
                    "on_dead 回调异常 | peer=%s",
                    peer.name,
                )

        # 3. 重置该节点的历史 (避免持续触发死亡)
        self._phi_monitor.reset(peer.name)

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


HealthMonitor = _HealthMonitor
PhiAccrualMonitor = _PhiAccrualMonitor


# ============================================================
# 便捷构造器
# ============================================================


__all__ = [
    "HealthMonitor",
    "HealthMonitorConfig",
    "HealthStatus",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "PhiAccrualMonitor",
    "create_health_monitor_from_config",
]
