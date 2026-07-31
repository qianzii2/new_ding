# =============================================================================
# 中文说明：这是 Windows 环境下的统一质量门禁入口。
# 脚本会按固定顺序运行环境、静态分析、架构、测试覆盖率、文档、拼写、
# 安全、变异测试以及可选的 Go watchdog 检查，并在最后汇总所有失败项。
#
# 常用调用方式：
#   .\check.ps1                 运行完整门禁
#   .\check.ps1 -SkipAudit      跳过依赖漏洞审计
#   .\check.ps1 -SkipMutation   跳过变异测试
#   .\check.ps1 -SkipHeavy      跳过变异测试和运行时 typeguard 检查
#
# 退出码约定：
#   0 = 全部已启用的检查通过；
#   1 = 至少一个质量检查失败；
#   2 = 运行环境不满足前置条件（例如缺少虚拟环境或 Python 版本不符）。
# =============================================================================
[CmdletBinding()]
param(
    # 不运行 pip-audit；适合网络不可用或只想进行本地代码检查的场景。
    [switch]$SkipAudit,
    # 不运行 mutmut 变异测试；变异测试通常比普通单元测试耗时更长。
    [switch]$SkipMutation,
    # 跳过运行时 typeguard 检查，并同时阻止变异测试；适合快速反馈。
    [switch]$SkipHeavy
)

# 单项检查失败后继续执行其余检查，最后统一报告失败项，而不是遇到第一个错误就中断。
$ErrorActionPreference = "Continue"
# 以脚本位置为基准计算仓库根目录，避免用户从任意当前目录执行时路径失效。
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
# 质量门禁统一使用项目虚拟环境中的 Python，避免调用到系统 Python。
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
# 质量工具的 Windows 可执行文件所在目录。
$ScriptsRoot = Join-Path $ProjectRoot ".venv\Scripts"
# 所有质量工具配置文件所在目录。
$ConfigRoot = Join-Path $ProjectRoot "tools\quality"
# 生产源码检查范围；main.py 是单文件入口，其余项目组件按目录检查。
$SourcePaths = @("corepkg", "adapters", "app", "features", "main.py")
# 需要同时检查的路径；在源码之外加入 tests，覆盖 Ruff、codespell 等对测试代码的检查。
$CheckedPaths = $SourcePaths + @("tests")

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

# 所有子命令都从同一仓库根目录启动，保证相对配置路径和缓存路径一致。
Set-Location $ProjectRoot
# 强制 Python 和 Hypothesis 使用 UTF-8，避免 Windows 默认代码页导致测试输入或日志乱码。
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
# 把 Hypothesis 的持久化示例数据库集中到缓存目录，避免污染源码目录。
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $ProjectRoot ".cache\hypothesis"
# 记录失败检查的显示名称；脚本末尾据此决定退出码。
$failures = [System.Collections.Generic.List[string]]::new()

function Invoke-Check {
    param(
        # 终端显示名称，同时也是失败汇总中的标识。
        [Parameter(Mandatory)][string]$Name,
        # 要执行的程序路径或可解析的命令名。
        [Parameter(Mandatory)][string]$Executable,
        # 传给程序的参数数组；使用数组可避免 PowerShell 对空格和引号的错误拆分。
        [Parameter(Mandatory)][string[]]$Arguments
    )

    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    # 清空上一条外部命令留下的退出码，避免当前检查继承旧状态。
    $global:LASTEXITCODE = 0
    try {
        & $Executable @Arguments
        # $? 捕获 PowerShell 调用错误，$LASTEXITCODE 捕获原生程序的非零退出码。
        # 两者任一失败都只记录，不立即终止，以便一次运行得到完整质量报告。
        if (-not $? -or $LASTEXITCODE -ne 0) {
            $failures.Add($Name)
        }
    } catch {
        # 处理命令不存在、参数绑定等 PowerShell 异常，并纳入统一失败汇总。
        Write-Error $_
        $failures.Add($Name)
    }
}

# 质量门禁要求 Python 3.12.x，避免不同解释器版本造成类型检查和测试结果漂移。
& $Python -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))'
if ($LASTEXITCODE -ne 0) {
    Write-Error "Quality checks require Python 3.12 exactly."
    exit 2
}

