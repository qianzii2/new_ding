# 目录结构

```
tools/
├── testing/
│   ├── test.ps1         # Pytest 测试入口
│   └── coverage.ps1     # 带覆盖率门槛的 Pytest 入口
└── quality/
    ├── check.ps1        # 统一质量检查入口
    ├── mutation_gate.ps1 # 变异测试
    ├── ruff.toml        # Ruff 配置
    ├── pyrefly.toml     # Pyrefly strict 配置
    ├── importlinter.ini # Import Linter 契约
    ├── pydoclint-baseline.txt # Pydoclint 基线
    ├── codespell-ignore.txt   # Codespell 忽略词
    └── mutmut_pytest.ini      # 变异测试配置
```

## 测试

```powershell
# 全部测试
.\tools\testing\test.ps1

# 指定目录
.\tools\testing\test.ps1 -Path tests\unit\corepkg

# 覆盖率
.\tools\testing\coverage.ps1
```

## 质量检查

```powershell
# 完整检查
.\tools\quality\check.ps1

# 跳过部分检查
.\tools\quality\check.ps1 -SkipAudit
.\tools\quality\check.ps1 -SkipMutation
.\tools\quality\check.ps1 -SkipHeavy
```

## 检查项

| 检查项 | 工具 |
| --- | --- |
| 静态分析 | Ruff ALL + format |
| 类型检查 | Pyrefly strict |
| 架构检查 | Import Linter |
| 测试 | pytest + pytest-cov |
| 变异测试 | mutmut |
| 安全 | CVE 审计 + secrets 检测 |
| 文档 | Pydoclint + Codespell |

## 环境要求

- Python 3.12（精确匹配）
- `.venv\Scripts\python.exe` 作为 Python 解释器
- 变异测试需要 WSL 环境（Windows）
