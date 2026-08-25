# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform contracts — 数据契约(msgspec.Struct + 不可变协议).

仅承载:
- envelope / rule / intent 这类 ``msgspec.Struct`` 结构
- 跨子包共享的 Protocol

不持有副作用,不引用 SDK,不依赖 platform/runtime/.
"""

from .envelope import (
    Envelope,
    MsgKind,
    SemanticMeta,
    SourceKind,
    SourceRef,
    Target,
)
from .intent import (
    Intent,
    IntentKind,
    QueryReadStatusIntent,
    ReadStatusResult,
    SendCardIntent,
    SendDingIntent,
    audit_log,
    send_card,
    send_ding,
    send_file,
    send_image,
    send_text,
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

__all__ = [
    "AllRule",
    "AnyRule",
    "Envelope",
    "Intent",
    "IntentKind",
    "KeywordRule",
    "MsgKind",
    "MsgKindRule",
    "QueryReadStatusIntent",
    "ReadStatusResult",
    "RegexRule",
    "Rule",
    "SemanticMeta",
    "SendCardIntent",
    "SendDingIntent",
    "SourceKind",
    "SourceRef",
    "SourceRule",
    "Target",
    "TypeRule",
    "audit_log",
    "send_card",
    "send_ding",
    "send_file",
    "send_image",
    "send_text",
]