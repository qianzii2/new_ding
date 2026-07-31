# =============================================================================
# 中文说明：mutmut 3.x 在 Windows 上通过 WSL 执行。
# 本脚本负责把 Windows 项目路径转换为 WSL 路径，选择 WSL 中的 Python，
# 运行 mutmut，并把 mutmut 生成的 mutants 目录移入 .cache，最后原样传递退出码。
#
# 环境变量：
#   MUTMUT_WSL_DISTRO  指定 WSL 发行版名称；未设置时使用 Debian。
#
# 退出码约定：
#   0 = mutmut 成功完成；
#   1 = mutmut 发现测试或变异测试失败；
#   2 = Windows/WSL/Python 前置条件不满足。
# =============================================================================
[CmdletBinding()]
param(
    # 由 check.ps1 传入的仓库根目录；必须是绝对 Windows 路径。
    [string]$ProjectRoot
)

# 变异测试需要可靠地完成路径转换和子进程调用；任意未处理错误都应立即终止。
$ErrorActionPreference = "Stop"
# mutmut 3.x 在 Windows 上依赖 WSL；先检查命令是否可用，再构造 WSL 命令。
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Error "mutmut 3.x requires WSL on Windows. Install a Python 3.12 WSL distribution."
    exit 2
}

# 解析传入路径，确保后续传给 WSL 的是规范化的绝对路径。
$ResolvedProjectRoot = (Resolve-Path $ProjectRoot).Path
# Windows 路径必须匹配“盘符:\路径”格式，才能安全映射到 /mnt/<drive>/...。
if ($ResolvedProjectRoot -notmatch '^(?<drive>[A-Za-z]):\\(?<path>.*)$') {
    Write-Error "Project root must be an absolute Windows path: $ResolvedProjectRoot"
    exit 2
}
# WSL 使用小写盘符和正斜杠，例如 C:\repo -> /mnt/c/repo。
$WslProjectRoot = "/mnt/$($Matches.drive.ToLower())/$($Matches.path -replace '\\', '/')"
# 在 sh 单引号字符串中转义单引号，防止路径字符破坏 shell 命令边界。
$ShellProjectRoot = $WslProjectRoot.Replace("'", "'\\''")
# 允许通过环境变量选择发行版；未指定时采用项目默认的 Debian。
$WslDistro = if ($env:MUTMUT_WSL_DISTRO) { $env:MUTMUT_WSL_DISTRO } else { "Debian" }
# 若之前已经用 uv 准备过 WSL 虚拟环境，优先复用它以减少安装和版本漂移。
$WslPython = "$WslProjectRoot/.cache/wsl-uv/venv/bin/python"
$ShellPython = $WslPython.Replace("'", "'\\''")
# 在一次 sh -c 中完成清理、环境变量设置、Python 版本验证、mutmut 执行和结果归档。
# 先尝试项目缓存中的 Python；不存在时回退到发行版的 python3。
$WslCommand = "cd '$ShellProjectRoot' && rm -rf mutants '$ShellProjectRoot/.cache/mutants' && export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 HYPOTHESIS_STORAGE_DIRECTORY='$ShellProjectRoot/.cache/hypothesis-wsl' && if [ -x '$ShellPython' ]; then '$ShellPython' -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' && '$ShellPython' -m mutmut run; else python3 -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' && python3 -m mutmut run; fi; MutationExitCode=$?; if [ -d mutants ]; then mkdir -p '$ShellProjectRoot/.cache' && mv mutants '$ShellProjectRoot/.cache/mutants'; fi; exit $MutationExitCode"
# 使用指定发行版调用 POSIX shell；最后将 WSL 的退出码交给 Windows 调用方。
& wsl.exe --distribution $WslDistro -- sh -c $WslCommand
exit $LASTEXITCODE
