# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Messaging — 消息收发适配器.

Protocol:
    - MessageChannel (corepkg.runtime.ports)
    - EventStream (corepkg.runtime.ports)

实现:
    - dingtalk_bot.py    : BotInstance — 钉钉 Robot SDK 适配器
    - dingtalk_token.py  : DingtalkToken — 钉钉 AccessToken 管理
    - dingtalk_stream.py : DingtalkStreamSource — 钉钉 Stream 消息源
    - erp_ws.py          : ErpInstance — ERP WebSocket Peer
    - erp_client.py      : ErpClientSource — 主动连接 ERP
    - erp_server.py      : ErpServerSource — 被动接收 ERP

历史包袱备忘 (2026-08):
    历史 ``base.py`` 已被删除 (2026-08); 文件只有 ``__all__: list[str] = []`` 空壳,
    README 还提"抽象基类"是误指. 任何后续要重建 ``base.py`` 抽象的尝试, 都应先
    grep 全仓库 ``messaging.base`` (无引用) 并确认 ``MessageChannel`` Protocol
    已经在 ``corepkg/runtime/ports.py`` 定义 — 不要再造一个空壳协议壳.
"""

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.dingtalk_token import DingtalkToken
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance

__all__ = [
    "BotInstance",
    "DingtalkStreamSource",
    "DingtalkToken",
    "ErpClientSource",
    "ErpInstance",
    "ErpServerSource",
]
