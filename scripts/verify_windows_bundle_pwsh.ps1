<#
.SYNOPSIS
    Automated PowerShell 5.1 AST, binary, launcher, and parity verifier for AnisGuard Windows ZIP bundles.
.DESCRIPTION
    Runs cleanly on Linux (via pwsh) or Windows (PowerShell 5.1 / 7+) without modifying the repository.
    Extracts the newest (or specified) AnisGuard-Windows-*.zip to a temporary directory and verifies:
      1. Zero PowerShell syntax errors across EVERY .ps1 file in the archive.
      2. Zero PowerShell 7-only syntax constructs (??, ??=, ternary ?:, &&, ||, -AsHashtable) that break stock Windows PowerShell 5.1.
      3. Valid PE32+ x86-64 Windows executable header on gem-core.exe.
      4. Presence of canonical v1.8/v1.9 modules (turn_router.py, skill_vault.py, cold_archive.py, unified_learning.py, spot_check_ritual.py).
      5. Source Lens 0.3.0 parity inside the Windows archive.
      6. Required Windows .bat launchers present with zero private host paths.
#>
param(
    [string]$ZipPath = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($ZipPath)) {
    $candidates = @(Get-ChildItem -Path (Join-Path $RepoRoot "release-bundle") -Recurse -Filter "AnisGuard-Windows-*.zip" -File | Sort-Object LastWriteTime -Descending)
    if ($candidates.Count -eq 0) {
        Write-Error "No AnisGuard-Windows-*.zip found under release-bundle/."
        exit 1
    }
    $ZipPath = $candidates[0].FullName
}

if (-not (Test-Path -LiteralPath $ZipPath)) {
    Write-Error "Windows bundle not found: $ZipPath"
    exit 1
}

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("anisguard-win-verify-" + [System.Guid]::NewGuid().ToString("N").Substring(0, 10))
New-Item -ItemType Directory -Path $TempDir -Force | Out-Null

$Failures = New-Object System.Collections.Generic.List[string]
$ChecksPassed = 0

