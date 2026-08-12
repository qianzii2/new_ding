# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""dingtalk_bot.py - Backward-compat facade.

B.4 重构: 实际实现已拆分到 dingtalk_bot/ 包.
此文件退化为 facade, 保留旧 import 路径兼容.

兼容路径:
    from adapters.messaging.dingtalk_bot import BotInstance  (旧)
    from adapters.messaging.dingtalk_bot import _BotInstance (测试用)

# --------------------------------------------------------------------------
# facade 保留说明 (2026-08 加注, 防止后续被误判为"可删除的死路径")
# --------------------------------------------------------------------------
#
# 状态: 这个文件 *故意* 只剩两行 import. 看着像 trivial forwarding, 但
#       是项目的 BC 兼容层, 删不得.
#
# 不能删的原因:
#   - 多个外部 (CI 流水线 / 业务 features / 历史 Helm chart) 仍写
#     ``from adapters.messaging.dingtalk_bot import BotInstance``. 一删,
#     全链路 import 失败.
#   - 真正的实现在 ``adapters/messaging/dingtalk_bot/`` package 下
#     (``_base.py`` + 9 个 Capability Mixin + ``__init__.py``), 通过
#     ``adapters.messaging.__init__`` 的推荐路径对外暴露.
#   - facade 仅是 "双入口中老的那条", 不是 bug.
#
# 后续如果项目真的需要删本文件:
#   - 必须先全仓库 grep 老路径, 全部替换为 ``adapters.messaging.BotInstance``;
#   - 删除 ``dingtalk_bot.py`` 顶部的 import, 留下空文件或删除文件;
#   - 在 release notes 写 "BC 破坏".
# 三步必须 *一起*, 否则外部 CI 会随机失败.
#
# 结论: 文件不该被 "就剩两行就合并一下" 重构, 它的意义在 ``__all__`` 与
# re-export, 不在自身内容.
# --------------------------------------------------------------------------
"""

from adapters.messaging.dingtalk_bot import BotInstance, _BotInstance

# Backward-compat: 顶层单文件 alias
__all__ = ["BotInstance", "_BotInstance"]
