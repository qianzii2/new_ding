# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""生命周期管理器.

管理浏览器实例的创建、销毁和空闲清理.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any, Callable

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from adapters.crawlers.base.browser_instance import BrowserInstance


_logger = get_logger(__name__)


# =============================================================================
# 生命周期管理器
# =============================================================================


class LifecycleManager:
    """爬虫实例生命周期管理器.

    自动管理实例的注册、追踪和空闲清理.

    用法::

        lifecycle = LifecycleManager(idle_timeout=300)

        # 注册实例
        await lifecycle.register("identity1", instance)

        # 获取实例 (不创建)
        inst = await lifecycle.get("identity1")

        # 移除实例
        await lifecycle.remove("identity1")

        # 启动定期清理
        task = lifecycle.start_periodic_cleanup(interval=60)

        # 关闭所有
        await lifecycle.shutdown()
    """

    def __init__(self, idle_timeout: float = 300, max_instances: int = 20):
        """初始化生命周期管理器.

        Args:
            idle_timeout: 空闲超时秒数, 超时后自动清理
            max_instances: 最大实例数, 超出后驱逐最久未使用的
        """
        self.idle_timeout = idle_timeout
        self.max_instances = max_instances
        self._instances: dict[str, "BrowserInstance"] = {}
        self._lock = asyncio.Lock()
        self._cleanup_task: asyncio.Task | None = None
        self._created_count: int = 0
        self._closed_count: int = 0
        # 可选回调: 驱逐/清理时通知外部移除对应的引用
        self._on_evict: list[Callable[[str], None]] = []

    def add_evict_callback(self, cb: "Callable[[str], None]") -> None:
        """注册驱逐回调, identity 被关闭时调用.

        Args:
            cb: 回调函数, 签名为 (identity: str) -> None
        """
        self._on_evict.append(cb)

    def _notify_evicted(self, identity: str) -> None:
        """通知所有监听者某个 identity 已被关闭."""
        for cb in self._on_evict:
            cb(identity)

    async def register(self, identity: str, instance: "BrowserInstance") -> None:
        """注册实例.

        Args:
            identity: 身份标识
            instance: 浏览器实例
        """
        async with self._lock:
            if len(self._instances) >= self.max_instances:
                await self._evict_oldest()

            self._instances[identity] = instance
            self._created_count += 1

    async def get(self, identity: str) -> "BrowserInstance | None":
        """获取实例 (不创建).

        Args:
            identity: 身份标识

        Returns:
            浏览器实例, 不存在返回 None
        """
        return self._instances.get(identity)

    async def remove(self, identity: str) -> bool:
        """移除并关闭实例.

        Args:
            identity: 身份标识

        Returns:
            是否成功移除
        """
        async with self._lock:
            if identity not in self._instances:
                return False

            inst = self._instances.pop(identity)
            self._closed_count += 1

        await self._close_instance(inst)
        self._notify_evicted(identity)
        return True

    async def _close_instance(self, inst: "BrowserInstance") -> None:
        """关闭单个实例."""
        if inst.page_pool:
            await inst.page_pool.close_all()
        elif inst.page:
            try:
                await inst.page.close()
            except Exception:
                _logger.debug("关闭 Page 时出错 (忽略): %s", inst.identity, exc_info=True)

        if inst.context:
            try:
                await inst.context.close()
            except Exception:
                _logger.debug("关闭 Context 时出错 (忽略): %s", inst.identity, exc_info=True)

        if inst.browser:
            try:
                await inst.browser.close()
            except Exception:
                _logger.debug("关闭 Browser 时出错 (忽略): %s", inst.identity, exc_info=True)

    async def _evict_oldest(self) -> bool:
        """驱逐最久未使用的实例.

        Returns:
            是否成功驱逐
        """
        if not self._instances:
            return False

        oldest_key = min(self._instances, key=lambda k: self._instances[k].last_used)
        inst = self._instances.pop(oldest_key)
        self._closed_count += 1
        await self._close_instance(inst)
        self._notify_evicted(oldest_key)
        return True

    async def cleanup_idle(self) -> int:
        """清理空闲超时实例.

        Returns:
            清理的实例数量
        """
        async with self._lock:
            now = time.monotonic()
            to_remove = [
                k for k, v in self._instances.items() if (now - v.last_used) > self.idle_timeout
            ]
            instances = {k: self._instances.pop(k) for k in to_remove}
            self._closed_count += len(instances)

        for key, inst in instances.items():
            await self._close_instance(inst)
            self._notify_evicted(key)

        return len(to_remove)

    def start_periodic_cleanup(self, interval: float = 60) -> asyncio.Task:
        """启动定期清理任务.

        Args:
            interval: 清理间隔秒数

        Returns:
            asyncio Task
        """
        self._cleanup_task = asyncio.create_task(self._periodic_cleanup(interval))
        return self._cleanup_task

    async def _periodic_cleanup(self, interval: float) -> None:
        """定期清理循环.

        设计:
        - ``asyncio.CancelledError`` 是 shutdown 的正常信号, 静默退出.
        - 其他异常 **不** 被吞掉, 让上层 asyncio 任务失败以便被 observability
          看到 (否则清理逻辑出错时只能等到 idle 超时才暴露, 太迟).
        """
        while True:
            await asyncio.sleep(interval)
            count = await self.cleanup_idle()
            if count > 0:
                _logger.info("清理了 %d 个空闲实例", count)

    async def shutdown(self) -> None:
        """关闭所有实例并停止清理任务."""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self._cleanup_task = None

        async with self._lock:
            for inst in list(self._instances.values()):
                await self._close_instance(inst)
            self._instances.clear()

    @property
    def active_count(self) -> int:
        """当前活跃实例数."""
        return len(self._instances)

    @property
    def total_created(self) -> int:
        """历史创建总数."""
        return self._created_count

    @property
    def total_closed(self) -> int:
        """历史关闭总数."""
        return self._closed_count

    def get_all_stats(self) -> dict[str, Any]:
        """获取所有实例统计."""
        return {
            "active_count": self.active_count,
            "total_created": self._created_count,
            "total_closed": self._closed_count,
            "idle_timeout": self.idle_timeout,
            "max_instances": self.max_instances,
            "instances": {k: v.get_stats() for k, v in self._instances.items()},
        }
