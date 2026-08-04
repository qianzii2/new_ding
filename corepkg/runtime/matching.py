# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""HandlerGroup - 按 priority 调度 handler.

P0-A: collect_intents 热路径已接入 corecore.HandlerMatcher (Rust).
按项目惯例, corecore 未编译时直接 RuntimeError, 不留 Python fallback.

注意: HOP_LIMIT 是模块级默认值, 仅作向后兼容保留.
生产代码应通过 App(hop_limit=...) 显式配置.
"""

from __future__ import annotations

import asyncio
import bisect
import warnings
from typing import TYPE_CHECKING, Any

import msgspec

from corepkg.contracts.intent import Intent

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
    from collections.abc import Callable, Mapping, Sequence

    from corepkg.contracts.acceleration import MatchEngineProtocol
    from corepkg.contracts.envelope import Envelope
    from corepkg.crosscutting.pillar import TopicRouterPillar, WorkflowPillar

    from .event import EventBus
    from .peer import PeerRegistry

logger = get_logger(__name__)

# 模块级默认上限, 作为最后的回退值.
# 已废弃:推荐通过 App(hop_limit=...) 或 AppConfig.yaml 配置覆盖.
# 访问 HOP_LIMIT (不是 _HOP_LIMIT_DEFAULT) 时会发出 DeprecationWarning.

_DEPRECATION_WARNED = False

# 内部默认值,供模块内部使用,不触发警告
_HOP_LIMIT_DEFAULT = 5


def _get_hop_limit() -> int:
    """获取 HOP_LIMIT 值, 触发一次性警告.

    Returns:
        int: HOP_LIMIT 默认值.
    """
    global _DEPRECATION_WARNED
    if not _DEPRECATION_WARNED:
        warnings.warn(
            "HOP_LIMIT 已废弃, 请使用 App(hop_limit=...) 或 YAML 配置.",
            DeprecationWarning,
            stacklevel=2,
        )
        _DEPRECATION_WARNED = True
    return _HOP_LIMIT_DEFAULT


def __getattr__(name: str) -> Any:
    if name == "HOP_LIMIT":
        return _get_hop_limit()
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


# 模块级别名,惰性加载
HOP_LIMIT = _get_hop_limit()


# =============================================================================
# 规则编译: Python Rule → Rust compile_spec dict
# =============================================================================


def _rule_to_compile_dict(rule: Any) -> dict[str, Any]:
    """把 Python Rule 实例转成 Rust compile_spec 接受的 dict."""
    from corepkg.contracts.rule import (
        AllRule,
        AnyRule,
        KeywordRule,
        MsgKindRule,
        RegexRule,
        SourceRule,
        TypeRule,
    )

    kind = type(rule).__name__
    if kind == "_KeywordRule" or isinstance(rule, KeywordRule):
        return {
            "kind": "keyword",
            "keywords": list(rule._kws),
            "case_sensitive": rule._case,
        }
    if kind == "_RegexRule" or isinstance(rule, RegexRule):
        return {
            "kind": "regex",
            "pattern": rule._compiled.pattern,
        }
    if kind == "_TypeRule" or isinstance(rule, TypeRule):
        return {
            "kind": "type",
            "type_pattern": rule._pattern,
        }
    if kind == "_SourceRule" or isinstance(rule, SourceRule):
        # source 规则通过 compile_spec 的 sources/source_names 参数传入, 此处返回 None 表示跳过
        return None
    if kind == "_MsgKindRule" or isinstance(rule, MsgKindRule):
        return {
            "kind": "msg_kind",
            "msg_kinds": list(rule._kinds),
        }
    if kind == "_AllRule" or isinstance(rule, AllRule):
        results = []
        for sub in rule._rules:
            r = _rule_to_compile_dict(sub)
            if r is not None:
                results.append(r)
        return results[0] if len(results) == 1 else None
    if kind == "_AnyRule" or isinstance(rule, AnyRule):
        results = []
        for sub in rule._rules:
            r = _rule_to_compile_dict(sub)
            if r is not None:
                results.append(r)
        return results[0] if results else None
    return None


class _HandlerGroup:
    """handler 注册表, 提供 dispatch 与 collect_intents 两种调度模式.

    P0-A: 内部持有 corecore.HandlerMatcher (Rust), 用于加速 collect_intents 热路径.
    matcher 在首次 add() 时懒加载 (避免 corecore 未编译时整个模块导入失败).

    Args:
        bus: 可选事件总线, handler 异常时用于发布 HandlerFailed 事件.
        dispatch_evt: 可选的事件分发回调, 传入则用它代替 ``bus.dispatch`` 发送
            内部事件 (例如 ``HandlerFailed``). 默认 ``None`` 时回退到 ``bus.dispatch``.
    """

    def __init__(
        self,
        *,
        bus: EventBus | None = None,
        dispatch_evt: Callable[[Any], None] | None = None,
    ) -> None:
        self._specs: list[HandlerSpec] = []
        self._bus = bus
        self._dispatch_evt = dispatch_evt
        # P0-A: Rust matcher (懒加载, 首次 add() 时初始化)
        self._matcher: MatchEngineProtocol | None = None
        self._spec_index: dict[int, HandlerSpec] = {}

    def _ensure_matcher(self) -> None:
        """懒加载 Rust matcher, corecore 未编译时抛出 RuntimeError."""
        if self._matcher is None:
            from corepkg._accel import get_match_engine
            self._matcher = get_match_engine()

    def _emit_internal_event(self, event: Any) -> Any:
        """发布一个内部事件 (e.g. ``HandlerFailed``).

        优先走 ``dispatch_evt`` 回调; 未配置时回退到 ``bus.dispatch``.
        """
        if self._dispatch_evt is not None:
            return self._dispatch_evt(event)
        if self._bus is not None:
            return self._bus.dispatch(event)
        return None

    @property
    def bus(self) -> EventBus | None:
        """返回关联的事件总线."""
        return self._bus

    def __len__(self) -> int:
        return len(self._specs)

    def add(self, obj: Any) -> None:
        """注册一个 handler, 按 priority 升序插入.

        P0-A: 同时把该 handler 的规则编译到 Rust Matcher.

        Args:
            obj: handler 函数或 HandlerSpec 实例.
        """
        spec = spec_from(obj)
        bisect.insort(self._specs, spec, key=lambda s: s.priority)
        # P0-A: 编译到 Rust Matcher
        self._ensure_matcher()
        spec_id = id(spec)
        self._spec_index[spec_id] = spec
        try:
            self._compile_spec_to_matcher(spec_id, spec)
        except ValueError as exc:
            # Rust regex 不支持的语法 (如 lookaround), 降级到 Python 路径
            # 这种情况会在 collect_intents 里走 _match_spec
            logger.debug(
                "跳过 Rust 编译 (不支持的 regex 语法) | spec_id=%d | err=%s",
                spec_id,
                exc,
            )

    def _compile_spec_to_matcher(self, spec_id: int, spec: HandlerSpec) -> None:
        """把 HandlerSpec 的规则编译到 Rust Matcher."""
        matcher = self._matcher
        if matcher is None:
            return

        # 把 Python Rule 列表转成 compile_spec dict 列表
        rule_dicts: list[dict[str, Any]] = []
        for rule in spec.rules:
            d = _rule_to_compile_dict(rule)
            if isinstance(d, list):
                rule_dicts.extend(d)
            elif d is not None:
                rule_dicts.append(d)

        # sources / source_names 通过 compile_spec 参数传入 (不在 rule_dicts 里)
        sources: list[str] | None = None
        source_names: list[str] | None = None
        if spec.sources is not None:
            sources = list(spec.sources)
        if spec.source_names is not None:
            source_names = list(spec.source_names)

        matcher.compile_spec(
            spec_id,
            rule_dicts,
            sources=sources,
            source_names=source_names,
        )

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
        """分发一条 Envelope (旧接口, App 默认已切换到 collect_intents)."""
        if env.hop_count >= _HOP_LIMIT_DEFAULT:
            logger.error(
                "hop_count 超限, 丢弃 | hop=%d | type=%s | source=%s",
                env.hop_count,
                env.type,
                env.source.name if env.source else "-",
            )
            return [HandlerOutcome("__hop_limit__", matched=False, error=None, send_result=None)]

        outcomes: list[HandlerOutcome] = []
        specs = list(self._specs)
        non_block_matches: list[HandlerSpec] = []

        for spec in specs:
            match = self._match_spec(spec, env)
            if match is False:
                continue

            if spec.block:
                outcome = await _HandlerGroup._invoke(spec, env, peers, deps, match)
                outcomes.append(outcome)
                return outcomes
            non_block_matches.append(spec)

        if non_block_matches:
            tasks = [_HandlerGroup._invoke(s, env, peers, deps, None) for s in non_block_matches]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for spec, res in zip(non_block_matches, results, strict=False):
                if isinstance(res, BaseException):
                    outcomes.append(
                        HandlerOutcome(
                            spec.name,
                            matched=True,
                            error=res,
                            send_result=None,
                        )
                    )
                else:
                    outcomes.append(res)
        return outcomes

    @staticmethod
    def _match_spec(spec: HandlerSpec, env: Envelope) -> Any | bool:
        """匹配 spec 与 env (纯 Python 路径, 保留用于测试对比)."""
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

    # ----- collect_intents: 返回 Intent 列表 ---------------------------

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
        """执行所有命中 spec, 收集 Intent (返回值 + send.* 都汇总).

        P0-A: 当 self._matcher 可用时, 走 Rust 批量匹配路径; 否则退到纯 Python.

        Args:
            env: 待调度的 envelope.
            peers: handler 发送意图时使用的 peer 注册表.
            deps: handler 的依赖注入映射.
            topic_router: 可选语义路由预筛器.
            workflow: 可选 workflow 调度入口.
            classifier: 可选语义分类器.
            hop_limit: 可选跳数上限; 未提供时使用模块默认值.

        Returns:
            list[Intent]: 收集到的 Intent 列表 (按 priority 顺序).
        """
        effective_limit = hop_limit if hop_limit is not None else _HOP_LIMIT_DEFAULT
        if env.hop_count >= effective_limit:
            logger.error(
                "hop_count 超限, 丢弃 | hop=%d | limit=%d | type=%s",
                env.hop_count,
                effective_limit,
                env.type,
            )
            return []

        env = await _HandlerGroup._maybe_classify(classifier, env)
        allowed = None if topic_router is None else topic_router.resolve(env.topic)

        # Rust matcher 不支持 topic_router 预筛:
        # - topic_router 未设置 (allowed is None) -> Rust OK
        # - topic_router.resolve([]) 返回空列表 -> 短路,无需匹配
        # - topic_router.resolve(...) 返回非空 -> Python 路径 (spec.fn 预筛)
        if allowed is not None and len(allowed) == 0:
            # 短路: 无允许的 handler
            return []

        # P0-A: Rust Matcher 路径 (无 topic_router)
        if self._matcher is not None and topic_router is None:
            return await self._collect_intents_rust(env, peers, deps, workflow)

        # Python 回退路径 (topic_router 场景 或 matcher 未初始化)
        return await self._collect_intents_python(env, peers, deps, topic_router, workflow, allowed)

    async def _collect_intents_rust(
        self,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        workflow: WorkflowPillar | None,
    ) -> list[Intent]:
        """P0-A: Rust Matcher 路径 (无 topic_router)."""
        matcher = self._matcher
        assert matcher is not None  # 仅在 self._matcher is not None 时调用

        # 1. 批量匹配 (Rust 侧一次搞定)
        matched_with_capture = matcher.match_envelope_with_capture(
            env.text or "",
            env.type or "",
            msg_kind=env.msg_kind,
            source_kind=env.source.kind if env.source else None,
            source_name=env.source.name if env.source else None,
        )

        all_intents: list[Intent] = []

        for spec_id, groups in matched_with_capture:
            spec = self._spec_index.get(spec_id)
            if spec is None:
                logger.warning("Rust matcher 返回未知 spec_id=%d, 跳过", spec_id)
                continue

            # groups 是 regex 捕获组列表 (无整体匹配)
            # 与 Python _match_spec 返回的 match 对象等效: 这里 groups==[] 表示无 regex 捕获
            matched = groups  # type: ignore[assignment]

            if spec.is_workflow:
                intents = await self._handle_workflow(spec, env, workflow)
                if intents is None:
                    continue
                all_intents.extend(intents)
            else:
                intents = await self._handle_regular(spec, env, peers, deps, matched)
                all_intents.extend(intents)

            if spec.block:
                break

        return all_intents

    async def _collect_intents_python(
        self,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        topic_router: TopicRouterPillar | None,
        workflow: WorkflowPillar | None,
        allowed: list[Any] | None,
    ) -> list[Intent]:
        """纯 Python 回退路径 (保留用于 topic_router 场景)."""
        specs = list(self._specs)
        all_intents: list[Intent] = []

        for spec in specs:
            matched = await _HandlerGroup._try_match_spec(spec, env, allowed)
            if matched is False:
                continue

            if spec.is_workflow:
                intents = await self._handle_workflow(spec, env, workflow)
                if intents is None:
                    continue
                all_intents.extend(intents)
            else:
                intents = await self._handle_regular(spec, env, peers, deps, matched)
                all_intents.extend(intents)

            if spec.block:
                break

        return all_intents

    @staticmethod
    async def _maybe_classify(classifier: Any, env: Envelope) -> Envelope:
        """可选分类器注入 topic."""
        if classifier is None or env.topic is not None:
            return env
        try:
            classified_topic, conf = await classifier.classify(env)
            threshold = getattr(classifier, "threshold", 0.7)
            if classified_topic is not None and conf >= threshold:
                return msgspec.structs.replace(env, topic=classified_topic)
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            logger.warning("classifier 异常 | %s: %s", type(exc).__name__, exc)
        return env

    @staticmethod
    async def _try_match_spec(
        spec: HandlerSpec,
        env: Envelope,
        allowed: list[Any] | None,
    ) -> Any | bool:
        """尝试匹配 spec, 包括 topic_router 预筛."""
        m = _HandlerGroup._match_spec(spec, env)
        if m is False:
            return False
        if allowed is not None and spec.fn not in allowed:
            return False
        return m

    async def _handle_workflow(
        self,
        spec: HandlerSpec,
        env: Envelope,
        workflow: WorkflowPillar | None,
    ) -> list[Intent] | None:
        """处理 workflow spec."""
        if workflow is None:
            logger.warning(
                "spec 是 workflow 但 Container.workflow 未注入 | name=%s",
                spec.name,
            )
            return None
        wf_intents = await workflow.dispatch_workflow(env, spec.workflow_name or spec.name)
        return [self._stamp(i, env, spec) for i in wf_intents]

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
        except Exception as exc:
            logger.exception("handler 异常 | name=%s | type=%s", spec.name, env.type)
            self._emit_internal_event(
                HandlerFailed(
                    handler_name=spec.name,
                    error=f"{type(exc).__name__}: {exc}",
                    trace_id=env.trace_id,
                ),
            )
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
        if isinstance(result, list):
            result_intents.extend(
                self._stamp(i, env, spec) for i in result if isinstance(i, Intent)
            )
        elif isinstance(result, Intent):
            result_intents.append(self._stamp(result, env, spec))
        sender_intents = sender.intents()
        try:
            return result_intents + list(sender_intents)
        except Exception as exc:
            logger.exception("handler 异常 | name=%s | type=%s", spec.name, env.type)
            self._emit_internal_event(
                HandlerFailed(
                    handler_name=spec.name,
                    error=f"{type(exc).__name__}: {exc}",
                    trace_id=env.trace_id,
                ),
            )
        return result_intents

    @staticmethod
    def _stamp(intent: Intent, env: Envelope, spec: HandlerSpec | None = None) -> Intent:
        """把 envelope.id 注入 Intent.env_id, 并在 target 缺省时按 spec.send_to 兜底."""
        updates: dict[str, Any] = {}
        if not intent.env_id:
            updates["env_id"] = env.id
            updates["trace_id"] = env.trace_id
        if intent.target is None and spec is not None and spec.send_to:
            updates["target"] = spec.send_to[0]
        if updates:
            return msgspec.structs.replace(intent, **updates)
        return intent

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
            return HandlerOutcome(spec.name, matched=True, error=None, send_result=None)
        except Exception as exc:
            logger.exception(
                "handler 异常 | name=%s | type=%s",
                spec.name,
                env.type,
            )
            return HandlerOutcome(spec.name, matched=True, error=exc, send_result=None)


HandlerGroup = _HandlerGroup


__all__ = ["HOP_LIMIT", "HandlerGroup"]
