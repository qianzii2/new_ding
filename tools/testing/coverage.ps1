# =============================================================================
# 中文说明：tools/testing/coverage.ps1 是 test.ps1 的“覆盖率增强版”。
#
# 行为要点：
#   - 与 test.ps1 共享相同的参数解析与项目路径解析逻辑；
#   - 通过设置 $env:COVERAGE_FILE 显式指定 coverage.py 的数据文件位置；
#   - 调用 pytest-cov，覆盖率数据写入 .cache/coverage/.coverage，
#     HTML 报告输出到 .cache/coverage/html/；
#   - 通过 --cov-fail-under=70.0 与 tools/quality/.coveragerc 中的 fail_under 保持一致；
#   - 把任意剩余参数继续透传给 pytest。
#
# 退出码 0/1 由 pytest 与 coverage 联合决定；
# 退出码 2 表示项目虚拟环境未找到。
# =============================================================================
[CmdletBinding()]
param(
    # 测试入口路径或目录；默认是 tests/ 整体。
    [string]$Path = "tests",
    # 接收所有未绑定的剩余参数，会原样追加到 pytest 调用。
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$PytestArgs
)

# 与 test.ps1 相同的项目根解析方式，避免在子目录调用时路径错位。
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
# 把 coverage 数据集中到 .cache/coverage/，避免覆盖默认的 .coverage 文件。
$CoverageFile = Join-Path $ProjectRoot ".cache\coverage\.coverage"
# HTML 报告目录，由 pytest-cov 在测试结束时生成。
$HtmlDirectory = Join-Path $ProjectRoot ".cache\coverage\html"

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

# 显式创建覆盖率目录，避免 coverage.py 在目录不存在时报错。
# Split-Path 取出 $CoverageFile 的目录部分，与 HTML 目录一起创建。
New-Item -ItemType Directory -Force -Path (Split-Path $CoverageFile), $HtmlDirectory | Out-Null
# 把覆盖数据库位置通过环境变量告诉 pytest-cov。
$env:COVERAGE_FILE = $CoverageFile
# Hypothesis 示例数据库路径同样集中到缓存目录。
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $ProjectRoot ".cache\hypothesis"

# 使用统一的 coverage.py 配置：分支开关、源码范围、exclude_also 等都从此处加载。
$CoverageConfig = Join-Path $ProjectRoot "tools\quality\.coveragerc"
# 切换到仓库根目录，确保 pytest.ini 中的相对路径和测试根生效。
Set-Location $ProjectRoot
# 调用 pytest-cov：
#   --cov=<module>      显式声明需要测量覆盖率的源码包/模块；
#   --cov-report        同时输出终端报告和 HTML 报告；
#   --cov-fail-under    与 .coveragerc 保持一致的 70% 阈值；
#   @PytestArgs         透传用户传入的其余参数。
& $Python -m pytest $Path `
    --cov-config $CoverageConfig `
    --cov=corepkg `
    --cov=adapters `
    --cov=app `
    --cov=features `
    --cov=main `
    --cov-report=term-missing `
    "--cov-report=html:$HtmlDirectory" `
    --cov-fail-under=70.0 `
    @PytestArgs
exit $LASTEXITCODE
