# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""统一日志 - 生产级 (带 trace_id, 分类日志, 结构化异常, 级别控制).

设计要点 (与历史 "每 logger 独立 handler" 反模式的区别):
- handler **只建一次**, 全部挂在 root logger 上, 子 logger 通过 ``propagate=True``
  冒泡到 root. 这样 app.log / error.log / console 只有一个文件句柄, 避免了
  多个 RotatingFileHandler 同时打开同一文件导致的 rotate 冲突与日志撕裂.
- 分类日志 (dispatch/handler/saga/sender) 用 ``_CategoryFilter`` 按 record.name
  路由到各自文件, 而不是每个 logger 各建一套分类 handler.
- 级别只有一个真值来源: ``logger.level`` (默认 NOTSET, 继承 root). 模块级覆盖
  (``APP_LOG_LEVEL_<MODULE>``) 和运行时 ``set_level()`` 都作用于 logger.level,
  不再去改 handler level.
"""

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
_RUNTIME_LOCK = threading.Lock()  # set_level / get_logger 初始化锁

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


# 模块级别覆盖映射 (env 初始化时读取一次)
_MODULE_LEVEL_OVERRIDES: dict[str, int] = {}


def _init_module_overrides() -> None:
    """初始化模块级别覆盖映射."""
    global _MODULE_LEVEL_OVERRIDES
    _MODULE_LEVEL_OVERRIDES = {}
    for key, value in os.environ.items():
        if key.startswith("APP_LOG_LEVEL_"):
            module_name = key[len("APP_LOG_LEVEL_") :].lower().replace("_", ".")
            _MODULE_LEVEL_OVERRIDES[module_name] = _parse_level(value)


def _module_override_for(logger_name: str) -> int | None:
    """返回 logger 命中的模块级覆盖级别 (最长前缀优先), 未命中返回 None.

    Args:
        logger_name: logger 名称.

    Returns:
        覆盖级别, 或 None.
    """
    lowered = logger_name.lower()
    best: tuple[int, int] | None = None  # (prefix_len, level)
    for module_name, level in _MODULE_LEVEL_OVERRIDES.items():
        if lowered == module_name or lowered.startswith(f"{module_name}."):
            if best is None or len(module_name) > best[0]:
                best = (len(module_name), level)
    return best[1] if best is not None else None


# =============================================================================
# 类别推断
# =============================================================================

_LogCategory = Literal["main", "dispatch", "handler", "saga", "sender"]

# 按最长前缀匹配的路由表: logger 名以某前缀开头时路由到对应分类文件.
# 注意: 这里用 startswith 而非 substring 匹配, 避免 "sender" 误匹配
# "message_handler_saga" 等包含子串的 logger 名. 未命中任何前缀时
# 回退到 "main".
_CATEGORY_ROUTES: list[tuple[str, _LogCategory]] = [
    # 精确前缀 (越长越靠前，做最长前缀匹配)
    ("corepkg.orchestration.saga", "saga"),
    ("saga", "saga"),
    ("corepkg.runtime.sender", "sender"),
    ("corepkg.runtime.peer", "sender"),
    ("adapters.messaging", "sender"),
    ("sender", "sender"),  # 简短名称兼容; 被 test_logging_advanced 锚定, 勿删
    ("corepkg.runtime.matching", "handler"),
    ("corepkg.runtime.handler", "handler"),
    ("app.handlers", "handler"),  # 必须在 "app." 之前
    ("features.", "handler"),
    ("dispatch_workflow", "dispatch"),  # 简短名称兼容; 被 test_logging_advanced 锚定, 勿删
    ("corepkg.runtime.", "dispatch"),
    ("corepkg.crosscutting.", "dispatch"),
    ("corepkg.", "dispatch"),
    ("app.", "dispatch"),
    ("adapters.", "dispatch"),
]


def _infer_category(name: str) -> _LogCategory:
    """从 logger 名称推断日志类别.

    使用显式前缀映射表, 按列表顺序做最长前缀匹配 (前缀越长越靠前).
    未命中任何前缀时回退到 "main".

    Args:
        name: logger 名称.

    Returns:
        日志类别.
    """
    lower = name.lower()
    for prefix, category in _CATEGORY_ROUTES:
        if lower.startswith(prefix):
            return category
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


class _CategoryFilter(logging.Filter):
    """按 record.name 的类别路由: 只有属于指定类别的记录才写入对应文件.

    挂在 root logger 的分类 handler 上, 替代历史 "每 logger 独立分类 handler".
    """

    def __init__(self, category: _LogCategory) -> None:
        super().__init__()
        self._category = category

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        return _infer_category(record.name) == self._category


# =============================================================================
# Handler 工厂
# =============================================================================


def _ensure_log_dir() -> pathlib.Path:
    """确保日志目录存在并返回其路径."""
    log_dir = pathlib.Path.cwd() / "logs"
    log_dir.mkdir(exist_ok=True, parents=True)
    return log_dir


def _make_rotating_file(
    filename: str,
    level: int,
    formatter: logging.Formatter,
    *filters: logging.Filter,
) -> RotatingFileHandler:
    """创建旋转文件处理器.

    Args:
        filename: 日志文件名.
        level: 日志级别.
        formatter: 格式化器.
        *filters: 附加的过滤器 (trace_id / structured / category).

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
    for f in filters:
        handler.addFilter(f)
    return handler


