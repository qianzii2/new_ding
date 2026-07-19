"""Platform contracts — 数据契约(msgspec.Struct + 不可变协议)。

仅承载:
- envelope / rule / intent / semantic / commands 这类 ``msgspec.Struct`` 结构
- 跨子包共享的 Protocol

不持有副作用、不引用 SDK、不依赖 platform/runtime/。
"""
from .envelope import (
    Envelope,
    MsgKind,
    SourceKind,
    SourceRef,
    Target,
)
from .intent import (
    AuditLog,
    Intent,
    IntentKind,
    RaiseCommand,
    Remember,
    SendFile,
    SendImage,
    SendText,
)
from .rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    Rule,
    SourceRule,
    TypeRule,
)
from .semantic import (
    EventAction,
    IntentAction,
    SemanticTopic,
    TopicRegistry,
    topic_from_event,
    topic_from_type,
)

__all__ = [
    "Envelope",
    "SourceKind", "SourceRef", "MsgKind", "Target",
    "Rule", "SourceRule", "MsgKindRule", "TypeRule", "RegexRule", "KeywordRule",
    "AllRule", "AnyRule",
    "Intent", "IntentKind",
    "SendText", "SendImage", "SendFile", "AuditLog", "Remember", "RaiseCommand",
    "SemanticTopic", "IntentAction", "EventAction", "TopicRegistry",
    "topic_from_type", "topic_from_event",
]