# 检查已安装依赖的元数据是否相互兼容；失败时继续执行，便于同时发现其他问题。
Invoke-Check "Environment consistency" $Python @("-m", "pip", "check")

# Ruff 配置显式传入，分别执行 lint 诊断和格式检查；后者只检查，不自动改文件。
$RuffConfig = Join-Path $ConfigRoot "ruff.toml"
Invoke-Check "Ruff lint" $Python (@("-m", "ruff", "check", "--config", $RuffConfig) + $CheckedPaths)
Invoke-Check "Ruff format" $Python (@("-m", "ruff", "format", "--check", "--config", $RuffConfig) + $CheckedPaths)

# 使用同一个虚拟环境运行 Pyrefly，并显式指定解释器和项目配置，确保第三方类型解析一致。
Invoke-Check "Pyrefly strict" $Python @(@(
    "-m", "pyrefly",
    "check",
    "--config", (Join-Path $ConfigRoot "pyrefly.toml"),
    "--python-interpreter-path", $Python
) + $SourcePaths)

# Deptry 检查依赖声明卫生 (使用 pyproject.toml 配置)
Invoke-Check "Deptry" $Python @("-m", "deptry", ".")
# Import Linter 检查模块层级；缓存放在 .cache，减少重复构建依赖图的耗时。
$ImportLinter = Join-Path $ScriptsRoot "lint-imports.exe"
Invoke-Check "Import Linter" $ImportLinter @(
    "--config", (Join-Path $ConfigRoot "importlinter.ini"),
    "--cache-dir", ".cache/import-linter"
)

# pytest-cov 使用独立的 coverage.py 配置，同时在命令行明确声明源码包、终端报告和门槛。
$CoverageConfig = Join-Path $ConfigRoot ".coveragerc"
$CoverageHtml = Join-Path $ProjectRoot ".cache\coverage\html"
Invoke-Check "Pytest with coverage and random order" $Python @(
    "-m", "pytest",
    "--cov-config", $CoverageConfig,
    "--cov=corepkg", "--cov=adapters", "--cov=app", "--cov=features", "--cov=main",
    "--cov-report=term-missing:skip-covered",
    "--cov-report=html:$CoverageHtml",
    "--cov-fail-under=70.0"
)

# pydoclint 检查源码中的文档字符串是否与函数签名保持一致。
$Pydoclint = Join-Path $ScriptsRoot "pydoclint.exe"
$PydoclintArgs = @(
    # 文档字符串采用 Google 风格。
    "--style", "google",
    # 要求参数类型标注出现在 Python 函数签名中。
    "--arg-type-hints-in-signature=True",
    # 不要求在 Google 文档字符串的 Args 段重复写参数类型，避免类型信息维护两份。
    "--arg-type-hints-in-docstring=False",
    # 允许类和 __init__ 同时有 docstring（更灵活的组织方式）。
    "--allow-init-docstring=True",
    # 使用 baseline 忽略现有的违规，新增问题才会导致失败。
    "--baseline", ".cache/pydoclint_baseline.txt"
) + $SourcePaths
Invoke-Check "Pydoclint signature consistency" $Pydoclint $PydoclintArgs

# codespell 扫描源码、测试和指定项目文档中的常见英文拼写错误。
$Codespell = Join-Path $ScriptsRoot "codespell.exe"
$CodespellArgs = @(
    # 允许业务缩写和外部字段名，词条逐行维护在独立文件中。
    "--ignore-words", (Join-Path $ConfigRoot "codespell-ignore.txt"),
    # 跳过缓存、版本控制目录、虚拟环境、构建产物和历史目录。
    "--skip", ".cache,.git,.venv,build,dist,downloads,logs,tests_old",
    # quiet level 2 隐藏低优先级提示，但仍保留会导致检查失败的拼写错误。
    "--quiet-level", "2"
) + $CheckedPaths + @("README.md", "tools\README.md")
Invoke-Check "Codespell" $Codespell $CodespellArgs

