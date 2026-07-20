# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""compensation 补偿图(PR-14).

Saga 失败时,对所有已完成(DONE)的 step 逆序执行 compensate()。本模块只导出
``compensation_order`` 工具,Saga 自己用 inline 的 ``msgspec.structs.replace``
(step 已改 msgspec)更新 step.status。
"""

from __future__ import annotations

from .step import Step, StepStatus


def compensation_order(steps: tuple[Step, ...]) -> list[Step]:
    """返回已完成 step 的逆序列表.

    仅返回 status=DONE 的 step;FAILED/PENDING 的不进补偿链。

    Args:
        steps: Saga 步骤元组.

    Returns:
        list[Step]: 已完成 step 的逆序列表.
    """
    done = [s for s in steps if s.status == StepStatus.DONE]
    return list(reversed(done))


__all__ = ["compensation_order"]
