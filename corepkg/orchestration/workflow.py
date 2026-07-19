"""@workflow 装饰器(PR-14)。

业务侧写一个类,标注 steps:Saga 编排所需的若干 Step 对象(顺序由 __post_init__ 决定)。
装饰器把类变成 Workflow 对象,提供 run(env) -> list[Intent] 入口,
并可选地把 steps 注册到 TopicRegistry.instance()(与 topic_router 复用同一张表)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..contracts.envelope import Envelope
from ..contracts.intent import Intent
from ..contracts.semantic import SemanticTopic, TopicRegistry
from ..runtime.logging import get_logger
from .step import Step

logger = get_logger(__name__)


@dataclass(frozen=True)
class Workflow:
    name: str
    steps: tuple[Step, ...]
    register_topics: bool = True

    async def run(self, env: Envelope, saga_runner: Any) -> list[Intent]:
        """被 WorkflowPillar 调用,委托给 Saga.run。"""
        from .saga import Saga

        saga = Saga(workflow=self, runner=saga_runner)
        intents = await saga.run(env)
        return intents

    def register(self, registry: TopicRegistry | None = None) -> None:
        """把 step.topic 非空者注册到 TopicRegistry。

        这样 topic_router 在收到匹配 topic 的 envelope 时,会把这个 Workflow
        视为候选 handler(由 HandlerGroup 走 WorkflowPillar 分支)。
        """
        if not self.register_topics:
            return
        registry = registry or TopicRegistry.instance()
        for step in self.steps:
            if step.topic is None:
                continue
            registry.subscribe(step.topic, self)


def workflow(
    *,
    name: str | None = None,
    register_topics: bool = True,
) -> Any:
    """@workflow 装饰器。

    业务类形态:
        @workflow(name="swap_urgent")
        class SwapUrgent:
            step_confirm = Step(name="confirm", topic=..., run=..., compensate=...)
            step_send = Step(...)

    装饰器自动采集类属性中 Step 类型的字段(以声明顺序)并组装为 Workflow。
    """

    def decorator(cls: type) -> type:
        steps: list[Step] = []
        for attr_name in dir(cls):
            if attr_name.startswith("_"):
                continue
            v = getattr(cls, attr_name, None)
            if isinstance(v, Step):
                steps.append(v)
        wf = Workflow(
            name=name or cls.__name__,
            steps=tuple(steps),
            register_topics=register_topics,
        )
        wf.register()
        logger.debug("workflow 注册 | name=%s | steps=%d", wf.name, len(wf.steps))
        cls.__workflow__ = wf  # type: ignore[attr-defined]
        return cls

    return decorator


__all__ = ["workflow", "Workflow"]


_ = field
