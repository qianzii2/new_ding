# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""config_loader: 从 YAML 装配 App, 带 pydantic schema 校验."""

from __future__ import annotations

import importlib
import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance
from adapters.scheduler.tick import TickSource, TickSpec
from app import App
from app.cue_loader import CueValidator
from app.errors import ConfigLoadError
from app.schemas import (
    AppYamlConfig,
    BotPeerSpec,
    CompositeRuleSpec,
    DependencySpec,
    DingtalkSourceSpec,
    ErpClientSourceSpec,
    ErpPeerSpec,
    ErpServerSourceSpec,
    KeywordRuleSpec,
    MsgKindRuleSpec,
    PeerSpec,
    PrologRuleSpec,
    RegexRuleSpec,
    RootConfig,
    RuleSpec,
    SourceRuleSpec,
    SourceSpec,
    TargetSpec,
    TickSourceSpec,
    TypeRuleSpec,
)
from corepkg.contracts.envelope import MsgKind, SourceKind, Target
from corepkg.contracts.prolog_adapter import get_prolog_engine
from corepkg.contracts.prolog_rule import PrologRule
from corepkg.contracts.rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    Rule,
    SourceRule,
    TypeRule,
)
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.crosscutting.plugin import install_plugin, load_plugin
from corepkg.runtime.health_monitor import (
    HealthMonitorConfig,
    PeerHealthConfig,
)


def _bot_instance(**kw: Any) -> Any:
    """创建 BotInstance.

    Args:
        **kw: BotInstance 参数.

    Returns:
        BotInstance 实例.
    """
    return BotInstance(**kw)


def _erp_instance(**kw: Any) -> Any:
    """创建 ErpInstance.

    Args:
        **kw: ErpInstance 参数.

    Returns:
        ErpInstance 实例.
    """
    return ErpInstance(**kw)


def _rule_from_spec(spec: RuleSpec) -> Rule | PrologRule:
    """将 :class:`RuleSpec` 反序列化为运行时 Rule 对象.

    历史: 之前签名是 ``dict[str, Any]``, 由 YAML 直接拿到 raw dict 再
    判断 ``spec["pattern"]`` -- 任何字段拼写错误都静默传播. 改为接收
    Pydantic 校验过的 ``RuleSpec`` 实例 (具体子类 KeywordRuleSpec /
    RegexRuleSpec / ...) 之后, ``spec.pattern`` / ``spec.keywords`` 全部
    类型安全, 拼写错误在 model_validate 阶段就抛 ValidationError.

    Args:
        spec: 已经 Pydantic 校验过的 RuleSpec 实例.

    Returns:
        对应的 Rule 实例.

    Raises:
        ValueError: 如果 rule kind 未知 (defense-in-depth, 已由 Pydantic 拦截).
    """
    if isinstance(spec, KeywordRuleSpec):
        return KeywordRule(*spec.keywords, case_sensitive=spec.case_sensitive)
    if isinstance(spec, RegexRuleSpec):
        # RegexRule 用 ``flags`` 而不是 ``case_sensitive: bool`` 接收大小写选项.
        # case_sensitive=True 等价 ``re.compile(pattern)``; False 等价 ``re.IGNORECASE``.
        flags = 0 if spec.case_sensitive else re.IGNORECASE
        return RegexRule(spec.pattern, flags=flags)
    if isinstance(spec, MsgKindRuleSpec):
        return MsgKindRule(*[MsgKind(x) for x in spec.kinds])
    if isinstance(spec, SourceRuleSpec):
        return SourceRule(
            kind=SourceKind(spec.source_kind) if spec.source_kind else None,
            names=spec.source_names,
        )
    if isinstance(spec, TypeRuleSpec):
        return TypeRule(spec.pattern)
    if isinstance(spec, CompositeRuleSpec):
        rules_list: list[Rule] = [_rule_from_spec(s) for s in spec.rules]
        composite: Rule = AllRule(*rules_list) if spec.kind == "all" else AnyRule(*rules_list)
        return composite
    if isinstance(spec, PrologRuleSpec):
        # Prolog 知识规则 (可选依赖)
        from corepkg.contracts.prolog_rule import (
            PrologRule,
        )

        engine = get_prolog_engine()
        prolog_file = spec.file or "business.pl"
        query = spec.query or "matches(X)"
        rule_id = query
        rule = PrologRule(engine, rule_id=rule_id, query=query)
        # 预加载知识库
        engine.load(prolog_file)
        return rule
    msg = f"未知 rule kind: {spec.kind!r}"
    raise ValueError(msg)