def _configure_root(*, console_level: int, file_level: int) -> None:
    """在 root logger 上一次性挂载所有 handler (仅执行一次).

    日志分布:
    - app.log: 所有日志 (DEBUG+)
    - dispatch.log / handler.log / saga.log / sender.log: 按 record.name 分类路由
    - error.log: 所有 WARNING+ (结构化异常格式)
    - console: 所有日志 (console_level+)
    """
    root = logging.getLogger()
    # root 保持最低级别, 让子 logger 的 level 与 handler level 各自生效.
    root.setLevel(logging.DEBUG)

    formatter = _MsFormatter(_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    trace_filter = _TraceIdFilter()
    structured_filter = _StructuredExceptionFilter()

    log_dir = _ensure_log_dir()

    # 1. 主日志文件 (所有 logger)
    root.addHandler(
        _make_rotating_file(
            str(log_dir / "app.log"),
            file_level,
            formatter,
            trace_filter,
            structured_filter,
        ),
    )

    # 2. 分类日志文件 (仅对应类别的 logger)
    for category in ("dispatch", "handler", "saga", "sender"):
        cat_dir = log_dir / category
        cat_dir.mkdir(exist_ok=True, parents=True)
        root.addHandler(
            _make_rotating_file(
                str(cat_dir / f"{category}.log"),
                file_level,
                formatter,
                trace_filter,
                structured_filter,
                _CategoryFilter(category),
            ),
        )

    # 3. 错误日志 (所有 WARNING+, 特殊格式)
    error_formatter = _MsFormatter(_ERROR_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    root.addHandler(
        _make_rotating_file(
            str(log_dir / "error.log"),
            logging.WARNING,
            error_formatter,
            trace_filter,
            structured_filter,
        ),
    )

    # 4. 控制台 (所有 logger)
    console = logging.StreamHandler()
    console.setLevel(console_level)
    console.setFormatter(formatter)
    console.addFilter(trace_filter)
    root.addHandler(console)


# =============================================================================
# 运行时级别调整
# =============================================================================

_RUNTIME_LEVELS: dict[str, int] = {}


def set_level(name: str, level: str) -> None:
    """运行时调整指定 logger 的日志级别 (作用于 logger.level).

    Args:
        name: logger 名称 (支持前缀匹配, 如 "corepkg" 匹配所有 corepkg.*)
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR/CRITICAL)
    """
    parsed_level = _parse_level(level)
    with _RUNTIME_LOCK:
        _RUNTIME_LEVELS[name.lower()] = parsed_level

        # 更新所有已存在的 logger 的 level
        root = logging.getLogger()
        for logger in list(root.manager.loggerDict.values()):
            if isinstance(logger, logging.Logger):
                logger_name = logger.name.lower()
                if logger_name == name.lower() or logger_name.startswith(f"{name.lower()}."):
                    logger.setLevel(parsed_level)


def get_level(name: str) -> int:
    """获取指定 logger 的有效日志级别.

    Args:
        name: logger 名称.

    Returns:
        int: 有效日志级别 (考虑继承).
    """
    return logging.getLogger(name).getEffectiveLevel()


# =============================================================================
# 主入口
# =============================================================================

_CONFIGURED = False


def _ensure_initialized() -> None:
    """确保 root logger 已配置 (仅执行一次, 线程安全)."""
    global _CONFIGURED
    if not _CONFIGURED:
        with _LOCK:
            if not _CONFIGURED:
                _init_module_overrides()
                console_level_str, file_level_str = _read_env_levels()
                _configure_root(
                    console_level=_parse_level(console_level_str),
                    file_level=_parse_level(file_level_str),
                )
                _CONFIGURED = True


def _apply_runtime_level(logger: logging.Logger) -> None:
    """应用运行时 set_level 与模块级覆盖到 logger.level (按最长前缀).

    优先级: 运行时 set_level > 模块级 env 覆盖.
    """
    lowered = logger.name.lower()
    with _RUNTIME_LOCK:
        # 运行时覆盖 (最长前缀优先)
        best_runtime: tuple[int, int] | None = None
        for name, level in _RUNTIME_LEVELS.items():
            if lowered == name or lowered.startswith(f"{name}."):
                if best_runtime is None or len(name) > best_runtime[0]:
                    best_runtime = (len(name), level)
    if best_runtime is not None:
        logger.setLevel(best_runtime[1])
        return
    # 模块级 env 覆盖
    if (override := _module_override_for(logger.name)) is not None:
        logger.setLevel(override)


def get_logger(name: str = "app") -> logging.Logger:
    """返回已配置的 Logger (handler 挂 root, 此处只返回 logger 本身).

    支持的特性:
    - 环境变量 APP_LOG_CONSOLE_LEVEL / APP_LOG_FILE_LEVEL 控制 handler 级别
    - 环境变量 APP_LOG_LEVEL_<MODULE> 控制模块级别 (作用于 logger.level)
    - 分类日志文件 (dispatch.log, handler.log, saga.log, sender.log)
    - 统一 error.log 收集所有 WARNING+
    - 结构化异常信息 (exc_type, exc_msg, exc_traceback)
    - 运行时 set_level() 调整 (作用于 logger.level)

    Args:
        name: logger 名称.

    Returns:
        logging.Logger: 配置好的 logger.
    """
    _ensure_initialized()

    logger = logging.getLogger(name)
    _apply_runtime_level(logger)
    return logger


__all__ = ["get_level", "get_logger", "set_level"]
