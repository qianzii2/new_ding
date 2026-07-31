# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""HandlerGroup - 按 priority 调度 handler.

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

    from corepkg.contracts.envelope import Envelope
    from corepkg.crosscutting.pillar import TopicRouterPillar, WorkflowPillar

    from .event import EventBus
    from .peer import PeerRegistry

logger = get_logger(__name__)

# 模块级默认上限, 作为最后的回退值.
# 已废弃:推荐通过 App(hop_limit=N) 或 AppConfig.yaml 配置覆盖.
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


class _HandlerGroup:
    """handler 注册表, 提供 dispatch 与 collect_intents 两种调度模式.

    Args:
        bus: 可选事件总线, handler 异常时用于发布 HandlerFailed 事件.
        dispatch_evt: 可选的事件分发回调, 传入则用它代替 ``bus.dispatch`` 发送
            内部事件 (例如 ``HandlerFailed``). 默认 ``None`` 时回退到 ``bus.dispatch``.

            该 hook 的目的: 让宿主 (如 ``App``) 在 ``stop()`` 后统一拒绝发
            出 fire-and-forget 事件, 避免 ``HandlerFailed`` 这类审计/告警关键
            事件在总线已被 stop 标志关闭时仍 ``asyncio.create_task`` 出来,
            任务泄漏进事件循环关闭期, GC warning 一片.这是**主动契约**而非
            性能优化, 改它请同步 ``app/_container.py`` 的 ``_emit``.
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

    def _emit_internal_event(self, event: Any) -> Any:
        """发布一个内部事件 (e.g. ``HandlerFailed``).

        优先走 ``dispatch_evt`` 回调; 未配置时回退到 ``bus.dispatch``.若
        两者都没有 (例如 ``Container`` 之外的极简单元测试场景), 返回
        ``None`` 表示"已发送/丢弃", 但实际上没发出 — 调用方需要意识到
        这种悄默丢弃是早期 ``HandlerGroup`` 行为, 默认 ``App`` 部署中
        不会出现.

        Returns:
            Any: 事件发送结果或 None.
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
        """返回已注册的 handler 数量.

        Returns:
            int: handler 数量.
        """
        return len(self._specs)

    def add(self, obj: Any) -> None:
        """注册一个 handler, 按 priority 升序插入.

        Args:
            obj: handler 函数或 HandlerSpec 实例.
        """
        spec = spec_from(obj)
        bisect.insort(self._specs, spec, key=lambda s: s.priority)

    def specs(self) -> tuple[HandlerSpec, ...]:
        """返回已注册 handler 规范的只读快照.

        Returns:
            tuple[HandlerSpec, ...]: 规范只读快照.
        """
        return tuple(self._specs)

    def add_specs(self, objs: Sequence[Any]) -> None:
        """批量注册 handler.

        Args:
            objs: handler 序列.
        """
        for o in objs:
            self.add(o)

    async def dispatch(
        self,
        env: Envelope,
        *,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
    ) -> list[HandlerOutcome]:
        """分发一条 Envelope (旧接口, App 默认已切换到 collect_intents).

        Args:
            env: Envelope.
            peers: PeerRegistry.
            deps: 依赖映射.

        Returns:
            list[HandlerOutcome]: 执行结果列表.
        """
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
        """匹配 spec 与 env.

        Args:
            spec: HandlerSpec.
            env: Envelope.

        Returns:
            Any | bool: 匹配成功返回 match 对象, 不匹配返回 False.
        """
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

        topic_router: 当传入时, 先 resolve(env.topic) 拿到允许的 handler 集合.
        workflow: 遇到 ``is_workflow=True`` 的 spec 时, 转给 workflow.dispatch_workflow.
        classifier: env.topic 为 None 时调一次 classify, 命中则注入 topic.
        hop_limit: 可显式覆盖模块级 HOP_LIMIT 默认值.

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
        specs = list(self._specs)
        allowed = None if topic_router is None else topic_router.resolve(env.topic)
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
        """可选分类器注入 topic.

        Args:
            classifier: 分类器.
            env: Envelope.

        Returns:
            Envelope: 可能被修改 topic 的 Envelope.
        """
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
        """尝试匹配 spec, 包括 topic_router 预筛.

        Args:
            spec: HandlerSpec.
            env: Envelope.
            allowed: topic_router 返回的允许函数列表.

        Returns:
            Any | bool: 匹配成功返回 match, 不匹配返回 False.
        """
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
        """处理 workflow spec.

        Args:
            spec: HandlerSpec.
            env: Envelope.
            workflow: WorkflowPillar.

        Returns:
            list[Intent] | None: workflow 返回的 intents 或 None.
        """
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
        """处理普通 handler spec.

        Args:
            spec: HandlerSpec.
            env: Envelope.
            peers: PeerRegistry.
            deps: 依赖映射.
            matched: 当前规则返回的匹配结果.

        Returns:
            list[Intent]: intents 列表.
        """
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
        """从 handler 返回值收集 intents.

        Args:
            result: handler 返回值.
            env: Envelope.
            spec: HandlerSpec.
            sender: Sender.

        Returns:
            list[Intent]: intents 列表.
        """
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
        """把 envelope.id 注入 Intent.env_id, 并在 target 缺省时按 spec.send_to 兜底.

        Args:
            intent: Intent.
            env: Envelope.
            spec: 可选, HandlerSpec.

        Returns:
            Intent: 更新后的 Intent.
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

    @staticmethod
    async def _invoke(
        spec: HandlerSpec,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        match: Any,
    ) -> HandlerOutcome:
        """调用单个 handler 并把异常包装成 HandlerOutcome.

        Args:
            spec: HandlerSpec.
            env: Envelope.
            peers: PeerRegistry.
            deps: 依赖映射.
            match: 匹配结果.

        Returns:
            HandlerOutcome: 执行结果.
        """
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
