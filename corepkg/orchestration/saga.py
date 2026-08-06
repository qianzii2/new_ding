# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga - 编排器.

驱动 Workflow 中的 step 顺序执行:
- 任意 step.run() 抛异常 -> 标记 FAILED, 触发补偿 (逆序补偿已完成 step).
- 全部成功 -> 返回最后一步的 result (默认空 Intent).
- 持久化: 把每一步状态写到 SagaStore (可选; 无 store 时只跑内存版).
- 事件: 完成后发布 SagaCompleted 事件供外部订阅.

实现细节:
- frozen dataclass 模式下, Step 状态变化必须 replace. Saga 自己存一份
  当前 step 快照 tuple, 完成 run/compensate 时整体更新.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from corepkg._utils import maybe_await
from corepkg.contracts.intent import Intent
from corepkg.orchestration.compensation import compensation_order
from corepkg.orchestration.step import Step, StepStatus
from corepkg.runtime.ids import new_envelope_id
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.orchestration.workflow import Workflow

logger = get_logger(__name__)


# =============================================================================
# Saga 事件
# =============================================================================


@dataclass(frozen=True, kw_only=True)
class SagaCompleted:
    """Saga 执行完成时发布 (无论成功还是补偿后完成).

    字段类型从 ``str`` 收紧为 :class:`SagaStatus` (StrEnum). SagaStatus 是
    StrEnum, 与 str 字节级兼容 (== 仍然是真值), 但消费者直接拿到 enum
    实例, 避免散落 ``== "done"`` 拼写错误. 早期版本字段注释是 ``str``
    ("SagaStatus.value"), 调用方需要 ``.value`` 还原字符串 — 这是历史包袱,
    现在 Saga / SagaNotifier 一律传 enum.
    """

    saga_id: str
    workflow_name: str
    status: SagaStatus
    trace_id: str = ""


# 导出事件类型供外部订阅
__all__ = ["Saga", "SagaCompleted", "SagaStatus"]


