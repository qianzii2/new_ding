# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Prolog 推理引擎适配器 — 为 AI 场景提供一阶逻辑推理能力..

使用 SWI-Prolog 通过 pyswip 进行 Python 集成.
可选依赖:pip install pyswip(需要系统安装 SWI-Prolog)

使用方式:
    from corepkg.contracts.prolog_adapter import PrologEngine

    engine = PrologEngine()
    engine.load("app/rules/business.pl")

    # 将 envelope 字段注入为事实
    env_dict = {
        'text': '我想下单购买商品',
        'source_kind': 'dingtalk',
    }

    # 查询是否匹配订单意图
    results = engine.query("matches(X)", env_dict)
    if results:
        print(f"匹配结果: {results[0]['X']}")

参考:
- SWI-Prolog: https://www.swi-prolog.org/
- pyswip: https://github.com/yuce/pyswip
"""

from __future__ import annotations

import contextlib
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_PROLOG_AVAILABLE = False
_Prolog = None

try:
    from pyswip import Prolog as _PrologImpl

    _Prolog = _PrologImpl
    _PROLOG_AVAILABLE = True
except ImportError:
    pass


class PrologError(Exception):
    """Prolog 引擎错误."""


@dataclass
class PrologEngine:
    """Prolog 推理引擎封装.

    提供知识库加载和查询能力.
    当 pyswip 不可用时,所有操作变为空操作(优雅降级).

    Attributes:
        knowledge_base_dir: 知识库文件目录, 默认为 rules
        strict: 严格模式,未找到知识库时抛出异常
    """

    knowledge_base_dir: Path = field(default_factory=lambda: Path("corepkg/rules"))
    strict: bool = False

    def __post_init__(self) -> None:
        """初始化 Prolog 引擎实例.

        设置知识库路径,检测 pyswip 可用性,创建 Prolog 实例.

        Raises:
            PrologError: 初始化失败时抛出.
        """
        if isinstance(self.knowledge_base_dir, str):
            self.knowledge_base_dir = Path(self.knowledge_base_dir)
        self._prolog: _PrologImpl | None = None
        self._loaded_rules: set[str] = field(default_factory=set)
        self._available = _PROLOG_AVAILABLE

        if self._available:
            try:
                self._prolog = _PrologImpl()
            except Exception as e:
                self._available = False
                msg = f"初始化 Prolog 引擎失败: {e}"
                raise PrologError(msg) from e

    @property
    def is_available(self) -> bool:
        """Prolog 引擎是否可用."""
        return self._available

    def load(self, pl_file: str) -> None:
        """加载知识库文件.

        Args:
            pl_file: 知识库文件名 (相对于 knowledge_base_dir)

        Raises:
            FileNotFoundError: 严格模式下文件不存在
            PrologError: Prolog 引擎不可用
        """
        if not self._available:
            if self.strict:
                msg = "Prolog 引擎不可用"
                raise PrologError(msg)
            return

        pl_path = self.knowledge_base_dir / pl_file
        if not pl_path.exists():
            if self.strict:
                msg = f"知识库文件不存在: {pl_path}"
                raise FileNotFoundError(msg)
            return

        if pl_file in self._loaded_rules:
            return

        try:
            self._prolog.consult(str(pl_path))  # type: ignore[operator]
            self._loaded_rules.add(pl_file)
        except Exception as e:
            msg = f"加载知识库 {pl_file} 失败: {e}"
            raise PrologError(msg) from e

    def query(self, goal: str, bindings: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """执行 Prolog 查询.

        Args:
            goal: Prolog 查询目标, 如 "matches(X)"
            bindings: 可选的上下文绑定, 将作为 env/2 事实注入

        Returns:
            查询结果列表, 每个元素是变量绑定字典

        Raises:
            PrologError: 查询执行失败
        """
        if not self._available:
            return []

        if self._prolog is None:
            return []

        # 注入上下文绑定为 env 事实
        if bindings:
            for key, value in bindings.items():
                if value is None:
                    continue
                value_str = str(value).replace("'", "\\'")
                fact = f"env({key}, '{value_str}')"
                with contextlib.suppress(Exception):
                    self._prolog.assertz(fact)  # type: ignore[operator]

        try:
            return list(self._prolog.query(goal))  # type: ignore[operator]
        except Exception as e:
            msg = f"查询 '{goal}' 失败: {e}"
            raise PrologError(msg) from e

    def matches(self, bindings: dict[str, Any]) -> bool:
        """判断是否有匹配的规则.

        Args:
            bindings: envelope 字段绑定

        Returns:
            是否有匹配
        """
        results = self.query("matches(X)", bindings)
        return len(results) > 0

    def infer(self, predicate: str, bindings: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """执行推理查询 (matches 的别名).

        Args:
            predicate: 推理谓词, 默认为 "matches(X)"
            bindings: 上下文绑定

        Returns:
            推理结果
        """
        return self.query(predicate, bindings)

    def reset(self) -> None:
        """重置引擎状态, 清除所有动态断言.

        Raises:
            PrologError: 重置失败
        """
        if not self._available or self._prolog is None:
            return

        try:
            self._prolog.retractall("env(_,_)")  # type: ignore[operator]
        except Exception as e:
            msg = f"重置引擎失败: {e}"
            raise PrologError(msg) from e


_PROLOG_ENGINE: PrologEngine | None = None
_PROLOG_LOCK = threading.Lock()


def get_prolog_engine() -> PrologEngine:
    """获取全局 Prolog 引擎实例 (单例, 线程安全).

    Returns:
        PrologEngine 实例
    """
    global _PROLOG_ENGINE
    if _PROLOG_ENGINE is None:
        with _PROLOG_LOCK:
            if _PROLOG_ENGINE is None:
                _PROLOG_ENGINE = PrologEngine()
    return _PROLOG_ENGINE
