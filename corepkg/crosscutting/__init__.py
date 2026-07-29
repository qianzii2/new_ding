# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform crosscutting — 横切关注点(trace / pillar / router / plugin)。.

包含 Protocol + 默认实现 + WorkflowPillar(saga 入口)。

布局:
- pillar.py — 所有 Pillar Protocol + Container 组合根
- trace_store.py — 默认 TracePillar 实现(进程内 JSONL 落盘)
- router.py — IntentClassifier Protocol + RegexClassifier + LLMRouterStub
- plugin.py — PluginManifest + load_plugin / install_plugin
- pillars/ — 具体的 pillar 实现(topic_router / rate_limit / otel_trace)
"""

# 横切关注点,各自从子模块导入,这里只汇总对外公开符号
from corepkg.crosscutting.pillar import (
    AuditPillar,
    AutoInjectable,
    Container,
    DispatchPillar,
    GuardPillar,
    MatchPillar,
    PillarContext,
    SendPillar,
    TopicRouterPillar,
    TracePillar,
    WorkflowPillar,
)

# pillars/ 中的默认实现
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

# 注意: TopicRouterPillar 在 pillar.py 中作为 Protocol 导出;
# 如需默认实现，使用:
#   from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.crosscutting.plugin import (
    PluginManifest,
    install_plugin,
    load_plugin,
)
from corepkg.crosscutting.router import (
    ClassifierFn,
    IntentClassifier,
    RegexClassifier,
)
from corepkg.crosscutting.trace_store import DispatchTrace, TraceStore

__all__ = [
    "AuditPillar",
    "AutoInjectable",
    "ClassifierFn",
    "Container",
    "DispatchPillar",
    # 追踪
    "DispatchTrace",
    "GuardPillar",
    # 路由器
    "IntentClassifier",
    # Pillar Protocol + 容器
    "MatchPillar",
    "OTelTracePillar",
    # 插件
    "PillarContext",
    "PluginManifest",
    "RegexClassifier",
    "SendPillar",
    "SlidingWindowRateLimiter",
    "TopicRouterPillar",
    "TracePillar",
    "TraceStore",
    "WorkflowPillar",
    "install_plugin",
    "load_plugin",
]
