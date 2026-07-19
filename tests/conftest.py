"""tests root conftest - 顶层 root path + 全局 fixture。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def event_loop_policy():
    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture(autouse=True)
def _clear_trace_context() -> None:
    """每个测试前清空 TraceContext,避免上一个测试的 trace_id 残留。

    ContextVar 不能简单地 clear();用 token.set / token.reset 包一个 use block
    在测试结束后自动 reset。这里 fixture 只做"标记一个默认值",具体隔离由
    每个测试自己负责(应用 dispatch 流程用 ``with TraceContext().use(tid):``)。
    """
    from corepkg.runtime.trace import TraceContext
    # 触发默认 "-" 初始化
    assert TraceContext().current() == "-"

