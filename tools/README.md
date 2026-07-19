# 开发工具

`tools/` 集中存放项目的质量检查配置和测试执行脚本。业务代码与测试代码不放在这里：业务模块仍位于 `corepkg/`、`adapters/`、`app/` 和 `features/`，测试用例仍位于根目录 `tests/`。

所有 PowerShell 脚本都会自动定位项目根目录，并使用项目自己的 `.venv\Scripts\python.exe`。首次使用前安装开发依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 目录结构

```text
tools/
├── quality/
│   ├── check.ps1              # 统一静态分析入口
│   ├── ruff.toml              # Ruff 检查和格式配置
│   ├── mypy.ini               # Mypy 类型检查配置
│   ├── pylintrc               # Pylint 配置
│   ├── bandit.yaml            # Bandit 安全检查配置
│   └── pyrightconfig.json     # Basedpyright 配置
└── testing/
    ├── test.ps1               # Pytest 测试入口
    └── coverage.ps1           # Pytest 覆盖率入口
```

## 质量检查

运行全部静态分析：

```powershell
.\tools\quality\check.ps1
```

脚本依次运行 Ruff lint、Ruff format、Basedpyright、Mypy、Pylint、Bandit、Semgrep、Vulture、Xenon、Interrogate、Deptry、Detect Secrets 和依赖审计。所有检查均执行完毕后统一返回失败状态。

Semgrep 自动规则和依赖审计可能访问网络。离线或只需本地检查时可以跳过：

```powershell
.\tools\quality\check.ps1 -SkipSemgrep -SkipAudit
```

静态分析缓存写入项目根目录 `.cache/`，该目录不会提交到版本库。

## 测试

运行全部测试：

```powershell
.\tools\testing\test.ps1
```

运行指定测试目录或文件：

```powershell
.\tools\testing\test.ps1 -Path tests\unit\core
.\tools\testing\test.ps1 -Path tests\unit\app\test_enc_hook.py
```

`-Path` 后的其余参数会原样传给 Pytest：

```powershell
.\tools\testing\test.ps1 -Path tests\unit\core -q -x
```

根目录 `pytest.ini` 保持 Pytest 和 IDE 的自动测试发现，并将缓存写入 `.cache\pytest\`。

## 覆盖率

运行全部测试并生成覆盖率：

```powershell
.\tools\testing\coverage.ps1
```

也可以限制测试范围并透传 Pytest 参数：

```powershell
.\tools\testing\coverage.ps1 -Path tests\unit -q
```

覆盖范围包括 `corepkg`、`adapters`、`app`、`features` 和 `main.py`。终端会显示缺失行，持久化结果位于：

- 覆盖率数据：`.cache\coverage\.coverage`
- HTML 报告：`.cache\coverage\html\index.html`

## 配置约定

- `requirements.txt` 只包含生产依赖。
- `requirements-dev.txt` 包含静态分析、测试和覆盖率工具。
- `pytest.ini` 保留在项目根目录，以兼容 Pytest 和 IDE 自动发现。
- 工具专用配置放在 `tools/quality/`，由 `check.ps1` 显式加载。
- 生成的缓存和报告统一写入 `.cache/`，不污染项目根目录。
