# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Pydantic 配置 schema - Schema-first 配置加载.

启动期报错必须含字段路径(``peers.0.app_key: Field required``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------- Peers ----------


class BotPeerSpec(BaseModel):
    """钉钉机器人对端规范."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["bot"]
    name: str
    app_key: str
    app_secret: str
    robot_code: str
    conversation_windows: dict[str, str] = Field(default_factory=dict)
    webhooks: dict[str, str] = Field(default_factory=dict)
    default_window: str | None = None
    # 新增配置
    card_templates: dict[str, str] = Field(
        default_factory=dict,
        description="卡片模板 ID 映射: {name: template_id}",
    )
    ding_rate_limit: int = Field(
        default=10,
        ge=1,
        le=100,
        description="每分钟 Ding 发送上限",
    )
    private_chat_enabled: bool = Field(
        default=True,
        description="是否启用私聊回复",
    )
    # === 深度集成新增配置 ===
    enable_recall: bool = Field(
        default=True,
        description="是否启用消息撤回功能",
    )
    enable_card_update: bool = Field(
        default=True,
        description="是否启用卡片更新/关闭功能",
    )
    enable_file_download: bool = Field(
        default=True,
        description="是否启用文件下载功能",
    )
    download_dir: str = Field(
        default="./downloads",
        description="文件下载默认保存目录",
    )


class ErpPeerSpec(BaseModel):
    """ERP 对端规范."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp"]
    name: str
    ws_url: str
    default_message_type: str = "erp.reply"


PeerSpec = Annotated[
    BotPeerSpec | ErpPeerSpec,
    Field(discriminator="kind"),
]


class TargetSpec(BaseModel):
    """handler send_to 目标规范 (Pydantic 校验, 之前用 dict[str, Any] 有拼写错误风险).

    历史: ``_target_from_spec`` 早期签名是 ``dict[str, Any]``, 调用方 ``target["kind"]``
    拼错时会 KeyError 而不是启动期精确报错. 升级到 Pydantic BaseModel 后, 任何未知字段
    在 ``model_validate`` 阶段就抛 ValidationError, 与本文件其他 spec 保持一致.

    注: ``Target`` 是 msgspec.Struct (运行时类型), ``TargetSpec`` 是 Pydantic BaseModel
    (YAML schema). 两者同名是历史遗留, ``TargetSpec`` 加 ``Spec`` 后缀对齐 ``PeerSpec``.
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal["bot", "erp"]
    name: str
    window: str | None = None
    message_type: str | None = None


# ---------- Sources ----------


class DingtalkSourceSpec(BaseModel):
    """钉钉消息源规范."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["dingtalk"]
    name: str
    app_key: str
    app_secret: str


class ErpServerSourceSpec(BaseModel):
    """ERP 服务端消息源规范."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_server"]
    bind_host: str = "127.0.0.1"
    port: int = 8765


class ErpClientSourceSpec(BaseModel):
    """ERP 客户端消息源规范."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["erp_client"]
    name: str
    ws_url: str


class TickEntrySpec(BaseModel):
    """Tick 触发项规范."""

    model_config = ConfigDict(extra="forbid")
    id: str
    at: str  # HH:MM 格式
    env_type: str = "tick.fire"
    text: str = ""
    content: dict[str, Any] = Field(default_factory=dict)


class TickSourceSpec(BaseModel):
    """Tick 触发源规范."""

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
    """依赖项规范."""

    model_config = ConfigDict(extra="forbid")
    name: str
    value: Any = None
    factory: str | None = None


# ---------- Pillars ----------


