# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据库监控指标收集器.

复用项目 MetricsCollector 模式, 支持 Prometheus 风格输出.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from adapters.crawlers.base.metrics import MetricsCollector


# =============================================================================
# 数据库指标配置
# =============================================================================


@dataclass
class DbMetricsConfig:
    """数据库指标配置.

    Attributes:
        enabled: 是否启用指标收集.
        prefix: 指标名称前缀.
        slow_query_threshold: 慢查询阈值(秒), 超过此阈值的查询会被标记.
    """

    enabled: bool = True
    prefix: str = "db"
    slow_query_threshold: float = 1.0


# =============================================================================
# 数据库指标收集器
# =============================================================================


class DbMetricsCollector:
    """数据库指标收集器.

    记录查询计数、耗时分布、连接池状态、慢查询统计.

    用法::

        metrics = DbMetricsCollector()
        metrics.record_query(duration=0.05, rows=10)
        metrics.record_connection_acquired(pool_name="default")
        print(metrics.get_summary())
    """

    def __init__(self, config: DbMetricsConfig | None = None):
        """初始化收集器.

        Args:
            config: 指标配置
        """
        self.config = config or DbMetricsConfig()
        self._counters: dict[str, float] = {}
        self._histograms: dict[str, list[float]] = {}
        self._gauges: dict[str, float] = {}
        self._slow_queries: list[dict[str, Any]] = []

    def _make_key(self, name: str, labels: dict[str, str] | None = None) -> str:
        """生成指标键名."""
        prefix = self.config.prefix
        if labels:
            label_str = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
            return f"{prefix}_{name}{{{label_str}}}"
        return f"{prefix}_{name}"

    def record_query(
        self,
        duration: float,
        rows: int | None = None,
        *,
        success: bool = True,
        labels: dict[str, str] | None = None,
    ) -> None:
        """记录一次查询.

        Args:
            duration: 查询耗时(秒).
            rows: 返回行数(SELECT)或影响行数(DML).
            success: 查询是否成功.
            labels: 标签字典(如 db="erp", operation="select").
        """
        if not self.config.enabled:
            return

        status = "success" if success else "error"
        key = self._make_key("queries_total", {**(labels or {}), "status": status})
        self._counters[key] = self._counters.get(key, 0) + 1

        duration_key = self._make_key("query_duration_seconds", labels)
        if duration_key not in self._histograms:
            self._histograms[duration_key] = []
        self._histograms[duration_key].append(duration)
        if len(self._histograms[duration_key]) > 1000:
            self._histograms[duration_key] = self._histograms[duration_key][-1000:]

        if rows is not None:
            rows_key = self._make_key("query_rows", labels)
            if rows_key not in self._histograms:
                self._histograms[rows_key] = []
            self._histograms[rows_key].append(float(rows))

        if duration >= self.config.slow_query_threshold:
            slow_key = self._make_key("slow_queries_total", labels)
            self._counters[slow_key] = self._counters.get(slow_key, 0) + 1
            self._slow_queries.append(
                {"duration": duration, "rows": rows, "labels": labels}
            )
            if len(self._slow_queries) > 100:
                self._slow_queries = self._slow_queries[-100:]

    def record_connection_acquired(
        self,
        pool_name: str = "default",
        duration: float = 0,
    ) -> None:
        """记录连接获取.

        Args:
            pool_name: 连接池名称.
            duration: 获取连接耗时(秒).
        """
        if not self.config.enabled:
            return

        key = self._make_key("connection_acquired_total", {"pool": pool_name})
        self._counters[key] = self._counters.get(key, 0) + 1

        if duration > 0:
            dur_key = self._make_key("connection_acquire_duration_seconds", {"pool": pool_name})
            if dur_key not in self._histograms:
                self._histograms[dur_key] = []
            self._histograms[dur_key].append(duration)

    def record_connection_released(
        self,
        pool_name: str = "default",
    ) -> None:
        """记录连接归还.

        Args:
            pool_name: 连接池名称.
        """
        if not self.config.enabled:
            return

        key = self._make_key("connection_released_total", {"pool": pool_name})
        self._counters[key] = self._counters.get(key, 0) + 1

    def set_pool_size(
        self,
        size: int,
        pool_name: str = "default",
    ) -> None:
        """设置连接池当前大小.

        Args:
            size: 连接池大小.
            pool_name: 连接池名称.
        """
        if not self.config.enabled:
            return

        key = self._make_key("pool_connections", {"pool": pool_name})
        self._gauges[key] = float(size)

    def record_transaction(
        self,
        *,
        committed: bool = True,
        labels: dict[str, str] | None = None,
    ) -> None:
        """记录事务状态.

        Args:
            committed: 是否提交成功, False 表示回滚.
            labels: 标签字典.
        """
        if not self.config.enabled:
            return

        status = "committed" if committed else "rolled_back"
        key = self._make_key("transactions_total", {**(labels or {}), "status": status})
        self._counters[key] = self._counters.get(key, 0) + 1

    def get_summary(self) -> dict[str, Any]:
        """获取指标摘要 (用于日志/导出).

        Returns:
            包含所有指标的字典
        """
        summary: dict[str, Any] = {
            "counters": {},
            "histograms": {},
            "gauges": {},
            "slow_queries": self._slow_queries[-10:],
        }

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
                    "p95": sorted_vals[min(int(n * 0.95), n - 1)],
                    "p99": sorted_vals[min(int(n * 0.99), n - 1)],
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
        self._slow_queries.clear()


# =============================================================================
# 兼容旧的 MetricsCollector 导入
# =============================================================================

_metrics_collector_cls: type[MetricsCollector] | None = None


def _get_metrics_collector_cls() -> type[MetricsCollector]:
    global _metrics_collector_cls
    if _metrics_collector_cls is None:
        try:
            from adapters.crawlers.base.metrics import MetricsCollector
            _metrics_collector_cls = MetricsCollector
        except ImportError:
            _metrics_collector_cls = DbMetricsCollector  # type: ignore[assignment]
    return _metrics_collector_cls


def create_metrics_collector(config: DbMetricsConfig | None = None) -> Any:
    """创建指标收集器实例.

    优先使用项目的 MetricsCollector, 降级到 DbMetricsCollector.

    Args:
        config: 指标配置.

    Returns:
        指标收集器实例.
    """
    cls = _get_metrics_collector_cls()
    if _metrics_collector_cls is MetricsCollector:
        from adapters.crawlers.base.config import MetricsConfig as CrawlerMetricsConfig
        crawler_config = CrawlerMetricsConfig(
            enabled=config.enabled if config else True,
            prefix=config.prefix if config else "db",
        )
        return cls(crawler_config)
    return cls(config)


__all__ = [
    "DbMetricsCollector",
    "DbMetricsConfig",
    "create_metrics_collector",
]
