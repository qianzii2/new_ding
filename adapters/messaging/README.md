# messaging — 消息收发适配器

> 服务三类角色：
> - **钉钉 Bot** — 主动发送（消息 / 图片 / 文件 / @人）
> - **钉钉 Stream** — 接收钉钉服务器推送（异步 Source）
> - **ERP WebSocket** — 主动连 / 被动接 ERP，双向收发

## 目录结构

```
messaging/
├── __init__.py              统一出口
├── base.py                  抽象基类（保留位）
├── dingtalk_bot.py          BotInstance —— 钉钉 Robot SDK 适配器
├── dingtalk_token.py        DingtalkToken —— 钉钉 AccessToken 管理（自动刷新）
├── dingtalk_stream.py       DingtalkStreamSource —— 钉钉 Stream 消息源
├── erp_ws.py                ErpInstance —— ERP WebSocket Peer
├── erp_client.py            ErpClientSource —— 主动连接 ERP
└── erp_server.py            ErpServerSource —— 被动接收 ERP
```

## 实现协议

| 模块 | 实现的 Protocol | 位置 |
| --- | --- | --- |
| `BotInstance` | `MessageChannel` | `corepkg.runtime.ports` |
| `DingtalkStreamSource` | `Source` / `EventStream` | `corepkg.runtime.source` / `corepkg.runtime.ports` |
| `ErpInstance` | `MessageChannel` | `corepkg.runtime.ports` |
| `ErpClientSource` | `Source` / `EventStream` | `corepkg.runtime.source` / `corepkg.runtime.ports` |
| `ErpServerSource` | `Source` / `EventStream` | `corepkg.runtime.source` / `corepkg.runtime.ports` |

## BotInstance（钉钉 Bot）

钉钉 Robot SDK 适配器，通过 `PeerRegistry` 注册后即可在 handler 中回复。

```python
from adapters.messaging import BotInstance

bot = BotInstance(
    name="order_bot",
    app_key="your_app_key",      # pragma: allowlist secret
    app_secret="your_app_secret", # pragma: allowlist secret
    robot_code="robot_code",
    conversation_windows={
        "default": "open_id",
        "ops": "cnxxxxx",
    },
    webhooks={
        "default": "https://your.webhook/hook",
        "ops": "https://your.webhook/ops",
    },
    default_window="default",  # 可选
)

# 发送文本
await bot.send_text("订单已收到", conversation_window="default")

# @指定人
await bot.send_text("请相关同事关注", at=["user_id_1", "user_id_2"])

# @所有人
await bot.send_text("紧急通知", is_at_all=True)

# 发送图片
await bot.send_image("/path/to/img.png", conversation_window="default")

# 发送文件
await bot.send_file("/path/to/report.xlsx", conversation_window="default")
```

行为约束：

- message channel 长度上限 2048 字符；超出自动拆分
- 图片 / 语音 / 视频 / 文件按扩展名自动映射到钉钉的 `messageType`
- OAuth2 access token 内部通过 `DingtalkToken` 自动管理（带刷新 + 缓存）

依赖：

```bash
pip install alibabacloud_dingtalk robot_1_0 alibabacloud_tea_util
```

## DingtalkToken（自动刷新 AccessToken）

```python
from adapters.messaging import DingtalkToken

token = DingtalkToken(app_key="...", app_secret="...")  # pragma: allowlist secret
access_token = await token.get_token()
```

`BotInstance` 内部已经使用 `DingtalkToken`；一般无需手动调用。

## DingtalkStreamSource（钉钉服务器推送）

把 `dingtalk_stream` SDK 包成 `Source`（一个 bot 一个 source）。`DingTalkStreamClient` 是同步阻塞 API，模块用独立线程跑 + 队列投回 asyncio loop。

```python
from adapters.messaging import DingtalkStreamSource

source = DingtalkStreamSource(
    name="order_bot",
    app_key="your_app_key",      # pragma: allowlist secret
    app_secret="your_app_secret", # pragma: allowlist secret
)

# 在 App 中注册
await app.add_source(source)
```

特点：

- `start()` 在新线程启动 `DingTalkStreamClient`
- 回调内部把消息投递到 `asyncio.Queue`
- 单独的 `_consume` task 从队列取出消息 → 构造 `Envelope` → 走 `dispatch_fn`
- 消息时间戳自动归一化（秒 / 毫秒 / 微秒）
- 延迟超过 30 秒的过期消息会被记录但不会派发

依赖：`pip install dingtalk_stream`

## ErpInstance（ERP WebSocket Peer）

`ErpInstance` 自身只负责"主动发送"（双向通信的"发"那一半）。**生产路径里**：

- **`ErpClientSource`**（主动连）— 自行管理 ws 连接，**不会**调用 `ErpInstance.connect()`
- **`ErpServerSource`**（被动接）— 通过 FastAPI 路由接收，**也不会**调用 `ErpInstance.connect()`
- `ErpInstance` 只作为 `Peer` 注册到 `App.peers`，配置层不需要 `.connect()`

> ⚠️ `ErpInstance.connect()` 仅用于单元测试 / 手动调试。生产代码不应调用。

```python
from adapters.messaging import ErpInstance

erp = ErpInstance(
    name="erp_a",
    ws_url="ws://your.erp/ws",
    default_message_type="erp.reply",
)

# 主动发送
await erp.send_text("收到，已处理", message_type="erp.reply")

# 仅在测试中
await erp.connect()
```

## ErpClientSource（主动连接 ERP）

启动时主动连接 ERP 的 `ws_url`，按 `ReconnectFSM` 指数退避重连。

```python
from adapters.messaging import ErpClientSource

source = ErpClientSource(
    name="erp_a",
    ws_url="ws://your.erp/ws",
    reconnect_delay_s=3.0,
    max_reconnect_delay_s=60.0,
    use_anyio=False,  # True 时把重连循环迁到 ReconnectFSM（任何 taskgroup 内可被 cancel）
)

await app.add_source(source)
```

特性：

- `ReconnectFSM` 指数退避 + jitter
- `use_anyio=True` 模式下 `sleep` 走 `anyio.sleep`，可在 taskgroup 中被 cancel
- 接收到的 ERP 消息由 `build_erp_envelope` 转为 `Envelope`（trace_id 始终本地生成，不采信上游 payload）

依赖：`pip install websockets`

## ErpServerSource（被动接收 ERP）

适用于本地服务作为 ws 服务端接收 ERP 端推送：

```python
from adapters.messaging import ErpServerSource

source = ErpServerSource(
    name="erp_server",
    listening_url="ws://0.0.0.0:8765",
)

await app.add_source(source)
```

接收到的消息同样走 `build_erp_envelope` 标准化。

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 添加新的 IM 通道 | 实现 `MessageChannel` Protocol |
| 添加新的消息源 | 实现 `Source` / `EventStream` Protocol |
| 异步 access token 管理 | 参考 `DingtalkToken` |
| 处理 ERP WebSocket 重连 | `corepkg.runtime.reconnect.ReconnectFSM` |
| 替换钉钉 SDK 边界 | `dingtalk_bot.py` 是唯一 SDK 入口 |