def _target_from_spec(spec: TargetSpec | dict[str, Any]) -> Target:
    """把 Pydantic 校验过的 :class:`TargetSpec` 转为运行时 ``Target``.

    历史: 之前签名是 ``dict[str, Any]``, 调用方 ``spec["kind"]`` 拼错时直接 KeyError.
    升级为 ``TargetSpec | dict`` 后:
    - 生产代码用 Pydantic 校验过的 ``TargetSpec`` (字段路径在 model_validate 阶段就报);
    - 测试代码仍然能传 ``dict`` 走兼容路径, 不强制每条测试都包一层 ``model_validate``.

    Args:
        spec: target 规范; Pydantic TargetSpec 或 raw dict.

    Returns:
        对应的 Target 实例.

    Raises:
        KeyError: dict 缺少必需字段 ``kind`` / ``name``.
    """
    if isinstance(spec, TargetSpec):
        return Target(
            kind=spec.kind,
            name=spec.name,
            window=spec.window,
            message_type=spec.message_type or "erp.reply",
        )
    # dict 兼容路径, 用于测试与历史 caller.
    return Target(
        kind=spec["kind"],
        name=spec["name"],
        window=spec.get("window"),
        message_type=spec.get("message_type", "erp.reply"),
    )


def _peer_from_schema(spec: PeerSpec) -> Any:
    """把 PeerSpec 反序列化为 Peer 实例.

    Args:
        spec: peer 规范.

    Returns:
        对应的 Peer 实例.

    Raises:
        TypeError: 如果 peer spec 类型未知.
    """
    if isinstance(spec, BotPeerSpec):
        return _bot_instance(
            name=spec.name,
            app_key=spec.app_key,
            app_secret=spec.app_secret,
            robot_code=spec.robot_code,
            conversation_windows=spec.conversation_windows,
            webhooks=spec.webhooks,
            default_window=spec.default_window,
            card_templates=spec.card_templates,
            ding_rate_limit=spec.ding_rate_limit,
            private_chat_enabled=spec.private_chat_enabled,
            enable_recall=spec.enable_recall,
            enable_card_update=spec.enable_card_update,
            enable_file_download=spec.enable_file_download,
            download_dir=spec.download_dir,
        )
    if isinstance(spec, ErpPeerSpec):
        return _erp_instance(
            name=spec.name,
            ws_url=spec.ws_url,
            default_message_type=spec.default_message_type,
        )
    msg = f"未处理的 peer spec: {spec!r}"
    raise TypeError(msg)


