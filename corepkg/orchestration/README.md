# orchestration — Saga 流程编排

> **稳定性：★★☆**（中等）

多步事务 + 失败补偿机制。

## 目录结构

```
orchestration/
├── step.py           Step + StepStatus — 状态机
├── workflow.py       @workflow 装饰器 + Workflow
├── saga.py          Saga — 编排器，SagaStatus，逆序补偿
└── compensation.py   compensation_order() 工具
```

## Step

Saga 的基本执行单元：

```python
from corepkg.orchestration.step import Step, StepStatus

async def reserve_inventory(env, step):
    return {"inventory_reserved": True}

async def cancel_inventory(env, step):
    ...

step = Step(
    name="reserve_inventory",
    run=reserve_inventory,
    compensate=cancel_inventory,
)
```

## StepStatus

```
PENDING → RUNNING → DONE → COMPENSATED
              ↓
          FAILED → COMPENSATING → COMPENSATED
                              ↓
                      COMPENSATE_FAILED
```

## Saga

Saga 编排器执行步骤，失败时逆序补偿：

```python
from corepkg.orchestration.saga import Saga, SagaStatus

saga = Saga(workflow=my_workflow, runner=container)
intents = await saga.run(env)

# saga.status == SagaStatus.DONE
# saga.status == SagaStatus.COMPENSATED
# saga.status == SagaStatus.FAILED
```

## Workflow

```python
from corepkg.orchestration import workflow, Step

@workflow(name="order_process")
def order_workflow() -> Workflow:
    return Workflow(
        steps=[
            Step(name="validate", run=validate_order, compensate=noop),
            Step(name="payment", run=process_payment, compensate=refund),
        ]
    )
```

## 公共 API

```python
from corepkg.orchestration import (
    Step, StepStatus, Workflow, workflow,
    Saga, SagaStatus, compensation_order,
)
```
