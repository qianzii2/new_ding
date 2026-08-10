# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform contracts — 数据契约(msgspec.Struct + 不可变协议)..

仅承载:
- envelope / rule / intent / semantic / commands 这类 ``msgspec.Struct`` 结构
- 跨子包共享的 Protocol

不持有副作用,不引用 SDK,不依赖 platform/runtime/.
"""

from .commands import (
    CancelOrder,
    Command,
    CommandBus,
    CommandHandler,
    CommandRaised,
)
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
    raise_command,
    query_read_status,
    remember,
    send_card,
    send_ding,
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

# 设计说明:`commands` 在根 README 的 ``from corepkg.contracts import ...``
# 公共 API 块中被承诺,但 ``corepkg/contracts/__init__.py`` 历史上只暴露
# envelope/intent/rule/semantic/prolog. ``app/__init__`` 通过显式
# ``from corepkg.contracts.commands import CommandRaised`` 绕过,导致文档与
# re-export 表面对齐但用户照 README 复制粘贴即 ImportError.
# 这里把 ``commands`` 的公共类型提到 ``corepkg.contracts`` 顶层,既修复
# 文档承诺,又保留 ``commands.py`` 作为实现细节模块 --
# ``corepkg.contracts.commands`` 仍然可显式导入.

__all__ = [
    "AllRule",
    "AnyRule",
    "CancelOrder",
    "Command",
    "CommandBus",
    "CommandHandler",
    "CommandRaised",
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
    "QueryReadStatusIntent",
    "ReadStatusResult",
    "RegexRule",
    "Rule",
    "SemanticTopic",
    "SendCardIntent",
    "SendDingIntent",
    "SourceKind",
    "SourceRef",
    "SourceRule",
    "Target",
    "TopicRegistry",
    "TypeRule",
    "audit_log",
    "get_prolog_engine",
    "query_read_status",
    "raise_command",
    "remember",
    "send_card",
    "send_ding",
    "send_file",
    "send_image",
    "send_text",
    "topic_from_event",
    "topic_from_type",
]
