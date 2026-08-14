# messaging — 消息收发适配器

> 服务三类角色：钉钉 Bot / 钉钉 Stream / ERP WebSocket

## 目录结构

```
messaging/
├── __init__.py
├── dingtalk_bot/       BotInstance — 钉钉 Robot SDK 适配器（按能力拆分 _base/_text/_card/…）
├── dingtalk_token.py  DingtalkToken — 钉钉 AccessToken 管理
├── dingtalk_stream.py DingtalkStreamSource — 钉钉 Stream 消息源
├── erp_ws.py          ErpInstance — ERP WebSocket Peer
├── erp_client.py      ErpClientSource — 主动连接 ERP
└── erp_server.py     ErpServerSource — 被动接收 ERP
```

## BotInstance

钉钉 Robot SDK 适配器：

```python
from adapters.messaging import BotInstance

bot = BotInstance(
    name="order_bot",
    app_key="your_app_key",
    app_secret="your_app_secret",
    robot_code="robot_code",
    conversation_windows={"default": "open_id"},
    webhooks={"default": "https://your.webhook/hook"},
)

await bot.send_text("订单已收到")
await bot.send_text("请相关同事关注", at=["user_id_1", "user_id_2"])
await bot.send_text("紧急通知", is_at_all=True)
await bot.send_image("/path/to/img.png")
await bot.send_file("/path/to/file.xlsx")

# 撤回消息
await bot.recall_message(message_id, window="default")

# 卡片操作
await bot.update_card(card_instance_id, card_data={"title": "新标题"})
await bot.close_card(card_instance_id)

# 钉提醒
await bot.recall_ding(ding_id)

# 文件下载
content = await bot.download_file(message_id)
await bot.download_file(message_id, save_path="/path/to/file")

# 私聊消息查询
result = await bot.query_private_chat(open_conversation_id)
```

## DingtalkToken

AccessToken 自动管理：

```python
from adapters.messaging import DingtalkToken

token = DingtalkToken(app_key="...", app_secret="...")
access_token = await token.get_token()
```

## DingtalkStreamSource

把钉钉 Stream SDK 包成 Source：

```python
from adapters.messaging import DingtalkStreamSource

source = DingtalkStreamSource(
    name="order_bot",
    app_key="your_app_key",
    app_secret="your_app_secret",
)

await app.add_source(source)
```

## ErpInstance

ERP WebSocket Peer：

```python
from adapters.messaging import ErpInstance

erp = ErpInstance(name="erp_a", ws_url="ws://your.erp/ws")
await erp.send_text("收到，已处理", message_type="erp.reply")
```

## ErpClientSource

主动连接 ERP，指数退避重连：

```python
from adapters.messaging import ErpClientSource

source = ErpClientSource(
    name="erp_a",
    ws_url="ws://your.erp/ws",
    reconnect_delay_s=3.0,
    max_reconnect_delay_s=60.0,
)

await app.add_source(source)
```

## ErpServerSource

被动接收 ERP：

```python
from adapters.messaging import ErpServerSource

source = ErpServerSource(
    name="erp_server",
    listening_url="ws://0.0.0.0:8765",
)

await app.add_source(source)
```

## 公共 API

```python
from adapters.messaging import (
    BotInstance, DingtalkToken, DingtalkStreamSource,
    ErpInstance, ErpClientSource, ErpServerSource,
)
```
