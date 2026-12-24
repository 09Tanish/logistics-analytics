<#
.SYNOPSIS
    Creates the Python virtual environment for Olist Analytics on Windows.

.DESCRIPTION
    Run from the project root in PowerShell:
        powershell -ExecutionPolicy Bypass -File scripts\windows\setup_dev.ps1

    It:
      1. Creates .venv with the Python launcher (py -3.11 or newer).
      2. Installs the exact dependency versions from requirements.lock, then
         the project itself (editable).
      3. Creates .env from .env.example if it does not exist yet.
      4. Prints the effective configuration (the password is masked).

    It does NOT install MySQL or change any database. See README.md.
#>
[CmdletBinding()]
param(
    [string]$PythonVersion = "3.11"
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $ProjectRoot

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python launcher 'py' not found. Install Python $PythonVersion+ from python.org."
}

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment (.venv)..."
    py -$PythonVersion -m venv .venv
}

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
& $Python -m pip install --upgrade pip
& $Python -m pip install "--only-binary=:all:" --require-hashes -r requirements.lock
if ($LASTEXITCODE -ne 0) { throw "Installing the locked dependencies failed (see above)." }
& $Python -m pip install --no-deps --no-build-isolation -e .
if ($LASTEXITCODE -ne 0) { throw "Installing the project failed (see above)." }

# Pre-commit guard: refuses commits containing original data, real-data
# reports, credentials or local artefacts (see README.md).
git config core.hooksPath .githooks
Write-Host "Enabled the pre-commit guard (.githooks/pre-commit)."

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. Edit it and set OLIST_DB_PASSWORD and OLIST_RAW_DATA_DIR."
}

Write-Host "`nEffective configuration:"
& (Join-Path $ProjectRoot ".venv\Scripts\olist-check-config.exe")

Write-Host "`nNext steps:"
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "  olist-check-sources        # verify your Olist CSV files"
Write-Host "  pytest                     # run the test suite"
