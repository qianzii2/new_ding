[CmdletBinding()]
param(
    [string]$Path = "tests",
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$PytestArgs
)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$CoverageFile = Join-Path $ProjectRoot ".cache\coverage\.coverage"
$HtmlDirectory = Join-Path $ProjectRoot ".cache\coverage\html"

if (-not (Test-Path $Python)) {
    Write-Error "Project virtual environment not found: $Python"
    exit 2
}

New-Item -ItemType Directory -Force -Path (Split-Path $CoverageFile), $HtmlDirectory | Out-Null
$env:COVERAGE_FILE = $CoverageFile

Set-Location $ProjectRoot
& $Python -m pytest $Path `
    --cov=corepkg `
    --cov=adapters `
    --cov=app `
    --cov=features `
    --cov=main `
    --cov-report=term-missing `
    "--cov-report=html:$HtmlDirectory" `
    @PytestArgs
exit $LASTEXITCODE
