[CmdletBinding()]
param(
    [switch]$SkipSemgrep,
    [switch]$SkipAudit
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$ConfigRoot = Join-Path $ProjectRoot "tools\quality"

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

Set-Location $ProjectRoot
$failures = [System.Collections.Generic.List[string]]::new()

function Invoke-Check {
    param(
        [Parameter(Mandatory)]
        [string]$Name,
        [Parameter(Mandatory)]
        [string[]]$Arguments
    )

    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) {
        $failures.Add($Name)
    }
}

$RuffConfig = Join-Path $ConfigRoot "ruff.toml"
Invoke-Check "Ruff lint" @("-m", "ruff", "check", "--config", $RuffConfig, "--cache-dir", ".cache/ruff", ".")
Invoke-Check "Ruff format" @("-m", "ruff", "format", "--check", "--config", $RuffConfig, "--cache-dir", ".cache/ruff", ".")
Invoke-Check "Basedpyright" @("-m", "basedpyright", "--project", (Join-Path $ConfigRoot "pyrightconfig.json"))
Invoke-Check "Mypy" @("-m", "mypy", "--config-file", (Join-Path $ConfigRoot "mypy.ini"))
Invoke-Check "Pylint" @("-m", "pylint", "--rcfile", (Join-Path $ConfigRoot "pylintrc"), "corepkg", "adapters", "app", "features", "main.py")
Invoke-Check "Bandit" @("-m", "bandit", "-c", (Join-Path $ConfigRoot "bandit.yaml"), "-r", "corepkg", "adapters", "app", "features", "main.py", "-ll")

if (-not $SkipSemgrep) {
    Invoke-Check "Semgrep" @("-m", "semgrep", "scan", "--config", "auto", "--error", ".")
}

Invoke-Check "Vulture" @("-m", "vulture", "--exclude", ".venv,tests_old,build,dist", "--min-confidence", "90", "--sort-by-size", "corepkg", "adapters", "app", "features", "main.py")
Invoke-Check "Xenon" @("-m", "xenon", "--max-absolute", "B", "--max-modules", "A", "--max-average", "A", "corepkg", "adapters", "app", "features", "main.py")
Invoke-Check "Interrogate" @("-m", "interrogate", "--fail-under", "100", "--exclude", ".venv", "--exclude", "tests", "--exclude", "tests_old", "--exclude", "build", "--exclude", "dist", ".")
Invoke-Check "Deptry" @("-m", "deptry", ".", "--extend-exclude", ".venv", "--extend-exclude", "tests_old", "--extend-exclude", "build", "--extend-exclude", "dist")
Invoke-Check "Detect secrets" @("-m", "detect_secrets", "scan", "--all-files")

if (-not $SkipAudit) {
    Invoke-Check "Dependency audit" @("-m", "pip_audit", "-r", "requirements.txt", "-r", "requirements-dev.txt")
}

if ($failures.Count -gt 0) {
    Write-Host "`nFailed checks: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}

Write-Host "`nAll static analysis checks passed." -ForegroundColor Green
