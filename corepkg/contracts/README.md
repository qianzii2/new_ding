# contracts — 数据契约层

> **稳定性：★★★**（最高）
>
> 纯数据结构定义，无副作用、无 SDK 依赖。

## 模块职责

`contracts/` 定义系统内部的数据结构契约，所有类型均使用 `msgspec.Struct(frozen=True, kw_only=True)` 实现，确保不可变性。

## 文件说明

| 文件 | 说明 |
|------|------|
| `envelope.py` | `Envelope`（统一消息体）、`SourceRef`（来源）、`Target`（目标） |
| `intent.py` | `Intent`（声明式意图）、工厂函数 `send_text/send_image/send_file/audit_log/remember/raise_command` |
| `rule.py` | `Rule`（协议）+ `RegexRule/KeywordRule/AllRule/AnyRule` 等实现 |
| `semantic.py` | `SemanticTopic`（语义话题）、`TopicRegistry`（话题注册表） |
| `commands.py` | `Command`（命令协议）、`CommandBus`（命令总线） |

## 核心类型

### Envelope

所有进入系统的消息统一包装为 `Envelope`：

```python
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef

env = Envelope(
    type="dingtalk.message",
    text="/订单 12345",
    source=SourceRef(kind=SourceKind.DINGTALK, name="ops_bot"),
    sender_id="user_001",
    sender_name="Alice",
)
```

### Intent

Handler 返回 `Intent` 声明"想做什么"，由 App 统一 fan-out：

```python
from corepkg.contracts.intent import send_text, send_image, audit_log

# 发送文本
intent = send_text("hello", target=Target(kind="bot", name="default"))

# 发送图片
intent = send_image("https://example.com/image.png")

# 审计日志
intent = audit_log("order.queried", order_id="12345")
```

### Rule

消息匹配规则：

```python
from corepkg.contracts.rule import RegexRule, KeywordRule, AllRule

# 正则匹配
rule = RegexRule(r"^/订单\s+(\S+)")

# 关键词匹配
rule = KeywordRule("查询")

# 全部匹配（兜底）
rule = AllRule()
```

## 设计约束

1. **禁止从 `contracts/` 导入带 IO/网络/日志副作用的模块**
2. **不得在 `contracts/` 子包内 `import corepkg.runtime`**
3. **只定义数据结构和纯协议（Protocol），不含业务逻辑**

## 公共 API

```python
from corepkg.contracts import (
    Envelope,
    Target,
    SourceRef,
    SourceKind,
    MsgKind,
    Intent,
    send_text,
    send_image,
    send_file,
    audit_log,
    remember,
    raise_command,
    RegexRule,
    KeywordRule,
    AllRule,
    AnyRule,
    SemanticTopic,
    Command,
    CommandBus,
)
```