def _source_from_schema(spec: SourceSpec) -> Any:
    """将 SourceSpec 转换为 Source 实例.

    Args:
        spec: Source spec.

    Returns:
        对应的 Source 实例.

    Raises:
        TypeError: 如果 source kind 未知.
    """
    kind = spec.kind
    if kind == "dingtalk":
        if not isinstance(spec, DingtalkSourceSpec):
            msg = f"期望 DingtalkSourceSpec,实际为 {type(spec).__name__}"
            raise TypeError(msg)
        return DingtalkStreamSource(
            name=spec.name,
            app_key=spec.app_key,
            app_secret=spec.app_secret,
        )
    if kind == "erp_server":
        if not isinstance(spec, ErpServerSourceSpec):
            msg = f"期望 ErpServerSourceSpec,实际为 {type(spec).__name__}"
            raise TypeError(msg)
        return ErpServerSource(bind_host=spec.bind_host, port=spec.port)
    if kind == "erp_client":
        if not isinstance(spec, ErpClientSourceSpec):
            msg = f"期望 ErpClientSourceSpec,实际为 {type(spec).__name__}"
            raise TypeError(msg)
        return ErpClientSource(name=spec.name, ws_url=spec.ws_url)
    if kind == "tick":
        if not isinstance(spec, TickSourceSpec):
            msg = f"期望 TickSourceSpec,实际为 {type(spec).__name__}"
            raise TypeError(msg)
        ts = TickSource(name=spec.name)
        for t in spec.ticks:
            ts.add_tick(
                TickSpec(
                    id=t.id,
                    at=t.at,
                    env_type=t.env_type,
                    text=t.text,
                    content=t.content,
                ),
            )
        return ts
    msg = f"未处理的 source kind: {kind!r}"
    raise TypeError(msg)


def _install_yaml_pillars(app: App, cfg: AppYamlConfig) -> None:
    """将 YAML 的 pillars 配置映射到 app container.

    与 topic_router 的语义对称: **只有 "App 尚未装对应 pillar" 时才装**.
    之前实现里 rate_limit 不论 yaml 给什么都会强制覆盖, 导致
    ``App(use_rate_limit=False)`` + YAML 显式声明的 ``use_rate_limit=false``
    都被悄悄无视.现在行为对称:

    - YAML ``pillars.rate_limit.enabled=False`` (或省略) → 保留 App 默认;
    - YAML ``pillars.topic_router.enabled=False`` + App 默认装了 → 卸载;
    - YAML 想装新实现 → 在 ``App.use_rate_limit=False`` 时被 ``guard is None``
      保护, 不再被覆盖.

    Args:
        app: App 实例.
        cfg: App 配置.
    """
    # topic_router 一直保留原有行为 (有显式 enabled 字段).
    # 注意: 卸载走 Container.uninstall 的对称 API, 而不是 ``container.topic = None``;
    # 戳属性会绕过未来 Container.__setattr__ 上的 invariant / audit 副作用 hook.
    tr = cfg.pillars.topic_router
    if not tr.enabled and app.container.topic is not None:
        app.container.uninstall("topic")
    elif tr.enabled and app.container.topic is None:
        app.container.install(topic=TopicRouterPillar())

    # rate_limit 策略: 与 topic 对称; 已装则不替换实例, 但走 apply_config
    # 让 yaml 仍能调整阈值.
    # 使用 hasattr 检查 apply_config 支持(GuardPillar 协议可选方法),
    # 避免 isinstance 耦合具体实现类型.
    rl = cfg.pillars.rate_limit
    if app.container.guard is None:
        app.container.install(
            guard=SlidingWindowRateLimiter(max_per_minute=rl.max_per_minute),
        )
    elif hasattr(app.container.guard, "apply_config"):
        # 通过协议方法配置,自定义 GuardPillar 不在此 mutate,
        # 因为其字段形态不固定.
        app.container.guard.apply_config(max_per_minute=rl.max_per_minute)


_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env(value: Any, *, field_path: str = "") -> Any:
    """递归展开配置字符串中的环境变量, 缺失时报告准确字段路径.

    Returns:
        任意值 (str 会被展开, dict/list 递归处理, 其他类型原样返回).
    """
    if isinstance(value, dict):
        return {
            key: _expand_env(item, field_path=f"{field_path}.{key}" if field_path else str(key))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _expand_env(item, field_path=f"{field_path}.{index}")
            for index, item in enumerate(value)
        ]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in os.environ:
            msg = f"配置字段 {field_path or '<root>'} 引用了缺失的环境变量 {name}"
            raise ValueError(msg)
        return os.environ[name]

    return _ENV_PATTERN.sub(replace, value)


