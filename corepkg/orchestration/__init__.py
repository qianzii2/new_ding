# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform orchestration — Saga / Process Manager / Workflow 编排..

跨 step 的状态机 + 补偿链 + TopicRegistry 订阅.底层用的 Envelope / Intent /
SemanticTopic / logging 都不在本包内,通过绝对相对导入复用.
"""

from corepkg.orchestration.compensation import compensation_order
from corepkg.orchestration.saga import Saga, SagaStatus
from corepkg.orchestration.step import (
    CompensateFn,
    RunFn,
    Step,
    StepStatus,
)
from corepkg.orchestration.workflow import Workflow, workflow

__all__ = [
    "CompensateFn",
    "RunFn",
    "Saga",
    "SagaStatus",
    "Step",
    "StepStatus",
    "Workflow",
    "compensation_order",
    "workflow",
]
