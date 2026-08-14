# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""HandlerGroup - 按 priority 调度 handler.

P0-A: collect_intents 热路径已接入 corecore.HandlerMatcher (Rust).
按项目惯例, corecore 未编译时直接 RuntimeError, 不留 Python fallback.

注意: HOP_LIMIT 是模块级默认值, 仅作向后兼容保留.
生产代码应通过 App(hop_limit=...) 显式配置.
"""

from __future__ import annotations

import bisect
from typing import TYPE_CHECKING, Any

import anyio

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
    from collections.abc import Callable, Mapping, Sequence

    from corepkg.contracts.acceleration import MatchEngineProtocol
    from corepkg.contracts.envelope import Envelope
    from corepkg.crosscutting.pillar import TopicRouterPillar, WorkflowPillar

    from .event import EventBus
    from .peer import PeerRegistry

logger = get_logger(__name__)

# 模块级 hop_limit 上限, 作为最后的回退值.
# 推荐通过 App(hop_limit=...) 或 YAML 配置覆盖.
HOP_LIMIT: int = 5


class _MatchProxy:
    """Rust matcher 路径下 ``env.match`` 的轻量代理.

    Rust 侧导出 regex 捕获组 + 整体匹配 + 每个捕获组的位置, 本类用它们提供与
    ``re.Match`` 对齐的 ``group(n)`` / ``groups()`` / ``string`` / ``span(n)`` /
    ``start(n)`` / ``end(n)`` 协议, 使 Rust 路径与 Python 路径的 match 语义一致.

    - ``group(0)`` 返回整体匹配文本; ``group(n>=1)`` 返回第 n 个捕获组.
    - ``span(0)`` 返回整体匹配位置; ``span(n>=1)`` 返回第 n 个捕获组位置.
    - ``string`` 返回被匹配的原始输入文本 (与 ``re.Match.string`` 对齐).
    - 命名捕获组 (groupdict) 由 Rust regex 不导出, 恒返回空 dict.
    """

    __slots__ = ("_full_match", "_groups", "_spans", "_string")

    def __init__(
        self,
        groups: Sequence[str],
        *,
        full_match: str = "",
        string: str = "",
        spans: Sequence[tuple[int, int]] = (),
    ) -> None:
        # 防御性拷贝, 防止外部修改 Rust 返回的 list 影响已发布的 Envelope.
        self._groups: tuple[str, ...] = tuple(groups)
        self._full_match = full_match
        self._string = string
        self._spans: tuple[tuple[int, int], ...] = tuple(spans)

    def group(self, n: int, default: str | None = None) -> str | None:
        """返回第 n 个捕获组.

        ``n=0`` 返回整体匹配文本; ``n>=1`` 返回对应捕获组, 越界返回 ``default``.
        """
        if n == 0:
            return self._full_match
        if 1 <= n <= len(self._groups):
            return self._groups[n - 1]
        return default

    def groups(self) -> tuple[str | None, ...]:
        """返回所有捕获组 (跳过 group(0)), 与 re.Match.groups() 对齐."""
        return tuple(self._groups)

    def groupdict(self) -> dict[str, str]:
        """命名捕获组; Rust 不导出, 恒返回空 dict."""
        return {}

    @property
    def string(self) -> str:
        """被匹配的原始输入文本, 与 re.Match.string 对齐."""
        return self._string

    def span(self, n: int = 0) -> tuple[int, int]:
        """返回第 n 个 group 的位置 (start, end), 越界返回 (-1, -1)."""
        if 0 <= n < len(self._spans):
            return self._spans[n]
        return (-1, -1)

    def start(self, n: int = 0) -> int:
        """返回第 n 个 group 的起始位置."""
        return self.span(n)[0]

    def end(self, n: int = 0) -> int:
        """返回第 n 个 group 的结束位置."""
        return self.span(n)[1]

    def __repr__(self) -> str:
        return f"_MatchProxy(groups={self._groups!r}, full_match={self._full_match!r})"


# =============================================================================
# 规则编译: Python Rule → Rust compile_spec dict
# =============================================================================


def _rule_to_dnf(rule: Any) -> list[list[Any]]:
    """单条 Python Rule -> DNF (OR-of-AND 的叶子规则列表).

    - AnyRule (OR): 每个子规则的 DNF 并集.
    - AllRule (AND): 每个子规则的 DNF 做笛卡尔积.
    - 叶子 (Keyword/Regex/Type/Source/MsgKind): 单元素单组.
    """
    from corepkg.contracts.rule import AllRule, AnyRule

    if isinstance(rule, AnyRule):
        out: list[list[Any]] = []
        for sub in rule._rules:
            out.extend(_rule_to_dnf(sub))
        return out
    if isinstance(rule, AllRule):
        groups: list[list[Any]] = [[]]
        for sub in rule._rules:
            sub_dnf = _rule_to_dnf(sub)
            groups = [g + s for g in groups for s in sub_dnf]
        return groups
    return [[rule]]


def _leaf_to_compile_dict(rule: Any) -> dict[str, Any] | None:
    """叶子规则 -> Rust compile_spec 的 rule dict.

    注意: SourceRule **返回** ``{"kind": "source", ...}`` dict (而非 None), 作为
    组内 source 规则编译进 Rust matcher, 与 ``@handler(sources=...)`` 的顶层约束
    (走 compile_spec 的 sources/source_names 参数) 是**两条独立路径**, 且两者在
    ``env.source is None`` 时的语义相反 (见 corecore/src/handler_matcher.rs 注释):
    - 顶层约束: 不生效 (视为命中);
    - 组内 source 规则: 不命中.
    """
    from corepkg.contracts.rule import (
        KeywordRule,
        MsgKindRule,
        RegexRule,
        SourceRule,
        TypeRule,
    )

    if isinstance(rule, KeywordRule):
        return {
            "kind": "keyword",
            "keywords": list(rule._kws),
            "case_sensitive": rule._case,
        }
    if isinstance(rule, RegexRule):
        return {
            "kind": "regex",
            "pattern": rule._compiled.pattern,
        }
    if isinstance(rule, TypeRule):
        return {
            "kind": "type",
            "type_pattern": rule._pattern,
        }
    if isinstance(rule, SourceRule):
        # 编译为组内 source 规则 (AND); 与 @handler(sources=...) 的全局约束独立.
        return {
            "kind": "source",
            "source_kinds": [rule._kind.value] if rule._kind is not None else [],
            "source_names": list(rule._names) if rule._names is not None else [],
        }
    if isinstance(rule, MsgKindRule):
        return {
            "kind": "msg_kind",
            "msg_kinds": list(rule._kinds),
        }
    return None


def _compile_rules_to_dnf(rules: Sequence[Any]) -> list[list[dict[str, Any]]]:
    """把 HandlerSpec.rules 编译成 DNF (list[list[dict]], 外层 OR, 内层 AND).

    spec.rules 之间是 AND; AllRule/AnyRule 递归展开为 DNF. SourceRule 编译为
    组内 ``{"kind": "source", ...}`` dict (见 _leaf_to_compile_dict), 与顶层
    sources/source_names 参数 (由 _compile_spec_to_matcher 单独传入) 是两条独立路径.
    """
    # spec.rules 之间是 AND
    groups: list[list[Any]] = [[]]
    for rule in rules:
        sub_dnf = _rule_to_dnf(rule)
        groups = [g + s for g in groups for s in sub_dnf]

    result: list[list[dict[str, Any]]] = []
    for group in groups:
        dicts: list[dict[str, Any]] = []
        for leaf in group:
            d = _leaf_to_compile_dict(leaf)
            if d is not None:
                dicts.append(d)
        result.append(dicts)
    return result


class _HandlerGroup:
    """handler 注册表, 提供 dispatch 与 collect_intents 两种调度模式.

    - ``collect_intents``: App 生产路径, 返回 ``list[Intent]``.
    - ``dispatch``: 历史 API, 返回 ``list[HandlerOutcome]``.
    两者共用同一个 Rust HandlerMatcher 匹配与 ``_MatchProxy``, match 语义一致.

    P0-A: 内部持有 corecore.HandlerMatcher (Rust), 用于加速匹配热路径.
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
        """初始化 Rust matcher.

        Raises:
            RuntimeError: corecore Rust 扩展未编译时.
        """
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

    def set_dispatch_evt(self, dispatch_evt: Callable[[Any], None]) -> None:
        """注入事件回调, 替代直接戳 ``_dispatch_evt`` 私有属性.

        ``Container.set_dispatch_evt`` 通过本公开 API 注入, 与 Container 的
        pillar 管理风格一致. 早期实现由调用方直接 ``handlers._dispatch_evt = ...``
        并标注 ``# type: ignore[attr-defined]``, 现在改为公开方法.

        Args:
            dispatch_evt: 事件分发回调, 接收事件对象并内部调度.
        """
        self._dispatch_evt = dispatch_evt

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
            # Rust regex 不支持的语法 (如 lookaround) 会在此抛 ValueError:
            # 该 spec 无法编译进 Rust Matcher, 在 collect_intents / dispatch
            # (均走 Rust) 中都永不命中. 升级为 warning 以免静默失效
            # (handler 作者应改用不含 lookaround 的等价正则).
            logger.warning(
                "跳过 Rust 编译 (不支持的 regex 语法, 该 handler 将永不命中) | spec_id=%d | err=%s",
                spec_id,
                exc,
            )

    def _compile_spec_to_matcher(self, spec_id: int, spec: HandlerSpec) -> None:
        """把 HandlerSpec 的规则编译到 Rust Matcher (DNF: 外层 OR, 内层 AND)."""
        matcher = self._matcher
        if matcher is None:
            return

        # 把 Python Rule 列表编译成 DNF (list[list[dict]]), 支持 AnyRule 的完整 OR 语义.
        rule_groups = _compile_rules_to_dnf(spec.rules)

        # sources / source_names 通过 compile_spec 参数传入 (AND 到每个 OR 组)
        sources: list[str] | None = None
        source_names: list[str] | None = None
        if spec.sources is not None:
            sources = list(spec.sources)
        if spec.source_names is not None:
            source_names = list(spec.source_names)

        matcher.compile_spec(
            spec_id,
            rule_groups,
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
        """分发一条 Envelope, 返回 ``HandlerOutcome`` 列表 (诊断/测试 API).

        **注意 (勿重蹈覆辙)**: 生产路径不用本方法 (App 走 ``collect_intents``),
        但它不是可删的"历史包袱" -- 测试依赖 ``HandlerOutcome`` 断言调度语义
        (priority 排序 / block 截断 / sources 过滤 / hop_limit / error 捕获),
        这些是 ``collect_intents`` 的 ``list[Intent]`` 无法表达的 (handler 异常
        会被吞掉并返回空列表, 无法区分"未命中"与"命中但报错"). 历史上曾试图
        删除本方法以"消除双路径", 导致 test_handler.py 的 ``TestHandlerGroup``
        11 个用例失语, 已回滚. 若要真正消除双路径, 必须先给 ``collect_intents``
        补充等价的可诊断返回 (如 per-handler outcome 事件), 否则勿删.

        返回 ``HandlerOutcome`` 列表, 与 ``collect_intents`` 的 ``list[Intent]``
        语义不同. 匹配与 match 对象语义和 ``collect_intents`` 一致 (Rust matcher +
        ``_MatchProxy``), 避免双路径语义漂移.
        """
        if env.hop_count >= HOP_LIMIT:
            logger.error(
                "hop_count 超限, 丢弃 | hop=%d | type=%s | source=%s",
                env.hop_count,
                env.type,
                env.source.name if env.source else "-",
            )
            return [HandlerOutcome("__hop_limit__", matched=False, error=None, send_result=None)]

        self._ensure_matcher()
        matcher = self._matcher
        assert matcher is not None
        matched = matcher.match_envelope_with_capture(
            env.text or "",
            env.type or "",
            msg_kind=env.msg_kind,
            source_kind=env.source.kind if env.source else None,
            source_name=env.source.name if env.source else None,
        )
        by_spec: dict[int, tuple[tuple[str, ...], str, tuple[tuple[int, int], ...]]] = {
            sid: (tuple(groups), full_match, tuple(spans))
            for sid, groups, full_match, spans in matched
        }

        outcomes: list[HandlerOutcome] = []
        non_block_matches: list[tuple[HandlerSpec, Any]] = []

        for spec in self._specs:
            hit = by_spec.get(id(spec))
            if hit is None:
                continue
            groups, full_match, spans = hit
            match = (
                _MatchProxy(groups, full_match=full_match, string=env.text or "", spans=spans)
                if groups
                else None
            )

            if spec.block:
                outcome = await _HandlerGroup._invoke(spec, env, peers, deps, match)
                outcomes.append(outcome)
                return outcomes
            non_block_matches.append((spec, match))

        if non_block_matches:
            results: list[Any] = [None] * len(non_block_matches)

            async def _invoke_one(index: int, spec: HandlerSpec, match: Any) -> None:
                try:
                    results[index] = await _HandlerGroup._invoke(spec, env, peers, deps, match)
                except BaseException as exc:  # noqa: BLE001 - 保持与 gather(return_exceptions=True) 等价
                    results[index] = exc

            async with anyio.create_task_group() as tg:
                for i, (s, m) in enumerate(non_block_matches):
                    tg.start_soon(_invoke_one, i, s, m)
            for (spec, _m), res in zip(non_block_matches, results, strict=False):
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

        P0-A: 完全依赖 Rust Matcher. corecore 未编译时抛出 RuntimeError.

        Args:
            env: 待调度的 envelope.
            peers: handler 发送意图时使用的 peer 注册表.
            deps: handler 的依赖注入映射.
            topic_router: 可选语义路由预筛器. 提供时, 仅允许 ``subscribers(env.topic)``
                返回的 handler 触发; ``resolve()`` 返回 ``[]`` 时直接短路, 返回空列表.
                ``None`` 时不过滤 (全量 Rust matcher 命中).
            workflow: 可选 workflow 调度入口.
            classifier: 可选语义分类器.
            hop_limit: 可选跳数上限; 未提供时使用模块默认值.

        Returns:
            list[Intent]: 收集到的 Intent 列表 (按 priority 顺序).

        Raises:
            RuntimeError: corecore Rust 扩展未编译时.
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

        env = await _HandlerGroup._maybe_classify(classifier, env)

        # 短路: topic_router.resolve([]) 返回空列表 -> 无允许的 handler.
        # 同时把 ``allowed`` (允许的 handler 集合) 传给 Rust 路径, 让 Rust
        # matcher 跳过不在允许列表里的 spec. 这是 TopicRouter 的核心契约:
        # 只允许订阅了当前 topic 的 handler 触发.
        allowed: Sequence[Callable[..., Any]] | None = None
        if topic_router is not None:
            allowed = topic_router.resolve(env.topic)
            if allowed is not None and len(allowed) == 0:
                return []

        # P0-A: 确保 Rust Matcher 已初始化 (必需依赖)
        self._ensure_matcher()
        return await self._collect_intents_rust(env, peers, deps, workflow, allowed=allowed)

    async def _collect_intents_rust(
        self,
        env: Envelope,
        peers: PeerRegistry,
        deps: Mapping[str, Any],
        workflow: WorkflowPillar | None,
        *,
        allowed: Sequence[Callable[..., Any]] | None = None,
    ) -> list[Intent]:
        """P0-A: Rust Matcher 路径.

        TopicRouter 通过 ``allowed`` 形参过滤命中 spec; ``allowed`` 为 ``None``
        或空表示不过滤.

        Args:
            env: 入站 envelope.
            peers: handler 发送时使用的 peer 注册表.
            deps: handler 依赖注入.
            workflow: 可选 workflow 调度入口.
            allowed: 可选 TopicRouter 允许的 handler 列表; 非空时只调用
                spec.fn 在该列表里的 spec. None 表示不过滤.
        """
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

        for spec_id, groups, full_match, spans in matched_with_capture:
            spec = self._spec_index.get(spec_id)
            if spec is None:
                logger.warning("Rust matcher 返回未知 spec_id=%d, 跳过", spec_id)
                continue

            # TopicRouter 过滤: 跳过不在 allowed 列表的 spec.
            # 注: allowed 是 handler 函数引用集合 (订阅时记录的原始函数);
            # 比较 spec.fn 的引用相等性.
            if allowed is not None and spec.fn not in allowed:
                continue

            # 用 _MatchProxy 包装, 提供与 re.Match 对齐的 .group(n) / .groups() /
            # .string / .span(n) / .start(n) / .end(n) 协议.
            # 无捕获组的 spec 不写入 match, 保留 env.match 原值.
            if groups:
                matched: Any = _MatchProxy(
                    groups,
                    full_match=full_match,
                    string=env.text or "",
                    spans=spans,
                )
            else:
                matched = None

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
                from corepkg.contracts.envelope import SemanticMeta
                return env.with_meta(SemanticMeta(topic=classified_topic))
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            logger.warning("classifier 异常 | %s: %s", type(exc).__name__, exc)
        return env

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
        # reply_to 优先 (真实会话上下文), 否则退回 spec.send_to[0] (声明式默认)
        if env.reply_to is not None:
            fallback = env.reply_to
        elif spec.send_to:
            fallback = spec.send_to[0]
        else:
            fallback = None
        return [
            stamp_intent(i, env_id=env.id, trace_id=env.trace_id, fallback_target=fallback)
            for i in wf_intents
        ]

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
        """从 handler 返回值收集 intents.

        此方法只做"返回值归一化" (None/Intent/list[Intent] → list[Intent]),
        不再做异常隔离 — 调用方 ``_handle_regular`` 已经把 handler 异常翻译成
        ``HandlerFailed`` 事件并提前 return [] 了. 早期实现把 sender 拼接
        包在 try/except 里, 一旦 list() 真抛异常 (实际不会发生), 会**丢掉
        sender_intents**; 这是隐藏的数据丢失路径, 现在去掉.
        """
        result_intents: list[Intent] = []
        # 用 sender 已解析的目标 (reply_to 优先, 经 _resolve_targets 去重) 而非
        # spec.send_to[0] (原始声明, window 可能写死). 这样 handler 返回值
        # 的 None-target Intent 能拿到 reply_to 的真实会话 window.
        fallback = sender.targets[0] if sender.targets else None
        stamp = lambda i: stamp_intent(i, env_id=env.id, trace_id=env.trace_id, fallback_target=fallback)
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
        """调用单个 handler 并把异常包装成 HandlerOutcome (仅供 dispatch() 历史 API 使用)."""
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
