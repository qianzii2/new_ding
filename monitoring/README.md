# monitoring — Streamlit 监控面板

> 实时展示 App 运行状态、节点健康、Handler 统计和事件流。

## 目录结构

```
monitoring/
├── main.py            Streamlit 入口
├── config.py          监控配置
├── state.py           状态管理（st.session_state 封装）
├── data_collector.py  数据采集（HTTP 健康端点 + 日志文件）
├── components/        可复用 UI 组件
└── pages/            各监控页面
```

## 快速开始

```bash
pip install -r requirements-monitoring.txt
streamlit run monitoring/main.py
# 浏览器打开 http://localhost:8501
```

## 页面概览

| 页面 | 说明 |
| --- | --- |
| 概览 | App 生命周期状态、核心指标卡片 |
| 健康 | Phi Accrual 健康监控、节点状态 |
| Handler | Handler 调用统计、成功率 |
| 事件 | 实时事件流 |
| 日志 | 应用日志实时查看 |

## 前提条件

主应用需启用健康监控（`use_health_monitor=True`），并开放 `/health` 端点（默认 `http://localhost:8081/health`）。

## 依赖

| 库 | 用途 |
| --- | --- |
| `streamlit` | Web UI 框架 |
| `aiohttp` | HTTP 健康端点请求 |
| `aiofiles` | 异步文件读写 |
| `pandas` | 数据表格 (monitoring/pages/_health.py 直接使用) |
| `polars` | 数据表格 (其余页面使用) |
