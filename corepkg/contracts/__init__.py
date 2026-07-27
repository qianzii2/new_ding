# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform contracts — 数据契约(msgspec.Struct + 不可变协议)。.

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
    Intent,
    IntentKind,
    audit_log,
    raise_command,
    remember,
    send_file,
    send_image,
    send_text,
)
from .prolog_adapter import PrologEngine, get_prolog_engine
from .prolog_rule import PrologRule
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
    "AllRule",
    "AnyRule",
    "Envelope",
    "EventAction",
    "Intent",
    "IntentAction",
    "IntentKind",
    "KeywordRule",
    "MsgKind",
    "MsgKindRule",
    "PrologEngine",
    "PrologRule",
    "RegexRule",
    "Rule",
    "SemanticTopic",
    "SourceKind",
    "SourceRef",
    "SourceRule",
    "Target",
    "TopicRegistry",
    "TypeRule",
    "audit_log",
    "get_prolog_engine",
    "raise_command",
    "remember",
    "send_file",
    "send_image",
    "send_text",
    "topic_from_event",
    "topic_from_type",
]
