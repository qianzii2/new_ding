# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""监控指标收集器.

轻量级指标收集器, 支持 Prometheus 风格输出.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from adapters.crawlers.base.config import MetricsConfig

if TYPE_CHECKING:
    from collections.abc import Callable


# =============================================================================
# 指标收集器
# =============================================================================


class MetricsCollector:
    """轻量级指标收集器.

    支持三种指标类型:
    - Counter: 计数器, 只增不减
    - Histogram: 直方图, 记录分布
    - Gauge: 仪表, 可增可减

    用法::

        metrics = MetricsCollector()
        metrics.inc("requests_total", labels={"status": "200"})
        metrics.observe("request_duration", 0.125)
        metrics.set_gauge("active_workers", 5)

        print(metrics.get_summary())
    """

    _HISTOGRAM_MAX_SAMPLES: int = 1000

    def __init__(self, config: MetricsConfig | None = None):
        """初始化收集器.

        Args:
            config: 指标配置
        """
        self.config = config or MetricsConfig()
        self._counters: dict[str, float] = {}
        self._histograms: dict[str, list[float]] = {}
        self._gauges: dict[str, float] = {}

    def inc(self, name: str, value: float = 1, *, labels: dict[str, str] | None = None) -> None:
        """递增计数器.

        Args:
            name: 指标名称
            value: 增量值
            labels: 标签字典
        """
        if not self.config.enabled:
            return

        key = self._make_key(name, labels)
        self._counters[key] = self._counters.get(key, 0) + value

    def observe(self, name: str, value: float, *, labels: dict[str, str] | None = None) -> None:
        """记录直方图数据点.

        Args:
            name: 指标名称
            value: 观测值
            labels: 标签字典
        """
        if not self.config.enabled:
            return

        key = self._make_key(name, labels)
        if key not in self._histograms:
            self._histograms[key] = []
        self._histograms[key].append(value)
        if len(self._histograms[key]) > self._HISTOGRAM_MAX_SAMPLES:
            self._histograms[key] = self._histograms[key][-self._HISTOGRAM_MAX_SAMPLES:]

    def set_gauge(self, name: str, value: float, *, labels: dict[str, str] | None = None) -> None:
        """设置仪表值.

        Args:
            name: 指标名称
            value: 设置的值
            labels: 标签字典
        """
        if not self.config.enabled:
            return

        key = self._make_key(name, labels)
        self._gauges[key] = value

    def dec(self, name: str, value: float = 1, *, labels: dict[str, str] | None = None) -> None:
        """递减仪表值.

        Args:
            name: 指标名称
            value: 递减量
            labels: 标签字典
        """
        if not self.config.enabled:
            return

        key = self._make_key(name, labels)
        self._gauges[key] = self._gauges.get(key, 0) - value

    def _make_key(self, name: str, labels: dict[str, str] | None = None) -> str:
        """生成指标键名."""
        prefix = self.config.prefix
        if labels:
            label_str = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
            return f"{prefix}_{name}{{{label_str}}}"
        return f"{prefix}_{name}"

    def get_summary(self) -> dict[str, Any]:
        """获取指标摘要 (用于日志/导出).

        Returns:
            包含所有指标的字典
        """
        summary: dict[str, Any] = {"counters": {}, "histograms": {}, "gauges": {}}

        for key, value in self._counters.items():
            summary["counters"][key] = value

        for key, values in self._histograms.items():
            if values:
                sorted_vals = sorted(values)
                n = len(sorted_vals)
                summary["histograms"][key] = {
                    "count": n,
                    "sum": sum(sorted_vals),
                    "min": sorted_vals[0],
                    "max": sorted_vals[-1],
                    "mean": sum(sorted_vals) / n,
                    "p50": sorted_vals[n // 2],
                    "p95": sorted_vals[int(n * 0.95)],
                    "p99": sorted_vals[int(n * 0.99)],
                }

        for key, value in self._gauges.items():
            summary["gauges"][key] = value

        return summary

    def to_prometheus(self) -> str:
        """导出 Prometheus 格式文本.

        Returns:
            Prometheus 文本格式的指标
        """
        lines: list[str] = []

        for key, value in sorted(self._counters.items()):
            metric_name = key.split("{")[0] if "{" in key else key
            labels_str = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
            lines.append(f"{metric_name}{labels_str} {value}")

        for key, stats in sorted(self._histograms.items()):
            metric_name = key.split("{")[0] if "{" in key else key
            labels_str = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
            if stats:
                lines.append(f"{metric_name}_count{labels_str} {len(stats)}")
                lines.append(f"{metric_name}_sum{labels_str} {sum(stats)}")

        for key, value in sorted(self._gauges.items()):
            metric_name = key.split("{")[0] if "{" in key else key
            labels_str = key[key.find("{") : key.find("}") + 1] if "{" in key else ""
            lines.append(f"{metric_name}{labels_str} {value}")

        return "\n".join(lines)

    def reset(self) -> None:
        """重置所有指标."""
        self._counters.clear()
        self._histograms.clear()
        self._gauges.clear()
