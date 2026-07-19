"""Envelope - 统一事件消息模型。

PR-11:Envelope / SourceRef / Target 由 @dataclass(frozen=True) 改为
``msgspec.Struct(frozen=True, kw_only=True)``。
- frozen:继续禁止字段赋值,语义与旧 dataclass 一致。
- kw_only:显式 keyword 构造,杜绝位置顺序隐式依赖,也对 PR-1 末尾追加的
  ``topic`` 字段构造安全(测试 ``test_topic_field_at_end`` 仍守住)。
- ``with_match`` / ``with_hop`` 改用 ``msgspec.structs.replace``,行为等价
  ``dataclasses.replace``,API 名称不变(INV-5 守护)。
"""

from __future__ import annotations

import enum
import re
import time
from typing import TYPE_CHECKING, Any

import msgspec
from msgspec import structs as _structs

from .semantic import SemanticTopic

# 保持 ``from core.envelope import replace``(旧 dataclass 接口)可用。
# 测试与外部代码继续用 replace(env, text="b") 形式。
replace = _structs.replace

if TYPE_CHECKING:
    # 类型检查时直接导入，避免循环依赖
    from corepkg.runtime.ids import new_envelope_id as _new_id
else:
    # 运行时延迟导入，避免循环依赖
    def _new_id() -> str:
        from corepkg.runtime.ids import new_envelope_id
        return new_envelope_id()


class SourceKind(str, enum.Enum):
    DINGTALK = "dingtalk"
    ERP = "erp"
    TICK = "tick"
    INTERNAL = "internal"


class MsgKind(str, enum.Enum):
    TEXT = "text"
    IMAGE = "image"
    FILE = "file"
    VOICE = "voice"
    VIDEO = "video"
    RICH_TEXT = "richText"
    UNKNOWN = "unknown"


class SourceRef(msgspec.Struct, frozen=True, kw_only=True):
    """来源。name 是受信任字段,handler 不应信 payload 中的同名字段。"""

    kind: SourceKind
    name: str


class Target(msgspec.Struct, frozen=True, kw_only=True):
    """send_to 元素。kind 决定字段语义。"""

    kind: str  # Literal["bot", "erp"] 保留为 str 以便 plugin 扩展
    name: str
    window: str | None = None
    message_type: str = "erp.reply"


# 类型别名：match 字段存储正则匹配结果
# 注意：msgspec.Struct 不支持 re.Match 序列化，但序列化路径不触碰此字段
if TYPE_CHECKING:
    MatchResult = re.Match[str] | None
else:
    MatchResult = Any  # 运行时使用 Any 避免类型检查器误报


class Envelope(msgspec.Struct, frozen=True, kw_only=True):
    id: str = msgspec.field(default_factory=_new_id)
    type: str = ""
    source: SourceRef | None = None
    msg_kind: MsgKind = MsgKind.UNKNOWN

    text: str = ""
    content: dict[str, Any] = msgspec.field(default_factory=dict)
    raw: dict[str, Any] = msgspec.field(default_factory=dict)
    source_msg_id: str | None = None
    conversation_id: str | None = None
    sender_id: str | None = None
    sender_name: str | None = None
    reply_to: Target | None = None

    match: MatchResult = None  # re.Match[str] | None; 运行时为 Any
    trace_id: str = ""
    upstream_trace_id: str | None = None
    hop_count: int = 0
    received_at: float = msgspec.field(default_factory=time.time)

    # topic 字段约束:必须追加在末尾,不许插入到既有字段中间,
    # 以免破坏 kw_only 构造的兼容性。
    topic: SemanticTopic | None = None

    def with_match(self, m: Any) -> "Envelope":
        return msgspec.structs.replace(self, match=m)

    def with_hop(self, n: int) -> "Envelope":
        return msgspec.structs.replace(self, hop_count=n)


__all__ = [
    "SourceKind",
    "MsgKind",
    "SourceRef",
    "Target",
    "Envelope",
    "MatchResult",
]
