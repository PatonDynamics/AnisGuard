$ErrorActionPreference = "Stop"

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$packager = Join-Path $repoRoot "scripts\package_release.py"

$python = Get-Command py -ErrorAction SilentlyContinue
if ($python) {
    & $python.Source -3 $packager windows
} else {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) {
        throw "Python 3 is required to build the release archive."
    }
    & $python.Source $packager windows
}

if ($LASTEXITCODE -ne 0) {
    throw "Windows release packaging failed with exit code $LASTEXITCODE."
}
