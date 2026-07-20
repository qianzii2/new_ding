# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""统一日志 - 简化版 (带 trace_id, console + rotating file)."""

from __future__ import annotations

import logging
import pathlib
import threading
import time
from logging.handlers import RotatingFileHandler
from typing import override

from .trace import current_trace_id

_LOCK = threading.Lock()

_LOG_FORMAT = (
    "%(asctime)s [%(levelname)s] [%(threadName)s] "
    "[%(filename)s:%(lineno)d] [%(trace_id)s] %(name)s: %(message)s"
)


class _MsFormatter(logging.Formatter):
    @override
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # type: ignore[override]
        ct = self.converter(record.created)
        if datefmt:
            s = time.strftime(datefmt, ct)
            return f"{s}.{int(record.msecs):03d}"
        return super().formatTime(record, datefmt)


class _TraceIdFilter(logging.Filter):
    """注入 trace_id 到日志 record 的 trace_id 属性."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = current_trace_id()
        return True


def _ensure_log_dir() -> str:
    log_dir = pathlib.Path.cwd() / "logs"
    log_dir.mkdir(exist_ok=True, parents=True)
    return str(log_dir)


def get_logger(name: str = "app") -> logging.Logger:
    """返回已配置的 Logger. 重复调用不重复添加 handler.

    Args:
        name: logger 名称.

    Returns:
        logging.Logger: 配置好的 logger.
    """
    logger = logging.getLogger(name)
    if getattr(logger, "_app_configured", False):
        return logger

    with _LOCK:
        if getattr(logger, "_app_configured", False):
            return logger

        logger.setLevel(logging.DEBUG)
        formatter = _MsFormatter(_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
        trace_filter = _TraceIdFilter()

        console = logging.StreamHandler()
        console.setLevel(logging.INFO)
        console.setFormatter(formatter)
        console.addFilter(trace_filter)

        log_path = pathlib.Path(_ensure_log_dir()) / "app.log"
        file_h = RotatingFileHandler(
            str(log_path),
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_h.setLevel(logging.DEBUG)
        file_h.setFormatter(formatter)
        file_h.addFilter(trace_filter)

        logger.addHandler(console)
        logger.addHandler(file_h)
        logger.propagate = False
        logger.__dict__["_app_configured"] = True
    return logger


__all__ = ["get_logger"]
