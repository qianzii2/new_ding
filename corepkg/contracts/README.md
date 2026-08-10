# contracts — 数据契约层

> **稳定性：★★★**（最高）

纯数据结构定义，无副作用、无 SDK 依赖。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `envelope.py` | `Envelope`、`SourceRef`、`Target`、`MsgKind`、`SourceKind` |
| `intent.py` | `Intent`、`IntentKind` + 工厂函数（send_text/send_image/send_file/send_card/send_ding/audit_log/remember/raise_command/query_read_status） |
| `rule.py` | `Rule` Protocol + `RegexRule`/`KeywordRule`/`AllRule`/`AnyRule`/`MsgKindRule`/`SourceRule`/`TypeRule` |
| `semantic.py` | `SemanticTopic`、`TopicRegistry`、`topic_from_type()`、`topic_from_event()` |
| `commands.py` | `Command`、`CommandBus`、`CommandRaised`、`CancelOrder` |
| `serialization.py` | `EnvelopeSerializer`、`SerializationFormat` |
| `prolog_rule.py` | `PrologRule`（可选） |
| `prolog_adapter.py` | `PrologEngine`（可选） |
| `acceleration.py` | corecore 加速层兼容入口 |

## Envelope

```python
from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind

env = Envelope(
    type="dingtalk.message",
    text="/订单 12345",
    source=SourceRef(kind=SourceKind.DINGTALK, name="ops_bot"),
    sender_id="user_001",
    sender_name="Alice",
)
```

## Intent

```python
from corepkg.contracts.intent import (
    send_text, send_image, send_file, send_card, send_ding,
    audit_log, remember, raise_command, query_read_status
)

intent = send_text("hello", target=Target(kind="bot", name="default"))
intent = send_card(...)
intent = send_ding(...)
intent = audit_log("order.queried", order_id="12345")
```

## Rule

```python
from corepkg.contracts.rule import RegexRule, KeywordRule, AllRule

rule = RegexRule(r"^/订单\s+(\S+)")
rule = KeywordRule("查询")
rule = AllRule()
```

## 公共 API

```python
from corepkg.contracts import (
    Envelope, Target, SourceRef, SourceKind, MsgKind,
    Intent, IntentKind,
    SendTextIntent, SendImageIntent, SendCardIntent, SendDingIntent,
    QueryReadStatusIntent, ReadStatusResult,
    audit_log, remember, raise_command, query_read_status,
    RegexRule, KeywordRule, AllRule, AnyRule, MsgKindRule, SourceRule, TypeRule,
    SemanticTopic, TopicRegistry, topic_from_type,
    Command, CommandBus, CommandRaised, CancelOrder,
)
```
