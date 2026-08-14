# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""@workflow 装饰器.

业务侧写一个类,标注 steps:Saga 编排所需的若干 Step 对象(顺序由 __post_init__ 决定).
装饰器把类变成 Workflow 对象,提供 run(env) -> list[Intent] 入口,
并可选地把 steps 注册到 TopicRegistry.instance()(与 topic_router 复用同一张表).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from corepkg.contracts.semantic import TopicRegistry
from corepkg.runtime.logging import get_logger

from .step import Step

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import Intent

logger = get_logger(__name__)


@dataclass(frozen=True)
class Workflow:
    """Saga 工作流定义.

    Args:
        name: 工作流名称.
        steps: Step 元组.
        register_topics: 是否自动注册 step.topic 到 TopicRegistry.
    """

    name: str
    steps: tuple[Step, ...]
    register_topics: bool = True

    async def run(self, env: Envelope, saga_runner: Any) -> list[Intent]:
        """被 WorkflowPillar 调用,委托给 Saga.run.

        Args:
            env: Envelope.
            saga_runner: Saga 运行器.

        Returns:
            list[Intent]: Intent 列表.
        """
        from .saga import Saga

        saga = Saga(workflow=self, runner=saga_runner)
        return await saga.run(env)

    async def __call__(self, env: Envelope, saga_runner: Any) -> list[Intent]:
        """让 Workflow 满足 TopicRegistry.subscribe 所需的 Callable[..., Any].

        调用入口是 ``TopicRouterPillar.resolve`` 返回的订阅者列表,消费者
        会以 ``handler(env, ...)`` 形式触发,因此这里需要暴露 __call__.

        Args:
            env: Envelope.
            saga_runner: Saga 运行器.

        Returns:
            list[Intent]: Intent 列表.
        """
        return await self.run(env, saga_runner)

    def register(self, registry: TopicRegistry | None = None) -> None:
        """把 step.topic 非空者注册到 TopicRegistry.

        这样 topic_router 在收到匹配 topic 的 envelope 时,会把这个 Workflow
        视为候选 handler(由 HandlerGroup 走 WorkflowPillar 分支).

        Args:
            registry: 可选, TopicRegistry 实例; 默认使用全局单例.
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
    """@workflow 装饰器.

    业务类形态:
        @workflow(name="swap_urgent")
        class SwapUrgent:
            step_confirm = Step(name="confirm", topic=..., run=..., compensate=...)
            step_send = Step(...)

    装饰器自动采集类属性中 Step 类型的字段(以声明顺序)并组装为 Workflow.

    Args:
        name: 可选的工作流名称,默认使用类名.
        register_topics: 是否注册步骤主题.

    Returns:
        Any: 接收工作流类并返回原类的装饰器函数.
    """

    def decorator(cls: type) -> type:
        steps: list[Step] = []
        # 用 cls.__dict__ 而非 dir(cls): dir() 返回字母序, 会打乱 Step 的声明顺序,
        # 而 Saga 按 Workflow.steps 顺序执行/补偿, 顺序错乱会破坏业务语义.
        # cls.__dict__ (Py3.7+) 保留类属性的定义顺序, 且只含类直接定义的属性.
        for attr_name, v in cls.__dict__.items():
            if attr_name.startswith("_"):
                continue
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


__all__ = ["Workflow", "workflow"]
