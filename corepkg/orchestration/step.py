"""Step - Saga 单步状态机。

PR-14:只搭脚手架,不强制业务使用。

状态机:
    PENDING -> RUNNING -> DONE
                   |-> FAILED  (run 抛异常)
    FAILED  -> COMPENSATING -> COMPENSATED
                             -> COMPENSATE_FAILED

补偿规则:由 saga.Saga 在逆序遍历已 DONE 的 step 时,逐个调用 step.compensate()。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from ..contracts.envelope import Envelope
from ..contracts.semantic import SemanticTopic


class StepStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    COMPENSATING = "compensating"
    COMPENSATED = "compensated"
    COMPENSATE_FAILED = "compensate_failed"


# handler 签名(env) -> Any(返回值会被 saga 丢弃,副作用由 compensate 负责)
RunFn = Callable[[Envelope], Awaitable[Any]]
CompensateFn = Callable[[Envelope, Any], Awaitable[None]]


@dataclass(frozen=True)
class Step:
    """Saga 一步。topic 用于自动注册到 TopicRegistry(可选)。

    run 接收 Envelope,返回任意值(result);若抛异常,Saga 标记 FAILED 并触发
    compensate。compensate 接收 Envelope + result,负责把副作用回滚。
    """

    name: str
    topic: SemanticTopic | None
    run: RunFn
    compensate: CompensateFn
    saga_id: str = ""
    status: StepStatus = StepStatus.PENDING
    result: Any = None
    error: str | None = None


__all__ = ["Step", "StepStatus", "RunFn", "CompensateFn"]
