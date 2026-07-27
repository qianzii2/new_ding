# watchdog — Python 进程看门狗

> watchdog 是独立运行的 Go 二进制，职责单一：**探测 Python App 的** `/health/ready`**，在 Python 崩溃时重启它**。watchdog 本身由 NSSM（Windows）或 systemd（Linux）托管，形成两级守护链。

## 架构

```
┌─────────────────────────────────────────────────────────────┐
│  NSSM / systemd                                             │
│  只监督 watchdog.exe 进程 (pid 1 / pid watchdog)             │
└──────────────┬──────────────────────────────────────────────┘
               │ 启动 / 停止
               ▼
        ┌─────────────────┐
        │  watchdog.exe   │  :8080/health  ← NSSM/systemd 探测
        │  (Go, 跨平台)   │
        └────────┬────────┘
                 │ 每 5s GET 127.0.0.1:8081/health/ready
                 ▼
        ┌─────────────────┐
        │  Python App     │  :8081/health/live  ← watchdog 探测
        │  (main.py)      │  :8081/health/ready ← 反映 lifecycle
        └─────────────────┘
```

Python 崩溃 → watchdog 探测失败 → 退避重启（最多 3 次 / 5 分钟） → 仍失败则 watchdog 退出 → NSSM/systemd 告警。

## 快速开始

```bash
# 构建（Windows）
cd watchdog
go build -o watchdog.exe .

# 运行（开发期，无需服务管理器）
./watchdog.exe -config ../configs/watchdog.json

# 构建 Linux 版（在 Windows 上交叉编译）
GOOS=linux GOARCH=amd64 go build -o watchdog .
```



## 配置文件

`configs/watchdog.json`（或 `-config` 指定路径）：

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


| 字段                            | 类型         | 默认      | 说明                             |
| ----------------------------- | ---------- | ------- | ------------------------------ |
| `python.command`              | `[]string` | —       | Python 启动命令（含参数）               |
| `python.work_dir`             | `string`   | `"."`   | 工作目录                           |
| `python.health_port`          | `int`      | `8081`  | Python App 的健康探针端口             |
| `python.start_grace`          | `string`   | `"10s"` | 启动后宽限期，此期间探测失败不计入重启            |
| `probe.interval`              | `string`   | `"5s"`  | 探测间隔                           |
| `probe.timeout`               | `string`   | `"3s"`  | 单次 HTTP 请求超时                   |
| `probe.threshold`             | `int`      | `3`     | 连续失败次数达到此值则判定 dead             |
| `backoff.initial`             | `string`   | `"1s"`  | 重启后首次等待                        |
| `backoff.max`                 | `string`   | `"60s"` | 退避上限（1s → 2s → 4s → ... → max） |
| `restart_budget.max_restarts` | `int`      | `3`     | 时间窗口内最大重启次数                    |
| `restart_budget.window`       | `string`   | `"5m"`  | 重启预算时间窗口                       |




## 探针语义


| 端点                       | 返回 200 的条件              | 用途                                |
| ------------------------ | ----------------------- | --------------------------------- |
| `GET :8081/health/live`  | 事件循环能响应                 | watchdog 判断进程是否存活                 |
| `GET :8081/health/ready` | `AppLifecycle == READY` | watchdog 判断是否应该接收流量（启动完成）         |
| `GET :8080/health`       | 始终                      | watchdog 自身健康状态，供 NSSM/systemd 探测 |


`/health/ready` **状态码含义**：

- `200`：App 处于 READY 状态，watchdog 继续监控
- `503`：App 处于 STARTING / STOPPING / STOPPED，watchdog 不计入死亡（STARTING 期间），或触发重启（STOPPING 之后）



## 部署



### Windows（NSSM）

```powershell
# 编译
cd watchdog
go build -o watchdog.exe .

# 注册 NSSM（需先安装 NSSM）
nssm install new-ding-watchdog .\watchdog.exe
nssm set new-ding-watchdog AppParameters "-config .\configs\watchdog.json"
nssm set new-ding-watchdog DisplayName "NewDing Watchdog"
nssm set new-ding-watchdog Description "Python App 看门狗"
nssm set new-ding-watchdog Start SERVICE_AUTO_START

# 启动
nssm start new-ding-watchdog
```



### Linux（systemd）

```bash
# 编译（Linux 服务器上）
GOOS=linux GOARCH=amd64 go build -o watchdog .

# 复制二进制和配置
cp watchdog /usr/local/bin/
cp configs/watchdog.json /opt/new-ding/configs/
cp configs/new-ding-watchdog.service /etc/systemd/system/

# 启用并启动
systemctl daemon-reload
systemctl enable --now new-ding-watchdog

# 查看日志
journalctl -u new-ding-watchdog -f
```



## 重启策略详解

```
Python 崩溃
    ↓
连续 3 次 GET /health/live 失败（每 5s 探测一次）
    ↓
watchdog 等待退避延迟（首次 1s，指数增长，上限 60s）
    ↓
重启 Python（预算内）
    ↓
等待 start_grace（10s）
    ↓
继续探测
    ↓
若 5 分钟内重启 ≥ 3 次
    ↓
watchdog exit(1)，NSSM/systemd 收到失败通知
```



## 进程隔离

- **Windows**：使用 `cmd /c` 启动 Python，SIGINT / Ctrl+C 优雅停止，超时 SIGKILL。（Job Object 完整版在 `process_windows.go` 中预留。）
- **Linux**：watchdog 本身就是 systemd 服务，Python 子进程自动继承 cgroup，watchdog 死则 systemd 回收全部子进程（含 Chromium）。



## 测试

```bash
cd watchdog
go test ./...
go vet ./...
```

CI 在 `tools/quality/check.ps1` 中自动运行，含 Linux 交叉编译验证。

## 可行但是目前不打算的事

- watchdog 不处理 Python 内部的业务逻辑
- 不做钉钉/ERP gateway
- 不引入 protobuf/gRPC
- 不重写 Rust 算法
- 不删除 `corepkg/runtime/health_monitor.py`（跨节点多实例 Phi Accrual 场景仍需要）

