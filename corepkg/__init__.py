# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corepkg -- 框架基础层.

Platform 层: 平台抽象 / 引擎骨架 / 横切关注点 / Saga 编排.

**设计原则**: 不动代码. 所有改动只进 `features/` / `app/`; `corepkg/` 锁定,
任何改动必须经架构委员会 review.

子包:
- ``corepkg.contracts``    数据契约(envelope / rule / intent / semantic / commands)
- ``corepkg.runtime``      引擎骨架(handler / matching / sender / event / peer / ...)
- ``corepkg.crosscutting`` 横切关注点(trace / pillar / router / plugin / 默认 pillar 实现)
- ``corepkg.orchestration`` Saga / Process Manager / Workflow

公共 API 入口(re-export,见 README 与 ``__all__``)
"""

from __future__ import annotations

from corepkg.contracts import (
    Envelope,
    Intent,
    SemanticTopic,
    Target,
    TopicRegistry,
)
from corepkg.runtime import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    CircuitOpenError,
    EventBus,
    HandlerGroup,
    HandlerSpec,
    NotSupportedForErpError,
    RetryConfig,
    Sender,
    SendResult,
    apply_intents,
    handler,
)

# HOP_LIMIT 是 HandlerGroup 的模块级回退默认值, 仅 ``Container`` 无 ``App``
# 场景(如单元测试)需要. 业务方应通过 ``App(hop_limit=N)`` 或 yaml 配置,
# 不应从 ``corepkg`` 顶层 import 它 — 故不在此处 re-export.
from corepkg.runtime.peer import Peer, PeerRegistry

# EnvelopeSerializer 与 SerializationFormat 由 ``corepkg.serialization`` 提供,
# 不放在 ``corepkg`` 顶层 ``__all__`` 中(避免与 contracts/runtime 子包混淆)。

__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "Envelope",
    "EventBus",
    "HandlerGroup",
    "HandlerSpec",
    "Intent",
    "NotSupportedForErpError",
    "Peer",
    "PeerRegistry",
    "RetryConfig",
    "SemanticTopic",
    "SendResult",
    "Sender",
    "Target",
    "TopicRegistry",
    "apply_intents",
    "handler",
]
