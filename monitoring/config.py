# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""监控配置."""
from dataclasses import dataclass


@dataclass
class MonitorConfig:
    """监控配置."""

    app_name: str = "new_ding"
    health_endpoint: str = "http://localhost:8081/health"
    refresh_interval: int = 3
    max_events: int = 500
    max_log_lines: int = 200
    log_file_path: str = "logs/app.log"

    health_timeout: float = 5.0
    enable_console_exporter: bool = False

    phi_warning_threshold: float = 4.0
    phi_critical_threshold: float = 8.0


DEFAULT_CONFIG = MonitorConfig()


def get_config(**overrides) -> MonitorConfig:
    """获取配置，支持覆盖."""
    cfg = DEFAULT_CONFIG
    for key, value in overrides.items():
        if hasattr(cfg, key) and value is not None:
            cfg = dataclass_replace(cfg, **{key: value})
    return cfg


def dataclass_replace(obj, **changes):
    """简单的 dataclass replace 实现."""
    from dataclasses import replace
    return replace(obj, **changes)


__all__ = ["DEFAULT_CONFIG", "MonitorConfig", "get_config"]
