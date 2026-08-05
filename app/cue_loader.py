# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CUE 配置验证器 - 提供编译时配置校验.

使用 pycue 库与 CUE 交互, 验证 YAML 配置是否符合 CUE schema 约束.
可选依赖: pip install cue (CUE Python 绑定)

用法:
    from app.cue_loader import CueValidator, CueLoadError

    validator = CueValidator()
    errors = validator.validate_config(yaml_config, "app")
    if errors:
        raise CueLoadError(errors)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_CUE_AVAILABLE = False
try:
    import cue
except ImportError:
    pass
else:
    _CUE_AVAILABLE = True


class CueLoadError(Exception):
    """CUE 验证失败异常."""

    def __init__(self, errors: list[str]) -> None:
        """初始化错误.

        Args:
            errors: 错误信息列表.
        """
        self.errors = errors
        super().__init__(
            f"CUE 验证失败 ({len(errors)} 个错误):\n" + "\n".join(f"  - {e}" for e in errors),
        )


@dataclass
class CueValidationError:
    """单个 CUE 验证错误."""

    path: str
    message: str

    def __repr__(self) -> str:
        """返回调试表示.

        Returns:
            格式化的调试字符串.
        """
        return f"CueValidationError(path={self.path!r}, message={self.message!r})"

    def __str__(self) -> str:
        """返回字符串表示.

        Returns:
            格式化的错误字符串.
        """
        return f"{self.path}: {self.message}"


@dataclass
class CueValidationResult:
    """CUE 验证结果."""

    valid: bool
    errors: list[CueValidationError]

    def __repr__(self) -> str:
        """返回调试表示.

        Returns:
            格式化的调试字符串.
        """
        return f"CueValidationResult(valid={self.valid}, errors={self.errors!r})"

    @classmethod
    def from_cue_errors(cls, errors: list[Any]) -> CueValidationResult:
        """从 cue 错误列表构建结果.

        Args:
            errors: cue 错误列表.

        Returns:
            CueValidationResult: 构建的验证结果.
        """
        cue_errors = []
        for err in errors:
            path = getattr(err, "path", "") or ""
            message = getattr(err, "msg", "") or str(err)
            cue_errors.append(CueValidationError(path=path, message=message))
        return cls(valid=False, errors=cue_errors)


@dataclass
class CueValidator:
    """CUE 配置验证器.

    验证 YAML 配置字典是否符合 CUE schema 定义的约束.

    Attributes:
        schema_dir: CUE schema 文件目录, 默认为 configs/schema
        strict: 严格模式, 不允许额外字段
    """

    schema_dir: Path = field(default_factory=lambda: Path("configs/schema"))
    strict: bool = False

    def __post_init__(self) -> None:
        """初始化后处理, 转换 schema_dir 为 Path 对象并设置可用性状态."""
        if isinstance(self.schema_dir, str):
            self.schema_dir = Path(self.schema_dir)
        self._schemas: dict[str, Any] = {}
        self._available = _CUE_AVAILABLE

    @property
    def is_available(self) -> bool:
        """CUE 是否可用."""
        return self._available

    def _load_schema(self, schema_name: str) -> Any | None:
        """加载 named schema.

        Args:
            schema_name: schema 名称.

        Returns:
            加载的 schema 对象, 不可用时返回 None.
        """
        if not self._available:
            return None
        if schema_name in self._schemas:
            return self._schemas[schema_name]
        return self._do_load_schema(schema_name)

    def _do_load_schema(self, schema_name: str) -> Any | None:
        """实际执行 schema 加载.

        Args:
            schema_name: schema 名称.

        Returns:
            加载的 schema 对象.

        Raises:
            FileNotFoundError: CUE schema 文件不存在.
        """
        schema_path = self.schema_dir / f"{schema_name}.cue"
        if not schema_path.exists():
            msg = f"CUE schema 不存在: {schema_path}"
            raise FileNotFoundError(msg)

        cue_mod = cue.load([str(self.schema_dir)])
        value = cue_mod.get(schema_name)
        self._schemas[schema_name] = value
        return value

    def validate(self, data: dict[str, Any], schema_name: str = "app") -> list[str]:
        """验证配置数据.

        Args:
            data: YAML 解析后的配置字典
            schema_name: schema 名称 (不含 .cue 后缀)

        Returns:
            错误列表, 为空表示验证通过
        """
        if not self._available:
            return []

        result = self._do_validate(data, schema_name)
        return self._extract_errors(result, schema_name)

    def _do_validate(self, data: dict[str, Any], schema_name: str) -> Any:
        """执行实际的 schema 验证.

        Args:
            data: 配置数据.
            schema_name: schema 名称.

        Returns:
            cue 验证结果对象.
        """
        schema = self._load_schema(schema_name)
        if schema is None:
            return None
        return cue.validate(data, schema, strict=self.strict)

    @staticmethod
    def _extract_errors(result: Any, schema_name: str) -> list[str]:
        """从验证结果提取错误列表.

        Args:
            result: 验证结果对象.
            schema_name: schema 名称.

        Returns:
            错误列表.
        """
        if result is None:
            return []
        if hasattr(result, "errors") and result.errors:
            return [str(e) for e in result.errors]
        if hasattr(result, "is_valid") and not result.is_valid:
            return [f"{schema_name}: 验证失败"]
        return []

    def validate_config(self, config: dict[str, Any]) -> CueValidationResult:
        """验证配置, 返回结构化结果.

        Args:
            config: YAML 配置字典

        Returns:
            CueValidationResult, 包含 valid 标志和错误列表
        """
        errors = self.validate(config)
        if errors:
            return CueValidationResult(
                valid=False,
                errors=[CueValidationError(path="", message=e) for e in errors],
            )
        return CueValidationResult(valid=True, errors=[])


def validate_yaml_config(
    yaml_path: str | Path,
    _schema_name: str = "app",
    *,
    schema_dir: str | Path | None = None,
) -> CueValidationResult:
    """便捷函数: 直接验证 YAML 文件.

    Args:
        yaml_path: YAML 文件路径
        _schema_name: CUE schema 名称 (已废弃, 保留参数以兼容旧API)
        schema_dir: CUE schema 目录

    Returns:
        CueValidationResult: 验证结果
    """
    schema_dir_input = schema_dir if schema_dir is not None else "configs/schema"
    validator = CueValidator(
        schema_dir=Path(schema_dir_input)
        if isinstance(schema_dir_input, str)
        else schema_dir_input,
    )
    config = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8"))
    return validator.validate_config(config)


class _CueValidatorHolder:
    """CUE 验证器单例持有者."""

    _instance: CueValidator | None = None

    @classmethod
    def get(cls) -> CueValidator:
        """获取或创建验证器实例.

        Returns:
            CueValidator: 验证器实例.
        """
        if cls._instance is None:
            cls._instance = CueValidator()
        return cls._instance


def get_cue_validator() -> CueValidator:
    """获取全局 CUE 验证器实例 (单例).

    Returns:
        CueValidator: 全局验证器实例.
    """
    return _CueValidatorHolder.get()
