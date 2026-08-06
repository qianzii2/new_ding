# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Pillar - 横切关注点的可插拔抽象 (D3).

每个 pillar 是一个 Protocol + 默认实现, 组合根在 Container.
业务不需要修改 App.__init__ 就能加鉴权/限流/审计等.

自动注入机制:
- Pillar 可以实现 ``AutoInjectable`` 协议来自动接收 Container 上下文
- Container.install() 会自动调用 ``pillar.inject_context(ctx)``
- 这样 Pillar 可以直接访问 bus / peers / deps / trace
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from corepkg.crosscutting.router import IntentClassifier
from corepkg.runtime.event import EventBus
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import PeerRegistry

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import Intent
    from corepkg.contracts.semantic import SemanticTopic


# ---------- Pillar Context ----------


@dataclass(frozen=True, kw_only=True)
class PillarContext:
    """所有 Pillar 共享的运行时上下文.

    当 Pillar 实现 ``AutoInjectable`` 协议时, Container.install()
    会自动注入此上下文, Pillar 无需手动获取依赖.

    示例::

        class MyPillar:
            def inject_context(self, ctx: PillarContext) -> None:
                self.bus = ctx.bus
                self.peers = ctx.peers


        container.install(audit=MyPillar())  # 自动注入
    """

    bus: EventBus
    peers: PeerRegistry
    deps: dict[str, Any]
    trace: TracePillar | None = None


# ---------- AutoInjectable Protocol ----------


class AutoInjectable(Protocol):
    """可选实现协议, Pillars 可通过此协议接收 Container 上下文.

    Container.install() 会自动检测并注入 PillarContext.

    实现示例::

        class MyAuditPillar:
            def inject_context(self, ctx: PillarContext) -> None:
                self.bus = ctx.bus
                self._setup_subscriptions()

    注意: 这是可选协议, 不实现此协议的 Pillar 仍可正常工作,
    只是无法自动获取上下文, 需要手动传入依赖.
    """

    def inject_context(self, ctx: PillarContext) -> None:
        """接收 Container 上下文.

        Args:
            ctx: PillarContext 实例, 包含 bus/peers/deps/trace.
        """
        ...


# ---------- Pillar Protocols ----------


