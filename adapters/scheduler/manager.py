# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SchedulerManager - 统一调度管理器.

管理多个调度源的生命周期,提供统一的:
- 添加/移除调度源
- 暂停/恢复单个源
- 动态增删任务
- 统一启停
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)


class SchedulerManager:
    """统一调度管理器.

    管理多个 SchedulerSource 的生命周期,类似于 LifecycleManager 管理爬虫实例.

    示例::

        manager = SchedulerManager()
        manager.add_source(tick_source)
        manager.add_source(interval_source)

        await manager.start(dispatch_fn)

        # 动态管理
        manager.pause_source("tick")
        manager.resume_source("tick")
        manager.remove_source("interval")

        await manager.stop()
    """

    def __init__(self) -> None:
        self._sources: dict[str, Source] = {}
        self._dispatch: DispatchFn | None = None
        self._running = False
        self._lock = asyncio.Lock()

    @property
    def source_names(self) -> list[str]:
        """列出所有已注册的数据源名称."""
        return list(self._sources.keys())

    @property
    def is_running(self) -> bool:
        """是否正在运行."""
        return self._running

    async def add_source(self, source: Source) -> bool:
        """添加一个调度源.

        Args:
            source: 要添加的 Source 实例.

        Returns:
            bool: 是否添加成功(同名源已存在时返回 False).
        """
        async with self._lock:
            if source.name in self._sources:
                logger.warning("调度源已存在 | name=%s", source.name)
                return False
            self._sources[source.name] = source
            logger.info("调度源已添加 | name=%s", source.name)

            # 如果管理器已在运行,自动启动新添加的源
            if self._running and self._dispatch is not None:
                await source.start(self._dispatch)

            return True

    async def remove_source(self, name: str) -> bool:
        """移除一个调度源.

        Args:
            name: 调度源名称.

        Returns:
            bool: 是否成功移除.
        """
        async with self._lock:
            if name not in self._sources:
                return False

            source = self._sources.pop(name)

            # 如果源正在运行,先停止它
            try:
                await source.stop()
            except Exception:
                logger.debug("停止调度源时异常 | name=%s", name)

            logger.info("调度源已移除 | name=%s", name)
            return True

    async def get_source(self, name: str) -> Source | None:
        """获取指定名称的调度源.

        Args:
            name: 调度源名称.

        Returns:
            Source | None: 对应的调度源,不存在返回 None.
        """
        return self._sources.get(name)

    def pause_source(self, name: str) -> bool:
        """暂停指定调度源.

        通用暂停:尝试调用 pause() 方法.
        不支持暂停的源会记录警告.

        Args:
            name: 调度源名称.

        Returns:
            bool: 是否成功暂停.
        """
        if name not in self._sources:
            return False

        source = self._sources[name]
        if hasattr(source, "pause") and callable(source.pause):
            source.pause()
            logger.info("调度源已暂停 | name=%s", name)
            return True

        logger.warning("调度源不支持暂停 | name=%s", name)
        return False

    def resume_source(self, name: str) -> bool:
        """恢复指定调度源.

        Args:
            name: 调度源名称.

        Returns:
            bool: 是否成功恢复.
        """
        if name not in self._sources:
            return False

        source = self._sources[name]
        if hasattr(source, "resume") and callable(source.resume):
            source.resume()
            logger.info("调度源已恢复 | name=%s", name)
            return True

        logger.warning("调度源不支持恢复 | name=%s", name)
        return False

    def pause_all(self) -> None:
        """暂停所有调度源.

        Note: 此方法为同步,pause_source 本身是同步的(只是设置标记).
        """
        for name in list(self._sources.keys()):
            self.pause_source(name)
        logger.info("所有调度源已暂停 | count=%d", len(self._sources))

    def resume_all(self) -> None:
        """恢复所有调度源.

        Note: 此方法为同步,resume_source 本身是同步的(只是设置标记).
        """
        for name in list(self._sources.keys()):
            self.resume_source(name)
        logger.info("所有调度源已恢复 | count=%d", len(self._sources))

    async def start(self, dispatch: DispatchFn) -> None:
        """启动所有调度源.

        Args:
            dispatch: 分发函数.
        """
        self._dispatch = dispatch
        self._running = True

        for name, source in self._sources.items():
            try:
                await source.start(dispatch)
                logger.info("调度源已启动 | name=%s", name)
            except Exception:
                logger.exception("调度源启动失败 | name=%s", name)

        logger.info("SchedulerManager 已启动 | sources=%d", len(self._sources))

    async def stop(self) -> None:
        """停止所有调度源."""
        self._running = False
        self._dispatch = None

        # 停止所有源
        for name, source in list(self._sources.items()):
            try:
                await source.stop()
                logger.info("调度源已停止 | name=%s", name)
            except Exception:
                logger.debug("停止调度源时异常 | name=%s", name)

        logger.info("SchedulerManager 已停止")

    def get_status(self) -> dict[str, Any]:
        """获取所有调度源的状态.

        Returns:
            dict[str, Any]: 状态字典.
        """
        result: dict[str, Any] = {
            "running": self._running,
            "source_count": len(self._sources),
            "sources": {},
        }

        for name, source in self._sources.items():
            source_info: dict[str, Any] = {"type": type(source).__name__}

            # 尝试获取额外状态信息
            if hasattr(source, "state"):
                state = source.state
                if hasattr(state, "name"):
                    source_info["state"] = state.name
                else:
                    source_info["state"] = str(state)

            if hasattr(source, "is_running"):
                source_info["is_running"] = source.is_running()

            if hasattr(source, "is_paused"):
                source_info["is_paused"] = source.is_paused()

            # IntervalSource 特有
            if hasattr(source, "list_tasks"):
                try:
                    source_info["tasks"] = source.list_tasks()
                except Exception:
                    pass

            result["sources"][name] = source_info

        return result


__all__ = ["SchedulerManager"]
