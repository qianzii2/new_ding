# orchestration — Saga 流程编排

> **稳定性：★★☆**（中等）
>
> 多步事务 + 失败补偿机制。

## 模块说明

| 文件 | 说明 |
|------|------|
| `step.py` | `Step`（步骤定义）、`StepStatus`（状态枚举）、`RunFn`、`CompensateFn` |
| `workflow.py` | `@workflow` 装饰器、`Workflow` |
| `saga.py` | `Saga`（编排器）、`SagaStatus` |
| `compensation.py` | `compensation_order()`（补偿顺序工具） |

## 核心概念

### Step

Step 是 Saga 的基本执行单元：

```python
from corepkg.orchestration.step import Step, StepStatus


async def reserve_inventory(env, step):
    item_id = env.content.get("item_id")
    # 预留库存...
    return {"inventory_reserved": True}


async def cancel_inventory(env, step):
    # 补偿：取消预留
    ...


step = Step(
    name="reserve_inventory",
    run=reserve_inventory,
    compensate=cancel_inventory,
)
```

### StepStatus

步骤状态机：

```
PENDING → RUNNING → DONE → COMPENSATED
                  ↘ FAILED → COMPENSATING → COMPENSATED
                                              ↘ COMPENSATE_FAILED
```

### Saga

Saga 编排器执行步骤，失败时逆序补偿：

```python
from corepkg.orchestration.saga import Saga, SagaStatus

saga = Saga(workflow=my_workflow, runner=container)
intents = await saga.run(env)

# saga.status == SagaStatus.DONE
# saga.status == SagaStatus.COMPENSATED
# saga.status == SagaStatus.FAILED
```

### Workflow

`@workflow` 装饰器定义工作流：

```python
from corepkg.orchestration.workflow import workflow, Workflow


@workflow(name="order_process")
def order_workflow() -> Workflow:
    return Workflow(
        steps=[
            Step(name="validate", run=validate_order, compensate=noop),
            Step(name="payment", run=process_payment, compensate=refund),
            Step(name="fulfill", run=fulfill_order, compensate=cancel_fulfillment),
        ]
    )
```

## 设计要点

1. **逆序补偿**：失败时从最后一步往前补偿
2. **持久化可选**：`SagaStore` 实现可持久化 saga 状态
3. **隔离失败**：单个步骤补偿失败不阻止其他步骤补偿

## 公共 API

```python
from corepkg.orchestration import (
    Step,
    StepStatus,
    Workflow,
    workflow,
    Saga,
    SagaStatus,
    compensation_order,
    RunFn,
    CompensateFn,
)

# SagaStore 实现（如需要持久化）
from corepkg.orchestration import SagaStore
from adapters.workflows import MemorySagaStore, SqliteSagaStore
```