try {
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $TempDir -Force
    $RootDir = Join-Path $TempDir "AnisGuard-Release"
    if (-not (Test-Path -LiteralPath $RootDir)) {
        $Failures.Add("Missing AnisGuard-Release top-level folder in archive.")
    }

    # 1 & 2. Parse every .ps1 file with the official PowerShell AST parser & check PS 5.1 safety
    $Ps1Files = @(Get-ChildItem -Path $RootDir -Recurse -Filter "*.ps1" -File)
    if ($Ps1Files.Count -eq 0) {
        $Failures.Add("No .ps1 files found in Windows archive.")
    }
    foreach ($f in $Ps1Files) {
        $tokens = $null
        $errors = $null
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errors)
        if ($errors -and $errors.Count -gt 0) {
            $Failures.Add("PS parse error in $($f.Name): $($errors[0].Message) (line $($errors[0].Extent.StartLineNumber))")
            continue
        }
        # Detect PS7-only AST nodes / operators that fail on stock Windows PowerShell 5.1
        $ps7Nodes = $ast.FindAll({
            param($node)
            $t = $node.GetType().Name
            return ($t -eq "TernaryExpressionAst" -or $t -eq "PipelineChainAst")
        }, $true)
        if ($ps7Nodes -and @($ps7Nodes).Count -gt 0) {
            $first = @($ps7Nodes)[0]
            $Failures.Add("PS7-only syntax ($($first.GetType().Name)) in $($f.Name) line $($first.Extent.StartLineNumber) breaks Windows PowerShell 5.1")
        }
        foreach ($tok in $tokens) {
            if ($tok.Kind -in @("QuestionQuestion", "QuestionQuestionEquals")) {
                $Failures.Add("PS7-only null-coalescing operator ($($tok.Kind)) in $($f.Name) line $($tok.Extent.StartLineNumber)")
            }
        }
        $raw = Get-Content -LiteralPath $f.FullName -Raw
        if ($f.Name -ne "verify_windows_bundle_pwsh.ps1" -and $raw -match "ConvertFrom-Json[^\r\n]*-AsHashtable") {
            $Failures.Add("PS7-only ConvertFrom-Json -AsHashtable found in $($f.Name)")
        }
    }
    $ChecksPassed++

    # 3. Verify gem-core.exe PE32+ x86-64 executable signature (MZ + PE\0\0 + 0x8664 AMD64)
    $ExePath = Join-Path $RootDir "gem-core.exe"
    if (-not (Test-Path -LiteralPath $ExePath)) {
        $Failures.Add("gem-core.exe missing from Windows archive.")
    } else {
        $bytes = [System.IO.File]::ReadAllBytes($ExePath)
        if ($bytes.Length -lt 1024 -or $bytes[0] -ne 0x4D -or $bytes[1] -ne 0x5A) {
            $Failures.Add("gem-core.exe does not have a valid Windows MZ header.")
        } else {
            $peOffset = [System.BitConverter]::ToInt32($bytes, 0x3C)
            $isPe = ($peOffset + 6 -lt $bytes.Length) -and ($bytes[$peOffset] -eq 0x50) -and ($bytes[$peOffset+1] -eq 0x45) -and ($bytes[$peOffset+2] -eq 0) -and ($bytes[$peOffset+3] -eq 0)
            $machine = [System.BitConverter]::ToUInt16($bytes, $peOffset + 4)
            if (-not $isPe -or $machine -ne 0x8664) {
                $Failures.Add("gem-core.exe is not a valid PE32+ x86-64 Windows binary (machine=0x$($machine.ToString('X4'))).")
            }
        }
    }
    $ChecksPassed++

    # 4. Verify required Windows launchers & core Python modules
    $RequiredRelPaths = @(
        "server.ps1",
        "server.py",
        "Setup-AnisGuard.bat",
        "Workspace-Shield-Pro.bat",
        "Deploy-Shield.ps1",
        "Remove-Shield.ps1",
        "anisguard/core/turn_router.py",
        "anisguard/core/skill_vault.py",
        "cold_archive.py",
        "unified_learning.py",
        "anisguard/core/live_pulse.py",
        "scripts/spot_check_ritual.py",
        "tools/source-lens/package.json",
        "tools/source-lens/dist/structural-parser.js",
        "plugins/anisguard-antigravity/mcp_app_server.py",
        "plugins/anisguard-antigravity/ui_app.html"
    )
    foreach ($rel in $RequiredRelPaths) {
        $target = Join-Path $RootDir $rel
        if (-not (Test-Path -LiteralPath $target)) {
            $Failures.Add("Missing required Windows bundle file: $rel")
        }
    }
    $ChecksPassed++

    # 5. Verify Source Lens 0.3.0 parity inside the Windows bundle
    $SlPkgPath = Join-Path $RootDir "tools/source-lens/package.json"
    if (Test-Path -LiteralPath $SlPkgPath) {
        $slPkg = Get-Content -LiteralPath $SlPkgPath -Raw | ConvertFrom-Json
        if ($slPkg.version -ne "0.3.0") {
            $Failures.Add("Windows bundle Source Lens version is '$($slPkg.version)', expected '0.3.0'.")
        }
    }
    $ChecksPassed++

    # 6. Verify .bat launchers contain zero private Linux user paths
    $BatFiles = @(Get-ChildItem -Path $RootDir -Filter "*.bat" -File)
    foreach ($bf in $BatFiles) {
        $btxt = Get-Content -LiteralPath $bf.FullName -Raw
        if ($btxt -match "/home/[a-zA-Z0-9._-]+") {
            $Failures.Add("Private Linux home path found inside Windows launcher $($bf.Name).")
        }
    }
    $ChecksPassed++

    Write-Host "========================================================================"
    Write-Host ("  ANISGUARD WINDOWS BUNDLE PWSH VERIFICATION  [{0}]" -f $(if ($Failures.Count -eq 0) { "PASS" } else { "FAIL" }))
    Write-Host "  Archive:   $ZipPath"
    Write-Host "  PS1 files: $($Ps1Files.Count) parsed (strict Windows PowerShell 5.1 AST)"
    Write-Host "  BAT files: $($BatFiles.Count) checked | gem-core.exe PE32+ x86-64 verified"
    Write-Host "  Checks:    $ChecksPassed / 5 completed | Failures: $($Failures.Count)"
    if ($Failures.Count -gt 0) {
        Write-Host "------------------------------------------------------------------------"
        foreach ($err in $Failures) {
            Write-Host "  [FAIL] $err"
        }
    }
    Write-Host "========================================================================"
    if ($Failures.Count -gt 0) { exit 1 }
} finally {
    if (Test-Path -LiteralPath $TempDir) {
        Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
