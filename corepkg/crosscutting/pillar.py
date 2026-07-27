# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Pillar - 横切关注点的可插拔抽象 (D3).

每个 pillar 是一个 Protocol + 默认实现, 组合根在 Container.
业务不需要修改 App.__init__ 就能加鉴权/限流/审计等.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from corepkg.runtime.event import EventBus
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import PeerRegistry

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import Intent
    from corepkg.contracts.semantic import SemanticTopic


# ---------- Pillar Protocols ----------


class MatchPillar(Protocol):
    """根据 envelope 查找候选 handler 列表的钩子."""

    def find(self, env: Envelope) -> list[Any]:
        """返回与 envelope 匹配的候选 handler 列表."""
        ...


class DispatchPillar(Protocol):
    """Dispatch 钩子 Protocol (预留)."""

    async def before_dispatch(self, env: Envelope) -> Envelope:
        """Dispatch 之前预处理/校验 envelope, 返回可能被改写的 envelope."""
        ...

    async def after_dispatch(self, env: Envelope) -> None:
        """Dispatch 完成后的钩子, 用于审计/追踪."""
        ...


class SendPillar(Protocol):
    """Send 钩子 Protocol (预留)."""

    async def before_send(self, intent: Intent, target: Any) -> Intent:
        """发送前的拦截, 可改写 intent."""
        ...

    async def after_send(self, intent: Intent, target: Any, result: Any) -> None:
        """发送完成后的钩子, 用于审计/重试统计."""
        ...


class TracePillar(Protocol):
    """全链路追踪抽象: begin -> record(event) -> end."""

    def begin(self, env: Envelope) -> str:
        """开始一次追踪, 返回 trace id."""
        ...

    def record(self, trace_id: str, **kw: Any) -> None:
        """记录一次事件, 字段名 kw 透传."""
        ...

    def end(self, trace_id: str) -> None:
        """结束追踪并刷新/落盘."""
        ...


class GuardPillar(Protocol):
    """鉴权/限流/敏感词. 返回 (allow, reason)."""

    def check(self, env: Envelope) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过, reason 在拒绝时提供原因."""
        ...


class AuditPillar(Protocol):
    """D1 订阅器: 订阅 IntentRaised / HandlerFailed, 落审计."""

    def register(self, bus: EventBus) -> None:
        """订阅事件总线上的相关事件."""
        ...


class TopicRouterPillar(Protocol):
    """基于 SemanticTopic 的 handler 预筛.

    resolve 返回 None 表示"该 topic 不参与路由", 调用方退回 Rule 链全匹配.
    """

    def resolve(self, topic: SemanticTopic | None) -> list[Any] | None:
        """根据 topic 返回候选 handler 列表; None 表示不参与路由."""
        ...


class WorkflowPillar(Protocol):
    """PR-14: Workflow 调度入口.

    dispatch_workflow 由 Container 注入默认实现; 调用方传 (env, workflow_name).
    返回 list[Intent] (与 collect_intents 对齐), 允许 workflow 链路任意组合.
    """

    async def dispatch_workflow(
        self,
        env: Envelope,
        workflow_name: str,
    ) -> list[Intent]:
        """执行指定 workflow, 返回该 workflow 产生的 intent 列表."""
        ...


# ---------- Composition Root ----------


@dataclass
class Container:
    """组合根: 持有所有 pillar 与 handler 注册表.

    Attributes:
        bus: 进程内事件总线.
        peers: peer 注册表.
        handlers: handler 调度器, 由 __post_init__ 初始化.
        deps: 依赖注入字典 (handler 通过 kw-only 参数访问).
        match: 可选, handler 匹配前的过滤钩子.
        trace: 可选, 全链路追踪实现.
        guard: 可选, 鉴权/限流实现.
        audit: 可选, 审计订阅器.
        topic: 可选, 语义路由预筛.
        workflow: 可选, workflow 调度入口.
        classifier: PR-16 可选, IntentClassifier Protocol 实例; 默认 None 不走 router hook.
    """

    bus: EventBus = field(default_factory=EventBus)
    peers: PeerRegistry = field(default_factory=PeerRegistry)
    handlers: Any = field(init=False)
    deps: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """初始化 handlers; 延迟 import 是为了避免循环依赖."""
        object.__setattr__(self, "handlers", HandlerGroup(bus=self.bus))

    match: MatchPillar | None = None
    trace: TracePillar | None = None
    guard: GuardPillar | None = None
    audit: AuditPillar | None = None
    topic: TopicRouterPillar | None = None
    workflow: WorkflowPillar | None = None
    classifier: Any = None  # PR-16: IntentClassifier Protocol 实例; 默认 None 不走 router hook

    def install(self, **pillars: Any) -> None:
        """注册多个 pillar 到容器.

        Args:
            **pillars: pillar 名 -> 实现实例的映射.

        Raises:
            KeyError: 传入了未知的 pillar 名称.
        """
        for name, p in pillars.items():
            if not hasattr(self, name):
                msg = f"unknown pillar {name!r}"
                raise KeyError(msg)
            setattr(self, name, p)
        if (audit := pillars.get("audit")) is not None:
            audit.register(self.bus)

    def uninstall(self, *names: str) -> None:
        """卸载已安装的 pillar, 置回 None.

        与 ``install`` 对称, 避免调用方直接 ``container.topic = None`` 这种
        戳属性写法 (历史 bug: yaml loader 早期版本在
        ``pillars.topic_router.enabled=False`` 时直接给 ``container.topic``
        赋值, 绕开了 audit.register 之类的副作用 hook, 也会让自定义子类
        在 __setattr__ 旁的 invariant 失效).

        Args:
            *names: pillar 名. 传入未知名抛 ``KeyError``, 已有 None 的 pillar
                重复卸载是 no-op.

        Raises:
            KeyError: 传入了未知的 pillar 名称.
        """
        for name in names:
            if not hasattr(self, name):
                msg = f"unknown pillar {name!r}"
                raise KeyError(msg)
            current = getattr(self, name)
            if current is None:
                continue
            # audit 类 pillar 的 unregister 留作扩展点: 当前没消费侧 hook,
            # 后续若 Pillar 自带反注册语义, 在此分支处理.
            setattr(self, name, None)

    def require(self, name: str) -> Any:
        """取出已安装的 pillar; 未安装抛 RuntimeError.

        Args:
            name: pillar 名称.

        Returns:
            Any: pillar 实现实例.

        Raises:
            RuntimeError: 对应 pillar 未安装.
        """
        v = getattr(self, name)
        if v is None:
            msg = f"pillar {name!r} not installed"
            raise RuntimeError(msg)
        return v


__all__ = [
    "AuditPillar",
    "Container",
    "DispatchPillar",  # 预留 Protocol
    "GuardPillar",
    "MatchPillar",
    "SendPillar",  # 预留 Protocol
    "TopicRouterPillar",
    "TracePillar",
    "WorkflowPillar",
]
