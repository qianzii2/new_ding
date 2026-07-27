// Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0

// App 配置 CUE schema - 与 app/schemas.py 保持同步.
//
// 用法:
//     cue eval -c -d AppConfig configs/schema/app.cue
//
// CUE 约束:
// - 必填字段用具体类型表示 (非 ?)
// - 可选字段用 ? 后缀
// - 枚举用 | 分隔
// - 额外字段通过 ... 允许 (可配置 strict mode)

// ---------- 枚举类型 ----------

// 对等端类型
PeerKind: *"bot" | "erp"

// 源类型
SourceKind: *"dingtalk" | "erp_server" | "erp_client" | "tick"

// 消息类型
MsgKind: *"text" | "image" | "file" | "voice" | "video" | "richText" | "unknown"

// 规则类型
RuleKind: *"keyword" | "regex" | "msg_kind" | "source" | "type" | "all" | "any"

// ---------- 嵌套类型 ----------

// 机器人对等端规格
#BotPeerSpec: {
	kind: "bot"
	name: string
	app_key: string
	app_secret: string
	robot_code: string
	conversation_windows?: { [string]: string }
	webhooks?: { [string]: string }
	default_window?: string
}

// ERP对等端规格
#ErpPeerSpec: {
	kind: "erp"
	name: string
	ws_url: string
	default_message_type?: string & >= ""
}

// 定时任务条目规格
#TickEntrySpec: {
	id: string
	// HH:MM 格式
	at: string
	env_type?: string & >= ""
	text?: string & >= ""
	content?: { [string]: _ }
}

// 定时任务源规格
#TickSourceSpec: {
	kind: "tick"
	name?: string & >= ""
	ticks?: [...#TickEntrySpec]
}

// 钉钉源规格
#DingtalkSourceSpec: {
	kind: "dingtalk"
	name: string
	app_key: string
	app_secret: string
}

// ERP服务端源规格
#ErpServerSourceSpec: {
	kind: "erp_server"
	bind_host?: string & >= ""
	port?: int & >=1 & <=65535
}

// ERP客户端源规格
#ErpClientSourceSpec: {
	kind: "erp_client"
	name: string
	ws_url: string
}

// 依赖规格
#DependencySpec: {
	name: string
	value?: _
	factory?: string
}

// 对等端健康检查规格
#PeerHealthSpec: {
	name: string
	host: string
	health_port?: int & >=1 & <=65535
	restart_command?: string & >= ""
}

// 健康监控配置规格
#HealthMonitorConfigSpec: {
	enabled?: bool
	self_node_id?: string & >= ""
	health_port?: int & >=1 & <=65535
	phi_threshold?: float & >=0
	check_interval?: float & >0
	peers?: [...#PeerHealthSpec]
}

// ---------- 支柱配置 ----------

// 主题路由支柱配置
#TopicRouterPillarConfig: {
	enabled?: bool
}

// 限流支柱配置
#RateLimitPillarConfig: {
	max_per_minute?: int & >=0
}

// 支柱配置
#PillarsConfig: {
	topic_router?: #TopicRouterPillarConfig
	rate_limit?: #RateLimitPillarConfig
}

// ---------- 规则规格 ----------

// 关键词规则
#KeywordRuleSpec: {
	kind: "keyword"
	keywords: [...string]
	case_sensitive?: bool
}

// 正则规则
#RegexRuleSpec: {
	kind: "regex"
	pattern: string
	case_sensitive?: bool
}

// 消息类型规则
#MsgKindRuleSpec: {
	kind: "msg_kind"
	kinds: [...MsgKind]
}

// 源规则
#SourceRuleSpec: {
	kind: "source"
	source_kind?: string
	source_names?: [...string]
}

// 类型规则
#TypeRuleSpec: {
	kind: "type"
	pattern: string
}

// 全部/任意规则
#CompositeRuleSpec: {
	kind: "all" | "any"
	rules: [...#RuleSpec]
}

// 规则规格 - 支持多种规则类型的统一定义
// keyword: 需要 keywords
// regex: 需要 pattern
// msg_kind: 需要 kinds
// source: 需要 source_kind 或 source_names
// type: 需要 pattern
// all/any: 需要 rules
#RuleSpec: {
	kind: RuleKind

	// 根据 kind 不同，需要提供不同的字段
	keywords?: [...string]
	pattern?: string
	case_sensitive?: bool
	kinds?: [...MsgKind]
	source_kind?: string
	source_names?: [...string]
	rules?: [...#RuleSpec]
}

// ---------- 应用配置 ----------

AppConfig: {
	peers: [...#BotPeerSpec | #ErpPeerSpec]
	sources: [...#DingtalkSourceSpec | #ErpServerSourceSpec | #ErpClientSourceSpec | #TickSourceSpec]
	handlers?: [...string]
	deps?: [...#DependencySpec]
	pillars?: #PillarsConfig
	plugins?: [...string]
	health_monitor?: #HealthMonitorConfigSpec
}

// ---------- 根配置 ----------

RootConfig: {
	app: AppConfig
}
