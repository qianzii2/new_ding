# monitoring — 实时监控面板

> **这是 new_ding 的 Streamlit 监控前端。** 通过 HTTP 健康端点和日志文件实时展示 App 运行状态、节点健康、Handler 统计和事件流。

## 快速开始

```bash
# 安装依赖
pip install -r requirements-monitoring.txt

# 启动监控面板
python -m monitoring.main
# 或
streamlit run monitoring/main.py

# 浏览器打开 http://localhost:8501
```

> **前提条件**：主应用需启用健康监控（`use_health_monitor=True`），并开放 `/health` 端点（默认 `http://localhost:8081/health`）。

## 页面概览

| 页面 | 说明 |
| --- | --- |
| 概览 | App 生命周期状态、核心指标卡片、消息统计 |
| 健康 | Phi Accrual 健康监控、节点状态表格、phi 历史曲线 |
| Handler | Handler 调用统计、成功率 |
| 事件 | 实时事件流（HandlerFailed / PeerDied / IntentRaised 等） |
| 日志 | 应用日志实时查看、分级过滤 |

## 子模块

| 目录 | 说明 |
| --- | --- |
| `main.py` | Streamlit 入口，页面导航、自动刷新控制 |
| `config.py` | 监控配置（端点、刷新间隔、阈值） |
| `state.py` | 状态管理，封装 `st.session_state` |
| `data_collector.py` | 数据采集（HTTP 健康端点 + 日志文件） |
| `components/` | 可复用 UI 组件（指标卡片、状态徽章等） |
| `pages/` | 各监控页面实现 |

## 配置

```python
from monitoring.config import get_config

cfg = get_config(
    health_endpoint="http://localhost:8081/health",
    refresh_interval=3,
    log_file_path="logs/app.log",
    phi_warning_threshold=4.0,
    phi_critical_threshold=8.0,
)
```

### 配置参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `app_name` | str | `"new_ding"` | 应用名称 |
| `health_endpoint` | str | `"http://localhost:8081/health"` | 健康检查端点 |
| `refresh_interval` | int | `3` | 自动刷新间隔（秒） |
| `log_file_path` | str | `"logs/app.log"` | 日志文件路径 |
| `max_events` | int | `500` | 事件缓冲区上限 |
| `max_log_lines` | int | `200` | 每次读取日志行数 |
| `phi_warning_threshold` | float | `4.0` | Phi 警告阈值 |
| `phi_critical_threshold` | float | `8.0` | Phi 危险阈值 |

## 状态管理

```python
from monitoring.state import StateManager

# 初始化（自动在首次访问时调用）
StateManager.init()

# 获取/设置状态
StateManager.set("app_lifecycle", "READY")
lifecycle = StateManager.get("app_lifecycle")

# 更新健康数据
StateManager.update_health("erp_primary", {
    "status": "ALIVE",
    "phi": 2.5,
    "host": "{{ERP_HOST}}",
    "port": 8080,
})

# 添加事件
StateManager.add_event("HandlerFailed", {"handler": "order_query"}, level="error")
```

## 数据采集

```python
from monitoring.data_collector import DataCollector

collector = DataCollector()

# 获取健康数据
health = await collector.fetch_health()
# HealthResponse(lifecycle="READY", peers={...}, success=True)

# 更新状态
collector.update_state_from_health(health)

# 读取日志 (异步 + 反向 seek,不阻塞事件循环)
logs = await collector.read_recent_logs(100)

# Tail 日志 (异步)
new_logs = await collector.tail_logs(callback=lambda log: print(log["message"]))
```

## 依赖

| 库 | 用途 |
| --- | --- |
| `streamlit` | Web UI 框架 |
| `aiohttp` | HTTP 健康端点请求 |
| `pandas` | 数据表格与处理 |
| `plotly` | 图表渲染 |
