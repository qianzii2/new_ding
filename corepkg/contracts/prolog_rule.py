# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Prolog 知识规则 - 与 corepkg 规则系统集成.

使用 Prolog 知识库进行复杂业务规则匹配。
与现有 KeywordRule、RegexRule 等规则类型平级。

使用方式:
    from corepkg.contracts.prolog_rule import PrologRule
    from corepkg.contracts.prolog_adapter import get_prolog_engine

    engine = get_prolog_engine()
    engine.load("business.pl")

    rule = PrologRule(engine, rule_id="matches(X)", query="intent:order")
    if rule.matches(envelope):
        print(f"命中规则: {rule.rule_id}")
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .envelope import Envelope
from .prolog_adapter import PrologEngine

if TYPE_CHECKING:
    pass


class PrologRule:
    """Prolog 知识规则.

    将 envelope 字段映射为 Prolog 事实，然后执行查询判断是否匹配。

    Attributes:
        engine: Prolog 引擎实例
        rule_id: 规则标识符 (用于调试和日志)
        query: 查询谓词，默认为 "matches(X)"
    """

    def __init__(
        self,
        engine: PrologEngine,
        rule_id: str | None = None,
        query: str = "matches(X)",
    ) -> None:
        self._engine = engine
        self._rule_id = rule_id or query
        self._query = query

    @property
    def rule_id(self) -> str:
        """规则标识符."""
        return self._rule_id

    def matches(self, env: Envelope) -> re.Match[str] | None:
        """判断 envelope 是否命中 Prolog 规则.

        Args:
            env: Envelope 实例

        Returns:
            命中返回 re.Match (用于与其他规则类型接口一致),
            不命中返回 None
        """
        bindings = self._env_to_bindings(env)
        results = self._engine.query(self._query, bindings)

        if results:
            # 返回占位 Match 对象，与其他 Rule 类型接口一致
            return re.match(r".*", "")
        return None

    def _env_to_bindings(self, env: Envelope) -> dict[str, Any]:
        """将 Envelope 转换为 Prolog 查询绑定.

        Args:
            env: Envelope 实例

        Returns:
            绑定字典
        """
        bindings: dict[str, Any] = {
            "id": env.id,
            "type": env.type,
            "msg_kind": env.msg_kind.value if hasattr(env.msg_kind, "value") else str(env.msg_kind),
            "text": env.text,
            "trace_id": env.trace_id,
            "hop_count": env.hop_count,
            "topic": str(env.topic) if env.topic else "",
        }

        if env.source:
            bindings["source_kind"] = env.source.kind.value if hasattr(env.source.kind, "value") else str(env.source.kind)
            bindings["source_name"] = env.source.name

        if env.conversation_id:
            bindings["conversation_id"] = env.conversation_id

        if env.sender_id:
            bindings["sender_id"] = env.sender_id

        if env.sender_name:
            bindings["sender_name"] = env.sender_name

        # content 字段展开为单独的绑定
        if env.content:
            for key, value in env.content.items():
                bindings[f"content_{key}"] = str(value)

        return bindings

    def __repr__(self) -> str:
        return f"PrologRule(rule_id={self._rule_id!r}, query={self._query!r})"