class MatchPillar(Protocol):
    """根据 envelope 查找候选 handler 列表的钩子.

    .. deprecated::
        仓库内部已无任何 caller 实现/安装此 Protocol (``Container.match``
        字段长期为 None). 保留仅为兼容外部读 README/GUIDE 的用户:
        后续真要扩展 handler 预筛, 推荐改用 ``TopicRouterPillar`` 或自定义
        ``Container.handlers.add_specs`` 前的筛选函数. 下个主版本 (v9)
        会移除. 不要在 v8.x 范围里新加调用方.
    """

    def find(self, env: Envelope) -> list[Any]:
        """返回与 envelope 匹配的候选 handler 列表."""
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
    """鉴权/限流/敏感词. 返回 (allow, reason).

    可选方法:
        apply_config(kwargs): 允许 YAML 配置动态调整参数,
            避免 isinstance 检查具体实现类型.
    """

    def check(self, env: Envelope) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过, reason 在拒绝时提供原因."""
        ...

    def apply_config(self, **kwargs: Any) -> None:
        """应用配置更新 (可选实现).

        Args:
            **kwargs: 配置键值对, 实现类决定接受哪些参数.
        """
        ...


class AuditPillar(Protocol):
    """D1 订阅器: 订阅 IntentRaised / HandlerFailed, 落审计.

    支持两种初始化方式:
    1. 传统方式: 实现 ``register(bus)`` 方法
    2. 自动注入: 实现 ``inject_context(ctx)`` 方法 (可选)

    Container.install() 会自动处理两种方式, 推荐使用 ``inject_context``
    因为它可以在 register 之前就访问其他已安装的 Pillar.
    """

    def register(self, bus: EventBus) -> None:
        """订阅事件总线上的相关事件."""
        ...

    def inject_context(self, ctx: PillarContext) -> None:
        """接收 Container 上下文 (可选实现).

        如果实现此方法, Container.install() 会优先调用此方法.
        此时 bus 可能尚未安装到 Container, 所以不应在此订阅事件.
        """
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
    handlers: HandlerGroup = field(init=False)
    deps: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """初始化 handlers; 延迟 import 是为了避免循环依赖."""
        # dispatch_evt 默认 None: 由 App.after_container() 通过 set_dispatch_evt() 注入.
        # 历史上 ``App._container`` 走 ``self.container.handlers._dispatch_evt = ...`` 这种
        # 戳私有属性的写法; 现在通过 :meth:`set_dispatch_evt` 公开 API, 防止后续 refactor
        # 把 ``_dispatch_evt`` 重命名/移除时把 App 一起拖崩.
        object.__setattr__(self, "handlers", HandlerGroup(bus=self.bus))

    match: MatchPillar | None = None
    trace: TracePillar | None = None
    guard: GuardPillar | None = None
    audit: AuditPillar | None = None
    topic: TopicRouterPillar | None = None
    workflow: WorkflowPillar | None = None
    classifier: IntentClassifier | None = None  # PR-16: 默认 None 不走 router hook

    # 安装时可接受的 pillar 名字白名单 (注意: ``handlers`` / ``bus`` / ``peers`` / ``deps``
    # 都是 dataclass 字段但**不是** pillar; 白名单显式收紧可避免历史 bug --
    # 早期实现用 ``hasattr(self, name)`` 兜底,会把 ``_bg_tasks`` 等私有属性误当 pillar
    # 通过 ``setattr`` 挂上,造成后续 invariant 失效.这里列出所有合法 pillar 名.
    _ALLOWED_PILLARS: ClassVar[frozenset[str]] = frozenset(
        {
            "match",
            "trace",
            "guard",
            "audit",
            "topic",
            "workflow",
            "classifier",
        },
    )

    def install(self, **pillars: Any) -> None:
        """注册多个 pillar 到容器并自动注入上下文.

        仅接受白名单内的 pillar 名 (``match / trace / guard / audit / topic /
        workflow / classifier``), 防止 ``container.handlers`` / ``container.bus``
        等核心字段被误覆盖.

        自动注入流程:
        1. 构建 PillarContext (包含 bus, peers, deps, trace)
        2. 对每个 pillar, 如果实现了 ``inject_context``, 调用它注入上下文
        3. 将 pillar 设置到 Container 对应属性
        4. 对 audit pillar 额外调用 ``register(self.bus)``

        Args:
            **pillars: pillar 名 -> 实现实例的映射.

        Raises:
            KeyError: 传入了未知的 pillar 名称.
        """
        unknown = set(pillars) - self._ALLOWED_PILLARS
        if unknown:
            msg = f"未知的 pillar {sorted(unknown)!r};允许的: {sorted(self._ALLOWED_PILLARS)}"
            raise KeyError(msg)

        ctx = PillarContext(
            bus=self.bus,
            peers=self.peers,
            deps=self.deps,
            trace=self.trace,
        )

        for name, p in pillars.items():
            if hasattr(p, "inject_context"):
                p.inject_context(ctx)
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
            if name not in self._ALLOWED_PILLARS:
                msg = f"未知的 pillar {name!r};允许的: {sorted(self._ALLOWED_PILLARS)}"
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
            msg = f"pillar {name!r} 未安装"
            raise RuntimeError(msg)
        return v

    def set_dispatch_evt(self, dispatch_evt: Any) -> None:
        """把 App 的事件回调注入到 ``self.handlers``, 取代戳私有属性.

        历史: 旧 ``App._container`` 走 ``self.container.handlers._dispatch_evt = ...``
        这种方式直接戳 ``_HandlerGroup._dispatch_evt``. 现在 App 持有事件回调
        句柄, 通过公开 API 注入, 内部属性重命名/重构时不再牵连 App.

        Args:
            dispatch_evt: App._emit 风格的回调, 接收事件对象, 在 App 任务生命周期
                内被调用.
        """
        # Container 已经初始化好 handlers, 直接赋值; 没有任何 dataclass 字段被影响.
        self.handlers._dispatch_evt = dispatch_evt  # type: ignore[attr-defined]


__all__ = [
    "AuditPillar",
    "AutoInjectable",
    "Container",
    "GuardPillar",
    "MatchPillar",
    "PillarContext",
    "TopicRouterPillar",
    "TracePillar",
    "WorkflowPillar",
]
