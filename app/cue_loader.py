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
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass

_CUE_AVAILABLE = True
try:
    import cue
except ImportError:
    _CUE_AVAILABLE = False


class CueLoadError(Exception):
    """CUE 验证失败异常."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(f"CUE 验证失败 ({len(errors)} 个错误):\n" + "\n".join(f"  - {e}" for e in errors))


@dataclass
class CueValidationError:
    """单个 CUE 验证错误."""

    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


@dataclass
class CueValidationResult:
    """CUE 验证结果."""

    valid: bool
    errors: list[CueValidationError]

    @classmethod
    def from_cue_errors(cls, errors: list[Any]) -> CueValidationResult:
        """从 cue 错误列表构建结果."""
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
        if isinstance(self.schema_dir, str):
            self.schema_dir = Path(self.schema_dir)
        self._schemas: dict[str, Any] = {}
        self._available = _CUE_AVAILABLE

    @property
    def is_available(self) -> bool:
        """CUE 是否可用."""
        return self._available

    def _load_schema(self, schema_name: str) -> Any | None:
        """加载 named schema."""
        if not self._available:
            return None
        if schema_name in self._schemas:
            return self._schemas[schema_name]

        schema_path = self.schema_dir / f"{schema_name}.cue"
        if not schema_path.exists():
            raise FileNotFoundError(f"CUE schema 不存在: {schema_path}")

        try:
            cue_mod = cue.load([str(self.schema_dir)])
            value = cue_mod.get(schema_name)
            if value is None:
                raise ValueError(f"Schema '{schema_name}' 在 {schema_path} 中未找到")
            self._schemas[schema_name] = value
            return value
        except Exception as e:
            raise RuntimeError(f"加载 CUE schema 失败: {e}") from e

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

        try:
            schema = self._load_schema(schema_name)
            if schema is None:
                return []

            result = cue.validate(data, schema, strict=self.strict)
            if result is None:
                return []

            if hasattr(result, "errors") and result.errors:
                return [str(e) for e in result.errors]

            if hasattr(result, "is_valid") and not result.is_valid:
                return [f"{schema_name}: 验证失败"]

            return []

        except Exception as e:
            return [f"CUE 验证异常: {e}"]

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
    schema_name: str = "app",
    *,
    schema_dir: str | Path | None = None,
) -> CueValidationResult:
    """便捷函数: 直接验证 YAML 文件.

    Args:
        yaml_path: YAML 文件路径
        schema_name: CUE schema 名称
        schema_dir: CUE schema 目录

    Returns:
        CueValidationResult
    """
    import yaml

    validator = CueValidator(schema_dir=schema_dir or "configs/schema")
    config = yaml.safe_load(Path(yaml_path).read_text())
    return validator.validate_config(config)


_CUE_VALIDATOR: CueValidator | None = None


def get_cue_validator() -> CueValidator:
    """获取全局 CUE 验证器实例 (单例)."""
    global _CUE_VALIDATOR
    if _CUE_VALIDATOR is None:
        _CUE_VALIDATOR = CueValidator()
    return _CUE_VALIDATOR
