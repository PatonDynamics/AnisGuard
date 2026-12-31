param (
    [Parameter(Mandatory=$false)]
    [string]$TargetFile = "..\gem-core.exe",
    
    [Parameter(Mandatory=$false)]
    [string]$CertPath = $env:SIGNING_CERT_PATH,
    
    [Parameter(Mandatory=$false)]
    [string]$CertPassword = $env:SIGNING_CERT_PASSWORD
)

# Workspace Shield (AnisGuard) Authenticode Signing Script
# Uses signtool.exe to sign the gem-core backend executable for Windows release.

Write-Host "========================================"
Write-Host " AnisGuard Windows Binary Signer"
Write-Host "========================================"

if (-not (Test-Path $TargetFile)) {
    Write-Error "Target binary not found: $TargetFile"
    exit 1
}

if ([string]::IsNullOrEmpty($CertPath) -or -not (Test-Path $CertPath)) {
    Write-Error "Valid Code Signing Certificate (PFX) path is required. Set `$env:SIGNING_CERT_PATH or pass -CertPath."
    exit 1
}

if ([string]::IsNullOrEmpty($CertPassword)) {
    Write-Warning "No certificate password provided. If the PFX is password-protected, this will fail."
}

# Look for signtool.exe in standard Windows SDK paths
$SigntoolPaths = @(
    "C:\Program Files (x86)\Windows Kits\10\bin\10.0.*\x64\signtool.exe",
    "C:\Program Files (x86)\Windows Kits\8.1\bin\x64\signtool.exe"
)

$Signtool = $null
foreach ($Path in $SigntoolPaths) {
    $Resolved = Resolve-Path $Path -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Path -First 1
    if ($Resolved -and (Test-Path $Resolved)) {
        $Signtool = $Resolved
        break
    }
}

if (-not $Signtool) {
    Write-Error "signtool.exe not found! Please install the Windows SDK."
    exit 1
}

Write-Host "Found signtool at: $Signtool"
Write-Host "Signing $TargetFile using certificate $CertPath..."

$TimestampServer = "http://timestamp.digicert.com"

# Build signtool arguments
$Args = @("sign", "/f", $CertPath, "/fd", "SHA256", "/tr", $TimestampServer, "/td", "SHA256")
if (-not [string]::IsNullOrEmpty($CertPassword)) {
    $Args += "/p"
    $Args += $CertPassword
}
$Args += $TargetFile

# Execute
& $Signtool $Args

if ($LASTEXITCODE -eq 0) {
    Write-Host "Success! Binary $TargetFile has been signed and timestamped."
} else {
    Write-Error "signtool failed with exit code $LASTEXITCODE."
    exit $LASTEXITCODE
}
