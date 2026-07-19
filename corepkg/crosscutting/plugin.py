"""Plugin manifest(PR-17)。

设计:
- PluginManifest:frozen dataclass,描述一个 plugin(模块名、可信、entry 函数)
- load_plugin(path):从 JSON 文件反序列化 manifest
- install_plugin(app, manifest):根据 trust 级别决定可做的事

信任模型:
- trusted=False(默认):仅 import handler_modules(等同在 yaml 直接写 handler_modules)
- trusted=True:可执行 manifest.entry 指向的 register(app) 函数,可覆盖 pillar

任何 production 部署必须在启动期显式声明 trusted path 白名单。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any

from ..runtime.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class PluginManifest:
    name: str
    version: str
    trusted: bool = False
    entry: str = ""                      # 形如 "my_plugin.handlers:register"
    handler_modules: tuple[str, ...] = ()
    pillar_overrides: dict[str, str] = field(default_factory=dict)
    # pillar_overrides 是字符串,运行时通过 entry 调用 register 获取真实对象

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PluginManifest":
        return cls(
            name=data["name"],
            version=data.get("version", "0.0.0"),
            trusted=bool(data.get("trusted", False)),
            entry=str(data.get("entry", "")),
            handler_modules=tuple(data.get("handler_modules", ())),
            pillar_overrides=dict(data.get("pillar_overrides", {})),
        )


def load_plugin(manifest_path: str | Path) -> PluginManifest:
    """从 JSON / YAML(简化:只支持 JSON)文件读 manifest。

    后续可加 YAML 支持,先用 JSON 满足 v8 范围。
    """
    p = Path(manifest_path)
    if not p.exists():
        raise FileNotFoundError(f"Plugin manifest not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    if "name" not in raw:
        raise ValueError("manifest 必须含 name 字段")
    return PluginManifest.from_dict(raw)


def install_plugin(app: Any, manifest: PluginManifest) -> None:
    """将 plugin 装到 app 上。

    行为表:
    - 不论 trust,handler_modules 都会 import(效果等同 yaml 的 handler_modules)。
      此处实际不做副作用,而是交给 App.install_pillar / config_loader 处理。
    - trusted=True 时,执行 entry 指向的 register(app) 函数,允许覆盖 pillar。
    - trusted=False 时,entry 即使非空也不执行(安全默认)。

    入参 app:duck-typed,需要支持 install_pillar / register_dep 等容器操作。
    本函数不强制 App 类型,以便 plugin 与测试最小桩共存。
    """
    logger.debug(
        "安装 plugin | name=%s | trusted=%s | modules=%d | entry=%s",
        manifest.name, manifest.trusted, len(manifest.handler_modules), manifest.entry,
    )

    # 1. import handler_modules(无副作用,真正 @handler 注册由模块顶层代码完成)
    for mod_name in manifest.handler_modules:
        try:
            import_module(mod_name)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "plugin handler_module 导入失败 | plugin=%s | mod=%s | %s: %s",
                manifest.name, mod_name, type(exc).__name__, exc,
            )
            raise

    # 2. trusted 才执行 entry
    if not manifest.trusted:
        if manifest.entry:
            logger.debug(
                "plugin 未被 trusted,跳过 entry | name=%s | entry=%s",
                manifest.name, manifest.entry,
            )
        return

    if not manifest.entry:
        # trusted=True 但无 entry,仅记录调试,什么都不做
        return

    mod_path, _, attr = manifest.entry.partition(":")
    if not attr:
        attr = "register"
    mod = import_module(mod_path)
    fn = getattr(mod, attr, None)
    if fn is None:
        raise AttributeError(
            f"plugin entry 解析失败 | name={manifest.name} | entry={manifest.entry}",
        )
    fn(app)
    logger.info("plugin trusted entry 已执行 | name=%s | fn=%s", manifest.name, attr)


__all__ = ["PluginManifest", "load_plugin", "install_plugin"]


# Pydantic plugin 配置(schemas.py 给 yaml 用):本文件不直接依赖 pydantic,
# yaml 端走 Pydantic 字段名校验;运行时函数不重复。
