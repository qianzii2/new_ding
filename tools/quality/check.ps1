[CmdletBinding()]
param(
    [switch]$SkipAudit,
    [switch]$SkipMutation,
    [switch]$SkipHeavy
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$ScriptsRoot = Join-Path $ProjectRoot ".venv\Scripts"
$ConfigRoot = Join-Path $ProjectRoot "tools\quality"
$SourcePaths = @("corepkg", "adapters", "app", "features", "main.py")
$CheckedPaths = $SourcePaths + @("tests")

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

Set-Location $ProjectRoot
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $ProjectRoot ".cache\hypothesis"
$failures = [System.Collections.Generic.List[string]]::new()

function Invoke-Check {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Executable,
        [Parameter(Mandatory)][string[]]$Arguments
    )

    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $global:LASTEXITCODE = 0
    try {
        & $Executable @Arguments
        if (-not $? -or $LASTEXITCODE -ne 0) {
            $failures.Add($Name)
        }
    } catch {
        Write-Error $_
        $failures.Add($Name)
    }
}

& $Python -c "import sys; raise SystemExit(sys.version_info[:2] != (3, 12))"
if ($LASTEXITCODE -ne 0) {
    Write-Error "Quality checks require Python 3.12 exactly."
    exit 2
}

Invoke-Check "Environment consistency" $Python @("-m", "pip", "check")

$RuffConfig = Join-Path $ConfigRoot "ruff.toml"
Invoke-Check "Ruff lint (ALL)" $Python (@("-m", "ruff", "check", "--config", $RuffConfig) + $CheckedPaths)
Invoke-Check "Ruff format" $Python (@("-m", "ruff", "format", "--check", "--config", $RuffConfig) + $CheckedPaths)

# Pyrefly is the only type checker allowed to fail the quality gate.
$PyreflyArgs = @(
    "check",
    "--config", (Join-Path $ConfigRoot "pyrefly.toml"),
    "--python-interpreter-path", $Python
) + $SourcePaths
Invoke-Check "Pyrefly strict" (Join-Path $ScriptsRoot "pyrefly.exe") $PyreflyArgs

Invoke-Check "Deptry" $Python @(
    "-m", "deptry", ".",
    "--extend-exclude", ".venv|tests_old|build|dist|downloads|logs",
    "--per-rule-ignores", "DEP001=selectolax|playwright|ddddocr"
)
$ImportLinter = Join-Path $ScriptsRoot "lint-imports.exe"
Invoke-Check "Import Linter" $ImportLinter @(
    "--config", (Join-Path $ConfigRoot "importlinter.ini"),
    "--cache-dir", ".cache/import-linter"
)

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

$Pydoclint = Join-Path $ScriptsRoot "pydoclint.exe"
$PydoclintArgs = @(
    "--style", "google",
    "--arg-type-hints-in-signature", "True",
    "--arg-type-hints-in-docstring", "False",
    "--skip-checking-private-functions", "True",
    "--check-class-attributes", "False",
    "--baseline", (Join-Path $ConfigRoot "pydoclint-baseline.txt"),
    "--auto-regenerate-baseline", "False"
) + $SourcePaths
Invoke-Check "Pydoclint signature consistency" $Pydoclint $PydoclintArgs

$Codespell = Join-Path $ScriptsRoot "codespell.exe"
$CodespellArgs = @(
    "--ignore-words", (Join-Path $ConfigRoot "codespell-ignore.txt"),
    "--skip", ".cache,.git,.venv,build,dist,downloads,logs,tests_old",
    "--quiet-level", "2"
) + $CheckedPaths + @("README.md", "tools\README.md")
Invoke-Check "Codespell" $Codespell $CodespellArgs

if (-not $SkipHeavy) {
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

$TrackedFiles = @(git ls-files)
if ($LASTEXITCODE -ne 0 -or $TrackedFiles.Count -eq 0) {
    Write-Error "Detect secrets requires a Git worktree with tracked files."
    $failures.Add("Detect secrets")
} else {
    Invoke-Check "Detect secrets" (Join-Path $ScriptsRoot "detect-secrets-hook.exe") (@("--no-verify") + $TrackedFiles)
}

if (-not $SkipHeavy -and -not $SkipMutation) {
    $MutationGate = Join-Path $ProjectRoot "tools\quality\mutation_gate.ps1"
    Invoke-Check "Mutation testing" "powershell.exe" @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", $MutationGate,
        "-ProjectRoot", $ProjectRoot
    )
}

if (-not $SkipAudit) {
    Invoke-Check "CVE audit" $Python @(
        "-m", "pip_audit",
        "-r", "requirements-dev.txt",
        "--cache-dir", ".cache/pip-audit",
        "--strict"
    )
}

# ---- Go watchdog checks ----
$Go = Get-Command go -ErrorAction SilentlyContinue
if ($Go) {
    $WatchdogDir = Join-Path $ProjectRoot "watchdog"
    if (Test-Path $WatchdogDir) {
        Write-Host "`n=== Go watchdog ===" -ForegroundColor Cyan
        $global:LASTEXITCODE = 0

        Push-Location $WatchdogDir
        try {
            & go test ./...
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog tests") }

            & go vet ./...
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog vet") }

            & go build -o watchdog.exe .
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog build (windows)") }

            # Linux cross-compile
            $env:GOOS = "linux"; $env:GOARCH = "amd64"
            & go build -o watchdog .
            Remove-Item "watchdog" -ErrorAction SilentlyContinue
            if ($LASTEXITCODE -ne 0) { $failures.Add("Go watchdog build (linux cross-compile)") }
            Remove-Item env:GOOS, env:GOARCH
        } finally {
            Pop-Location
        }
    }
}

if ($failures.Count -gt 0) {
    Write-Host "`nFailed checks: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}

Write-Host "`nAll quality checks passed." -ForegroundColor Green
