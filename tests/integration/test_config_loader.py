# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""配置加载器测试: YAML 加载 + 环境变量覆盖 + 回退逻辑.

覆盖应测项: K001-K004, L001-L003

测试策略:
- 使用 tmp_path 创建临时 YAML 文件
- monkeypatch 环境变量
- 正向断言: 配置正确解析，环境变量覆盖生效
- 反向断言: 空 YAML、无效 YAML、缺少键
"""

from __future__ import annotations

import os
import pathlib
from typing import Any

import pytest
import yaml

from configs.loader import AppConfig, PeerConfig, SourceConfig, load_config


# ---- 工具 ----

def _write_yaml(tmp: pathlib.Path, content: dict[str, Any]) -> pathlib.Path:
    """写入临时 YAML 文件."""
    p = tmp / "app.yaml"
    p.write_text(yaml.dump(content), encoding="utf-8")
    return p


def _make_valid_yaml() -> dict[str, Any]:
    return {
        "app": {
            "peers": [
                {
                    "kind": "bot",
                    "name": "order_bot",
                    "app_key": "key-from-yaml",
                    "app_secret": "secret-from-yaml",
                    "robot_code": "robot-001",
                    "conversation_windows": {"default": "oc_xxx"},
                    "webhooks": {"default": "https://example.com/webhook"},
                }
            ],
            "sources": [
                {
                    "kind": "dingtalk",
                    "name": "order_bot",
                    "app_key": "src-key-from-yaml",
                    "app_secret": "src-secret-from-yaml",
                }
            ],
        }
    }


class TestLoadConfig:
    """配置加载: 正常路径."""

    def test_load_valid_yaml(self, tmp_path: pathlib.Path) -> None:
        """加载合法 YAML 返回正确 AppConfig."""
        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert len(cfg.peers) == 1
        assert len(cfg.sources) == 1

        peer = cfg.peers[0]
        assert peer.kind == "bot"
        assert peer.name == "order_bot"
        assert peer.app_key == "key-from-yaml"
        assert peer.app_secret == "secret-from-yaml"
        assert peer.robot_code == "robot-001"
        assert peer.conversation_windows == {"default": "oc_xxx"}
        assert peer.webhooks == {"default": "https://example.com/webhook"}
        # 反向断言: 敏感字段不应为空
        assert peer.app_key != ""
        assert peer.app_secret != ""
        assert peer.robot_code != ""

        src = cfg.sources[0]
        assert src.kind == "dingtalk"
        assert src.name == "order_bot"
        assert src.app_key == "src-key-from-yaml"
        assert src.app_secret == "src-secret-from-yaml"

    def test_peer_config_is_frozen(self, tmp_path: pathlib.Path) -> None:
        """PeerConfig 是 frozen dataclass."""
        cfg = PeerConfig(
            kind="bot", name="test", app_key="k", app_secret="s",
        )
        with pytest.raises(AttributeError):  # frozen dataclass 拒绝赋值
            cfg.app_key = "modified"  # type: ignore[misc]

    def test_app_config_dataclass(self) -> None:
        """AppConfig 可以直接构造."""
        cfg = AppConfig(
            peers=[PeerConfig(kind="bot", name="p1", app_key="k1", app_secret="s1")],
            sources=[],
        )
        assert len(cfg.peers) == 1
        assert len(cfg.sources) == 0


class TestEnvVarOverride:
    """环境变量覆盖."""

    def test_global_app_key_overrides_all(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """DING_APP_KEY 覆盖所有 peer 和 source 的 app_key."""
        monkeypatch.setenv("DING_APP_KEY", "global-key")
        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert cfg.peers[0].app_key == "global-key"
        assert cfg.sources[0].app_key == "global-key"
        # 反向断言: 覆盖后的值不是 YAML 原始值
        assert cfg.peers[0].app_key != "key-from-yaml"

    def test_global_app_secret_overrides_all(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """DING_APP_SECRET 覆盖所有."""
        monkeypatch.setenv("DING_APP_SECRET", "global-secret")
        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert cfg.peers[0].app_secret == "global-secret"
        assert cfg.sources[0].app_secret == "global-secret"

    def test_per_peer_env_var_overrides(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """DING_ORDER_BOT_APP_KEY 仅覆盖该 peer，不影响其他 peer/source."""
        monkeypatch.setenv("DING_ORDER_BOT_APP_KEY", "per-bot-key")
        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert cfg.peers[0].app_key == "per-bot-key"
        # source 也是 "order_bot" 名，所以也被覆盖（设计如此：同名的 peer 和 source 共享环境变量）
        assert cfg.sources[0].app_key == "per-bot-key"

    def test_global_overrides_per_peer(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """全局环境变量优先级高于 per-peer 环境变量."""
        monkeypatch.setenv("DING_APP_KEY", "global-key")
        monkeypatch.setenv("DING_ORDER_BOT_APP_KEY", "per-bot-key")
        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert cfg.peers[0].app_key == "global-key", "全局变量应优先"
        # 反向断言: per-peer 环境变量被忽略
        assert cfg.peers[0].app_key != "per-bot-key"

    def test_env_var_not_set_uses_yaml(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """环境变量未设置时使用 YAML 值."""
        # 确保环境变量未设置（使用 monkeypatch 隔离）
        for key in list(os.environ):
            if key.startswith("DING_"):
                monkeypatch.delenv(key, raising=False)

        p = _write_yaml(tmp_path, _make_valid_yaml())
        cfg = load_config(str(p))

        assert cfg.peers[0].app_key == "key-from-yaml"
        # 反向断言: 不是空字符串
        assert cfg.peers[0].app_key != ""


class TestConfigBoundary:
    """配置加载边界值."""

    def test_empty_yaml(self, tmp_path: pathlib.Path) -> None:
        """空 YAML 返回空 AppConfig."""
        p = _write_yaml(tmp_path, {})
        cfg = load_config(str(p))

        assert len(cfg.peers) == 0
        assert len(cfg.sources) == 0

    def test_missing_app_key(self, tmp_path: pathlib.Path) -> None:
        """缺少 app 键的 YAML 返回空 AppConfig."""
        p = _write_yaml(tmp_path, {"other": "value"})
        cfg = load_config(str(p))

        assert len(cfg.peers) == 0
        assert len(cfg.sources) == 0

    def test_invalid_yaml_syntax(self, tmp_path: pathlib.Path) -> None:
        """无效 YAML 语法抛出异常."""
        p = tmp_path / "bad.yaml"
        p.write_text("invalid: [unclosed", encoding="utf-8")

        with pytest.raises(yaml.YAMLError):
            load_config(str(p))

    def test_file_not_found(self, tmp_path: pathlib.Path) -> None:
        """文件不存在抛出 FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            load_config(str(tmp_path / "nonexistent.yaml"))

    def test_empty_peers_list(self, tmp_path: pathlib.Path) -> None:
        """peers 为空列表."""
        p = _write_yaml(tmp_path, {"app": {"peers": [], "sources": []}})
        cfg = load_config(str(p))

        assert len(cfg.peers) == 0
        assert len(cfg.sources) == 0

    def test_peers_is_none(self, tmp_path: pathlib.Path) -> None:
        """peers 为 None 时返回空列表."""
        p = _write_yaml(tmp_path, {"app": {"peers": None, "sources": None}})
        cfg = load_config(str(p))

        assert len(cfg.peers) == 0
        assert len(cfg.sources) == 0

    def test_peer_without_name(self, tmp_path: pathlib.Path) -> None:
        """peer 没有 name 字段时默认为空字符串."""
        p = _write_yaml(tmp_path, {
            "app": {
                "peers": [{"kind": "bot", "app_key": "k", "app_secret": "s"}],
                "sources": [],
            }
        })
        cfg = load_config(str(p))

        assert cfg.peers[0].name == ""

    def test_non_dict_peer_skipped(self, tmp_path: pathlib.Path) -> None:
        """非 dict 类型的 peer 被跳过."""
        p = _write_yaml(tmp_path, {
            "app": {
                "peers": ["not_a_dict", {"kind": "bot", "name": "real", "app_key": "k", "app_secret": "s"}],
                "sources": [],
            }
        })
        cfg = load_config(str(p))

        assert len(cfg.peers) == 1
        assert cfg.peers[0].name == "real"

    def test_multiple_peers(self, tmp_path: pathlib.Path) -> None:
        """多个 peer 正确加载."""
        p = _write_yaml(tmp_path, {
            "app": {
                "peers": [
                    {"kind": "bot", "name": "bot1", "app_key": "k1", "app_secret": "s1"},
                    {"kind": "bot", "name": "bot2", "app_key": "k2", "app_secret": "s2"},
                ],
                "sources": [],
            }
        })
        cfg = load_config(str(p))

        assert len(cfg.peers) == 2
        assert cfg.peers[0].name == "bot1"
        assert cfg.peers[1].name == "bot2"