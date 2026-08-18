# watchdog — Go 进程看门狗

> 独立运行的 Go 二进制，职责单一：探测 Python App 的 `/health/live`，在 Python 崩溃时重启。
>
> 注意 (勿误改): watchdog 探的是 `/health/live`（进程存活），**不是** `/health/ready`。
> 若探 `/health/ready`，Python 正常 `stop()` 后 ready 端点会返回 503，watchdog 会把
> 正常的优雅停机误判为崩溃并重启——这是历史文档误写，代码 (`runLoop` 里 `probe.CheckLive`)
> 才是对的，此处已更正文档。

## 目录结构

```
watchdog/
├── main_linux.go     Linux 入口
├── main_windows.go  Windows 入口
├── process.go       进程管理
├── process_linux.go Linux 进程管理
├── process_windows.go Windows 进程管理
├── probe.go        HTTP 探针
├── health.go       健康检查端点
├── backoff.go      指数退避
├── config.go       配置解析
├── config_test.go
├── backoff_test.go
├── probe_test.go
└── go.mod
```

## 架构

```
NSSM / systemd
    ↓
watchdog.exe  (:8080/health，每 5s GET /health/live)
    ↓
Python App  (:8081/health/live, :8081/health/ready)
```

## 快速开始

```bash
# 构建
cd watchdog
go build -o watchdog.exe .

# 运行
./watchdog.exe -config ../configs/watchdog.json
```

## 配置文件

```json
{
    "python": {
        "command": ["python", "main.py", "--config", "configs/app.yaml"],
        "work_dir": ".",
        "health_port": 8081,
        "start_grace": "10s"
    },
    "probe": {
        "interval": "5s",
        "timeout": "3s",
        "threshold": 3
    },
    "backoff": {
        "initial": "1s",
        "max": "60s"
    },
    "restart_budget": {
        "max_restarts": 3,
        "window": "5m"
    }
}
```

## 配置说明

| 字段 | 说明 |
| --- | --- |
| `python.command` | Python 启动命令 |
| `python.health_port` | Python App 健康探针端口 |
| `python.start_grace` | 启动后宽限期 |
| `probe.interval` | 探测间隔 |
| `probe.threshold` | 连续失败次数达到此值则判定 dead |
| `backoff.initial/max` | 重启退避策略 |
| `restart_budget.max_restarts` | 时间窗口内最大重启次数 |

## 部署

### Windows（NSSM）

```powershell
nssm install new-ding-watchdog .\watchdog.exe
nssm set new-ding-watchdog AppParameters "-config .\configs\watchdog.json"
nssm start new-ding-watchdog
```

### Linux（systemd）

```bash
cp watchdog /usr/local/bin/
cp configs/new-ding-watchdog.service /etc/systemd/system/
systemctl enable --now new-ding-watchdog
```
