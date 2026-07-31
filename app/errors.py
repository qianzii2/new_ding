# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""app 包的公开错误类型.

``ConfigLoadError`` 在此模块独立定义, 避免 ``app.config_loader`` 与
``app.__init__`` 之间的循环导入::

    app.__init__                app.config_loader
        |                               |
        +--- imports ConfigLoadError --->+
                                        |
        <--- defines App, etc. ------- <-+

``config_loader`` 通过本模块获取异常类, 而 ``__init__`` 通过本模块
做 re-export, 使 ``from app import ConfigLoadError`` 成为稳定公共 API.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pydantic import ValidationError


class ConfigLoadError(ValueError):
    """YAML 校验失败的清晰错误, 含字段路径.

    Args:
        path: 配置文件路径, 出现在错误首行.
        err: pydantic 抛出的 ``ValidationError``, 被逐条格式化为
            ``loc: msg (type)`` 形式.

    Attributes:
        args: ``(message,)`` 形式, 首行为配置文件路径,
            后续每行 ``  loc: msg (type)``.
    """

    def __init__(
        self,
        path: str,
        err: ValidationError | ValueError,
    ) -> None:
        """构造 ConfigLoadError.

        支持两种来源:
        - pydantic ``ValidationError``: 逐条 ``loc: msg (type)``.
        - 普通 ``ValueError``: 走 ``general: msg`` 一行, 不调用 ``errors()``.

        Args:
            path: 配置文件路径, 出现在错误首行.
            err: ValidationError 或 ValueError.
        """
        lines = [f"配置加载失败: {path}"]
        errors_method = getattr(err, "errors", None)
        if callable(errors_method):
            field_errors: list[dict[str, Any]] = list(errors_method())  # type: ignore[operator]
            for e in field_errors:
                loc = ".".join(str(p) for p in e.get("loc", ()))
                lines.append(f"  {loc}: {e.get('msg')} ({e.get('type')})")
            # 末尾追加总结行, 方便 CI grep "N errors" 计数与人类一眼定位规模.
            lines.append(f"({len(field_errors)} errors)")
        else:
            lines.extend((f"  general: {err}", "(1 error)"))
        super().__init__("\n".join(lines))


__all__ = ["ConfigLoadError"]
