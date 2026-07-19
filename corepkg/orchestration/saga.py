"""Saga - 编排器(PR-14)。

驱动 Workflow 中的 step 顺序执行:
- 任意 step.run() 抛异常 → 标记 FAILED,触发补偿(逆序补偿已完成 step)
- 全部成功 → 返回最后一步的 result(默认空 Intent)
- 持久化:把每一步状态写到 SagaStore(可选;无 store 时只跑内存版)

实现细节:
- frozen dataclass 模式下,Step 状态变化必须 replace。Saga 自己存一份
  当前 step 快照 tuple,完成 run/compensate 时整体更新。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from ..contracts.envelope import Envelope
from ..contracts.intent import Intent
from ..runtime.ids import new_envelope_id
from ..runtime.logging import get_logger
from .compensation import compensation_order
from .step import Step, StepStatus
from .workflow import Workflow

logger = get_logger(__name__)


class SagaStatus(str, enum.Enum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    COMPENSATED = "compensated"
    COMPENSATE_FAILED = "compensate_failed"


@dataclass(frozen=True)
class Saga:
    workflow: Workflow
    runner: Any  # WorkflowPillar 或测试 stub;提供 SagaStore
    saga_id: str = field(default_factory=new_envelope_id)
    status: SagaStatus = SagaStatus.RUNNING

    async def run(self, env: Envelope) -> list[Intent]:
        """顺序执行 step;失败触发逆序补偿。

        返回 list[Intent]:目前是空,业务如需"成功返回 Intent"可在 step.run
        末尾 append Intent 到 _intent_bucket,Saga 在 DONE 状态汇总返回。
        """
        intents: list[Intent] = []
        current: tuple[Step, ...] = self.workflow.steps
        for step in current:
            current, intents = await self._run_step(step, env, current, intents)
            if self._failed_in(current):
                return await self._compensate(env, current)
        self._mark_status(SagaStatus.DONE)
        return intents

    async def _run_step(
        self,
        step: Step,
        env: Envelope,
        steps: tuple[Step, ...],
        intents: list[Intent],
    ) -> tuple[tuple[Step, ...], list[Intent]]:
        running = replace(step, status=StepStatus.RUNNING)
        steps = tuple(running if s.name == step.name else s for s in steps)
        await self._persist(steps)
        try:
            result = await step.run(env)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "Saga step 失败 | saga=%s | step=%s | %s: %s",
                self.saga_id, step.name, type(exc).__name__, exc,
            )
            failed = replace(step, status=StepStatus.FAILED, error=f"{type(exc).__name__}: {exc}")
            steps = tuple(failed if s.name == step.name else s for s in steps)
            await self._persist(steps)
            return steps, intents
        done = replace(step, status=StepStatus.DONE, result=result)
        steps = tuple(done if s.name == step.name else s for s in steps)
        await self._persist(steps)
        # step.run 可以返回 Intent / list[Intent]
        if isinstance(result, Intent):
            intents.append(result)
        elif isinstance(result, list):
            intents.extend(i for i in result if isinstance(i, Intent))
        return steps, intents

    async def _compensate(
        self,
        env: Envelope,
        steps: tuple[Step, ...],
    ) -> list[Intent]:
        order = compensation_order(steps)
        any_failed = False
        for step in order:
            steps = tuple(
                replace(s, status=StepStatus.COMPENSATING) if s.name == step.name else s
                for s in steps
            )
            await self._persist(steps)
            try:
                await step.compensate(env, step.result)
            except Exception as exc:  # noqa: BLE001
                any_failed = True
                logger.error(
                    "Saga compensate 失败 | saga=%s | step=%s | %s: %s",
                    self.saga_id, step.name, type(exc).__name__, exc,
                )
                steps = tuple(
                    replace(s, status=StepStatus.COMPENSATE_FAILED)
                    if s.name == step.name else s
                    for s in steps
                )
                await self._persist(steps)
                continue
            steps = tuple(
                replace(s, status=StepStatus.COMPENSATED) if s.name == step.name else s
                for s in steps
            )
            await self._persist(steps)
        self._mark_status(
            SagaStatus.COMPENSATE_FAILED if any_failed else SagaStatus.COMPENSATED,
        )
        return []

    @staticmethod
    def _failed_in(steps: tuple[Step, ...]) -> bool:
        return any(s.status == StepStatus.FAILED for s in steps)

    def _mark_status(self, status: SagaStatus) -> None:
        # Saga 自身是 frozen;通过 object.__setattr__ 更新 status(避免破坏接口)
        object.__setattr__(self, "status", status)
        logger.debug("Saga 状态变化 | saga=%s | status=%s", self.saga_id, status)

    async def _persist(self, steps: tuple[Step, ...]) -> None:
        store = getattr(self.runner, "saga_store", None)
        if store is None:
            return
        # 轻量持久化:仅存 step 名称 + status + error(避免 result 序列化风险)
        try:
            await store.put(self.saga_id, self.workflow.name, [
                {"name": s.name, "status": s.status.value, "error": s.error}
                for s in steps
            ])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Saga 持久化失败 | saga=%s | %s", self.saga_id, exc)


__all__ = ["Saga", "SagaStatus"]
