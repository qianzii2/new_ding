# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""config_loader:从 YAML 装配 App,带 pydantic schema 校验。

Schema-first 设计:
- 默认走 ``AppConfig.model_validate(raw)``,启动期精确报错(字段路径)。
"""

from __future__ import annotations

import importlib
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from types import ModuleType

import yaml
from adapters.messaging.tick import TickSource, TickSpec
from pydantic import ValidationError

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance
from app import App
from app.errors import ConfigLoadError
from app.schemas import (
    AppConfig,
    BotPeerSpec,
    DependencySpec,
    DingtalkSourceSpec,
    ErpClientSourceSpec,
    ErpPeerSpec,
    ErpServerSourceSpec,
    PeerSpec,
    RootConfig,
    SourceSpec,
    TickSourceSpec,
)
from corepkg.contracts.envelope import MsgKind, SourceKind, Target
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
from corepkg.runtime.events import PeerDied
from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
)


def _bot_instance(**kw: Any) -> Any:
    """Create BotInstance.

    Args:
        **kw: BotInstance 参数.

    Returns:
        BotInstance 实例.
    """
    return BotInstance(**kw)


def _erp_instance(**kw: Any) -> Any:
    """Create ErpInstance.

    Args:
        **kw: ErpInstance 参数.

    Returns:
        ErpInstance 实例.
    """
    return ErpInstance(**kw)


def _rule_from_spec(spec: dict[str, Any]) -> Rule:
    """Dict to Rule converter.

    Args:
        spec: rule 规范字典.

    Returns:
        对应的 Rule 实例.

    Raises:
        ValueError: 如果 rule kind 未知.
    """
    kind = spec.get("kind")
    match kind:
        case "keyword":
            kws = spec.get("keywords", [])
            rule = KeywordRule(*kws, case_sensitive=spec.get("case_sensitive", False))
        case "regex":
            rule = RegexRule(spec["pattern"])
        case "msg_kind":
            kinds = [MsgKind(x) for x in spec["kinds"]]
            rule = MsgKindRule(*kinds)
        case "source":
            rule = SourceRule(
                kind=SourceKind(spec["source_kind"]) if "source_kind" in spec else None,
                names=spec.get("source_names"),
            )
        case "type":
            rule = TypeRule(spec["pattern"])
        case "all":
            rule = AllRule(*[_rule_from_spec(s) for s in spec["rules"]])
        case "any":
            rule = AnyRule(*[_rule_from_spec(s) for s in spec["rules"]])
        case _:
            msg = f"未知 rule kind: {kind!r}"
            raise ValueError(msg)
    return rule


def _target_from_spec(spec: dict[str, Any]) -> Target:
    """把 dict 反序列化为 Target。.

    Args:
        spec: target 规范字典.

    Returns:
        对应的 Target 实例.
    """
    return Target(
        kind=spec["kind"],
        name=spec["name"],
        window=spec.get("window"),
        message_type=spec.get("message_type", "erp.reply"),
    )


def _peer_from_schema(spec: PeerSpec) -> Any:
    """把 PeerSpec 反序列化为 Peer 实例。.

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
    """Convert SourceSpec to Source instance.

    Args:
        spec: Source spec.

    Returns:
        Corresponding Source instance.

    Raises:
        TypeError: If source kind is unknown.
    """
    kind = spec.kind
    if kind == "dingtalk":
        if not isinstance(spec, DingtalkSourceSpec):
            msg = f"Expected DingtalkSourceSpec, got {type(spec).__name__}"
            raise TypeError(msg)
        return DingtalkStreamSource(
            name=spec.name,
            app_key=spec.app_key,
            app_secret=spec.app_secret,
        )
    if kind == "erp_server":
        if not isinstance(spec, ErpServerSourceSpec):
            msg = f"Expected ErpServerSourceSpec, got {type(spec).__name__}"
            raise TypeError(msg)
        return ErpServerSource(bind_host=spec.bind_host, port=spec.port)
    if kind == "erp_client":
        if not isinstance(spec, ErpClientSourceSpec):
            msg = f"Expected ErpClientSourceSpec, got {type(spec).__name__}"
            raise TypeError(msg)
        return ErpClientSource(name=spec.name, ws_url=spec.ws_url)
    if kind == "tick":
        if not isinstance(spec, TickSourceSpec):
            msg = f"Expected TickSourceSpec, got {type(spec).__name__}"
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