def load_yaml_text(path: str) -> dict[str, Any]:
    """读取 YAML 并递归展开 ``${ENV_VAR}``.

    Returns:
        解析后的根 dict.

    Raises:
        FileNotFoundError: 配置文件不存在.
        TypeError: 根节点不是映射.
    """
    p = Path(path)
    if not p.exists():
        example = p.with_suffix(".yaml.example")
        msg = f"配置文件不存在: {p}\n请参考 {example}"
        raise FileNotFoundError(msg)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        msg = f"配置根节点必须是映射: {p}"
        raise TypeError(msg)
    return _expand_env(raw)


def _handlers_from_reference(reference: str) -> tuple[Any, ...]:
    """解析 ``module:object``, 或读取模块显式导出的 ``HANDLERS``.

    合并自旧的 ``_handlers_from_module``: 没有 ``:object`` 后缀时, 视为
    ``module.HANDLERS`` 必须显式导出 (list/tuple 非空). 整段语义在过去
    散落到两个函数里, 反复切分后只剩 4 行实质逻辑, 合并后 caller 走单一
    入口.

    Returns:
        解析得到的 handler 实例元组.

    Raises:
        ValueError: module:object 格式但目标对象不存在, 或模块未导出 HANDLERS.
    """
    module_name, separator, object_name = reference.partition(":")
    module = importlib.import_module(module_name)
    if separator:
        try:
            return (getattr(module, object_name),)
        except AttributeError as exc:
            msg = f"handler 引用不存在: {reference!r}; 模块 {module_name!r} 中没有 {object_name!r}"
            raise ValueError(msg) from exc
    exported = getattr(module, "HANDLERS", None)
    if not isinstance(exported, (list, tuple)) or not exported:
        msg = (
            f"handler 模块 {module_name!r} 必须显式导出非空 HANDLERS (list/tuple), "
            f"或使用 module:object 形式 (实际引用: {reference!r})"
        )
        raise ValueError(msg)
    return tuple(exported)


def load_app_from_yaml(path: str, *, use_cue: bool = False) -> App:
    """从 YAML 文件加载 App.

    Args:
        path: YAML 配置文件路径.
        use_cue: 是否启用 CUE 验证 (需要 pip install cue).

    Returns:
        App: 配置的 App 实例.
    """
    raw = load_yaml_text(path)

    # CUE 编译时验证 (可选)
    if use_cue:
        _run_cue_validation(raw, path)

    cfg = _load_and_validate_config(raw, path)
    return _build_app_from_config(cfg, path)


def _run_cue_validation(raw: dict[str, Any], path: str) -> None:
    """执行 CUE 验证 (可选).

    Args:
        raw: 解析后的 YAML 配置.
        path: 配置文件路径.

    Raises:
        ConfigLoadError: CUE 验证失败时抛出.
    """
    cue_validator = CueValidator()
    if cue_validator.is_available():
        result = cue_validator.validate_config(raw)
        if not result.valid:
            errors = [str(e) for e in result.errors]
            raise ConfigLoadError(path, ValueError(f"CUE 验证失败: {errors}"))


def _load_and_validate_config(raw: dict[str, Any], path: str) -> AppYamlConfig:
    """加载并验证配置.

    Args:
        raw: 解析后的 YAML 配置.
        path: 配置文件路径.

    Returns:
        验证后的 AppYamlConfig.

    Raises:
        ConfigLoadError: 配置验证失败时抛出.
    """
    try:
        return RootConfig.model_validate(raw).app
    except ValidationError as e:
        raise ConfigLoadError(path, e) from e


