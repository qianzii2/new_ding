# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""统一日志 - 生产级 (带 trace_id, 分类日志, 结构化异常, 级别控制)."""

from __future__ import annotations

import logging
import os
import pathlib
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler
from typing import Literal, override

from .trace import current_trace_id

_LOCK = threading.Lock()

_LOG_FORMAT = (
    "%(asctime)s [%(levelname)s] [%(threadName)s] "
    "[%(filename)s:%(lineno)d] [%(trace_id)s] %(name)s: %(message)s"
)

_ERROR_LOG_FORMAT = (
    "%(asctime)s [%(levelname)s] [%(trace_id)s] %(name)s: %(message)s"
    " | exc_type=%(exc_type)s | exc_msg=%(exc_msg)s"
)

# =============================================================================
# 日志级别配置
# =============================================================================

_LevelConfig = tuple[str, str]  # (console_level, file_level)


def _parse_level(level_str: str) -> int:
    """解析日志级别字符串.

    Args:
        level_str: 日志级别字符串.

    Returns:
        int: 日志级别 int 值.
    """
    return getattr(logging, level_str.upper(), logging.INFO)


def _read_env_levels() -> _LevelConfig:
    """从环境变量读取日志级别配置.

    Returns:
        _LevelConfig: (console_level, file_level) 元组.
    """
    console = os.environ.get("APP_LOG_CONSOLE_LEVEL", "INFO").upper()
    file_level = os.environ.get("APP_LOG_FILE_LEVEL", "DEBUG").upper()

    # APP_LOG_LEVEL 会同时覆盖两者
    if override_level := os.environ.get("APP_LOG_LEVEL"):
        console = override_level.upper()
        file_level = override_level.upper()

    return (console, file_level)


# 模块级别覆盖映射
_MODULE_LEVEL_OVERRIDES: dict[str, int] = {}


def _init_module_overrides() -> None:
    """初始化模块级别覆盖映射."""
    global _MODULE_LEVEL_OVERRIDES
    _MODULE_LEVEL_OVERRIDES = {}
    for key, value in os.environ.items():
        if key.startswith("APP_LOG_LEVEL_"):
            module_name = key[len("APP_LOG_LEVEL_") :].lower().replace("_", ".")
            _MODULE_LEVEL_OVERRIDES[module_name] = _parse_level(value)


def _resolve_level(
    base_level: str,
    logger_name: str,
) -> int:
    """解析 logger 的实际日志级别.

    优先级: 模块覆盖 > base_level

    Args:
        base_level: 基础日志级别.
        logger_name: logger 名称.

    Returns:
        int: 日志级别 int 值.
    """
    # 检查模块级别覆盖
    for module_name, level in _MODULE_LEVEL_OVERRIDES.items():
        if logger_name.startswith(module_name):
            return level
    return _parse_level(base_level)


# =============================================================================
# 类别推断
# =============================================================================

_LogCategory = Literal["main", "dispatch", "handler", "saga", "sender"]


def _infer_category(name: str) -> _LogCategory:
    """从 logger 名称推断日志类别.

    Args:
        name: logger 名称.

    Returns:
        日志类别.
    """
    lower_name = name.lower()
    if "saga" in lower_name:
        return "saga"
    if "sender" in lower_name or "peer" in lower_name:
        return "sender"
    if "dispatch" in lower_name or "container" in lower_name:
        return "dispatch"
    if "handler" in lower_name or "matching" in lower_name:
        return "handler"
    return "main"


# =============================================================================
# Formatter
# =============================================================================


class _MsFormatter(logging.Formatter):
    @override
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # type: ignore[override]
        ct = self.converter(record.created)
        if datefmt:
            s = time.strftime(datefmt, ct)
            return f"{s}.{int(record.msecs):03d}"
        return super().formatTime(record, datefmt)


# =============================================================================
# Filters
# =============================================================================


