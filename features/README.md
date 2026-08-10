# features — 功能开发指南

> **这是你平时写业务代码的地方。** 新需求、handler、service、usecase、model 都在这里。

## 目录结构

```
features/
├── order/               # 订单功能
│   ├── model.py         # 领域模型
│   ├── repository.py    # 仓储实现
│   ├── services.py      # 纯业务规则
│   ├── usecase.py      # 应用层用例
│   └── handlers/        # 命令处理器
│       ├── query.py    # /订单 <id> — 查询
│       ├── submit.py   # 提交订单
│       ├── issue.py    # 订单问题关键词 — 转接客服
│       └── help.py     # /订单 — 帮助
│
├── schedule/            # 排班功能
│   ├── model.py
│   ├── repository.py
│   ├── services.py
│   ├── usecase.py
│   └── handlers/
│       ├── urgent.py   # /紧急 <描述> — priority 5
│       ├── oncall.py   # /值班 — priority 40
│       └── swap.py     # /换班 <老> <新> — priority 50
│
└── shared.py           # 共享工具（parse_args 等）
```

## 添加新 Feature

### 1. 创建目录结构

```
features/new_feature/
├── model.py         # 定义模型 + Repository Protocol
├── repository.py    # 默认实现
├── services.py      # 业务规则（纯函数）
├── usecase.py       # 应用层用例
└── handlers/
    ├── cmd_a.py    # 命令A handler
    └── cmd_b.py    # 命令B handler
```

### 2. 定义 model

```python
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

class NewStatus(str, Enum):
    PENDING = "pending"
    DONE = "done"

@dataclass(frozen=True)
class NewItem:
    id: str
    status: NewStatus
    name: str = ""

class NewRepository(Protocol):
    async def get(self, id: str) -> NewItem | None: ...
    async def put(self, item: NewItem) -> None: ...
```

### 3. 实现 handler

```python
from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler

@handler(
    rules=[KeywordRule("查询")],
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def query_handler(
    env: Envelope,
    send,
    *,
    new_uc: NewUseCase,
) -> list[Intent]:
    result = await new_uc.handle_query(env)
    return [send_text(result.content)]
```

### 4. 注册到 YAML

```yaml
app:
  handlers:
    - features.new_feature.handlers.cmd_a
  deps:
    - name: new_uc
      factory: features.new_feature.usecase.make_new_usecase
```

## Intent 体系

| Intent | 用途 |
| --- | --- |
| `send_text(content)` | 发送文本 |
| `send_image(path_or_url)` | 发送图片 |
| `send_file(path)` | 发送文件 |
| `send_card(...)` | 发送卡片消息 |
| `send_ding(...)` | 发送钉消息 |
| `audit_log(action, **fields)` | 审计日志 |
| `remember(key, value, ttl=...)` | 记忆上下文 |
| `raise_command(cmd)` | 触发 Command |

## Rule 匹配体系

| Rule | 用法 |
| --- | --- |
| `KeywordRule("查询")` | 关键词匹配 |
| `RegexRule(r"^/订单\s+(\S+)$")` | 正则匹配 |
| `MsgKindRule(MsgKind.TEXT)` | 消息类型过滤 |
| `SourceRule(kind=SourceKind.DINGTALK)` | 来源过滤 |
| `AllRule(r1, r2)` | 全部满足 |
| `AnyRule(r1, r2)` | 满足任一 |

## Priority（优先级）

数字越小优先级越高：

| 范围 | 用途 |
| --- | --- |
| 1–9 | 系统级（如 /help） |
| 10–19 | 核心业务 |
| 20–29 | 辅助业务 |
| 30–49 | 辅助逻辑 |
| 50+ | 低优先级 |

`block=True` 的 handler 命中后立即返回，不再执行后续 handler。
