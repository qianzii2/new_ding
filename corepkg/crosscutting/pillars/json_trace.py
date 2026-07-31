# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""JSON 格式日志处理器 - 支持日志聚合系统 (Loki/ELK).

提供 JSONL 格式输出,便于日志聚合系统摄取:
- 字段化: ts, level, logger, trace_id, message, module, line
- 标准 JSON: msgspec.json.encode 保证性能
- 滚动写入: 继承 RotatingFileHandler 的滚动逻辑
"""

from __future__ import annotations

import datetime
import logging
import pathlib
from logging.handlers import RotatingFileHandler
from typing import Any, override

import msgspec

from corepkg.runtime.trace import current_trace_id


class _JsonFormatter(logging.Formatter):
    """JSON 格式化器.

    输出结构:
    {
        "ts": "2026-07-29T10:30:00.000Z",
        "level": "INFO",
        "logger": "corepkg.runtime.sender",
        "trace_id": "abc123def456",
        "message": "发送成功 | target=order_bot",
        "module": "sender",
        "func": "apply_intents",
        "line": 123
    }
    """

    def __init__(self) -> None:
        """初始化格式化器."""
        super().__init__()

    @override
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.datetime.fromtimestamp(record.created, tz=datetime.UTC).strftime(
                "%Y-%m-%dT%H:%M:%S.%f"
            )[:-3]
            + "Z",
            "level": record.levelname,
            "logger": record.name,
            "trace_id": getattr(record, "trace_id", "-"),
            "message": record.getMessage(),
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
        }

        # 添加线程信息
        entry["thread"] = record.thread
        entry["thread_name"] = record.threadName

        # 添加进程信息
        entry["process"] = record.process

        # 添加异常信息
        if record.exc_info:
            entry["exception"] = {
                "type": getattr(record, "exc_type", record.exc_info[0].__name__),
                "message": getattr(record, "exc_msg", str(record.exc_info[1])),
            }

        # 添加额外字段 (通过 extra= 传入)
        if hasattr(record, "extra_data"):
            entry["data"] = record.extra_data

        return msgspec.json.encode(entry).decode("utf-8")


class _JsonTraceFilter(logging.Filter):
    """注入 trace_id 和额外数据到 record."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = current_trace_id()
        return True


class _JsonFileHandler(RotatingFileHandler):
    """JSONL 格式文件处理器.

    特性:
    - 输出 JSONL 格式 (每行一个 JSON 对象)
    - 自动注入 trace_id
    - 支持滚动写入
    """

    def __init__(
        self,
        filename: str,
        max_bytes: int = 10 * 1024 * 1024,
        backup_count: int = 5,
        encoding: str = "utf-8",
    ) -> None:
        """初始化 JSON 文件处理器.

        Args:
            filename: 日志文件路径.
            max_bytes: 单个文件最大字节数.
            backup_count: 保留的备份文件数.
            encoding: 编码格式.
        """
        super().__init__(
            filename,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding=encoding,
        )
        self.setFormatter(_JsonFormatter())
        self.addFilter(_JsonTraceFilter())


class _JsonConsoleHandler(logging.StreamHandler):
    """JSONL 格式控制台处理器.

    用于开发调试或容器日志收集.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(_JsonFormatter())
        self.addFilter(_JsonTraceFilter())


# =============================================================================
# 结构化日志辅助
# =============================================================================


def with_context(**kwargs: Any) -> dict[str, Any]:
    """创建带上下文的日志数据.

    用于 logger.info("message", extra={"extra_data": with_context(key=value)})

    Args:
        **kwargs: 上下文键值对.

    Returns:
        上下文字典.
    """
    return kwargs


class _StructuredLoggerAdapter(logging.LoggerAdapter):
    """结构化日志适配器.

    支持以字典形式传递上下文:
        logger.info("发送成功", extra={"extra_data": {"target": "order_bot", "count": 3}})

    等价于:
        logger.info("发送成功 | target=order_bot | count=3")
    """

    @override
    def process(self, msg: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        # 合并 extra_data
        extra = kwargs.get("extra", {})
        extra_data = extra.get("extra_data", {})
        context = getattr(self, "context", {})

        # 合并上下文
        merged = {**context, **extra_data}
        if merged:
            extra["extra_data"] = merged

        kwargs["extra"] = extra
        return msg, kwargs


def get_structured_logger(name: str, **context: Any) -> _StructuredLoggerAdapter:  # type: ignore[return-value]
    """获取结构化日志记录器.

    Args:
        name: logger 名称.
        **context: 默认上下文键值对.

    Returns:
        结构化日志适配器.
    """
    base = logging.getLogger(name)
    return _StructuredLoggerAdapter(base, {"context": context})


# =============================================================================
# JSON 日志配置辅助
# =============================================================================


def setup_json_logging(
    log_dir: str | pathlib.Path = "logs",
    filename: str = "app.json",
    level: str = "DEBUG",
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> _JsonFileHandler:
    """设置 JSON 日志处理器.

    Args:
        log_dir: 日志目录.
        filename: 日志文件名.
        level: 日志级别.
        max_bytes: 单个文件最大字节数.
        backup_count: 保留的备份文件数.

    Returns:
        配置好的 JSON 文件处理器.
    """
    log_path = pathlib.Path(log_dir)
    log_path.mkdir(exist_ok=True, parents=True)

    handler = _JsonFileHandler(
        str(log_path / filename),
        max_bytes=max_bytes,
        backup_count=backup_count,
    )
    handler.setLevel(getattr(logging, level.upper(), logging.DEBUG))

    return handler


__all__ = [
    "get_structured_logger",
    "setup_json_logging",
    "with_context",
]
