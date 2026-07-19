"""Pydantic 配置 schema - PR-4 Schema-first 配置加载。

启动期报错必须含字段路径(``peers.0.app_key: Field required``)。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


# ---------- Peers ----------

class BotPeerSpec(BaseModel):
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
    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp"]
    name: str
    ws_url: str
    default_message_type: str = "erp.reply"


PeerSpec = Annotated[
    Union[BotPeerSpec, ErpPeerSpec],
    Field(discriminator="kind"),
]


# ---------- Sources ----------

class DingtalkSourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["dingtalk"]
    name: str
    app_key: str
    app_secret: str


class ErpServerSourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_server"]
    bind_host: str = "0.0.0.0"
    port: int = 8765


class ErpClientSourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_client"]
    name: str
    ws_url: str


class TickEntrySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    at: str                                # HH:MM
    env_type: str = "tick.fire"
    text: str = ""
    content: dict[str, Any] = Field(default_factory=dict)


class TickSourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["tick"]
    name: str = "tick"
    ticks: list[TickEntrySpec] = Field(default_factory=list)


SourceSpec = Annotated[
    Union[DingtalkSourceSpec, ErpServerSourceSpec,
          ErpClientSourceSpec, TickSourceSpec],
    Field(discriminator="kind"),
]


# ---------- Dependency ----------

class DependencySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    value: Any = None
    factory: str | None = None


# ---------- Pillars(PR-4 仅实现 topic_router 节点示例) ----------

class TopicRouterPillarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True


class RateLimitPillarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_per_minute: int = 30


class PillarsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic_router: TopicRouterPillarConfig = Field(
        default_factory=TopicRouterPillarConfig,
    )
    rate_limit: RateLimitPillarConfig = Field(
        default_factory=RateLimitPillarConfig,
    )


# ---------- Health Monitor ----------

class PeerHealthSpec(BaseModel):
    """对端健康检查配置"""
    model_config = ConfigDict(extra="forbid")
    name: str  # 对端名称
    host: str  # 对端 IP 或域名
    health_port: int = 8080  # 对端 /health 端口
    restart_command: str = ""  # 节点死亡时执行的重启命令


class HealthMonitorConfigSpec(BaseModel):
    """健康监控总配置"""
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False  # 默认 False，需显式启用
    self_node_id: str = "node"  # 本节点 ID
    health_port: int = 8080  # 本节点暴露的 /health 端口
    phi_threshold: float = 8.0  # φ > 此值判定死亡（默认 8.0 = 99.9999% 置信）
    check_interval: float = 5.0  # 检查间隔（秒）
    peers: list[PeerHealthSpec] = Field(default_factory=list)  # 对端列表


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
    rules: list["RuleSpec"] | None = None

    @model_validator(mode="after")
    def _check_required_fields(self) -> "RuleSpec":
        if self.kind == "keyword" and not self.keywords:
            raise ValueError("keyword rule 需要 keywords 字段")
        if self.kind == "regex" and not self.pattern:
            raise ValueError("regex rule 需要 pattern 字段")
        if self.kind == "msg_kind" and not self.kinds:
            raise ValueError("msg_kind rule 需要 kinds 字段")
        if self.kind in ("all", "any") and not self.rules:
            raise ValueError(f"{self.kind} rule 需要 rules 字段(子规则列表)")
        return self


RuleSpec.model_rebuild()


# ---------- Root ----------

class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    peers: list[PeerSpec] = Field(default_factory=list)
    sources: list[SourceSpec] = Field(default_factory=list)
    handler_modules: list[str] = Field(default_factory=list)
    deps: list[DependencySpec] = Field(default_factory=list)
    pillars: PillarsConfig = Field(default_factory=PillarsConfig)
    # Plugin manifest 路径列表(每个指向一个 JSON 文件)
    plugins: list[str] = Field(default_factory=list)
    # 健康监控配置
    health_monitor: HealthMonitorConfigSpec = Field(
        default_factory=HealthMonitorConfigSpec,
    )


__all__ = [
    "BotPeerSpec",
    "ErpPeerSpec",
    "PeerSpec",
    "DingtalkSourceSpec",
    "ErpServerSourceSpec",
    "ErpClientSourceSpec",
    "TickEntrySpec",
    "TickSourceSpec",
    "SourceSpec",
    "DependencySpec",
    "RuleSpec",
    "TopicRouterPillarConfig",
    "RateLimitPillarConfig",
    "PillarsConfig",
    "PeerHealthSpec",
    "HealthMonitorConfigSpec",
    "AppConfig",
]
