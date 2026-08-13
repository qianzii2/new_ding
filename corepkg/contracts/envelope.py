# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope - 统一事件消息模型.

注意: 本模块的 ``Envelope`` (msgspec.Struct, 运行时模型) 与
``corepkg.contracts.envelope_corecore.Envelope`` (Rust PyEnvelope, 存储模型)
是 *两个不同类型*, schema 已漂移且不可互换:
- 运行时版: ``content/raw: dict[str, Any]``, ``topic`` 在 ``meta`` 内, 带 ``match``;
- 存储版:   ``content/raw: HashMap<String, String>`` (仅标量值), 顶层 ``topic``,
  无 ``match``, 提供 ``to_json``/``from_dict`` 序列化.
当前两者在生产代码中不交叉 (EnvelopeStorageAdapter 仅被自身测试使用),
但如果未来需要持久化运行时 Envelope, 必须先统一 schema 或加显式桥接层,
否则 ``dict[str, Any]`` -> ``HashMap<String, String>`` 会丢嵌套数据.

Envelope / SourceRef / Target 由 @dataclass(frozen=True) 改为
``msgspec.Struct(frozen=True, kw_only=True)``.
- frozen: 继续禁止字段赋值, 语义与旧 dataclass 一致.
- kw_only: 显式 keyword 构造, 杜绝位置顺序隐式依赖.
- ``with_match`` / ``with_hop`` / ``with_meta`` 改用 ``msgspec.structs.replace``,
  行为等价 ``dataclasses.replace``, API 名称不变 (INV-5 守护).
- PR-3: topic 字段从 Envelope 顶层挪入 meta: SemanticMeta, 通过
  ``env.topic`` property 保持 API 兼容.
"""

from __future__ import annotations

import enum
import time
import uuid
from typing import TYPE_CHECKING, Any

import msgspec
from msgspec import structs as _structs

if TYPE_CHECKING:
    from corepkg.runtime.ids import new_envelope_id as _new_id

    from .semantic import SemanticTopic
else:
    from . import semantic as _semantic

    SemanticTopic = _semantic.SemanticTopic

    # 运行时直接用 uuid, 不通过 ``from corepkg.runtime.ids`` 触发 corepkg.runtime/__init__
    # 的副作用加载 (后者会反向 import contracts.envelope 形成循环).
    # 行为与 ``corepkg.runtime.ids.new_envelope_id`` 完全等价 (取 uuid4 前 12 位 hex).
    def _new_id() -> str:
        return uuid.uuid4().hex[:12]


# 保持 ``from core.envelope import replace`` (旧 dataclass 接口) 可用.
# 测试与外部代码继续用 replace(env, text="b") 形式.
replace = _structs.replace


class SourceKind(enum.StrEnum):
    """消息来源类型."""

    DINGTALK = "dingtalk"
    ERP = "erp"
    TICK = "tick"
    INTERNAL = "internal"


class MsgKind(enum.StrEnum):
    """消息种类."""

    TEXT = "text"
    IMAGE = "image"
    FILE = "file"
    VOICE = "voice"
    VIDEO = "video"
    RICH_TEXT = "richText"
    UNKNOWN = "unknown"


class SourceRef(msgspec.Struct, frozen=True, kw_only=True):
    """消息来源. name 是受信任字段, handler 不应信 payload 中的同名字段."""

    kind: SourceKind
    name: str


class Target(msgspec.Struct, frozen=True, kw_only=True):
    """send_to 元素. kind 决定字段语义."""

    kind: str  # Literal["bot", "erp"] 保留为 str 以便 plugin 扩展
    name: str
    window: str | None = None
    message_type: str = "erp.reply"


# 类型别名: match 字段存储正则匹配结果
# 注意: msgspec.Struct 不支持 re.Match 序列化, 但序列化路径不触碰此字段
if TYPE_CHECKING:
    import re

    MatchResult = re.Match[str] | None
else:
    MatchResult = Any  # 运行时使用 Any 避免类型检查器误报


class SemanticMeta(msgspec.Struct, frozen=True, kw_only=True):
    """语义元信息容器.

    PR-3: 把 topic 等语义路由信息统一放入 meta 字段,
    支持未来扩展更多 meta 字段而不破坏 Envelope 结构.
    """

    topic: "SemanticTopic | None" = None


class Envelope(msgspec.Struct, frozen=True, kw_only=True):
    """统一事件消息体.

    Attributes:
        id: 唯一 ID.
        type: 消息类型 (如 dingtalk.message).
        source: 来源引用.
        msg_kind: 消息种类.
        text: 主要文本内容.
        content: 结构化内容 (JSON 风格).
        raw: 原始 payload.
        source_msg_id: 来源消息 ID.
        conversation_id: 会话 ID.
        sender_id: 发送者 ID.
        sender_name: 发送者名称.
        reply_to: 默认回复目标.
        match: 正则匹配结果 (运行时 Any, 类型检查为 re.Match).
        trace_id: 追踪 ID.
        upstream_trace_id: 上游追踪 ID.
        hop_count: 跳数 (防环路).
        received_at: 接收时间戳.
        meta: PR-3 语义元信息容器; topic 已挪入 meta.topic.
            通过 ``env.topic`` property 访问 (API 不变).
    """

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

    # meta: PR-3 把语义路由信息统一放入 meta 字段.
    # SemanticMeta 由 topic 等语义信息组成, 支持未来扩展更多 meta 字段.
    meta: "SemanticMeta | None" = None

    def with_match(self, m: Any) -> Envelope:
        """返回 match 字段被替换为 m 的新 Envelope.

        Args:
            m: 新的正则匹配结果.

        Returns:
            Envelope: 新 Envelope 实例.
        """
        return msgspec.structs.replace(self, match=m)

    def with_hop(self, n: int) -> Envelope:
        """返回 hop_count 字段被替换为 n 的新 Envelope.

        Args:
            n: 新的跳数.

        Returns:
            Envelope: 新 Envelope 实例.
        """
        return msgspec.structs.replace(self, hop_count=n)

    def with_meta(self, meta: "SemanticMeta | None") -> Envelope:
        """返回 meta 字段被替换为 meta 的新 Envelope.

        Args:
            meta: 新的语义 meta.

        Returns:
            Envelope: 新 Envelope 实例.
        """
        return msgspec.structs.replace(self, meta=meta)

    @property
    def topic(self) -> "SemanticTopic | None":
        """语义主题 (兼容访问). 等价于 self.meta.topic if self.meta else None.

        PR-3: 字段由顶层 ``topic`` 挪入 ``meta.topic``; 通过 property 保持
        ``env.topic`` 访问方式不变.
        """
        return self.meta.topic if self.meta is not None else None


__all__ = [
    "Envelope",
    "MatchResult",
    "MsgKind",
    "SemanticMeta",
    "SourceKind",
    "SourceRef",
    "Target",
]
