# =============================================================================
# 中文说明：tools/testing/test.ps1 是项目测试运行的轻量入口。
#
# 行为要点：
#   - 仅调用 pytest，不做任何覆盖率或静态分析；
#   - 所有参数透传给 pytest，便于复用 `-k`、`-m`、`-x`、`-q` 等选项；
#   - 退出码原样返回，CI 可以直接消费。
#
# 常用调用方式：
#   .\tools\testing\test.ps1                                 # 跑全部（pytest.ini 中默认排除 benchmark）
#   .\tools\testing\test.ps1 -Path tests\unit\features        # 只跑指定子目录
#   .\tools\testing\test.ps1 -k handler -m "not benchmark"    # 按关键字 + 标记过滤
# =============================================================================
[CmdletBinding()]
param(
    # 测试入口路径或目录；默认是 tests/ 整体。
    [string]$Path = "tests",
    # 接收所有未绑定的剩余参数；会原样追加到 pytest 调用。
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$PytestArgs
)

# 以脚本所在位置为基准解析仓库根目录，使脚本可以放在任意当前目录下调用。
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
# 与质量门禁保持一致，统一使用项目虚拟环境内的 Python 解释器。
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

# 没有虚拟环境时立即报错并以 2 退出；2 表示环境前置条件不满足。
if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

# 在调用 pytest 之前切换到仓库根目录，保证 pytest.ini 和路径解析生效。
Set-Location $ProjectRoot
# 集中 Hypothesis 的数据库到缓存目录，避免在源码目录生成 .hypothesis。
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $ProjectRoot ".cache\hypothesis"
# 将参数数组展开传给 pytest，捕获原生退出码以便调用方继续处理。
& $Python -m pytest $Path @PytestArgs
exit $LASTEXITCODE
