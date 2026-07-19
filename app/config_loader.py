"""config_loader:从 YAML 装配 App(PR-4 起带 pydantic schema 校验)。

Schema-first 设计:
- 默认走 ``AppConfig.model_validate(raw)``,启动期精确报错(字段路径)。
- ``App(use_yaml_schema_validation=False)`` 时退回 dict 解析,等价 PR-3 行为。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app import App
from app.schemas import (
    AppConfig, BotPeerSpec, DependencySpec, ErpPeerSpec,
    PeerSpec, SourceSpec, PeerHealthSpec, HealthMonitorConfigSpec,
)
from corepkg.contracts.envelope import MsgKind, SourceKind, Target
from corepkg.contracts.rule import (
    AllRule, AnyRule, KeywordRule, MsgKindRule, RegexRule,
    Rule, SourceRule, TypeRule,
)
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.tick import TickSource, TickSpec

# BotInstance / ErpInstance:钉钉 SDK 装好才可 import;这里延迟到 use 时再触发。
def _bot_instance(**kw):
    from adapters.messaging import BotInstance as _BotInstance
    return _BotInstance(**kw)


def _erp_instance(**kw):
    from adapters.messaging import ErpInstance as _ErpInstance
    return _ErpInstance(**kw)


class ConfigLoadError(ValueError):
    """YAML 校验失败的清晰错误,含字段路径。"""

    def __init__(self, path: str, err: ValidationError) -> None:
        lines = [f"配置加载失败: {path}"]
        for e in err.errors():
            loc = ".".join(str(p) for p in e.get("loc", ()))
            lines.append(f"  {loc}: {e.get('msg')} ({e.get('type')})")
        super().__init__("\n".join(lines))


def _rule_from_spec(spec: dict[str, Any]) -> Rule:
    """把 dict 反序列化为 Rule(从 config_loader 旧接口保留,PR-4 不变)。"""
    kind = spec.get("kind")
    if kind == "keyword":
        kws = spec.get("keywords", [])
        return KeywordRule(*kws, case_sensitive=spec.get("case_sensitive", False))
    if kind == "regex":
        return RegexRule(spec["pattern"])
    if kind == "msg_kind":
        kinds = [MsgKind(x) for x in spec["kinds"]]
        return MsgKindRule(*kinds)
    if kind == "source":
        return SourceRule(
            kind=SourceKind(spec["source_kind"]) if "source_kind" in spec else None,
            names=spec.get("source_names"),
        )
    if kind == "type":
        return TypeRule(spec["pattern"])
    if kind == "all":
        return AllRule(*[_rule_from_spec(s) for s in spec["rules"]])
    if kind == "any":
        return AnyRule(*[_rule_from_spec(s) for s in spec["rules"]])
    raise ValueError(f"未知 rule kind: {kind!r}")


def _target_from_spec(spec: dict[str, Any]) -> Target:
    return Target(
        kind=spec["kind"],
        name=spec["name"],
        window=spec.get("window"),
        message_type=spec.get("message_type", "erp.reply"),
    )


def _peer_from_schema(spec: PeerSpec) -> Any:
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
    raise TypeError(f"未处理的 peer spec: {spec!r}")


def _source_from_schema(spec: SourceSpec) -> Any:
    kind = spec.kind
    if kind == "dingtalk":
        return DingtalkStreamSource(
            name=spec.name,
            app_key=spec.app_key,
            app_secret=spec.app_secret,
        )
    if kind == "erp_server":
        return ErpServerSource(bind_host=spec.bind_host, port=spec.port)
    if kind == "erp_client":
        return ErpClientSource(name=spec.name, ws_url=spec.ws_url)
    if kind == "tick":
        ts = TickSource(name=spec.name)
        for t in spec.ticks:
            ts.add_tick(TickSpec(
                id=t.id, at=t.at, env_type=t.env_type,
                text=t.text, content=t.content,
            ))
        return ts
    raise TypeError(f"未处理的 source kind: {kind!r}")


def _install_yaml_pillars(app: App, cfg: AppConfig) -> None:
    """把 yaml ``pillars:`` 配置映射到 app container。
    
    配置策略:
    - topic_router:仅当 yaml 中 enabled=True 时启用;disabled 时卸载默认实例
    - rate_limit:yaml 值覆盖构造函数默认值(保证 YAML 优先)
    """
    tr = cfg.pillars.topic_router
    if not tr.enabled and app.container.topic is not None:
        # 显式禁用 → 卸载默认 topic_router
        app.container.topic = None
    elif tr.enabled and app.container.topic is None:
        # yaml 启用但当前没有 → 安装默认实现(兼容未显式配置的 App)
        from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar as _DefaultTopicRouter
        app.container.install(topic=_DefaultTopicRouter())

    # rate_limit:yaml 给的值会覆盖 App 默认值(即便 yaml 用的是默认 30 也覆盖,保证一致)
    rl = cfg.pillars.rate_limit
    from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
    app.container.install(
        guard=SlidingWindowRateLimiter(max_per_minute=rl.max_per_minute),
    )


def load_yaml_text(path: str) -> dict[str, Any]:
    import yaml
    p = Path(path)
    if not p.exists():
        example = p.with_suffix(".yaml.example")
        raise FileNotFoundError(f"配置文件不存在: {p}\n请参考 {example}")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def load_app_from_yaml(path: str) -> App:
    """从 YAML 装载 App，走 Pydantic 校验路径，启动期精确报错。"""
    raw = load_yaml_text(path)
    app_section = raw.get("app", {})

    app = App()

    try:
        cfg = AppConfig.model_validate(app_section)
    except ValidationError as e:
        raise ConfigLoadError(path, e) from e

    # peers
    for peer_spec in cfg.peers:
        app.register_peer(_peer_from_schema(peer_spec))

    # sources
    for src_spec in cfg.sources:
        app.register_source(_source_from_schema(src_spec))

    # handler modules:动态 import 触发 @handler 副作用
    import importlib
    for mod_name in cfg.handler_modules:
        importlib.import_module(mod_name)

    # deps
    for dep_spec in cfg.deps:
        _register_dep(app, dep_spec)

    # pillars
    _install_yaml_pillars(app, cfg)

    # plugins manifest
    for plugin_path in cfg.plugins:
        from corepkg.crosscutting.plugin import install_plugin, load_plugin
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
        from importlib import import_module
        parts = dep_spec.factory.rpartition(".")
        mod_path, factory_fn = parts[0] or parts[2], parts[2]
        # parts[0] 可能为空字符串(如 "make_order" 无包前缀),此时取 parts[2]
        mod = import_module(mod_path) if mod_path else __import__(factory_fn)
        if mod_path:
            obj = getattr(mod, factory_fn)()
        else:
            obj = mod()
        app.register_dep(**{name: obj})
    else:
        raise ValueError(f"dep {name!r} 必须提供 value 或 factory")


def _install_health_monitor(app: App, cfg: AppConfig) -> None:
    """从 YAML 配置安装健康监控。

    当 YAML 中 health_monitor.enabled=True 时覆盖 App 构造函数中的实例。

    注意:App.__init__ 在 use_health_monitor=True 时已经订阅了 PeerDied。
    EventBus.subscribe 不去重,所以这里用 subscriber_count 判定并跳过重复订阅。
    """
    health_cfg = cfg.health_monitor

    if not health_cfg.enabled:
        return

    from corepkg.runtime.health_monitor import (
        HealthMonitorConfig,
        PeerHealthConfig,
        HealthMonitor,
    )
    from corepkg.runtime.events import PeerDied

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
        on_dead=app._on_peer_dead,
    )

    app._health_monitor = monitor
    # 防御性:仅当 App.__init__ 没订阅时补订阅(通常 use_health_monitor=False
    # 走 YAML 启用,但 use_health_monitor=True 走 YAML 覆盖时已订阅,
    # 此时应跳过避免重复触发 _handle_peer_died_event。)
    if app.bus.subscriber_count(PeerDied) == 0:
        app.bus.subscribe(PeerDied, app._handle_peer_died_event)


__all__ = ["load_app_from_yaml", "load_yaml_text", "ConfigLoadError"]
