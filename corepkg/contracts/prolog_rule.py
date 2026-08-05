# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PrologRule - 基于 Prolog 推理引擎的规则匹配.

继承 Rule 基类, 允许将 SWI-Prolog 推理能力作为 Envelope 匹配规则.
使用方式::

    from corepkg.contracts.prolog_adapter import get_prolog_engine
    from corepkg.contracts.prolog_rule import PrologRule

    engine = get_prolog_engine()
    engine.load("business.pl")

    rule = PrologRule(engine, rule_id="matches(X)", query="intent:order")


    @handler(rules=[rule])
    async def order_handler(env, send): ...
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, override

from corepkg.contracts.rule import Rule
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from .envelope import Envelope
    from .prolog_adapter import PrologEngine

logger = get_logger(__name__)


class PrologRule(Rule):
    """Prolog 推理规则.

    基于 SWI-Prolog 推理引擎, 将 Envelope 字段注入为 facts,
    执行查询后判断是否有匹配.

    注意: 此规则继承 Rule 基类以保持接口一致, 但实际推理逻辑
    在 matches() 方法中调用 PrologEngine.query().

    Attributes:
        _engine: Prolog 推理引擎.
        _rule_id: 规则唯一标识.
        _query: Prolog 查询目标.
    """

    def __init__(
        self,
        engine: PrologEngine,
        rule_id: str,
        query: str,
    ) -> None:
        self._engine = engine
        self._rule_id = rule_id
        self._query = query

    @property
    def rule_id(self) -> str:
        """返回规则唯一标识."""
        return self._rule_id

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """判断 Envelope 是否匹配 Prolog 规则.

        将 Envelope 的关键字段注入为 env/2 facts,
        执行预配置的 Prolog 查询, 有结果则匹配成功.

        Args:
            env: 待匹配的 Envelope.

        Returns:
            re.Match[str] | None: 匹配成功返回占位 Match 对象,
            失败返回 None.
        """
        if not self._engine.is_available:
            # Prolog 不可用时跳过匹配, 避免误拒
            return re.match(r".*", "")

        bindings = {
            "type": env.type,
            "text": env.text,
            "msg_kind": env.msg_kind.value if hasattr(env.msg_kind, "value") else str(env.msg_kind),
            "source_kind": env.source.kind.value
            if env.source and hasattr(env.source.kind, "value")
            else (env.source.kind if env.source else None),
            "source_name": env.source.name if env.source else None,
            "sender_id": env.sender_id,
            "conversation_id": env.conversation_id,
        }

        try:
            results = self._engine.query(self._query, bindings)
            if results:
                return re.match(r".*", "")
        except Exception:
            logger.debug(
                "Prolog 查询失败 | rule=%s | query=%s",
                self._rule_id,
                self._query,
            )

        return None

    def __repr__(self) -> str:
        """返回规则的字符串表示.

        Returns:
            str: 规则的可读字符串表示.
        """
        return f"PrologRule(rule_id={self._rule_id!r}, query={self._query!r})"


__all__ = ["PrologRule"]
