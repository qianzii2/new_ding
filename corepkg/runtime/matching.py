# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""HandlerGroup - 按 priority 调度 handler.

纯 Python 实现: 逐条遍历 HandlerSpec, 用 Rule.matches() 做匹配.
"""

from __future__ import annotations

import bisect
from typing import TYPE_CHECKING, Any

import asyncio

from corepkg.contracts.intent import Intent, stamp_intent

from .events import HandlerFailed
from .handler import (
    HandlerOutcome,
    HandlerSpec,
    call_handler,
    spec_from,
)
from .logging import get_logger
from .sender import Sender

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from corepkg.contracts.envelope import Envelope

    from .event import EventBus
    from .peer import PeerRegistry

logger = get_logger(__name__)

# 模块级 hop_limit 上限, 作为最后的回退值.
HOP_LIMIT: int = 5


class HandlerGroup:
    """handler 注册表, 提供 dispatch 与 collect_intents 两种调度模式.

    - ``collect_intents``: App 生产路径, 返回 ``list[Intent]``.
    - ``dispatch``: 返回 ``list[HandlerOutcome]`` (诊断/测试 API).
    两者共用同一套 Rule.matches() 匹配逻辑.

    Args:
        bus: 可选事件总线, handler 异常时用于发布 HandlerFailed 事件.
    """

    def __init__(
        self,
        *,
        bus: EventBus | None = None,
    ) -> None:
        self._specs: list[HandlerSpec] = []
        self._bus = bus

    @property
    def bus(self) -> EventBus | None:
        """返回关联的事件总线."""
        return self._bus

    def __len__(self) -> int:
        return len(self._specs)

    def add(self, obj: Any) -> None:
        """注册一个 handler, 按 priority 升序插入.

        Args:
            obj: handler 函数或 HandlerSpec 实例.
        """
        spec = spec_from(obj)
        bisect.insort(self._specs, spec, key=lambda s: s.priority)

    def specs(self) -> tuple[HandlerSpec, ...]:
        return tuple(self._specs)

    def add_specs(self, objs: Sequence[Any]) -> None:
        for o in objs:
            self.add(o)

    async def dispatch(
        self,
        env: Envelope,
        *,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
    ) -> list[HandlerOutcome]:
        """分发一条 Envelope, 返回 ``HandlerOutcome`` 列表 (诊断/测试 API).

        返回 ``HandlerOutcome`` 列表, 与 ``collect_intents`` 的 ``list[Intent]``
        语义不同. 匹配与 match 对象语义和 ``collect_intents`` 一致.
        """
        if env.hop_count >= HOP_LIMIT:
            logger.error(
                "hop_count 超限, 丢弃 | hop=%d | type=%s | source=%s",
                env.hop_count,
                env.type,
                env.source.name if env.source else "-",
            )
            return [HandlerOutcome("__hop_limit__", matched=False, error=None, send_result=None)]

        outcomes: list[HandlerOutcome] = []
        non_block_matches: list[tuple[HandlerSpec, Any]] = []

        for spec in self._specs:
            matched = self._match_spec(spec, env)
            if matched is None:
                continue

            if spec.block:
                outcome = await HandlerGroup._invoke(spec, env, peers, deps, matched)
                outcomes.append(outcome)
                return outcomes
            non_block_matches.append((spec, matched))

        if non_block_matches:
            results: list[Any] = [None] * len(non_block_matches)

            async def _invoke_one(index: int, spec: HandlerSpec, match: Any) -> None:
                try:
                    results[index] = await HandlerGroup._invoke(
                        spec, env, peers, deps, match
                    )
                except Exception:
                    results[index] = None
                    logger.warning(
                        "non_block handler 异常 | name=%s | env_type=%s",
                        spec.name,
                        env.type,
                    )

            async with asyncio.TaskGroup() as tg:
                for i, (s, m) in enumerate(non_block_matches):
                    tg.create_task(_invoke_one(i, s, m))

            for (spec, _m), res in zip(non_block_matches, results, strict=False):
                if res is not None:
                    outcomes.append(res)
        return outcomes

    # ----- collect_intents: 返回 Intent 列表 ---------------------------

    async def collect_intents(
        self,
        env: Envelope,
        *,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        hop_limit: int | None = None,
    ) -> list[Intent]:
        """执行所有命中 spec, 收集 Intent (返回值 + send.* 都汇总).

        Args:
            env: 待调度的 envelope.
            peers: handler 发送意图时使用的 peer 注册表.
            deps: handler 的依赖注入映射.
            hop_limit: 可选跳数上限; 未提供时使用模块默认值.

        Returns:
            list[Intent]: 收集到的 Intent 列表 (按 priority 顺序).
        """
        effective_limit = hop_limit if hop_limit is not None else HOP_LIMIT
        if env.hop_count >= effective_limit:
            logger.error(
                "hop_count 超限, 丢弃 | hop=%d | limit=%d | type=%s",
                env.hop_count,
                effective_limit,
                env.type,
            )
            return []

        all_intents: list[Intent] = []

        for spec in self._specs:
            matched = self._match_spec(spec, env)
            if matched is None:
                continue

            intents = await self._handle_regular(spec, env, peers, deps, matched)
            all_intents.extend(intents)

            if spec.block:
                break

        return all_intents

    @staticmethod
    def _match_spec(spec: HandlerSpec, env: Envelope) -> Any:
        """用 Python Rule 匹配一个 spec.

        返回第一个规则的 re.Match，或 None.
        一次遍历完成所有规则匹配，返回首个 match（保留捕获组）。
        """
        match = None
        for rule in spec.rules:
            m = rule.matches(env)
            if m is None:
                return None
            if match is None:
                match = m
        return match

    async def _handle_regular(
        self,
        spec: HandlerSpec,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        matched: Any,
    ) -> list[Intent]:
        """处理普通 handler spec."""
        env_with = env.with_match(matched)
        env_with = env_with.with_hop(env_with.hop_count + 1)
        sender = Sender(
            handler_targets=spec.send_to,
            env=env_with,
            allow_echo=spec.allow_echo,
        )
        try:
            result = await call_handler(
                spec.fn,
                env=env_with,
                send=sender,
                deps=deps,
                declared_deps=spec.deps,
            )
        except Exception as exc:
            logger.exception("handler 异常 | name=%s | type=%s", spec.name, env.type)
            if self._bus is not None:
                try:
                    self._bus.dispatch(
                        HandlerFailed(
                            handler_name=spec.name,
                            error=f"{type(exc).__name__}: {exc}",
                            trace_id=env.trace_id,
                        ),
                    )
                except Exception as dispatch_exc:
                    logger.warning("HandlerFailed 发布失败 | %s: %s", type(dispatch_exc).__name__, dispatch_exc)
            return []
        return self._collect_intents_from_result(result, env, spec, sender)

    def _collect_intents_from_result(
        self,
        result: Any,
        env: Envelope,
        spec: HandlerSpec,
        sender: Sender,
    ) -> list[Intent]:
        """从 handler 返回值收集 intents."""
        result_intents: list[Intent] = []
        fallback = sender.targets[0] if sender.targets else None
        stamp = lambda i: stamp_intent(
            i, env_id=env.id, trace_id=env.trace_id, fallback_target=fallback
        )
        if isinstance(result, list):
            result_intents.extend(stamp(i) for i in result if isinstance(i, Intent))
        elif isinstance(result, Intent):
            result_intents.append(stamp(result))
        return result_intents + list(sender.intents())

    @staticmethod
    async def _invoke(
        spec: HandlerSpec,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        match: Any,
    ) -> HandlerOutcome:
        """调用单个 handler 并把异常包装成 HandlerOutcome."""
        env_with = env.with_match(match) if match is not None else env
        env_with = env_with.with_hop(env_with.hop_count + 1)
        sender = Sender(
            handler_targets=spec.send_to,
            env=env_with,
            allow_echo=spec.allow_echo,
        )
        try:
            await call_handler(
                spec.fn,
                env=env_with,
                send=sender,
                deps=deps,
                declared_deps=spec.deps,
            )
            return HandlerOutcome(spec.name, matched=True, error=None, send_result=None)
        except Exception as exc:
            logger.exception("handler 异常 | name=%s | type=%s", spec.name, env.type)
            return HandlerOutcome(spec.name, matched=True, error=exc, send_result=None)


__all__ = ["HOP_LIMIT", "HandlerGroup"]