class _TraceIdFilter(logging.Filter):
    """注入 trace_id 到日志 record 的 trace_id 属性."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = current_trace_id()
        return True


class _StructuredExceptionFilter(logging.Filter):
    """捕获异常信息并结构化注入到 record 属性."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info:
            exc_type, exc_value, _ = record.exc_info
            record.exc_type = exc_type.__name__ if exc_type else "Unknown"
            record.exc_msg = str(exc_value) if exc_value else ""
            # 保留简短堆栈用于 error.log
            try:
                record.exc_traceback = "".join(traceback.format_exception(*record.exc_info))
            except Exception:
                record.exc_traceback = ""
        else:
            record.exc_type = ""
            record.exc_msg = ""
            record.exc_traceback = ""
        return True


# =============================================================================
# Handler 工厂
# =============================================================================


def _ensure_log_dir() -> str:
    """确保日志目录存在.

    Returns:
        str: 日志目录路径.
    """
    log_dir = pathlib.Path.cwd() / "logs"
    log_dir.mkdir(exist_ok=True, parents=True)
    return str(log_dir)


def _ensure_category_dir(category: _LogCategory) -> pathlib.Path:
    """确保类别日志目录存在.

    Args:
        category: 日志类别.

    Returns:
        pathlib.Path: 类别目录路径.
    """
    log_dir = pathlib.Path(_ensure_log_dir())
    if category != "main":
        cat_dir = log_dir / category
        cat_dir.mkdir(exist_ok=True, parents=True)
        return cat_dir
    return log_dir


