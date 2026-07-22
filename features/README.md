# features — 功能开发指南

> **这是你平时写业务代码的地方。** 新需求、handler、service、usecase、model 都在这里。`corepkg/` 和 `adapters/` 是底层，不用改。

---

## 目录结构

每个 feature 是一个自包含子目录：

```
features/
├── order/           # 订单功能
│   ├── model.py         # 领域模型（Order, OrderStatus, OrderRepository）
│   ├── repository.py     # 仓储实现（InMemoryOrderRepository）
│   ├── services.py      # 纯业务规则（OrderService）
│   ├── usecase.py      # 应用层用例（OrderUseCase）
│   └── handlers/
│       ├── query.py     # /订单 <id> — 查询
│       ├── help.py      # /订单 — 帮助
│       └── issue.py     # 订单问题关键词 — 转接客服
│
├── schedule/        # 排班功能
│   ├── model.py         # Schedule, ScheduleType, ScheduleRepository
│   ├── repository.py     # InMemoryScheduleRepository
│   ├── services.py      # ScheduleService
│   ├── usecase.py      # ScheduleUseCase
│   └── handlers/
│       ├── urgent.py    # /紧急 <描述> — priority 5
│       ├── oncall.py    # /值班 — priority 40
│       └── swap.py      # /换班 <老> <新> — priority 50
```

---

## 添加新 Feature 的步骤

### 1. 创建 feature 目录

```text
features/new_feature/
├── model.py         # 定义模型 + Repository Protocol
├── repository.py    # 默认实现（如 InMemoryNewRepo）
├── services.py     # 业务规则（纯函数，无 IO）
├── usecase.py      # 应用层用例（调用 repository + services）
└── handlers/
    ├── _common.py  # 共享工具（sender, text, parse_args）- 可选，推荐
    ├── cmd_a.py    # 命令A handler
    └── cmd_b.py    # 命令B handler
```

> 注意: `handlers/_common.py` 是可选的共享工具文件。直接从 `features.shared` 导入也是可以的。

### 2. 定义 model

```python
# features/new_feature/model.py
from __future__ import annotations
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

### 3. 实现 repository

```python
# features/new_feature/repository.py
from features.new_feature.model import NewItem, NewRepository


class InMemoryNewRepository(NewRepository):
    def __init__(self) -> None:
        self._items: dict[str, NewItem] = {}

    async def get(self, id: str) -> NewItem | None:
        return self._items.get(id)

    async def put(self, item: NewItem) -> None:
        self._items[item.id] = item
```

### 4. 实现 services（纯业务规则）

```python
# features/new_feature/services.py
from features.new_feature.model import NewItem, NewStatus


class NewService:
    def is_valid(self, item: NewItem) -> bool:
        """纯函数，无副作用。"""
        return item.status != NewStatus.PENDING or bool(item.name)
```

### 5. 实现 usecase（应用层用例）

```python
# features/new_feature/usecase.py
from features.new_feature.model import NewRepository
from features.new_feature.services import NewService


class NewUseCase:
    def __init__(self, repo: NewRepository) -> None:
        self._repo = repo
        self._svc = NewService()

    async def handle_create(self, id: str, name: str) -> list[Intent]:
        """返回 Intent list，由 App 层统一 fan-out。"""
        from corepkg.contracts.intent import send_text

        item = NewItem(id=id, status=NewStatus.PENDING, name=name)
        await self._repo.put(item)
        return [send_text(f"已创建 {id}")]
```

### 6. 实现 handler

```python
# features/new_feature/handlers/cmd_a.py
from __future__ import annotations

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler

from features.new_feature.usecase import NewUseCase


