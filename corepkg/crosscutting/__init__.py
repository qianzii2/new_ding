# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform crosscutting — 横切关注点(trace / pillar / router / plugin).

包含 Protocol + 默认实现.

布局:
|- pillar.py — 所有 Pillar Protocol + Container 组合根
|- router.py — IntentClassifier Protocol + RegexClassifier
|- pillars/ — 具体的 pillar 实现(topic_router / rate_limit / token_bucket)
"""

from corepkg.crosscutting.pillar import (
    AuditPillar,
    AutoInjectable,
    Container,
    GuardPillar,
    PillarContext,
    TopicRouterPillar,
    TracePillar,
    WorkflowPillar,
)
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar as _DefaultTopicRouter
from corepkg.crosscutting.router import (
    ClassifierFn,
    IntentClassifier,
    RegexClassifier,
)

__all__ = [
    "AuditPillar",
    "AutoInjectable",
    "ClassifierFn",
    "Container",
    "GuardPillar",
    "IntentClassifier",
    "PillarContext",
    "RegexClassifier",
    "SlidingWindowRateLimiter",
    "TokenBucketRateLimiter",
    "TopicRouterPillar",
    "TracePillar",
    "WorkflowPillar",
    "_DefaultTopicRouter",
]