# 重型检查默认开启；-SkipHeavy 可用于本地快速迭代。
if (-not $SkipHeavy) {
    # 对关键契约模块启用 typeguard，运行测试时验证集合中的所有元素类型。
    Invoke-Check "Runtime typeguard" $Python @(
        "-m", "pytest",
        "tests\unit\corepkg\contracts\test_envelope.py",
        "tests\unit\corepkg\contracts\test_rule.py",
        "tests\unit\corepkg\contracts\test_properties.py",
        "--typeguard-packages=corepkg.contracts.envelope,corepkg.contracts.rule",
        "--typeguard-collection-check-strategy=ALL_ITEMS",
        "-q"
    )
}

# detect-secrets-hook 需要一个 Git 工作树中的受跟踪文件清单；直接读取清单可避免扫描缓存和未纳入版本控制的临时文件。
$TrackedFiles = @(git ls-files)
if ($LASTEXITCODE -ne 0 -or $TrackedFiles.Count -eq 0) {
    Write-Error "Detect secrets requires a Git worktree with tracked files."
    $failures.Add("Detect secrets")
} else {
    # --no-verify 让 hook 直接检查传入的文件，不尝试把自身作为 Git 提交 hook 安装或再次调度。
    Invoke-Check "Detect secrets" (Join-Path $ScriptsRoot "detect-secrets-hook.exe") (@("--no-verify") + $TrackedFiles)
}

# 只有未跳过重型检查且未显式跳过 mutation 时，才启动 WSL 中的 mutmut。
if (-not $SkipHeavy -and -not $SkipMutation) {
    $MutationGate = Join-Path $ProjectRoot "tools\quality\mutation_gate.ps1"
    Invoke-Check "Mutation testing" "powershell.exe" @(
        # 不加载用户 PowerShell 配置，保证子进程行为可重复。
        "-NoProfile",
        # 当前脚本只为本次调用绕过执行策略，不修改系统或用户策略。
        "-ExecutionPolicy", "Bypass",
        "-File", $MutationGate,
        "-ProjectRoot", $ProjectRoot
    )
}

# 默认运行严格的依赖漏洞审计；-SkipAudit 只影响 pip-audit，不会跳过其他安全检查。
if (-not $SkipAudit) {
    Invoke-Check "CVE audit" $Python @(
        "-m", "pip_audit",
        # 审计开发依赖集合，因为质量门禁本身依赖其中的工具。
        "-r", "requirements-dev.txt",
        # 缓存漏洞数据库或网络响应，减少重复下载。
        "--cache-dir", ".cache/pip-audit",
        # 将无法解析或发现的审计问题视为失败，而不是仅输出警告。
        "--strict"
    )
}

# ---- Go watchdog 检查 ----
# Go 不是 Python 质量门禁的硬依赖；仅当 go 可执行文件和 watchdog 目录都存在时运行。
$Go = Get-Command go -ErrorAction SilentlyContinue
if ($Go) {
    $WatchdogDir = Join-Path $ProjectRoot "watchdog"
    if (Test-Path $WatchdogDir) {
        Write-Host "`n=== Go watchdog ===" -ForegroundColor Cyan
        $global:LASTEXITCODE = 0

        Push-Location $WatchdogDir
        try {
            # 运行 Go 单元测试，验证 watchdog 的功能行为。
            & go test ./...
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog tests") }

            # 运行静态检查，捕获 Go 编译器未覆盖的可疑构造。
            & go vet ./...
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog vet") }

            # 构建 Windows 可执行文件，确认当前平台的发布产物可以生成。
            & go build -o watchdog.exe .
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog build (windows)") }

            # 在 Windows 上交叉编译 Linux amd64 版本，验证跨平台发布路径。
            $env:GOOS = "linux"; $env:GOARCH = "amd64"
            & go build -o watchdog .
            # 删除临时 Linux 制品，避免覆盖仓库中的同名文件或留下未跟踪产物。
            Remove-Item "watchdog" -ErrorAction SilentlyContinue
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog build (linux cross-compile)") }
            # 清理本次交叉编译设置，避免污染调用方 PowerShell 会话。
            Remove-Item env:GOOS, env:GOARCH
        } finally {
            # 无论 Go 检查是否抛出异常，都恢复进入该目录前的工作目录。
            Pop-Location
        }
    }
}

# 统一处理失败项：至少一项失败时返回 1，供 CI 或提交脚本判定门禁未通过。
if ($failures.Count -gt 0) {
    Write-Host "`nFailed checks: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}

Write-Host "`nAll quality checks passed." -ForegroundColor Green