@handler(
    rules=[KeywordRule("创建订单")],
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def new_create_handler(
    env: Envelope,
    send,
    *,
    new_uc: NewUseCase,
) -> list[Intent]:
    """创建订单处理器。"""
    from features.shared import parse_args

    args = parse_args(env)
    # 用法: 创建订单 <id> <名称>，至少需要命令+id+名称
    # args[0]=命令, args[1]=id, args[2]=名称
    if len(args) < 3:
        return [send_text("用法: 创建订单 <id> <名称>")]
    id_, name = args[1], args[2]
    result = await new_uc.handle_create(id_, name)
    return result
```

### 7. 注册到 YAML

```yaml
# configs/app.yaml
app:
  handler_modules:
    - features.new_feature.handlers.cmd_a
  deps:
    - name: new_uc
      factory: features.new_feature.usecase.make_new_usecase
```

或在 Python 代码中：

```python
from features.new_feature.repository import InMemoryNewRepository
from features.new_feature.usecase import NewUseCase

app.register_handler(new_create_handler)
app.register_dep(new_uc=NewUseCase(InMemoryNewRepository()))
```

### 8. 在 factories.py 中注册工厂函数（可选）

如果选择使用 `factory` 字段，需要在 `app/factories.py` 中添加工厂函数：

```python
# app/factories.py
from features.new_feature.repository import InMemoryNewRepository
from features.new_feature.usecase import NewUseCase


def make_new_usecase() -> NewUseCase:
    """默认使用内存实现；生产替换为 DB repository。"""
    return NewUseCase(InMemoryNewRepository())
```

---

## 依赖注入（deps）机制

`@handler` 的 `deps` 参数声明需要注入的依赖：

```python
@handler(
    rules=[KeywordRule("查询")],
    deps=["order_uc"],  # ← 注入 key
)
async def handler_fn(env, send, *, order_uc: OrderUseCase):
    # order_uc 自动从 app.register_dep(...) 注入
    ...
```

### dep factory 在 YAML 中的写法

```yaml
app:
  deps:
    # 推荐方式：工厂函数（自动创建依赖对象）
    - name: order_uc
      factory: app.factories.make_order_usecase

    - name: schedule_uc
      factory: app.factories.make_schedule_usecase

    # 直接值（适合简单对象或已有实例）
    - name: config
      value:
        debug: true
        max_retries: 3
```

**注意**：`value` 直接接收 Python 对象，YAML 会被解析为 dict/list/str 等基础类型。
如果需要复杂对象，推荐在 `app/factories.py` 中写工厂函数，通过 `factory` 字段引用。

详细步骤请参考上面的"添加新 Feature"章节第 8 步。

---

## Intent 体系

Handler 返回 `list[Intent]`，App 统一处理：

| Intent | 用途 | 关键参数 |
| --- | --- | --- |
| `send_text(content)` | 发送文本 | `target`, `at` |
| `send_image(path_or_url)` | 发送图片 | `target` |
| `send_file(path)` | 发送文件 | `target` |
| `audit_log(action, **fields)` | 审计日志 | — |
| `remember(key, value, ttl=...)` | 记忆上下文 | — |
| `raise_command(cmd)` | 触发 Command | — |

```python
from corepkg.contracts.intent import (
    send_text,
    send_image,
    send_file,
    audit_log,
    remember,
    raise_command,
)

# 同时返回多个 Intent
return [
    send_text("处理完成"),
    audit_log("order_created", order_id=id),
    remember("last_order_id", id, ttl=3600),
]
```

---

## Rule 匹配体系

| Rule | 用法 | 示例 |
| --- | --- | --- |
| `KeywordRule("查询")` | 关键词匹配 | `KeywordRule("查询订单")` |
| `RegexRule(r"^/订单\s+(\S+)$")` | 正则匹配 | 捕获参数 |
| `MsgKindRule(MsgKind.TEXT)` | 消息类型过滤 | — |
| `SourceRule(kind=SourceKind.DINGTALK)` | 来源过滤 | — |
| `TypeRule("order.create")` | topic 类型匹配 | — |
| `AllRule(r1, r2)` | 全都满足 | — |
| `AnyRule(r1, r2)` | 满足任一 | — |

### 组合示例

```python
from corepkg.contracts.rule import AllRule, KeywordRule, MsgKindRule
from corepkg.contracts.envelope import MsgKind

@handler(
    rules=[AllRule(
        KeywordRule("紧急"),
        MsgKindRule(MsgKind.TEXT),
    )],
)
```

---

## Priority（优先级）

数字越小优先级越高，先匹配先处理。

| 范围 | 用途 |
| --- | --- |
| 1–9 | 系统级（如 /help） |
| 10–19 | 核心业务（如订单查询） |
| 20–29 | 辅助业务（如帮助） |
| 30–49 | 辅助逻辑（如问题转接） |
| 50+ | 低优先级 |

`block=True` 的 handler 命中后立即返回，不再执行后续 handler。

---

## 测试新 Feature

```bash
# 运行特定 feature 测试
pytest tests/unit/features/test_new_feature.py

# 用 StubSource 写集成测试
from app import App, StubSource
from corepkg.runtime.peer import PeerRegistry

app = App()
app.register_handler(new_create_handler)
app.register_dep(new_uc=NewUseCase(InMemoryNewRepository()))
app.register_peer(StubPeer(...))  # mock peer

source = StubSource("test")
app.register_source(source)
source.enqueue(test_envelope)  # 不是 emit，是 enqueue
```

---

## 与旧目录的映射

| 旧路径 | 新路径 |
| --- | --- |
| `domain.model.Order` | `features.order.model.Order` |
| `application.factories.make_order_usecase` | `app.factories.make_order_usecase` |
| `application.OrderUseCase` | `features.order.usecase.OrderUseCase` |
| `handlers.urgent` | `features.schedule.handlers.urgent.urgent` |
| `handlers.order_query` | `features.order.handlers.query.order_query` |
