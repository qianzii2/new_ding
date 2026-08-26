# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""入口: 启动 DingApp.

用法::

    python main.py [--config configs/app.yaml]

配置优先级: 环境变量 > YAML 文件 > 默认值

环境变量:
    DING_APP_KEY       — 全局 app_key 覆盖
    DING_APP_SECRET    — 全局 app_secret 覆盖
    DING_ROBOT_CODE    — 全局 robot_code 覆盖
"""

from __future__ import annotations

import os
import sys

import asyncio

from ding_app import DingApp
from adapters.messaging import BotInstance, DingtalkStreamSource

# 从代码中注册 handler（规则在装饰器中定义，不写 YAML）
from my_handlers import order_query, order_help, order_issue, order_submit_handler


def main() -> None:
    """Main entry point."""
    app = DingApp()

    # ---- 尝试加载 YAML 配置 ----
    config_path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "DING_CONFIG_PATH", "configs/app.yaml",
    )

    peers_loaded = False
    sources_loaded = False

    try:
        from configs.loader import load_config

        cfg = load_config(config_path)
        for peer_cfg in cfg.peers:
            app.register_peer(
                BotInstance(
                    name=peer_cfg.name,
                    app_key=peer_cfg.app_key,
                    app_secret=peer_cfg.app_secret,
                    robot_code=peer_cfg.robot_code,
                    conversation_windows=peer_cfg.conversation_windows,
                    webhooks=peer_cfg.webhooks,
                )
            )
        peers_loaded = bool(cfg.peers)

        for src_cfg in cfg.sources:
            app.register_source(
                DingtalkStreamSource(
                    name=src_cfg.name,
                    app_key=src_cfg.app_key,
                    app_secret=src_cfg.app_secret,
                )
            )
        sources_loaded = bool(cfg.sources)

    except FileNotFoundError:
        print(f"[WARN] 配置文件不存在: {config_path}，使用代码注册")
    except Exception as exc:
        print(f"[WARN] 配置加载失败: {exc}，使用代码注册")

    # ---- 回退：YAML 未加载时使用代码注册 ----
    if not peers_loaded:
        app_key = os.environ.get("DING_APP_KEY", "")
        app_secret = os.environ.get("DING_APP_SECRET", "")
        robot_code = os.environ.get("DING_ROBOT_CODE", "")
        if not app_key or not app_secret or not robot_code:
            msg = (
                "缺少必要环境变量: DING_APP_KEY, DING_APP_SECRET, DING_ROBOT_CODE。"
                "请设置环境变量或提供 configs/app.yaml 配置文件。"
            )
            raise RuntimeError(msg)
        app.register_peer(
            BotInstance(
                name="order_bot",
                app_key=app_key,
                app_secret=app_secret,
                robot_code=robot_code,
                conversation_windows={"default": "oc_xxxxxxxx"},
                webhooks={"default": "https://oapi.dingtalk.com/robot/send?access_token=xxxxxx"},
            )
        )

    if not sources_loaded:
        app.register_source(
            DingtalkStreamSource(
                name="order_bot",
                app_key=os.environ.get("DING_APP_KEY", "YOUR_APP_KEY"),
                app_secret=os.environ.get("DING_APP_SECRET", "YOUR_APP_SECRET"),
            )
        )

    # ---- 注册 Handlers（规则在 @handler 装饰器中定义）----
    app.register_handler(order_query)
    app.register_handler(order_help)
    app.register_handler(order_issue)
    app.register_handler(order_submit_handler)

    asyncio.run(app.run)


if __name__ == "__main__":
    main()