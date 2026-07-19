"""HandlerGroup - 按 priority 调度 handler。

注意:HOP_LIMIT 是模块级默认值,仅作向后兼容保留。
生产代码应通过 App(hop_limit=...) 显式配置。
"""

from __future__ import annotations

import asyncio
import bisect
from typing import TYPE_CHECKING, Any, Mapping, Sequence

import msgspec

from ..contracts.envelope import Envelope
from ..contracts.intent import Intent
from ..contracts.semantic import SemanticTopic
from .event import EventBus
from .events import HandlerFailed
from .handler import (
    HandlerOutcome,
    HandlerSpec,
    call_handler,
    spec_from,
)
from .logging import get_logger
from .peer import PeerRegistry
from .sender import Sender

if TYPE_CHECKING:
    # TYPE_CHECKING:仅类型注解用,不实际 import,避免 crosscutting ↔ runtime 循环
    from ..crosscutting.pillar import TopicRouterPillar, WorkflowPillar

logger = get_logger(__name__)

# 模块级默认上限,作为最后的回退值。
# 推荐通过 App(hop_limit=N) 或 AppConfig.yaml 配置覆盖。
HOP_LIMIT = 5


class HandlerGroup:
    def __init__(self, *, bus: EventBus | None = None) -> None:
        self._specs: list[HandlerSpec] = []
        self._bus = bus

    @property
    def bus(self) -> EventBus | None:
        return self._bus

    def __len__(self) -> int:
        return len(self._specs)

    def add(self, obj: Any) -> None:
        spec = spec_from(obj)
        bisect.insort(self._specs, spec, key=lambda s: s.priority)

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
        """分发一条 Envelope(旧接口,App 默认已切换到 collect_intents)。"""
        if env.hop_count >= HOP_LIMIT:
            logger.error(
                "hop_count 超限,丢弃 | hop=%d | type=%s | source=%s",
                env.hop_count, env.type,
                env.source.name if env.source else "-",
            )
            return [HandlerOutcome("__hop_limit__", matched=False,
                                   error=None, send_result=None)]

        outcomes: list[HandlerOutcome] = []
        specs = list(self._specs)
        non_block_matches: list[HandlerSpec] = []

        for spec in specs:
            if env.source is not None:
                if spec.sources is not None and env.source.kind not in spec.sources:
                    continue
                if spec.source_names is not None and env.source.name not in spec.source_names:
                    continue

            match = None
            ok = True
            for rule in spec.rules:
                m = rule.matches(env)
                if m is None:
                    ok = False
                    break
                if match is None:
                    match = m
            if not ok:
                continue

            if spec.block:
                outcome = await self._invoke(spec, env, peers, deps, match)
                outcomes.append(outcome)
                return outcomes
            non_block_matches.append(spec)

        if non_block_matches:
            tasks = [self._invoke(s, env, peers, deps, None) for s in non_block_matches]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for spec, res in zip(non_block_matches, results):
                if isinstance(res, Exception):
                    outcomes.append(HandlerOutcome(
                        spec.name, matched=True, error=res, send_result=None,
                    ))
                else:
                    outcomes.append(res)
        return outcomes

    # ----- D2 版本:返回 Intent 而非立刻 fan-out ---------------------------

    async def collect_intents(
        self,
        env: Envelope,
        *,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        topic_router: TopicRouterPillar | None = None,
        workflow: WorkflowPillar | None = None,
        classifier: Any = None,
        hop_limit: int | None = None,
    ) -> list[Intent]:
        """D2 风格:执行所有命中 spec,收集 Intent(返回值 + send.* 都汇总)。

        PR-2 新增 topic_router kw-only 参数:当传入时,先 resolve(env.topic)
        拿到允许的 handler 集合;只跑该子集;返回 None 表示全匹配。
        PR-14 新增 workflow kw-only 参数:遇到 ``is_workflow=True`` 的 spec 时,
        转给 ``workflow.dispatch_workflow(env, spec.workflow_name)``,跳过原 handler 路径。
        PR-16 新增 classifier kw-only 参数:env.topic 为 None 时调一次 classify,
        命中且 confidence >= 阈值则把返回的 topic 注入 env.topic(否则不动)。
        hop_limit:可显式覆盖模块级 HOP_LIMIT 默认值。
        """
        effective_limit = hop_limit if hop_limit is not None else HOP_LIMIT
        if env.hop_count >= effective_limit:
            logger.error(
                "hop_count 超限,丢弃 | hop=%d | limit=%d | type=%s",
                env.hop_count, effective_limit, env.type,
            )
            return []

        # classifier hook(只补 env.topic,不强制覆盖已有 topic)
        if classifier is not None and env.topic is None:
            try:
                classified_topic, conf = await classifier.classify(env)
                if classified_topic is not None and conf >= getattr(
                    classifier, "threshold", 0.7,
                ):
                    env = msgspec.structs.replace(env, topic=classified_topic)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "classifier 异常 | %s: %s",
                    type(exc).__name__, exc,
                )

        specs = list(self._specs)
        allowed = (
            None if topic_router is None
            else topic_router.resolve(env.topic)
        )
        all_intents: list[Intent] = []

        for spec in specs:
            m = self._first_match(spec, env)
            if m is False:
                continue

            # topic_router 预筛(allowed 不为 None 时生效)
            if allowed is not None and spec.fn not in allowed:
                continue

            # is_workflow 转发到 WorkflowPillar(走 Saga 流程)
            if spec.is_workflow:
                if workflow is None:
                    logger.warning(
                        "spec 是 workflow 但 Container.workflow 未注入 | name=%s",
                        spec.name,
                    )
                    continue
                wf_intents = await workflow.dispatch_workflow(
                    env, spec.workflow_name or spec.name,
                )
                all_intents.extend(self._stamp(i, env, spec) for i in wf_intents)
                if spec.block:
                    break
                continue

            # 把 match 写回(兼容原 dispatcher 行为)
            env_with = env.with_match(m if m is not None else None)
            env_with = env_with.with_hop(env_with.hop_count + 1)
            sender = Sender(
                handler_targets=spec.send_to,
                env=env_with,
                peers=peers,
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
                if isinstance(result, list):
                    all_intents.extend(
                        self._stamp(i, env, spec) for i in result
                        if isinstance(i, Intent)
                    )
                elif isinstance(result, Intent):
                    all_intents.append(self._stamp(result, env, spec))
                all_intents.extend(sender.intents())
            except Exception as exc:
                logger.error(
                    "handler 异常 | name=%s | type=%s | %s: %s",
                    spec.name, env.type, type(exc).__name__, exc, exc_info=True,
                )
                # 通过 bus 发布 HandlerFailed,订阅者可以记录 / 重试 / 报警
                if self._bus is not None:
                    self._bus.dispatch(HandlerFailed(
                        handler_name=spec.name,
                        error=f"{type(exc).__name__}: {exc}",
                        trace_id=env.trace_id,
                    ))
                continue

            if spec.block:
                break

        return all_intents

    @staticmethod
    def _stamp(intent: Intent, env: Envelope, spec: HandlerSpec | None = None) -> Intent:
        """把 envelope.id 注入 Intent.env_id;若 spec.send_to 存在且 intent.target=None,
        用 spec.send_to[0] 注入 target——避免 App.dispatch 的 default_targets 把消息
        发到任意注册顺序的 handler 的 target(历史 bug,见 PR-18)。

        PR-7:envelope.id 注入 Intent.env_id,供下游 idempotency 去重。
        PR-11:Intent 改 msgspec.Struct,改用 msgspec.structs.replace。
        PR-18:target 缺省时按当前命中的 spec.send_to 兜底,而不是所有 spec 的并集。
        """
        updates: dict[str, Any] = {}
        if not intent.env_id:
            updates["env_id"] = env.id
            updates["trace_id"] = env.trace_id
        # 仅当 intent.target 缺省且 spec 显式声明 send_to 时注入
        if intent.target is None and spec is not None and spec.send_to:
            updates["target"] = spec.send_to[0]
        if updates:
            return msgspec.structs.replace(intent, **updates)
        return intent

    def _first_match(self, spec: HandlerSpec, env: Envelope) -> Any | bool:
        """返回首个 re.Match(可能是空 Match);返回 False 表示不命中。"""
        if env.source is not None:
            if spec.sources is not None and env.source.kind not in spec.sources:
                return False
            if spec.source_names is not None and env.source.name not in spec.source_names:
                return False
        first_m = None
        for rule in spec.rules:
            m = rule.matches(env)
            if m is None:
                return False
            if first_m is None:
                first_m = m
        return first_m

    async def _invoke(
        self,
        spec: HandlerSpec,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        match: Any,
    ) -> HandlerOutcome:
        env_with = env.with_match(match) if match is not None else env
        env_with = env_with.with_hop(env_with.hop_count + 1)
        sender = Sender(
            handler_targets=spec.send_to,
            env=env_with,
            peers=peers,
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
            return HandlerOutcome(spec.name, matched=True, error=None,
                                   send_result=None)
        except Exception as exc:
            logger.error(
                "handler 异常 | name=%s | type=%s | %s: %s",
                spec.name, env.type, type(exc).__name__, exc, exc_info=True,
            )
            return HandlerOutcome(spec.name, matched=True, error=exc, send_result=None)


__all__ = ["HandlerGroup", "HOP_LIMIT"]
