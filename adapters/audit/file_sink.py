# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""默认 AuditLog 订阅方 - JSONL 文件落盘.

设计要点:
- 异步 (aiofiles), 不阻塞 sender 的 apply_intents 路径
- 按日期切分 (audit-YYYY-MM-DD.jsonl), 便于外部 logrotate / 归档
- atomic append (不重写整个文件), 单文件大小由外部 logrotate 控制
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
from typing import TYPE_CHECKING

import aiofiles

from corepkg.runtime.events import AuditLogRaised

if TYPE_CHECKING:
    from corepkg.runtime.event import EventBus

logger = logging.getLogger(__name__)


class AuditFileSink:
    """JSONL 文件 Audit sink."""

    def __init__(self, dir: str = "./logs/audit") -> None:
        """初始化 sink.

        Args:
            dir: 落盘目录,自动创建 (mkdir -p).
        """
        self._dir = Path(dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, ts: float) -> Path:
        """生成当天 JSONL 文件路径.

        Args:
            ts: Unix 时间戳 (秒).

        Returns:
            Path: audit-YYYY-MM-DD.jsonl 完整路径.
        """
        return self._dir / f"audit-{datetime.fromtimestamp(ts):%Y-%m-%d}.jsonl"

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
            async with aiofiles.open(path, "a", encoding="utf-8") as f:
                await f.write(line + "\n")
        except Exception:
            # sink 故障绝不能影响 sender / handler 主路径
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
