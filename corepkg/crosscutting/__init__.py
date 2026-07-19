"""Platform crosscutting — 横切关注点(trace / pillar / router / plugin)。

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
    Container,
    DispatchPillar,
    GuardPillar,
    MatchPillar,
    SendPillar,
    TopicRouterPillar,
    TracePillar,
    WorkflowPillar,
)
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

# pillars/ 中的默认实现
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
# TopicRouterPillar 默认实现也叫 TopicRouterPillar(满足 pillar.Protocol),通过别名导出
from corepkg.crosscutting.pillars.topic_router import (
    TopicRouterPillar as _TopicRouterPillarDefault,
)

# 与 platform.crosscutting.pillar 里 Protocol 同名;为方便老 caller(``from corepkg.crosscutting
# import TopicRouterPillarImpl``),给一个别名。
TopicRouterPillarImpl = _TopicRouterPillarDefault


__all__ = [
    # Pillar Protocol + Container
    "MatchPillar", "DispatchPillar", "SendPillar", "TracePillar",
    "GuardPillar", "AuditPillar", "TopicRouterPillar", "WorkflowPillar",
    "Container",
    # Pillar 默认实现
    "TopicRouterPillarImpl", "SlidingWindowRateLimiter", "OTelTracePillar",
    # Router
    "IntentClassifier", "RegexClassifier", "ClassifierFn",
    # Plugin
    "PluginManifest", "load_plugin", "install_plugin",
    # Trace
    "DispatchTrace", "TraceStore",
]
