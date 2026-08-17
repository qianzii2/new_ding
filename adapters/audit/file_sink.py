# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""默认 AuditLog 订阅方 - JSONL 文件落盘.

设计要点:
- 异步 (aiofiles), 不阻塞 sender 的 apply_intents 路径
- 按日期切分 (audit-YYYY-MM-DD.jsonl), 便于外部 logrotate / 归档
- 缓存文件句柄: 同一天内复用打开的文件句柄, 日期切换时关闭旧句柄打开新句柄
  (历史实现每次写入都 open→write→close, 高频审计场景下产生大量 syscall)
- 序列化失败兜底 ``default=str``, 任何不可 JSON 化的值都强制转字符串
  (审计不应因为 payload 含 datetime / Decimal / 自定义类而 silently drop)
- IO 异常被吞掉并记日志, 避免 sink 故障影响业务路径

不要在本模块做 "审计就一定存在" 的承诺;生产环境若需合规
(等保 / GDPR / SOC2),应换为 ELK / Splunk / 远程审计服务订阅方.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiofiles

from corepkg.runtime.events import AuditLogRaised

if TYPE_CHECKING:
    from corepkg.runtime.event import EventBus

logger = logging.getLogger(__name__)


class AuditFileSink:
    """JSONL 文件 Audit sink.

    缓存文件句柄以提升高频写入性能:
    - 同一天内复用同一个文件句柄 (append mode)
    - 日期切换时自动关闭旧句柄、打开新句柄
    - 句柄故障时自动重置 (下次写入重新打开)
    """

    def __init__(self, dir: str = "./logs/audit") -> None:
        """初始化 sink.

        Args:
            dir: 落盘目录,自动创建 (mkdir -p).
        """
        self._dir = Path(dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._handle: Any = None  # aiofiles 异步文件句柄
        self._handle_path: Path | None = None  # 当前句柄对应的路径

    def _path_for(self, ts: float) -> Path:
        """生成当天 JSONL 文件路径.

        Args:
            ts: Unix 时间戳 (秒).

        Returns:
            Path: audit-YYYY-MM-DD.jsonl 完整路径.
        """
        return self._dir / f"audit-{datetime.fromtimestamp(ts):%Y-%m-%d}.jsonl"

    async def _get_handle(self, path: Path) -> Any | None:
        """获取或创建文件句柄.

        路径变化时关闭旧句柄并打开新句柄; 句柄写入失败时返回 None,
        调用方应跳过本次写入.

        Args:
            path: 目标文件路径.

        Returns:
            aiofiles 异步文件句柄, 或 None (打开失败).
        """
        if self._handle_path == path and self._handle is not None:
            return self._handle

        # 关闭旧句柄 (忽略异常, 旧句柄已不可用)
        if self._handle is not None:
            try:
                await self._handle.close()
            except Exception:
                pass
            self._handle = None
            self._handle_path = None

        # 打开新句柄
        try:
            self._handle = await aiofiles.open(path, "a", encoding="utf-8")
            self._handle_path = path
            return self._handle
        except OSError as exc:
            logger.warning("audit sink 文件打开失败 | path=%s | %s", path, exc)
            self._handle = None
            self._handle_path = None
            return None

    async def close(self) -> None:
        """关闭文件句柄, 释放资源.

        应在应用停止时调用, 确保缓冲数据落盘.
        """
        if self._handle is not None:
            try:
                await self._handle.close()
            except Exception:
                pass
            self._handle = None
            self._handle_path = None

    async def on_audit(self, event: AuditLogRaised) -> None:
        """订阅回调: 把事件追加到当天 JSONL 文件."""
        try:
            line = json.dumps(
                {
                    "action": event.action,
                    "payload": event.payload,
                    "env_id": event.env_id,
                    "trace_id": event.trace_id,
                    "ts": event.timestamp,
                },
                default=str,
                ensure_ascii=False,
            )
            path = self._path_for(
                event.timestamp if event.timestamp > 0 else datetime.now().timestamp()
            )
            handle = await self._get_handle(path)
            if handle is None:
                return  # 文件打开失败, 已记录日志
            await handle.write(line + "\n")
            await handle.flush()  # 确保数据立即落盘, 避免测试/审计读不到最新数据
        except Exception:
            # sink 故障绝不能影响 sender / handler 主路径
            # 同时重置句柄, 下次写入时重新打开
            self._handle = None
            self._handle_path = None
            logger.exception(
                "audit sink write failed | action=%s | env_id=%s",
                event.action,
                event.env_id,
            )


def install(bus: EventBus, dir: str = "./logs/audit") -> AuditFileSink:
    """注册 AuditFileSink 到 EventBus.

    Args:
        bus: EventBus 实例.
        dir: 落盘目录.

    Returns:
        AuditFileSink: 已注册的 sink 实例 (持有引用便于测试 unsubscribe).
    """
    sink = AuditFileSink(dir)
    bus.subscribe(AuditLogRaised, sink.on_audit)
    logger.info("AuditFileSink installed | dir=%s", dir)
    return sink


__all__ = ["AuditFileSink", "install"]