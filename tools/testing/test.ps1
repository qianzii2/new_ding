[CmdletBinding()]
param(
    [string]$Path = "tests",
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$PytestArgs
)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

Set-Location $ProjectRoot
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $ProjectRoot ".cache\hypothesis"
& $Python -m pytest $Path @PytestArgs
exit $LASTEXITCODE
