# new_ding

声明式钉钉机器人框架。规则在装饰器里，handler 只返回意图，框架负责调度、限流、熔断。

## 核心概念

### 7 种规则

```python
RegexRule(r"^/订单\s+(\S+)\s*$")          # 正则匹配，捕获组 → env.match.group(1)
KeywordRule("紧急", "加急")               # 包含任一关键词即命中
SourceRule(kind=SourceKind.DINGTALK)       # 限定来源类型
SourceRule(names=["bot1", "bot2"])         # 限定来源名称
MsgKindRule(MsgKind.TEXT)                  # 限定消息类型
TypeRule("dingtalk.*")                     # 按 type 字符串 pattern 匹配
AllRule(RegexRule(...), KeywordRule(...))  # 全部命中才算
AnyRule(RegexRule(...), KeywordRule(...))  # 任一命中即可
```

规则是纯逻辑，不依赖 SDK。空关键词/空子规则抛 `ValueError`。

### 34 种 Intent

handler 不调 SDK——返回声明式意图，框架统一 fan-out。

| 能力 | 工厂函数 |
|------|---------|
| 发送 | `send_text` `send_image` `send_file` |
| 强提醒 | `send_ding` `recall_ding` `send_ding_message` `query_ding_read_status` |
| 卡片 | `send_card` `update_card` `close_card` `streaming_update_card` |
| | `register_card_callback` `create_and_deliver_card` `list_card_templates` `get_card_template` |
| 撤回 | `recall_message` |
| 批量 | `batch_send_oto` `batch_recall_group` `batch_recall_oto` |
| 查询 | `query_read_status` |
| 表情 | `reply_emotion` `recall_emotion` |
| AI | `execute_ai_skill` |
| 插件 | `set_robot_plugin` `query_robot_plugin` `clear_robot_plugin` |
| 群管理 | `add_robot_to_group` `get_bot_list_in_group` `query_bot_instance_in_group` |
| | `manage_single_chat_status` |
| 审计 | `audit_log` |
| 下载 | `download_file` |

每个 Intent 是 `msgspec.Struct(frozen=True)`，不可变。`stamp_intent()` 自动注入 `env_id`、`trace_id`、`fallback_target`。

### Envelope

统一消息模型。`frozen=True`，修改走 `with_match()` / `with_hop()` / `with_meta()` 返回新实例。

```python
env.text             # 消息文本
env.source           # 来源（kind + name）
env.msg_kind         # 消息类型
env.match            # 正则匹配结果（捕获组）
env.hop_count        # 跳数计数器
env.reply_to         # 回复目标
```

### @handler

```python
@handler(
    name="唯一标识",                      # 必填
    rules=[RegexRule(...)],              # 必填，至少一条
    send_to=[Target(kind="bot", name="bot1")],  # 默认发送目标
    priority=100,       # 越小越优先
    block=True,         # 命中后阻止后续 handler
    allow_echo=False,   # 是否允许回复原消息来源
    sources=[...],      # 限定来源类型
    source_names=[...], # 限定来源名称
)
async def fn(env, send, *, db=None):  # kw-only 参数自动注入
    ...
```

支持函数和类（类需 `handle` 方法）。同步函数自动包装为 awaitable。

### EventBus

进程内事件总线。订阅者异常隔离。

```python
bus.subscribe(HandlerFailed, on_failed)   # 订阅
await bus.publish(HandlerFailed(...))      # 同步等待所有订阅者
bus.dispatch(MessageDelivered(...))        # 异步派发（需先 bus.start()）
```

### 全弹性

| 机制 | 配置 | 行为 |
|------|------|------|
| 限流 | `rate_limit_max_per_minute=30` | 按 source 滑动窗口，超限拒绝 |
| 熔断 | `failure_threshold=5, recovery_timeout_secs=30` | CLOSED→OPEN→HALF_OPEN，自动恢复 |
| 重试 | `max_attempts=3, base_delay=1.0, backoff_factor=2.0` | 指数退避 + jitter |
| 幂等 | `max_size=10000, ttl_s=3600` | claim→complete→TTL 过期 |
| 防环 | `hop_limit=5` | 消息最多跳转 5 次 |

## 示例

```python
from ding_app import DingApp
from adapters.messaging import BotInstance, DingtalkStreamSource
from corepkg.contracts.envelope import Target
from corepkg.contracts.rule import RegexRule, KeywordRule
from corepkg.contracts.intent import send_text, send_ding
from corepkg.runtime.handler import handler

@handler(name="order", rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
         send_to=[Target(kind="bot", name="order_bot")], priority=10)
async def order(env, send):
    return [send_text(f"订单 {env.match.group(1)} 状态: 已发货")]

@handler(name="urgent", rules=[KeywordRule("紧急")],
         send_to=[Target(kind="bot", name="order_bot")], priority=1)
async def urgent(env, send):
    return [send_ding(receivers=["manager001"], content="紧急消息")]

app = DingApp()
app.register_peer(BotInstance(
    name="order_bot", app_key="KEY", app_secret="SECRET", robot_code="RC",
    conversation_windows={"default": "oc_xxx"},
    webhooks={"default": "https://oapi.dingtalk.com/robot/send?access_token=xxx"},
))
app.register_source(DingtalkStreamSource(name="order_bot", app_key="KEY", app_secret="SECRET"))
app.register_handler(order)
app.register_handler(urgent)

import asyncio; asyncio.run(app.run())
```

## 配置

代码注册（推荐）或 YAML + 环境变量覆盖。

```yaml
# configs/app.yaml
app:
  peers:
    - name: order_bot
      app_key: xxx
      app_secret: xxx
      robot_code: xxx
      conversation_windows: { default: oc_xxx }
      webhooks: { default: https://... }
  sources:
    - name: order_bot
      app_key: xxx
      app_secret: xxx
```

环境变量：`DING_APP_KEY` / `DING_APP_SECRET` / `DING_ROBOT_CODE`（全局），或 `DING_<NAME>_APP_KEY`（按名称）。

## 结构

```
new_ding/
├── ding_app.py              # 应用容器
├── main.py                  # 入口
├── corepkg/
│   ├── contracts/           # 数据契约（Envelope, Rule, Intent）
│   ├── crosscutting/        # 横切关注点（Container, Pillar, 限流）
│   └── runtime/             # 运行时引擎（EventBus, 调度, Sender, 熔断）
├── adapters/messaging/      # 钉钉 SDK 适配器
│   ├── dingtalk_bot/        #   BotInstance（12 个 Capability Mixin）
│   ├── dingtalk_stream.py   #   Stream 消息源
│   └── dingtalk_token.py    #   Access Token 管理
├── configs/                 # 配置加载
└── tests/                   # 532 个测试
```

## 开发

```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

Python 3.12 · asyncio · msgspec · 钉钉 SDK · pytest · ruff

Apache-2.0