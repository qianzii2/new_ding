# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 配置 CUE schema - 与 app/schemas.py 保持同步.

用法:
    cue eval -c -d AppConfig configs/schema/app.cue

CUE 约束:
- 必填字段用具体类型表示 (非 ?)
- 可选字段用 ? 后缀
- 枚举用 | 分隔
- 额外字段通过 ... 允许 (可配置 strict mode)
"""

# ---------- Enums ----------

# Peer kind
PeerKind: "bot" | "erp"

// Source kind
SourceKind: "dingtalk" | "erp_server" | "erp_client" | "tick"

// Message kind
MsgKind: "text" | "image" | "file" | "voice" | "video" | "richText" | "unknown"

// Rule kind
RuleKind: "keyword" | "regex" | "msg_kind" | "source" | "type" | "all" | "any"

// ---------- Nested Types ----------

# BotPeerSpec
BotPeerSpec: {
    kind: "bot"
    name: string
    app_key: string
    app_secret: string
    robot_code: string
    conversation_windows?: { [string]: string }
    webhooks?: { [string]: string }
    default_window?: string
}

# ErpPeerSpec
ErpPeerSpec: {
    kind: "erp"
    name: string
    ws_url: string
    default_message_type?: string & >= ""
}

# TickEntrySpec
TickEntrySpec: {
    id: string
    at: string  # HH:MM 格式
    env_type?: string & >= ""
    text?: string & >= ""
    content?: { [string]: _ }
}

# TickSourceSpec
TickSourceSpec: {
    kind: "tick"
    name?: string & >= ""
    ticks?: [...TickEntrySpec]
}

# DingtalkSourceSpec
DingtalkSourceSpec: {
    kind: "dingtalk"
    name: string
    app_key: string
    app_secret: string
}

# ErpServerSourceSpec
ErpServerSourceSpec: {
    kind: "erp_server"
    bind_host?: string & >= ""
    port?: int & >=1 & <=65535
}

# ErpClientSourceSpec
ErpClientSourceSpec: {
    kind: "erp_client"
    name: string
    ws_url: string
}

# DependencySpec
DependencySpec: {
    name: string
    value?: _
    factory?: string
}

# PeerHealthSpec
PeerHealthSpec: {
    name: string
    host: string
    health_port?: int & >=1 & <=65535
    restart_command?: string & >= ""
}

# HealthMonitorConfigSpec
HealthMonitorConfigSpec: {
    enabled?: bool
    self_node_id?: string & >= ""
    health_port?: int & >=1 & <=65535
    phi_threshold?: float & >=0
    check_interval?: float & >0
    peers?: [...PeerHealthSpec]
}

# ---------- Pillar Configs ----------

TopicRouterPillarConfig: {
    enabled?: bool
}

RateLimitPillarConfig: {
    max_per_minute?: int & >=0
}

PillarsConfig: {
    topic_router?: TopicRouterPillarConfig
    rate_limit?: RateLimitPillarConfig
}

# ---------- Rule Specs ----------

# KeywordRule
KeywordRuleSpec: {
    kind: "keyword"
    keywords: [...string] & len(>) > 0
    case_sensitive?: bool
}

# RegexRule
RegexRuleSpec: {
    kind: "regex"
    pattern: string & >= ""
    case_sensitive?: bool
}

# MsgKindRule
MsgKindRuleSpec: {
    kind: "msg_kind"
    kinds: [...MsgKind] & len(>) > 0
}

# SourceRule
SourceRuleSpec: {
    kind: "source"
    source_kind?: string
    source_names?: [...string] & len(>) > 0
}

# TypeRule
TypeRuleSpec: {
    kind: "type"
    pattern: string & >= ""
}

# AllRule / AnyRule
CompositeRuleSpec: {
    kind: "all" | "any"
    rules: [...RuleSpec] & len(>) > 0
}

# Discriminated union via closed struct
# CUE 不直接支持 discriminated union，用 closed struct 模拟
RuleSpec: {
    kind: RuleKind

    # 互斥字段组
    keywords?: [...string] & len(>) > 0
    pattern?: string & >= ""
    case_sensitive?: bool
    kinds?: [...string] & len(>) > 0
    source_kind?: string
    source_names?: [...string] & len(>) > 0
    rules?: [...RuleSpec] & len(>) > 0

    # 验证: kind 与字段匹配
    # keyword rule 需要 keywords
    keywords: _ if kind == "keyword" && keywords == null

    # regex rule 需要 pattern
    pattern: _ if kind == "regex" && pattern == null

    # msg_kind rule 需要 kinds
    kinds: _ if kind == "msg_kind" && kinds == null

    # all/any rule 需要 rules
    rules: _ if (kind == "all" || kind == "any") && rules == null
}

# ---------- AppConfig ----------

AppConfig: {
    peers: [...BotPeerSpec | ErpPeerSpec]
    sources: [...DingtalkSourceSpec | ErpServerSourceSpec | ErpClientSourceSpec | TickSourceSpec]
    handlers?: [...string] & len(>) >= 0
    deps?: [...DependencySpec]
    pillars?: PillarsConfig
    plugins?: [...string]
    health_monitor?: HealthMonitorConfigSpec
}

# ---------- Root Config ----------

RootConfig: {
    app: AppConfig
}
