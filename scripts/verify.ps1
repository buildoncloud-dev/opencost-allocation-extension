$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    python scripts/verify.py @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
