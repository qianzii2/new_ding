[CmdletBinding()]
param(
    [string]$ProjectRoot
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Error "mutmut 3.x requires WSL on Windows. Install a Python 3.12 WSL distribution."
    exit 2
}

$ResolvedProjectRoot = (Resolve-Path $ProjectRoot).Path
if ($ResolvedProjectRoot -notmatch '^(?<drive>[A-Za-z]):\\(?<path>.*)$') {
    Write-Error "Project root must be an absolute Windows path: $ResolvedProjectRoot"
    exit 2
}
$WslProjectRoot = "/mnt/$($Matches.drive.ToLower())/$($Matches.path -replace '\\', '/')"
$ShellProjectRoot = $WslProjectRoot.Replace("'", "'\\''")
$WslDistro = if ($env:MUTMUT_WSL_DISTRO) { $env:MUTMUT_WSL_DISTRO } else { "Debian" }
$WslPython = "$WslProjectRoot/.cache/wsl-uv/venv/bin/python"
$ShellPython = $WslPython.Replace("'", "'\\''")
$WslCommand = "cd '$ShellProjectRoot' && rm -rf mutants '$ShellProjectRoot/.cache/mutants' && export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 HYPOTHESIS_STORAGE_DIRECTORY='$ShellProjectRoot/.cache/hypothesis-wsl' && if [ -x '$ShellPython' ]; then '$ShellPython' -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' && '$ShellPython' -m mutmut run; else python3 -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' && python3 -m mutmut run; fi; MutationExitCode=$?; if [ -d mutants ]; then mkdir -p '$ShellProjectRoot/.cache' && mv mutants '$ShellProjectRoot/.cache/mutants'; fi; exit $MutationExitCode"
& wsl.exe --distribution $WslDistro -- sh -c $WslCommand
exit $LASTEXITCODE
