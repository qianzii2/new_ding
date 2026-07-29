# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""验证 ``corepkg`` 与 ``app`` 的公共 API 与 README 声明一致.

失败意味着:
- README 列表过时(实际已删除)—— 应改 README
- README 列表正确但 re-export 缺失 —— 应修 ``corepkg/__init__.py`` / ``app/__init__.py``
"""

from __future__ import annotations

import pytest

from tests.contract.asserts import expect_true

pytestmark = pytest.mark.contract


def _extract_imported_names(markdown: str) -> list[str]:
    """提取 ```python ... ``` 代码块中 ``from <module> import (...)`` 列表里的标识符.

    严格匹配 import 行的可读名字,避免把 markdown 注释 / 错误码 / 字段名误抓进来。
    多行 import 用括号续行也支持。
    """
    import re

    names: list[str] = []
    in_block = False
    in_import = False
    for line in markdown.splitlines():
        if not in_block:
            if line.strip().startswith("```python"):
                in_block = True
            continue
        if line.strip() == "```":
            in_block = False
            in_import = False
            continue

        stripped = line.strip()
        # 进入 import 列表:`from X import (` 或 `from X import a, b, c`
        if not in_import:
            if re.match(r"^\s*from\s+\S+\s+import\s+", stripped):
                if "(" in stripped and ")" not in stripped:
                    in_import = True
                # 即使是单行 import(无括号),也只把同行的标识符抓进去
                names.extend(_parse_import_line(stripped))
        else:
            # 续行
            names.extend(_parse_import_line(stripped))
            if ")" in stripped:
                in_import = False
    return names


def _parse_import_line(line: str) -> list[str]:
    """从 ``... import a, b as c, (d,)`` 这一行抽出顶层名字.

    ``import x as y`` 计入 y,``import (a, b)`` 计入 a, b。
    """
    import re

    m = re.search(r"\bimport\s+(.+)$", line)
    if m is None:
        return []
    tail = m.group(1)
    # 去掉尾部括号再补齐
    tail = tail.removesuffix(")")
    tail = tail.removeprefix("(")
    out: list[str] = []
    for item in tail.split(","):
        item = item.strip()
        if not item:
            continue
        # `a as b` / `a` —— 两者都接受
        parts = re.split(r"\s+as\s+", item, maxsplit=1)
        name = parts[1].strip() if len(parts) == 2 else parts[0].strip()
        # 跳过引号字符串,非标识符
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name):
            out.append(name)
    return out


class TestPublicAPISurface:
    """corepkg/__init__.py 与 app/__init__.py 必须 re-export README 承诺的符号."""

    @staticmethod
    def test_corepkg_readme_symbols_are_importable() -> None:
        from pathlib import Path

        readme = Path("corepkg/README.md").read_text(encoding="utf-8")
        names = _extract_imported_names(readme)

        import corepkg

        missing = [n for n in set(names) if not hasattr(corepkg, n)]
        expect_true(
            not missing,
            f"corepkg 缺失 README 承诺的符号: {sorted(missing)}",
        )

    @staticmethod
    def test_app_readme_symbols_are_importable() -> None:
        from pathlib import Path

        readme = Path("app/README.md").read_text(encoding="utf-8")
        names = _extract_imported_names(readme)

        import app

        missing = [n for n in set(names) if not hasattr(app, n)]
        expect_true(
            not missing,
            f"app 缺失 README 承诺的符号: {sorted(missing)}",
        )

    @staticmethod
    def test_corepkg_all_is_subset_of_runtime_and_contracts() -> None:
        """corepkg.__all__ 中的每个符号都应来自 contracts / runtime 子包."""
        import corepkg
        from corepkg import contracts, runtime

        for name in corepkg.__all__:
            in_contracts = hasattr(contracts, name)
            in_runtime = hasattr(runtime, name)
            expect_true(
                in_contracts or in_runtime,
                f"corepkg.__all__ 中的 {name!r} 不在 contracts / runtime 中暴露",
            )


class TestSubpackageAllResolves:
    """corepkg 各子包的 __all__ 都应可真实解析,导入不抛异常."""

    @staticmethod
    @pytest.mark.parametrize(
        "subpkg",
        ["contracts", "runtime", "crosscutting", "orchestration"],
    )
    def test_subpackage_all_imports(subpkg: str) -> None:
        import importlib

        mod = importlib.import_module(f"corepkg.{subpkg}")
        assert hasattr(mod, "__all__"), f"corepkg.{subpkg} 缺少 __all__"
        missing: list[str] = []
        for name in mod.__all__:
            try:
                getattr(mod, name)
            except (ImportError, AttributeError) as exc:
                missing.append(f"{name}: {exc}")
        expect_true(
            not missing,
            f"corepkg.{subpkg}.__all__ 中存在不可解析符号: {missing}",
        )

    @staticmethod
    def test_contracts_all_has_envelope_intent_rule_semantic() -> None:
        """Contracts 子包必须暴露核心数据类."""
        from corepkg import contracts

        for name in ("Envelope", "Intent", "SourceRef", "SourceKind", "MsgKind"):
            expect_true(
                hasattr(contracts, name),
                f"corepkg.contracts 缺少 {name}",
            )

    @staticmethod
    def test_runtime_all_has_eventbus_handler_peers() -> None:
        """Runtime 子包必须暴露 EventBus / handler 装饰器 / PeerRegistry."""
        from corepkg import runtime

        for name in ("EventBus", "HandlerGroup", "PeerRegistry"):
            expect_true(
                hasattr(runtime, name),
                f"corepkg.runtime 缺少 {name}",
            )

    @staticmethod
    def test_crosscutting_all_has_container_pillars() -> None:
        from corepkg import crosscutting

        for name in (
            "Container",
            "TracePillar",
            "GuardPillar",
            "AuditPillar",
            "WorkflowPillar",
        ):
            expect_true(
                hasattr(crosscutting, name),
                f"corepkg.crosscutting 缺少 {name}",
            )

    @staticmethod
    def test_orchestration_all_has_saga_workflow() -> None:
        from corepkg import orchestration

        for name in ("Saga", "Step", "Workflow", "SagaStatus", "StepStatus"):
            expect_true(
                hasattr(orchestration, name),
                f"corepkg.orchestration 缺少 {name}",
            )


class TestAppSurface:
    """app.__all__ 中的符号必须可解析,且不应在 ``import app`` 时触发适配器副作用."""

    @staticmethod
    def test_app_all_resolves() -> None:

        import app

        for name in app.__all__:
            try:
                getattr(app, name)
            except (ImportError, AttributeError) as exc:
                pytest.fail(f"app.__all__ 中 {name} 不可解析: {exc}")

    @staticmethod
    def test_app_getattr_bot_instance_lazy() -> None:
        """``app.BotInstance`` 不应在 ``import app`` 时触发导入错误,仅在访问时加载。"""
        import importlib

        importlib.reload(__import__("app"))
        # BotInstance 不在 __all__ 中,但 __getattr__ 应能解析
        # 当 SDK 未安装时,直接访问会抛 ImportError,这是预期行为。
        # 至少不应在模块导入阶段就抛 ImportError。
        import app as app_module  # ruff:ignore[unused-import]


__all__ = ["TestAppSurface", "TestPublicAPISurface", "TestSubpackageAllResolves"]