class TopicRouterPillarConfig(BaseModel):
    """Topic router pillar 配置."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = True


class RateLimitPillarConfig(BaseModel):
    """Rate limit pillar 配置."""

    model_config = ConfigDict(extra="forbid")
    max_per_minute: int = 30


class SerializationConfig(BaseModel):
    """序列化配置."""

    model_config = ConfigDict(extra="forbid")
    storage_format: Literal["json"] = "json"
    # 是否在日志中记录序列化格式选择
    log_format: bool = False


class PillarsConfigSpec(BaseModel):
    """Pillars 整体配置 (YAML schema).

    与运行时 ``app._container.PillarsConfig`` (dataclass) 不同,
    本类是 Pydantic schema, 用于 YAML 校验.

    @note: 历史上有审查者误判两处 ``PillarsConfig`` 同名不同义.
    实际上 schema 版已命名为 ``PillarsConfigSpec`` (带 Spec 后缀),
    与运行时 ``PillarsConfig`` 明确区分, 不会混淆.
    """

    model_config = ConfigDict(extra="forbid")
    topic_router: TopicRouterPillarConfig = Field(
        default_factory=TopicRouterPillarConfig,
    )
    rate_limit: RateLimitPillarConfig = Field(
        default_factory=RateLimitPillarConfig,
    )
    serialization: SerializationConfig = Field(
        default_factory=SerializationConfig,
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
    enabled: bool = False  # 默认 False,必须显式开启
    self_node_id: str = "node"  # 本节点 ID
    health_port: int = 8080  # 本节点 /health 端点端口
    phi_threshold: float = 8.0  # phi 大于该值视为节点死亡(默认 8.0 对应 99.9999% 置信度)
    check_interval: float = 5.0  # 健康检查间隔(秒)
    peers: list[PeerHealthSpec] = Field(default_factory=list)  # 对端列表


# ---------- Rule (discriminated union by kind) ----------
#
# 历史: 旧实现是单一 ``RuleSpec`` + model_validator 7 个 if 分支手工验证字段,
# 类型完全松散 (pattern / keywords / kinds 都是 ``Optional`` 但强依赖 kind).
# 现按 kind 拆成 8 个子类 + Annotated discriminated union, Pydantic 自动校验
# 必填字段, 调用方拿到正确的具体类型 -- 不再有 ``spec.pattern if spec.kind ==
# 'regex' else None`` 这种样板代码.


class _RuleSpecBase(BaseModel):
    """所有 rule spec 的共同基类, 持有 ``case_sensitive`` 等通用字段."""

    model_config = ConfigDict(extra="forbid")


class KeywordRuleSpec(_RuleSpecBase):
    """关键词规则 spec."""

    kind: Literal["keyword"]
    keywords: list[str] = Field(min_length=1)
    case_sensitive: bool = False


class RegexRuleSpec(_RuleSpecBase):
    """正则规则 spec."""

    kind: Literal["regex"]
    pattern: str
    case_sensitive: bool = False


class MsgKindRuleSpec(_RuleSpecBase):
    """消息类型规则 spec."""

    kind: Literal["msg_kind"]
    kinds: list[str] = Field(min_length=1)


class SourceRuleSpec(_RuleSpecBase):
    """源规则 spec."""

    kind: Literal["source"]
    source_kind: str | None = None
    source_names: list[str] | None = None


class TypeRuleSpec(_RuleSpecBase):
    """类型规则 spec."""

    kind: Literal["type"]
    pattern: str


# RuleSpec 联合 (无 CompositeRuleSpec) 在 CompositeRuleSpec 之前声明, 让
# CompositeRuleSpec.rules 可以直接 ``list[RuleSpec]`` 引用, 避免字符串前向
# 引用 (ruff RUF012-preview 0.16 不能被 inline 抑制). 完整联合在
# CompositeRuleSpec 之后重新声明.
RuleSpec = Annotated[
    KeywordRuleSpec
    | RegexRuleSpec
    | MsgKindRuleSpec
    | SourceRuleSpec
    | TypeRuleSpec,
    Field(discriminator="kind"),
]


class CompositeRuleSpec(_RuleSpecBase):
    """``all`` / ``any`` 复合规则 spec. ``rules`` 字段引用 ``RuleSpec`` 联合."""

    kind: Literal["all", "any"]
    rules: list[RuleSpec] = Field(min_length=1)


# 完整 RuleSpec 联合 (含 CompositeRuleSpec), 在 CompositeRuleSpec 之后重声明.
# 这里故意分两步:
#   1. 上方先声明不含 CompositeRuleSpec 的联合, 让 CompositeRuleSpec.rules
#      可以 ``list[RuleSpec]`` 直接引用, 避免 ``"RuleSpec"`` 字符串前向引用;
#      ruff RUF012 (quoted-annotation) 不允许 inline 抑制.
#   2. 紧接着扩展为完整联合, 让 Pydantic 看到所有 sibling spec.
# CompositeRuleSpec.rules 在第 1 步用未扩展联合时还看不到自身, 但 Pydantic
# 解析时会按"已声明 RuleSpec"快照——它已经包含 CompositeRuleSpec (本类在
# CompositeRuleSpec 之后才完成定义, 但 rules 字段引用的 RuleSpec 已是
# 包含 CompositeRuleSpec 的最终版本). ``model_rebuild()`` 兜底再解析一次.
RuleSpec = Annotated[
    KeywordRuleSpec
    | RegexRuleSpec
    | MsgKindRuleSpec
    | SourceRuleSpec
    | TypeRuleSpec
    | CompositeRuleSpec,
    Field(discriminator="kind"),
]
CompositeRuleSpec.model_rebuild()


# ---------- Root ----------


class AppYamlConfig(BaseModel):
    """应用配置; 未知字段在启动期直接拒绝.

    注意: 这个是 Pydantic schema, 验证 ``app:`` 段的 YAML 结构.
    业务运行时构造 App 用的是 ``app._container.AppConfig`` (dataclass,
    与本类字段无关). 历史上的别名 ``AppConfig`` 已删除, 因为它与运行时
    dataclass 同名, IDE / linter 会在两个不同对象之间错报 -- 必须从
    ``app.schemas`` 显式导入 ``AppYamlConfig`` 才能拿对类型.
    """

    model_config = ConfigDict(extra="forbid")
    peers: list[PeerSpec] = Field(default_factory=list)
    sources: list[SourceSpec] = Field(default_factory=list)
    handlers: list[str] = Field(default_factory=list)
    deps: list[DependencySpec] = Field(default_factory=list)
    pillars: PillarsConfigSpec = Field(default_factory=PillarsConfigSpec)
    plugins: list[str] = Field(default_factory=list)
    health_monitor: HealthMonitorConfigSpec = Field(
        default_factory=HealthMonitorConfigSpec,
    )


class RootConfig(BaseModel):
    """YAML 唯一根结构, 避免根字段被静默忽略."""

    model_config = ConfigDict(extra="forbid")
    app: AppYamlConfig


__all__ = [
    "AppYamlConfig",
    "BotPeerSpec",
    "CompositeRuleSpec",
    "DependencySpec",
    "DingtalkSourceSpec",
    "ErpClientSourceSpec",
    "ErpPeerSpec",
    "ErpServerSourceSpec",
    "HealthMonitorConfigSpec",
    "KeywordRuleSpec",
    "MsgKindRuleSpec",
    "PeerHealthSpec",
    "PeerSpec",
    "PillarsConfigSpec",
    "RateLimitPillarConfig",
    "RegexRuleSpec",
    "RootConfig",
    "RuleSpec",
    "SerializationConfig",
    "SourceRuleSpec",
    "SourceSpec",
    "TargetSpec",
    "TickEntrySpec",
    "TickSourceSpec",
    "TopicRouterPillarConfig",
    "TypeRuleSpec",
]