def _make_file_handler(
    filename: str,
    level: int,
    formatter: logging.Formatter,
    trace_filter: logging.Filter,
    structured_filter: logging.Filter,
) -> RotatingFileHandler:
    """创建旋转文件处理器.

    Args:
        filename: 日志文件名.
        level: 日志级别.
        formatter: 格式化器.
        trace_filter: trace_id 过滤器.
        structured_filter: 结构化异常过滤器.

    Returns:
        RotatingFileHandler: 旋转文件处理器.
    """
    handler = RotatingFileHandler(
        filename,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(formatter)
    handler.addFilter(trace_filter)
    handler.addFilter(structured_filter)
    return handler


def _setup_handlers(
    *,
    name: str,
    console_level: int,
    file_level: int,
    formatter: _MsFormatter,
    trace_filter: _TraceIdFilter,
    structured_filter: _StructuredExceptionFilter,
) -> list[logging.Handler]:
    """创建并返回所需 handler 列表.

    Args:
        name: logger 名称.
        console_level: 控制台日志级别.
        file_level: 文件日志级别.
        formatter: 日志格式化器.
        trace_filter: trace_id 过滤器.
        structured_filter: 结构化异常过滤器.

    Returns:
        list[logging.Handler]: handler 列表.

    日志分布:
    - app.log: 所有日志 (DEBUG+)
    - dispatch.log: dispatch 流程 (DEBUG+)
    - handler.log: handler 执行 (DEBUG+)
    - saga.log: saga 编排 (DEBUG+)
    - sender.log: 发送流程 (DEBUG+)
    - error.log: 所有 WARNING+ (所有类别汇总)
    """
    category = _infer_category(name)
    handlers: list[logging.Handler] = []

    # 1. 主日志文件 (所有 logger 都写入)
    log_dir = pathlib.Path(_ensure_log_dir())
    main_file = _make_file_handler(
        str(log_dir / "app.log"),
        file_level,
        formatter,
        trace_filter,
        structured_filter,
    )
    handlers.append(main_file)

    # 2. 分类日志文件 (仅特定类别)
    if category != "main":
        cat_dir = _ensure_category_dir(category)
        cat_file = _make_file_handler(
            str(cat_dir / f"{category}.log"),
            file_level,
            formatter,
            trace_filter,
            structured_filter,
        )
        handlers.append(cat_file)

    # 3. 错误日志 (所有 WARNING+,使用特殊格式)
    error_dir = pathlib.Path(_ensure_log_dir())
    error_formatter = _MsFormatter(_ERROR_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    error_file = RotatingFileHandler(
        str(error_dir / "error.log"),
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    error_file.setLevel(logging.WARNING)
    error_file.setFormatter(error_formatter)
    error_file.addFilter(trace_filter)
    error_file.addFilter(structured_filter)
    handlers.append(error_file)

    # 4. 控制台 (所有 logger)
    console = logging.StreamHandler()
    console.setLevel(console_level)
    console.setFormatter(formatter)
    console.addFilter(trace_filter)
    handlers.append(console)

    return handlers


# =============================================================================
# 运行时级别调整
# =============================================================================

_RUNTIME_LEVELS: dict[str, int] = {}


def set_level(name: str, level: str) -> None:
    """运行时调整指定 logger 的日志级别.

    Args:
        name: logger 名称 (支持前缀匹配, 如 "corepkg" 匹配所有 corepkg.*)
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR/CRITICAL)
    """
    parsed_level = _parse_level(level)
    _RUNTIME_LEVELS[name.lower()] = parsed_level

    # 更新所有已存在的 logger
    root = logging.getLogger()
    for logger in list(root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            logger_name = logger.name.lower()
            if logger_name == name.lower() or logger_name.startswith(f"{name.lower()}."):
                for handler in logger.handlers:
                    handler.setLevel(parsed_level)


def get_level(name: str) -> int:
    """获取指定 logger 的当前日志级别.

    Args:
        name: logger 名称.

    Returns:
        int: 日志级别.
    """
    logger = logging.getLogger(name)
    return logger.level


# =============================================================================
# 主入口
# =============================================================================

_CONFIGURED = False


def _ensure_initialized() -> None:
    """确保模块级别覆盖已初始化 (仅执行一次, 线程安全)."""
    global _CONFIGURED
    if not _CONFIGURED:
        with _LOCK:
            if not _CONFIGURED:
                _init_module_overrides()
                _CONFIGURED = True


def get_logger(name: str = "app") -> logging.Logger:
    """返回已配置的 Logger. 重复调用不重复添加 handler.

    支持的特性:
    - 环境变量 APP_LOG_CONSOLE_LEVEL / APP_LOG_FILE_LEVEL 控制级别
    - 环境变量 APP_LOG_LEVEL_<MODULE> 控制模块级别
    - 分类日志文件 (dispatch.log, handler.log, saga.log, sender.log)
    - 统一 error.log 收集所有 WARNING+
    - 结构化异常信息 (exc_type, exc_msg, exc_traceback)
    - 运行时 set_level() 调整

    Args:
        name: logger 名称.

    Returns:
        logging.Logger: 配置好的 logger.
    """
    _ensure_initialized()

    logger = logging.getLogger(name)
    if getattr(logger, "_app_configured", False):
        # 检查运行时级别覆盖
        if name.lower() in _RUNTIME_LEVELS:
            for handler in logger.handlers:
                handler.setLevel(_RUNTIME_LEVELS[name.lower()])
        return logger

    with _LOCK:
        if getattr(logger, "_app_configured", False):
            return logger

        console_level_str, file_level_str = _read_env_levels()

        logger.setLevel(logging.DEBUG)
        formatter = _MsFormatter(_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
        trace_filter = _TraceIdFilter()
        structured_filter = _StructuredExceptionFilter()

        console_level = _resolve_level(console_level_str, name)
        file_level = _resolve_level(file_level_str, name)

        handlers = _setup_handlers(
            name=name,
            console_level=console_level,
            file_level=file_level,
            formatter=formatter,
            trace_filter=trace_filter,
            structured_filter=structured_filter,
        )

        for handler in handlers:
            logger.addHandler(handler)
        logger.propagate = False
        logger.__dict__["_app_configured"] = True

    return logger


__all__ = ["get_level", "get_logger", "set_level"]
