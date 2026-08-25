# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapters - 钉钉消息收发适配器.

> **依赖原则**: 本层可以依赖 `corepkg` (Platform 层).

## 子模块

| 目录 | 说明 |
| --- | --- |
| `messaging/` | 消息收发: 钉钉 Bot / Stream / Token |
"""

from adapters.messaging import (
    BotInstance,
    DingtalkStreamSource,
    DingtalkToken,
)

__all__ = [
    "BotInstance",
    "DingtalkStreamSource",
    "DingtalkToken",
]