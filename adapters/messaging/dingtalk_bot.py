# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""dingtalk_bot.py - Backward-compat facade.

B.4 重构: 实际实现已拆分到 dingtalk_bot/ 包.
此文件退化为 facade, 保留旧 import 路径兼容.

兼容路径:
    from adapters.messaging.dingtalk_bot import BotInstance  (旧)
    from adapters.messaging.dingtalk_bot import _BotInstance (测试用)
"""

from adapters.messaging.dingtalk_bot import BotInstance, _BotInstance

# Backward-compat: 顶层单文件 alias
__all__ = ["BotInstance", "_BotInstance"]
