# 开发工具

`tools/` 提供项目的测试、覆盖率和代码质量检查入口，以及这些检查使用的配置文件。脚本会自动定位项目根目录，因此可以从仓库根目录或其他当前目录调用。

## 目录结构

```text
tools/
├── README.md
├── testing/
│   ├── test.ps1                 # Pytest 测试入口
│   └── coverage.ps1             # 带覆盖率门槛的 Pytest 入口
└── quality/
    ├── check.ps1               # 统一质量检查入口
    ├── mutation_gate.ps1       # 在 WSL 中运行 mutmut
    ├── ruff.toml               # Ruff 全量规则配置
    ├── importlinter.ini        # Import Linter 契约
    ├── .coveragerc              # Coverage 配置
    ├── pyrefly.toml             # Pyrefly strict 配置
    ├── pydoclint-baseline.txt   # Pydoclint 现有问题基线
    ├── codespell-ignore.txt     # Codespell 忽略词
    └── mutmut_pytest.ini        # 变异测试使用的 Pytest 配置
```

## 环境要求

质量脚本和测试脚本使用项目根目录下的 `.venv\Scripts\python.exe`，不会自动创建虚拟环境，也不会使用系统 Python。首次使用时执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`tools\quality\check.ps1` 要求 Python **3.12**，并且会先运行 `pip check`。如果虚拟环境不存在、Python 版本不正确或依赖冲突，脚本会直接返回退出码 `2`。

这些入口是 PowerShell 脚本，当前文档中的调用方式适用于 Windows PowerShell / PowerShell 7。质量检查中的变异测试在 Windows 上还需要 WSL，并要求 WSL 内的 Python 为 3.12。

## 测试

运行全部测试：

```powershell
.\tools\testing\test.ps1
```

运行指定目录或文件：

```powershell
.\tools\testing\test.ps1 -Path tests\unit\corepkg
.\tools\testing\test.ps1 -Path tests\unit\app\test_enc_hook.py
```

`-Path` 默认值为 `tests`。脚本还支持把其他参数透传给 Pytest：

```powershell
.\tools\testing\test.ps1 -Path tests\unit\corepkg -q -x
.\tools\testing\test.ps1 -Path tests\unit\corepkg -k envelope
```

脚本只负责调用 Pytest，并返回 Pytest 的退出码。Pytest 的默认配置位于项目根目录的 `pytest.ini`。

## 覆盖率

运行全部测试并生成终端及 HTML 覆盖率报告：

```powershell
.\tools\testing\coverage.ps1
```

限制测试范围或透传 Pytest 参数：

```powershell
.\tools\testing\coverage.ps1 -Path tests\unit -q
.\tools\testing\coverage.ps1 -Path tests\unit\corepkg -k envelope
```

覆盖率统计范围由脚本固定为 `corepkg`、`adapters`、`app`、`features` 和 `main.py`。当前覆盖率门槛由脚本中的 `--cov-fail-under` 控制，修改门槛时应同步检查 `tools\quality\check.ps1`，因为统一质量检查也会执行一次带覆盖率的测试。

生成物位于：

- `.cache\coverage\.coverage`：Coverage 数据库
- `.cache\coverage\html\index.html`：HTML 报告入口

## 统一质量检查

运行完整检查：

```powershell
.\tools\quality\check.ps1
```

检查会继续执行完所有项目，最后统一报告失败项；只要有阻断检查失败，退出码就是 `1`。主要检查包括：

- 环境一致性：`pip check`
- 静态基地：Ruff `ALL`（包含 E/F/W/I/S/C901/D/ERA/UP/B/C4/N/SIM/PL 等规则族）与 Ruff format
- 类型门禁：Pyrefly strict（唯一硬门禁）
- 架构与依赖：Import Linter、Deptry
- 动态基地：pytest、pytest-cov、pytest-asyncio、Hypothesis、typeguard、pytest-randomly
- 测试有效性：mutmut
- 依赖与安全：pip-audit、detect-secrets
- 补充一致性：Pydoclint、Codespell

检查源代码的范围通常是 `corepkg`、`adapters`、`app`、`features` 和 `main.py`，部分检查还会包含 `tests`、`README.md` 与本文件。具体规则以 `tools\quality\check.ps1` 及其配置文件为准。

### 跳过选项

这些选项只适合本地缩短检查时间，不应替代 CI 或发布检查：

```powershell
# 跳过 CVE 审计（仅离线开发）
.\tools\quality\check.ps1 -SkipAudit

# 跳过变异测试
.\tools\quality\check.ps1 -SkipMutation

# 跳过较重的 Typeguard 和变异测试
.\tools\quality\check.ps1 -SkipHeavy

# 本地快速检查，跳过网络检查和较重检查
.\tools\quality\check.ps1 -SkipAudit -SkipHeavy
```

`-SkipHeavy` 会同时跳过 Typeguard 测试和变异测试；`-SkipMutation` 只控制变异测试。CVE 审计可能需要网络，其他检查仍会执行。

### Ruff、Pyrefly 和 Pydoclint

Ruff `ALL` 和 Ruff format 是静态质量门禁；Pyrefly strict 是唯一类型硬门禁。Pydoclint 使用 `pydoclint-baseline.txt`，只补充 Ruff D 规则无法表达的签名与文档一致性。新增问题应修复，而不是更新基线。

## 质量检查产物与缓存

各工具的缓存和报告集中写入项目根目录的 `.cache\`，例如：

- `.cache\ruff\`
- `.cache\pytest\`
- `.cache\hypothesis\`
- `.cache\coverage\`
- `.cache\import-linter\`
- `.cache\pip-audit\`

这些目录属于生成物，已在 `.gitignore` 中忽略。Detect Secrets 只检查 Git 已跟踪的文件；本地未跟踪文件不会被它纳入该次检查。

## 常见问题

### 找不到虚拟环境

确认当前仓库根目录存在 `.venv\Scripts\python.exe`，然后重新安装开发依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### 质量检查要求 Python 3.12

检查 `.venv` 实际使用的版本：

```powershell
.\.venv\Scripts\python.exe --version
```

如果不是 3.12，应重新创建虚拟环境。不要只修改脚本中的版本判断，因为项目依赖和质量规则也按该版本验证。

### 变异测试无法启动

Windows 原生环境需要安装并启用 WSL，并在 WSL 中准备 Python 3.12。仅做本地快速检查时可以使用 `-SkipMutation` 或 `-SkipHeavy`。

### CVE 审计失败

先确认网络和开发依赖安装正常。若当前只需要离线或快速反馈，可以使用 `-SkipAudit`；跳过结果不应作为 CI 或发布检查结果。

## 相关文件

- `requirements.txt`：生产依赖
- `requirements-dev.txt`：生产依赖加开发、测试和质量工具
- `pytest.ini`：Pytest 和 IDE 测试发现配置
- `.gitignore`：缓存、报告和本地环境的忽略规则
