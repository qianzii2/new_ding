# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""配置加载器 — YAML 文件 + 环境变量覆盖.

优先级: 环境变量 > YAML 文件 > 默认值

用法::

    from configs.loader import load_config
    cfg = load_config("configs/app.yaml")
    for peer in cfg.peers:
        app.register_peer(peer)
"""

from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field

import yaml


@dataclass(frozen=True, kw_only=True)
class PeerConfig:
    """单个 peer 配置."""
    kind: str
    name: str
    app_key: str
    app_secret: str
    robot_code: str = ""
    conversation_windows: dict[str, str] = field(default_factory=dict)
    webhooks: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class SourceConfig:
    """单个 source 配置."""
    kind: str
    name: str
    app_key: str
    app_secret: str


@dataclass(frozen=True, kw_only=True)
class AppConfig:
    """应用配置."""
    peers: list[PeerConfig] = field(default_factory=list)
    sources: list[SourceConfig] = field(default_factory=list)


def load_config(path: str | os.PathLike[str]) -> AppConfig:
    """加载 YAML 配置文件，敏感字段支持环境变量覆盖.

    环境变量映射:
    - DING_APP_KEY       → 覆盖所有 peer/source 的 app_key
    - DING_APP_SECRET    → 覆盖所有 peer/source 的 app_secret
    - DING_ROBOT_CODE    → 覆盖 peer 的 robot_code

    Args:
        path: YAML 配置文件路径.

    Returns:
        AppConfig: 解析后的配置对象.

    Raises:
        FileNotFoundError: 配置文件不存在.
        yaml.YAMLError: YAML 解析失败.
    """
    raw = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8"))
    app_raw = raw.get("app", {}) if isinstance(raw, dict) else {}

    global_app_key = os.environ.get("DING_APP_KEY", "")
    global_app_secret = os.environ.get("DING_APP_SECRET", "")
    global_robot_code = os.environ.get("DING_ROBOT_CODE", "")

    peers: list[PeerConfig] = []
    for p in app_raw.get("peers", []) or []:
        if not isinstance(p, dict):
            continue
        name = p.get("name", "")
        peers.append(PeerConfig(
            kind=p.get("kind", "bot"),
            name=name,
            app_key=global_app_key or os.environ.get(f"DING_{name.upper()}_APP_KEY", p.get("app_key", "")),
            app_secret=global_app_secret or os.environ.get(f"DING_{name.upper()}_APP_SECRET", p.get("app_secret", "")),
            robot_code=global_robot_code or os.environ.get(f"DING_{name.upper()}_ROBOT_CODE", p.get("robot_code", "")),
            conversation_windows=p.get("conversation_windows", {}),
            webhooks=p.get("webhooks", {}),
        ))

    sources: list[SourceConfig] = []
    for s in app_raw.get("sources", []) or []:
        if not isinstance(s, dict):
            continue
        name = s.get("name", "")
        sources.append(SourceConfig(
            kind=s.get("kind", "dingtalk"),
            name=name,
            app_key=global_app_key or os.environ.get(f"DING_{name.upper()}_APP_KEY", s.get("app_key", "")),
            app_secret=global_app_secret or os.environ.get(f"DING_{name.upper()}_APP_SECRET", s.get("app_secret", "")),
        ))

    return AppConfig(peers=peers, sources=sources)


__all__ = ["AppConfig", "PeerConfig", "SourceConfig", "load_config"]