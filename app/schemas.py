# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Pydantic 配置 schema - Schema-first 配置加载.

启动期报错必须含字段路径(``peers.0.app_key: Field required``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------- Peers ----------


class BotPeerSpec(BaseModel):
    """Bot peer specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["bot"]
    name: str
    app_key: str
    app_secret: str
    robot_code: str
    conversation_windows: dict[str, str] = Field(default_factory=dict)
    webhooks: dict[str, str] = Field(default_factory=dict)
    default_window: str | None = None


class ErpPeerSpec(BaseModel):
    """ERP peer specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp"]
    name: str
    ws_url: str
    default_message_type: str = "erp.reply"


PeerSpec = Annotated[
    BotPeerSpec | ErpPeerSpec,
    Field(discriminator="kind"),
]


# ---------- Sources ----------


class DingtalkSourceSpec(BaseModel):
    """DingTalk source specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["dingtalk"]
    name: str
    app_key: str
    app_secret: str


class ErpServerSourceSpec(BaseModel):
    """ERP server source specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_server"]
    bind_host: str = "127.0.0.1"
    port: int = 8765


class ErpClientSourceSpec(BaseModel):
    """ERP client source specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_client"]
    name: str
    ws_url: str


class TickEntrySpec(BaseModel):
    """Tick entry specification."""

    model_config = ConfigDict(extra="forbid")
    id: str
    at: str  # HH:MM
    env_type: str = "tick.fire"
    text: str = ""
    content: dict[str, Any] = Field(default_factory=dict)


class TickSourceSpec(BaseModel):
    """Tick source specification."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["tick"]
    name: str = "tick"
    ticks: list[TickEntrySpec] = Field(default_factory=list)


SourceSpec = Annotated[
    DingtalkSourceSpec | ErpServerSourceSpec | ErpClientSourceSpec | TickSourceSpec,
    Field(discriminator="kind"),
]


# ---------- Dependency ----------


class DependencySpec(BaseModel):
    """Dependency specification."""

    model_config = ConfigDict(extra="forbid")
    name: str
    value: Any = None
    factory: str | None = None


# ---------- Pillars ----------


class TopicRouterPillarConfig(BaseModel):
    """Topic router pillar config."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = True


class RateLimitPillarConfig(BaseModel):
    """Rate limit pillar config."""

    model_config = ConfigDict(extra="forbid")
    max_per_minute: int = 30


class PillarsConfig(BaseModel):
    """Pillars configuration."""

    model_config = ConfigDict(extra="forbid")
    topic_router: TopicRouterPillarConfig = Field(
        default_factory=TopicRouterPillarConfig,
    )
    rate_limit: RateLimitPillarConfig = Field(
        default_factory=RateLimitPillarConfig,
    )


# ---------- Health Monitor ----------


class PeerHealthSpec(BaseModel):
    """对端健康检查配置."""

    model_config = ConfigDict(extra="forbid")
    name: str  # 对端名称
    host: str  # 对端 IP 或域名
    health_port: int = 8080  # 对端 /health 端口
    restart_command: str = ""  # 节点死亡时执行的重启命令


class HealthMonitorConfigSpec(BaseModel):
    """健康监控总配置."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False  # default False, must be explicitly enabled
    self_node_id: str = "node"  # this node's ID
    health_port: int = 8080  # port for /health endpoint on this node
    phi_threshold: float = 8.0  # phi > this value means dead (default 8.0 = 99.9999% confidence)
    check_interval: float = 5.0  # check interval in seconds
    peers: list[PeerHealthSpec] = Field(default_factory=list)  # peer list


# ---------- Rule(Rule 的 discriminated union 用 model_validator 简化) ----------


class RuleSpec(BaseModel):
    """Rule discriminated union on ``kind``.

    不同 kind 对应不同字段;本 spec 用 model_validator 检查必填字段组合。
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal["keyword", "regex", "msg_kind", "source", "type", "all", "any"]
    keywords: list[str] | None = None
    pattern: str | None = None
    case_sensitive: bool = False
    kinds: list[str] | None = None
    source_kind: str | None = None
    source_names: list[str] | None = None
    rules: list[RuleSpec] | None = None

    @model_validator(mode="after")
    def _check_required_fields(self) -> RuleSpec:
        if self.kind == "keyword" and not self.keywords:
            msg = "keyword rule 需要 keywords 字段"
            raise ValueError(msg)
        if self.kind == "regex" and not self.pattern:
            msg = "regex rule 需要 pattern 字段"
            raise ValueError(msg)
        if self.kind == "msg_kind" and not self.kinds:
            msg = "msg_kind rule 需要 kinds 字段"
            raise ValueError(msg)
        if self.kind in {"all", "any"} and not self.rules:
            msg = f"{self.kind} rule 需要 rules 字段(子规则列表)"
            raise ValueError(msg)
        return self


RuleSpec.model_rebuild()


# ---------- Root ----------


class AppConfig(BaseModel):
    """应用配置；未知字段在启动期直接拒绝。"""

    model_config = ConfigDict(extra="forbid")
    peers: list[PeerSpec] = Field(default_factory=list)
    sources: list[SourceSpec] = Field(default_factory=list)
    handlers: list[str] = Field(default_factory=list)
    deps: list[DependencySpec] = Field(default_factory=list)
    pillars: PillarsConfig = Field(default_factory=PillarsConfig)
    plugins: list[str] = Field(default_factory=list)
    health_monitor: HealthMonitorConfigSpec = Field(
        default_factory=HealthMonitorConfigSpec,
    )


class RootConfig(BaseModel):
    """YAML 唯一根结构，避免根字段被静默忽略."""

    model_config = ConfigDict(extra="forbid")
    app: AppConfig


__all__ = [
    "AppConfig",
    "BotPeerSpec",
    "DependencySpec",
    "DingtalkSourceSpec",
    "ErpClientSourceSpec",
    "ErpPeerSpec",
    "ErpServerSourceSpec",
    "HealthMonitorConfigSpec",
    "PeerHealthSpec",
    "PeerSpec",
    "PillarsConfig",
    "RateLimitPillarConfig",
    "RootConfig",
    "RuleSpec",
    "SourceSpec",
    "TickEntrySpec",
    "TickSourceSpec",
    "TopicRouterPillarConfig",
]
