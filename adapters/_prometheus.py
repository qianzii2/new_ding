# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Prometheus 文本格式导出工具.

统一 scheduler/database/crawlers 三套 MetricsCollector 的 to_prometheus /
export_prometheus 方法, 消除重复的 key 解析与格式化逻辑.
"""

from __future__ import annotations

from typing import Any


def format_prometheus(
    counters: dict[str, float],
    histograms: dict[str, list[float]],
    gauges: dict[str, float],
) -> str:
    """将 counters / histograms / gauges 格式化为 Prometheus 文本.

    key 格式为 ``{prefix}_{name}{{label=value,...}}``, 本函数解析出 metric_name
    与 labels 部分, 按 Prometheus 文本格式逐行输出.

    注意: 不生成 HELP / TYPE 行, 调用方按需自行添加.
    """
    lines: list[str] = []

    for key, value in sorted(counters.items()):
        name = key.split("{")[0] if "{" in key else key
        label = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
        lines.append(f"{name}{label} {value}")

    for key, stats in sorted(histograms.items()):
        name = key.split("{")[0] if "{" in key else key
        label = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
        if stats:
            lines.append(f"{name}_count{label} {len(stats)}")
            lines.append(f"{name}_sum{label} {sum(stats)}")

    for key, value in sorted(gauges.items()):
        name = key.split("{")[0] if "{" in key else key
        label = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
        lines.append(f"{name}{label} {value}")

    return "\n".join(lines)


__all__ = ["format_prometheus"]