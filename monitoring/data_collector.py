# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据采集器 - 从 App HTTP 端点和日志文件采集数据."""

import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiofiles
import aiohttp

from monitoring.config import MonitorConfig
from monitoring.state import StateManager

logger = logging.getLogger(__name__)

# 反向 seek 时的块大小;8KB 是大多数 FS page size 的整数倍,IO 效率最高.
_TAIL_BLOCK_SIZE = 8192


@dataclass
class HealthResponse:
    """健康响应."""

    lifecycle: str
    peers: dict[str, dict]
    success: bool
    error: str | None = None


class DataCollector:
    """数据采集器."""

    def __init__(self, config: MonitorConfig | None = None):
        self.config = config or MonitorConfig()
        self._client: aiohttp.ClientSession | None = None
        self._last_log_size = 0
        self._log_file_path = Path(self.config.log_file_path)

    async def _get_client(self) -> aiohttp.ClientSession:
        """获取 HTTP 客户端."""
        if self._client is None or self._client.closed:
            timeout = aiohttp.ClientTimeout(total=self.config.health_timeout)
            self._client = aiohttp.ClientSession(timeout=timeout)
        return self._client

    async def close(self):
        """关闭客户端."""
        if self._client and not self._client.closed:
            await self._client.close()

    async def fetch_health(self) -> HealthResponse:
        """从 /health 端点获取健康数据."""
        try:
            client = await self._get_client()
            async with client.get(self.config.health_endpoint) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return HealthResponse(
                        lifecycle=data.get("lifecycle", "UNKNOWN"),
                        peers=data.get("peers", {}),
                        success=True,
                    )
                return HealthResponse(
                    lifecycle="ERROR",
                    peers={},
                    success=False,
                    error=f"HTTP {resp.status}",
                )
        except aiohttp.ClientError as e:
            return HealthResponse(
                lifecycle="ERROR",
                peers={},
                success=False,
                error=str(e),
            )
        except TimeoutError:
            return HealthResponse(
                lifecycle="TIMEOUT",
                peers={},
                success=False,
                error="Request timeout",
            )
        except Exception as e:
            return HealthResponse(
                lifecycle="ERROR",
                peers={},
                success=False,
                error=str(e),
            )

    def update_state_from_health(self, health: HealthResponse) -> None:
        """将健康数据更新到状态管理器."""
        StateManager.update_app_lifecycle(health.lifecycle)

        for peer_name, peer_data in health.peers.items():
            peer_info = {
                "status": peer_data.get("status", "UNKNOWN"),
                "phi": peer_data.get("phi", 0.0),
                "host": peer_name,
                "port": 0,
            }
            StateManager.update_health(peer_name, peer_info)

        for peer_name in list(StateManager.get("health_data", {}).keys()):
            if peer_name not in health.peers:
                peer_data = StateManager.get("health_data", {}).get(peer_name)
                if peer_data:
                    StateManager.update_health(
                        peer_name,
                        {
                            "status": "UNKNOWN",
                            "phi": 0.0,
                            "host": peer_data.host if hasattr(peer_data, "host") else peer_name,
                            "port": peer_data.port if hasattr(peer_data, "port") else 0,
                        },
                    )

    async def read_recent_logs(self, lines: int | None = None) -> list[dict[str, Any]]:
        """异步读取日志文件末尾 N 行 (反向 seek,不加载整个文件).

        Args:
            lines: 最多返回的行数;None 时用 ``self.config.max_log_lines``.

        Returns:
            list[dict[str, Any]]: 解析后的日志条目列表,按文件顺序(最旧 -> 最新).

        Notes:
            - 全程异步 (aiofiles),不阻塞 Streamlit 主事件循环
            - 反向 seek 只读必要的尾部字节,100MB 文件也只读 ~64KB
            - 文件不存在 / 0 字节 / 解析异常 都返回空 list,不抛
        """
        if lines is None:
            lines = self.config.max_log_lines
        if lines <= 0:
            return []
        if not self._log_file_path.exists():
            return []

        try:
            buf = await self._read_tail_bytes(lines)
            if not buf:
                return []

            # buf 末尾可能含一个空字节 (文件以 \n 结尾),split 后会有空串;过滤掉
            raw_lines = buf.split(b"\n")
            # 保留最后 N 行非空字节
            non_empty = [ln for ln in raw_lines if ln]
            recent_bytes = non_empty[-lines:]

            logs: list[dict[str, Any]] = []
            for raw in recent_bytes:
                try:
                    text = raw.decode("utf-8", errors="replace")
                except Exception:
                    continue
                parsed = self._parse_log_line(text)
                if parsed:
                    logs.append(parsed)
            return logs
        except Exception:
            logger.exception("read_recent_logs failed | path=%s", self._log_file_path)
            return []

    async def _read_tail_bytes(self, lines: int) -> bytes:
        """反向 seek 读取文件末尾至少 ``lines`` 行的字节.

        Args:
            lines: 至少需要的行数.

        Returns:
            bytes: 读取到的字节(含末尾换行符).
        """
        async with aiofiles.open(self._log_file_path, "rb") as f:
            await f.seek(0, 2)  # SEEK_END
            file_size = await f.tell()
            if file_size == 0:
                return b""

            pos = file_size
            buf = b""
            newline_count = 0
            # 反向累积块,直到看到至少 ``lines`` 个换行符或读完
            while pos > 0 and newline_count <= lines:
                read_size = min(_TAIL_BLOCK_SIZE, pos)
                pos -= read_size
                await f.seek(pos)
                chunk = await f.read(read_size)
                buf = chunk + buf
                newline_count = buf.count(b"\n")
            return buf

    async def tail_logs(self, callback, lines: int = 50) -> list[dict[str, Any]]:
        """异步 tail 日志文件,返回自上次调用以来的新增行.

        Args:
            callback: 每条新日志触发一次的同步回调;None 则跳过.
            lines: 保留参数兼容,实际增量由文件大小决定.

        Returns:
            list[dict[str, Any]]: 新增的日志条目列表.
        """
        if not self._log_file_path.exists():
            return []

        try:
            # stat 是 sync 调用,但只是 inode 元信息查询,不涉及文件内容 IO,
            # 在主流 FS 上微秒级,不阻塞事件循环.
            current_size = self._log_file_path.stat().st_size

            if current_size < self._last_log_size:
                # 文件被截断/轮转,从头开始
                self._last_log_size = 0

            if current_size == self._last_log_size:
                return []

            async with aiofiles.open(self._log_file_path, encoding="utf-8") as f:
                await f.seek(self._last_log_size)
                new_text = await f.read(current_size - self._last_log_size)

            self._last_log_size = current_size
            new_lines = new_text.splitlines()

            logs: list[dict[str, Any]] = []
            for line in new_lines:
                parsed = self._parse_log_line(line)
                if not parsed:
                    continue
                logs.append(parsed)
                if callback:
                    callback(parsed)

            return logs
        except Exception:
            logger.exception("tail_logs failed | path=%s", self._log_file_path)
            return []

    def _parse_log_line(self, line: str) -> dict[str, Any] | None:
        """解析单行日志."""
        if not line.strip():
            return None

        pattern = (
            r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[^ ]*)\s*"
            r"\[([A-Z]+)\]\s*"
            r"\[([^\]]+)\]\s*"
            r"\[([^\]]+)\]\s*"
            r"\[([^\]]+)\]\s*"
            r"([\w.]+):\s*"
            r"(.*)$"
        )

        match = re.match(pattern, line)
        if match:
            message = match.group(6).strip()
            tail = match.group(7).strip() if match.group(7) else ""
            return {
                "timestamp": match.group(1),
                "level": match.group(2),
                "thread": match.group(3),
                "trace_id": match.group(4),
                "logger": match.group(5),
                "message": f"{message}: {tail}" if tail else message,
            }

        simple_pattern = r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[^ ]*)\s*\[([A-Z]+)\]\s*(.*)$"
        simple_match = re.match(simple_pattern, line)
        if simple_match:
            return {
                "timestamp": simple_match.group(1),
                "level": simple_match.group(2),
                "thread": "-",
                "trace_id": "-",
                "logger": "-",
                "message": simple_match.group(3).strip(),
            }

        return {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "level": "INFO",
            "thread": "-",
            "trace_id": "-",
            "logger": "-",
            "message": line.strip(),
        }

    def parse_events_from_logs(self, logs: list[dict[str, Any]]) -> None:
        """从日志中解析事件并更新状态."""

        for log in logs:
            message = log.get("message", "")

            if log.get("level") == "ERROR":
                if "handler" in message.lower() or "exception" in message.lower():
                    StateManager.add_event(
                        "HandlerFailed",
                        {
                            "message": message,
                            "trace_id": log.get("trace_id", ""),
                            "logger": log.get("logger", ""),
                        },
                        level="error",
                    )

            if "健康监控" in message or "peer" in message.lower():
                if "已死亡" in message or "dead" in message.lower():
                    StateManager.add_event(
                        "PeerDied",
                        {
                            "message": message,
                            "peer": self._extract_peer_name(message),
                        },
                        level="error",
                    )
                elif "变更" in message or "changed" in message.lower():
                    StateManager.add_event(
                        "PeerHealthChanged",
                        {
                            "message": message,
                            "peer": self._extract_peer_name(message),
                        },
                        level="warning",
                    )

    def _extract_peer_name(self, message: str) -> str:
        """从消息中提取 peer 名称."""
        patterns = [
            r"peer[=:\s]+(\S+)",
            r"name[=:\s]+(\S+)",
            r"对端[=:\s]+(\S+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, message, re.IGNORECASE)
            if match:
                return match.group(1)
        return "unknown"

    async def collect_once(self) -> HealthResponse:
        """执行一次完整的数据采集."""
        health = await self.fetch_health()
        self.update_state_from_health(health)

        logs = await self.read_recent_logs(100)
        self.parse_events_from_logs(logs)

        return health


def create_collector(config: MonitorConfig | None = None) -> DataCollector:
    """创建采集器实例."""
    return DataCollector(config)


__all__ = ["DataCollector", "HealthResponse", "create_collector"]