def _build_app_from_config(cfg: AppYamlConfig, path: str) -> App:
    """从 AppYamlConfig 构建 App 实例.

    Args:
        cfg: 验证后的配置.
        path: 配置文件路径 (用于错误报告).

    Returns:
        配置好的 App 实例.

    Raises:
        ConfigLoadError: 注册依赖失败时抛出.
    """
    app = App()

    for peer_spec in cfg.peers:
        peer = _peer_from_schema(peer_spec)
        app.register_peer(peer)
        if isinstance(peer, BotInstance):
            app.deps.setdefault("bot", peer)

    for src_spec in cfg.sources:
        app.register_source(_source_from_schema(src_spec))

    for dep_spec in cfg.deps:
        try:
            _register_dep(app, dep_spec)
        except ValueError as e:
            raise ConfigLoadError(path, e) from e

    for reference in cfg.handlers:
        for handler_obj in _handlers_from_reference(reference):
            app.register_handler(handler_obj)

    app.validate_configuration()

    # pillars
    _install_yaml_pillars(app, cfg)

    # 插件清单
    for plugin_path in cfg.plugins:
        manifest = load_plugin(plugin_path)
        install_plugin(app, manifest)

    # 健康监控配置
    _install_health_monitor(app, cfg)

    return app


def _register_dep(app: App, dep_spec: DependencySpec) -> None:
    """注册单个 dep, 含 strict 校验.

    设计要点(对原实现的彻底修复):
    - factory 必须是完整路径 (含 ``.``): 之前 ``rpartition(".")`` 之后
      ``if not mod_path: mod_path = fn_name`` 这条分支把 "无包前缀" 当作
      "同名模块", 实际等于直接 import 函数名作为模块, 在 ``app.factories``
      这种 ``app.factories.make_order_usecase`` 风格下会失败; 注释里承诺
      的语义与实现脱节.这里直接收紧: **factory 必须含 ``.``**, 否则
      启动期 ``ValueError``, 与 schema-first 原则一致.

    Args:
        app: App 实例.
        dep_spec: DependencySpec (含 name / value / factory).

    Raises:
        ValueError: factory 字符串无包前缀, 或两者均为空.
    """
    name = dep_spec.name
    if dep_spec.value is not None:
        app.register_dep(**{name: dep_spec.value})
        return
    if dep_spec.factory is not None:
        factory_ref = dep_spec.factory
        if "." not in factory_ref:
            msg = (
                f"dep {name!r} 的 factory 必须是完整路径 (含 '.') 例: "
                f"app.factories.make_order_usecase; 实得 {factory_ref!r}"
            )
            raise ValueError(msg)
        mod_path, _, fn_name = factory_ref.rpartition(".")
        mod = importlib.import_module(mod_path)
        obj = getattr(mod, fn_name)()
        app.register_dep(**{name: obj})
        return
    msg = f"dep {name!r} 必须提供 value 或 factory"
    raise ValueError(msg)


def _install_health_monitor(app: App, cfg: AppYamlConfig) -> None:
    """根据 YAML 配置安装健康监控 (走公开 API, 不再戳私有属性).

    替代之前的 ``app._health_monitor = ...; # ruff:ignore[private-member-access]`` 风格;
    现在统一走 ``App.configure_health_monitor(config, peers)``.

    Args:
        app: App 实例.
        cfg: App 配置.
    """
    health_cfg = cfg.health_monitor

    if not health_cfg.enabled:
        return

    monitor_config = HealthMonitorConfig(
        enabled=True,
        self_node_id=health_cfg.self_node_id,
        health_port=health_cfg.health_port,
        phi_threshold=health_cfg.phi_threshold,
        check_interval=health_cfg.check_interval,
    )

    peer_configs = [
        PeerHealthConfig(
            name=p.name,
            host=p.host,
            health_port=p.health_port,
            restart_command=p.restart_command,
        )
        for p in health_cfg.peers
    ]

    app.configure_health_monitor(monitor_config, peer_configs)
    # 注意: configure_health_monitor 内部已处理 "已订阅过则跳过" 的去重,
    # 这里不再用 subscriber_count(PeerDied) == 0 这种 TOCTOU 风格判断.


__all__ = ["ConfigLoadError", "load_app_from_yaml", "load_yaml_text"]
