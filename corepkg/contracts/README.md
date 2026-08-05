# contracts — 数据契约层

> **稳定性：★★★**（最高）
>
> 纯数据结构定义，无副作用、无 SDK 依赖。

## 模块职责

`contracts/` 定义系统内部的数据结构契约，所有类型均使用 `msgspec.Struct(frozen=True, kw_only=True)` 实现，确保不可变性。

## 文件说明

| 文件 | 说明 |
|------|------|
| `envelope.py` | `Envelope`（统一消息体）、`SourceRef`（来源）、`Target`（目标）、`MsgKind`、`SourceKind` |
| `envelope_corecore.py` | Rust `corecore.envelope` 的兼容入口（`Envelope` / `from_dict` / `FlatBuffersSerializer`）。无 Python 回退——`corecore` 未编译时 `from_dict` 会失败 |
| `intent.py` | `Intent`（声明式意图）、`IntentKind` + 工厂函数 `send_text/send_image/send_file/audit_log/remember/raise_command` |
| `rule.py` | `Rule`（协议）+ `RegexRule/KeywordRule/AllRule/AnyRule/MsgKindRule/SourceRule/TypeRule` 等实现 |
| `prolog_rule.py` | `PrologRule`（Prolog 知识规则） |
| `prolog_adapter.py` | `PrologEngine`（SWI-Prolog 推理引擎）、`get_prolog_engine()` |
| `semantic.py` | `SemanticTopic`（语义话题）、`TopicRegistry`（话题注册表）、`topic_from_type()`、`topic_from_event()`、`EventAction`、`IntentAction` |
| `commands.py` | `Command`（命令协议）、`CommandBus`（命令总线）、`CommandRaised` 事件 |

## FlatBuffers 序列化

高性能二进制序列化通过 `envelope_corecore.py` 提供（可选，需启用 Rust corecore 的 `flatbuffers` feature）：

```bash
# 安装 flatc 编译器
brew install flatbuffers  # macOS
apt install flatbuffers  # Linux

# 构建时启用
cargo build --features flatbuffers
```

详细文档见 `corecore/src/flatbuffers_serde.rs`。

## Prolog 知识库

`corepkg/rules/business.pl` 提供意图识别、优先级判断、升级规则等一阶逻辑推理能力：

```prolog
% 意图识别
matches('intent:order') :- env(text, Text), contains_any(Text, ['订单', '下单', '购买']).
matches('intent:complaint') :- env(text, Text), contains_any(Text, ['投诉', '不满', '退款']).

% 优先级判断
priority(high) :- env(user_tier, vip), (env(urgency, high); contains_any(Text, ['紧急', '急'])).
```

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

> **注意**：`audit_log` / `remember` 是"非发送"Intent。`remember` 的缓存写入由 handler 自行处理；`audit_log` 通过 `corepkg.runtime.events.AuditLogRaised` 事件发布到 EventBus，**App 默认会订阅 `AuditFileSink`（adapters/audit/file_sink.py）把审计事件追加到按日期切分的 JSONL 文件**。若生产路径需要远程审计（ELK / SIEM），可在 `App` 启动时覆盖默认订阅方或在 `AppConfig.audit.enabled=False` 后自行 `bus.subscribe(AuditLogRaised, your_sink)`。无任何订阅方时 sender 仍计 `succeeded=1`，但会输出 `WARNING` 提示审计可观测性失效。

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

### PrologRule (可选)

使用 Prolog 知识库进行复杂业务规则匹配（需要安装 `pyswip` 和 SWI-Prolog）：

```python
from corepkg.contracts.prolog_rule import PrologRule
from corepkg.contracts.prolog_adapter import get_prolog_engine

engine = get_prolog_engine()
engine.load("business.pl")

rule = PrologRule(engine, rule_id="matches(X)")
if rule.matches(envelope):
    print("命中 Prolog 规则")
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
    IntentKind,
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
    MsgKindRule,
    SourceRule,
    TypeRule,
    PrologRule,
    PrologEngine,
    get_prolog_engine,
    SemanticTopic,
    TopicRegistry,
    EventAction,
    IntentAction,
    Command,
    CommandBus,
)
```
