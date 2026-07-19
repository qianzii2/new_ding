"""Pillar - 横切关注点的可插拔抽象(D3)。

每个 pillar 是一个 Protocol + 默认实现,组合根在 Container。
业务不需要修改 App.__init__ 就能加鉴权/限流/审计等。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, Sequence

from ..contracts.envelope import Envelope
from ..contracts.intent import Intent
from ..contracts.semantic import SemanticTopic
from ..runtime.event import EventBus
from ..runtime.peer import PeerRegistry


# ---------- Pillar Protocols ----------

class MatchPillar(Protocol):
    def find(self, env: Envelope) -> list[Any]: ...


class DispatchPillar(Protocol):
    """Dispatch 钩子 Protocol（预留）。"""

    async def before_dispatch(self, env: Envelope) -> Envelope: ...
    async def after_dispatch(self, env: Envelope) -> None: ...


class SendPillar(Protocol):
    """Send 钩子 Protocol（预留）。"""

    async def before_send(self, intent: Intent, target: Any) -> Intent: ...
    async def after_send(self, intent: Intent, target: Any, result: Any) -> None: ...


class TracePillar(Protocol):
    def begin(self, env: Envelope) -> str: ...
    def record(self, trace_id: str, **kw: Any) -> None: ...
    def end(self, trace_id: str) -> None: ...


class GuardPillar(Protocol):
    """鉴权/限流/敏感词。返回 (allow, reason)。"""

    def check(self, env: Envelope) -> tuple[bool, str | None]: ...


class AuditPillar(Protocol):
    """D1 订阅器:订阅 IntentRaised / HandlerFailed,落审计。"""

    def register(self, bus: EventBus) -> None: ...


class TopicRouterPillar(Protocol):
    """基于 SemanticTopic 的 handler 预筛。

    resolve 返回 None 表示"该 topic 不参与路由",调用方退回 Rule 链全匹配。
    """

    def resolve(self, topic: SemanticTopic | None) -> list[Any] | None: ...


class WorkflowPillar(Protocol):
    """PR-14:Workflow 调度入口。

    dispatch_workflow 由 Container 注入默认实现;调用方传 (env, workflow_name)。
    返回 list[Intent](与 collect_intents 对齐),允许 workflow 链路任意组合。
    """

    async def dispatch_workflow(
        self,
        env: Envelope,
        workflow_name: str,
    ) -> list[Intent]: ...


# ---------- Composition Root ----------

@dataclass
class Container:
    bus: EventBus = field(default_factory=EventBus)
    peers: PeerRegistry = field(default_factory=PeerRegistry)
    handlers: Any = field(init=False)
    deps: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # 延迟 import:避免 crosscutting.pillar ↔ runtime.matching 循环依赖
        from ..runtime.matching import HandlerGroup
        object.__setattr__(self, "handlers", HandlerGroup(bus=self.bus))

    match: MatchPillar | None = None
    trace: TracePillar | None = None
    guard: GuardPillar | None = None
    audit: AuditPillar | None = None
    topic: TopicRouterPillar | None = None
    workflow: WorkflowPillar | None = None
    classifier: Any = None  # PR-16:IntentClassifier Protocol 实例;默认 None 不走 router hook

    def install(self, **pillars: Any) -> None:
        for name, p in pillars.items():
            if not hasattr(self, name):
                raise KeyError(f"unknown pillar {name!r}")
            setattr(self, name, p)
        if (audit := pillars.get("audit")) is not None:
            audit.register(self.bus)

    def require(self, name: str) -> Any:
        v = getattr(self, name)
        if v is None:
            raise RuntimeError(f"pillar {name!r} not installed")
        return v


__all__ = [
    "MatchPillar",
    "DispatchPillar",  # 预留 Protocol
    "SendPillar",      # 预留 Protocol
    "TracePillar",
    "GuardPillar",
    "AuditPillar",
    "TopicRouterPillar",
    "WorkflowPillar",
    "Container",
]
