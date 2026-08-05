# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""监控配置."""

from dataclasses import dataclass, replace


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


def get_config(**overrides: object) -> MonitorConfig:
    """获取配置，支持覆盖.

    仅覆盖 ``overrides`` 中既存在于 ``MonitorConfig`` 字段、且值非 ``None`` 的项.
    注意: 这里 **不会** 修改 ``DEFAULT_CONFIG`` 本身 (Python 字符串/数值/容器均按值
    复制语义, ``replace`` 返回新实例); 下次再调用会再次从同一默认出发, 行为可预测.
    """
    cfg = DEFAULT_CONFIG
    for key, value in overrides.items():
        if value is None or not hasattr(cfg, key):
            continue
        cfg = replace(cfg, **{key: value})
    return cfg


__all__ = ["DEFAULT_CONFIG", "MonitorConfig", "get_config"]
