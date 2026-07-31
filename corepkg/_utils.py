# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corepkg 公共工具函数.

本模块存放被多个子包共用的工具函数,避免重复代码.
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any


def maybe_await(value: Any) -> Any:
    """统一处理 sync/async 函数的调用结果.

    生产代码中 peer.send_text 等是 ``async def``,
    但测试 stub 经常用同步 ``def``.此函数统一处理两种情况:

    - 如果 value 是 awaitable(协程,Task,Future),返回包装后的协程
    - 如果 value 不是 awaitable,也返回协程(内部会 await asyncio.sleep(0) 让出控制权)

    调用方可以统一写成 ``await maybe_await(some_func())``,
    而不需要关心 some_func 是同步还是异步.

    示例::

        # 同步函数
        result = await maybe_await(sync_func())  # 会让出一次控制权后返回

        # 异步函数
        result = await maybe_await(async_func())  # 正确 await 后返回

    注意:对于同步函数,虽然底层是立即返回,但包装后的协程
    至少会执行一次 ``asyncio.sleep(0)``,确保不会在事件循环中造成同步阻塞.

    Args:
        value: 要处理的同步或异步值.

    Returns:
        可 await 的协程对象.
    """
    if inspect.isawaitable(value):

        async def _await_then() -> Any:
            return await value

        return _await_then()

    async def _return_value() -> Any:
        await asyncio.sleep(0)
        # 无 awaitable 的情况下,显式让出事件循环以保证 await 行为一致
        # (避免同步 peer.send_text 实现直接返回时上下文的奇怪之处).
        return value

    return _return_value()


__all__ = ["maybe_await"]