class SagaStatus(enum.StrEnum):
    """Saga 生命周期状态枚举:运行中 -> 终态."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    COMPENSATED = "compensated"
    COMPENSATE_FAILED = "compensate_failed"


@dataclass
class Saga:
    """Saga 编排器:驱动 Workflow 的 Step 执行,处理补偿逻辑.

    ``status`` 在 Saga 生命周期内会变化,因此 dataclass 是非 frozen 的;
    从调用方的视角看,其他字段都是不可变的.

    事件发布:
    - Saga 完成时发布 SagaCompleted 事件到 runner 的 EventBus (如果有).
    - 调用方可通过订阅 SagaCompleted 事件做审计/告警/监控.
    """

    workflow: Workflow
    runner: Any  # WorkflowPillar 或测试桩;提供 EventBus 和 SagaStore
    saga_id: str = field(default_factory=new_envelope_id)
    status: SagaStatus = SagaStatus.RUNNING

    @staticmethod
    def _get_trace_id(env: Envelope) -> str:
        """从 envelope 获取 trace_id.

        Args:
            env: envelope.

        Returns:
            str: trace_id 或空字符串.
        """
        return getattr(env, "trace_id", "") or ""

    async def _publish_event(self, event: SagaCompleted) -> None:
        """发布 Saga 事件到 EventBus."""
        bus = getattr(self.runner, "bus", None)
        if bus is None:
            return
        try:
            await bus.publish(event)
        except Exception:
            logger.debug(
                "Saga 事件发布失败 | saga=%s | event=%s",
                self.saga_id,
                type(event).__name__,
            )

    async def run(self, env: Envelope) -> list[Intent]:
        """顺序执行 step; 失败触发逆序补偿.

        Args:
            env: 触发本 Saga 的 Envelope.

        Returns:
            list[Intent]: 目前为空, 业务如需 "成功返回 Intent" 可在 step.run
            末尾 append Intent 到 _intent_bucket, Saga 在 DONE 状态汇总返回.
        """
        intents: list[Intent] = []
        current: tuple[Step, ...] = self.workflow.steps
        for step in current:
            current, intents = await self._run_step(step, env, current, intents)
            if self._failed_in(current):
                return await self._compensate(env, current)
        self._mark_status(SagaStatus.DONE)
        await self._publish_event(
            SagaCompleted(
                saga_id=self.saga_id,
                workflow_name=self.workflow.name,
                status=self.status,
                trace_id=self._get_trace_id(env),
            ),
        )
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
            result = await maybe_await(step.run(env))
        except Exception as exc:
            logger.exception(
                "Saga step failed | saga=%s | step=%s",
                self.saga_id,
                step.name,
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
                await maybe_await(step.compensate(env, step.result))
            except Exception:
                any_failed = True
                logger.exception(
                    "Saga compensate failed | saga=%s | step=%s",
                    self.saga_id,
                    step.name,
                )
                steps = tuple(
                    replace(s, status=StepStatus.COMPENSATE_FAILED) if s.name == step.name else s
                    for s in steps
                )
                await self._persist(steps)
                continue
            steps = tuple(
                replace(s, status=StepStatus.COMPENSATED) if s.name == step.name else s
                for s in steps
            )
            await self._persist(steps)
        final_status = SagaStatus.COMPENSATE_FAILED if any_failed else SagaStatus.COMPENSATED
        self._mark_status(final_status)
        await self._publish_event(
            SagaCompleted(
                saga_id=self.saga_id,
                workflow_name=self.workflow.name,
                status=self.status,
                trace_id=self._get_trace_id(env),
            ),
        )
        return []

    @staticmethod
    def _failed_in(steps: tuple[Step, ...]) -> bool:
        return any(s.status == StepStatus.FAILED for s in steps)

    def _mark_status(self, status: SagaStatus) -> None:
        self.status = status
        logger.debug("Saga 状态变化 | saga=%s | status=%s", self.saga_id, status)

    async def _persist(self, steps: tuple[Step, ...]) -> None:
        """持久化 Saga 状态到 store.

        异常分级:
        - AttributeError / TypeError / ValueError: 开发错误, logger.error.
          这些表示调用方传了错误的参数或 store 接口不匹配, 需要开发者修复.
        - RuntimeError / OSError: 运行时错误, logger.warning.
          可能是网络抖动或数据库暂时不可用, Saga 仍可继续运行(内存模式).
        """
        store = getattr(self.runner, "saga_store", None)
        if store is None:
            return
        # 轻量持久化:仅存 step 名称 + status + error(避免 result 序列化风险)
        step_data = [
            {"name": s.name, "status": s.status.value, "error": s.error} for s in steps
        ]
        try:
            await store.put(self.saga_id, self.workflow.name, step_data)
        except AttributeError as exc:
            # 开发错误: store 接口与预期不匹配
            logger.error(
                "Saga 持久化接口错误(需开发者修复) | saga=%s | %s",
                self.saga_id,
                exc,
            )
        except TypeError as exc:
            # 开发错误: 参数类型错误
            logger.error(
                "Saga 持久化类型错误(需开发者修复) | saga=%s | %s",
                self.saga_id,
                exc,
            )
        except ValueError as exc:
            # 开发错误: 值不合法
            logger.error(
                "Saga 持久化值错误(需开发者修复) | saga=%s | %s",
                self.saga_id,
                exc,
            )
        except RuntimeError as exc:
            # 运行时错误: 可能是序列化失败或其他运行时问题
            logger.warning(
                "Saga 持久化运行时错误(可恢复,Saga 继续运行) | saga=%s | %s",
                self.saga_id,
                exc,
            )
        except OSError as exc:
            # 运行时错误: IO 问题, 网络或数据库暂时不可用
            logger.warning(
                "Saga 持久化 IO 错误(可恢复,Saga 继续运行) | saga=%s | %s",
                self.saga_id,
                exc,
            )


__all__ = ["Saga", "SagaCompleted", "SagaStatus"]