def _install_yaml_pillars(app: App, cfg: AppConfig) -> None:
    """Map YAML pillars config to app container.

    Args:
        app: App instance.
        cfg: App config.
    """
    tr = cfg.pillars.topic_router
    if not tr.enabled and app.container.topic is not None:
        # 显式禁用 → 卸载默认 topic_router
        app.container.topic = None
    elif tr.enabled and app.container.topic is None:
        # yaml 启用但当前没有 → 安装默认实现(兼容未显式配置的 App)
        app.container.install(topic=TopicRouterPillar())

    # rate_limit:yaml 给的值会覆盖 App 默认值(即便 yaml 用的是默认 30 也覆盖,保证一致)
    rl = cfg.pillars.rate_limit
    app.container.install(
        guard=SlidingWindowRateLimiter(max_per_minute=rl.max_per_minute),
    )


_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env(value: Any, *, field_path: str = "") -> Any:
    """递归展开配置字符串中的环境变量，缺失时报告准确字段路径。"""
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
    """读取 YAML 并递归展开 ``${ENV_VAR}``。"""
    p = Path(path)
    if not p.exists():
        example = p.with_suffix(".yaml.example")
        msg = f"配置文件不存在: {p}\n请参考 {example}"
        raise FileNotFoundError(msg)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        msg = f"配置根节点必须是映射: {p}"
        raise ValueError(msg)
    return _expand_env(raw)


def _handlers_from_reference(reference: str) -> tuple[Any, ...]:
    """解析 ``module:object``，或读取模块显式导出的 ``HANDLERS``。"""
    module_name, separator, object_name = reference.partition(":")
    module = importlib.import_module(module_name)
    if separator:
        try:
            return (getattr(module, object_name),)
        except AttributeError as exc:
            msg = f"handler 引用不存在: {reference}"
            raise ValueError(msg) from exc
    return _handlers_from_module(module, reference)


def _handlers_from_module(module: ModuleType, reference: str) -> tuple[Any, ...]:
    exported = getattr(module, "HANDLERS", None)
    if not isinstance(exported, (list, tuple)) or not exported:
        msg = f"handler 模块 {reference!r} 必须显式导出非空 HANDLERS，或使用 module:object"
        raise ValueError(msg)
    return tuple(exported)


def load_app_from_yaml(path: str) -> App:
    """从 YAML 文件加载 App.

    Args:
        path: YAML 配置文件路径.

    Returns:
        App: 配置的 App 实例.

    Raises:
        ConfigLoadError: YAML 验证失败时抛出.
    """
    raw = load_yaml_text(path)
    try:
        cfg = RootConfig.model_validate(raw).app
    except ValidationError as e:
        raise ConfigLoadError(path, e) from e

    app = App()

    for peer_spec in cfg.peers:
        app.register_peer(_peer_from_schema(peer_spec))

    for src_spec in cfg.sources:
        app.register_source(_source_from_schema(src_spec))

    for dep_spec in cfg.deps:
        _register_dep(app, dep_spec)

    for reference in cfg.handlers:
        for handler_obj in _handlers_from_reference(reference):
            app.register_handler(handler_obj)

    app.validate_configuration()

    # pillars
    _install_yaml_pillars(app, cfg)

    # plugins manifest
    for plugin_path in cfg.plugins:
        manifest = load_plugin(plugin_path)
        install_plugin(app, manifest)

    # 健康监控配置
    _install_health_monitor(app, cfg)

    return app


def _register_dep(app: App, dep_spec: DependencySpec) -> None:
    name = dep_spec.name
    if dep_spec.value is not None:
        app.register_dep(**{name: dep_spec.value})
    elif dep_spec.factory is not None:
        parts = dep_spec.factory.rpartition(".")
        mod_path, _, fn_name = parts
        if not mod_path:
            # 没有包前缀的 factory(如 "make_order"),把名字当成模块路径导入。
            mod_path = fn_name
        mod = importlib.import_module(mod_path)
        obj = getattr(mod, fn_name)()
        app.register_dep(**{name: obj})
    else:
        msg = f"dep {name!r} 必须提供 value 或 factory"
        raise ValueError(msg)


def _install_health_monitor(app: App, cfg: AppConfig) -> None:
    """Install health monitor from YAML config.

    Args:
        app: App instance.
        cfg: App config.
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

    monitor = HealthMonitor(
        config=monitor_config,
        peers=peer_configs,
        on_dead=app._on_peer_dead,  # ruff:ignore[private-member-access] - internal API
    )

    app._health_monitor = monitor  # ruff:ignore[private-member-access] - internal API
    # Defensive: subscribe only if App.__init__ hasn't subscribed yet.
    # Normally use_health_monitor=False with YAML enables it,
    # but use_health_monitor=True with YAML already subscribed,
    # so skip to avoid duplicate _handle_peer_died_event triggers.
    if app.bus.subscriber_count(PeerDied) == 0:
        app.bus.subscribe(PeerDied, app._handle_peer_died_event)  # ruff:ignore[private-member-access] - internal API


__all__ = ["ConfigLoadError", "load_app_from_yaml", "load_yaml_text"]
