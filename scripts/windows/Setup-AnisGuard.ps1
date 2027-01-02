# AnisGuard Pro - Windows Installer
# Installs to %USERPROFILE%\AnisGuard, creates Desktop shortcut.
# ASCII-only: compatible with PowerShell 5.1 (Windows 11 default).

param([switch]$NoLaunch)

$ErrorActionPreference = "Stop"
$scriptDir = [IO.Path]::GetFullPath($PSScriptRoot)
$sourceDir = $scriptDir
if ((Split-Path -Leaf $scriptDir) -ieq 'windows' -and (Split-Path -Leaf (Split-Path -Parent $scriptDir)) -ieq 'scripts' -and (Test-Path -LiteralPath (Join-Path $scriptDir '..\..\server.ps1') -PathType Leaf)) {
    $sourceDir = [IO.Path]::GetFullPath((Join-Path $scriptDir '..\..'))
}
$installDir = [IO.Path]::GetFullPath((Join-Path $env:USERPROFILE "AnisGuard"))
$backupRoot = [IO.Path]::GetFullPath((Join-Path $env:USERPROFILE ".anisguard\upgrade-backups"))
$shortcutApplicationData = [Environment]::GetFolderPath('ApplicationData')
$shortcutDesktop = [Environment]::GetFolderPath('Desktop')

function Assert-SetupDirectory([string]$Path, [switch]$AllowAbsent) {
    $cursor = [IO.Path]::GetFullPath($Path)
    if (-not $AllowAbsent -and -not (Test-Path -LiteralPath $cursor)) {
        throw "Required directory missing: $cursor"
    }
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Ordinary directory required: $cursor"
            }
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
}

function Test-SetupOverlap([string]$Left, [string]$Right) {
    $leftPath = [IO.Path]::GetFullPath($Left).TrimEnd([char[]]@('/', '\'))
    $rightPath = [IO.Path]::GetFullPath($Right).TrimEnd([char[]]@('/', '\'))
    return ($leftPath -ieq $rightPath -or
        $leftPath.StartsWith($rightPath + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
        $rightPath.StartsWith($leftPath + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))
}

function Get-SetupInventory([string]$Directory) {
    Assert-SetupDirectory $Directory
    $root = [IO.Path]::GetFullPath($Directory).TrimEnd([char[]]@('/', '\'))
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($root)
    $entries = @()
    while ($pending.Count) {
        foreach ($item in Get-ChildItem -LiteralPath $pending.Pop() -Force) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Reparse point requires reviewed preservation: $($item.FullName)"
            }
            $relative = $item.FullName.Substring($root.Length + 1).Replace('\', '/')
            if ($item.PSIsContainer) {
                $entries += [pscustomobject]@{ path = $relative; type = 'directory'; length = 0; sha256 = $null }
                $pending.Push($item.FullName)
            } else {
                $entries += [pscustomobject]@{ path = $relative; type = 'file'; length = $item.Length;
                    sha256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
            }
        }
    }
    return @($entries | Sort-Object path)
}

function Assert-SetupReleaseManifest($Inventory) {
    $manifestPath = Join-Path $sourceDir 'RELEASE_MANIFEST.json'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw 'A reviewed Windows RELEASE_MANIFEST.json is required.'
    }
    $manifestItem = Get-Item -LiteralPath $manifestPath -Force
    if ($manifestItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Release manifest reparse point requires reviewed preservation.'
    }
    try {
        $manifest = [IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json
    } catch {
        throw "Release manifest is invalid JSON: $($_.Exception.Message)"
    }
    if ($manifest.schema_version -ne 1 -or $manifest.platform -cne 'windows' -or
        $manifest.scope -cne 'runtime_allowlist_only' -or
        $manifest.profile -notin @('public', 'personal') -or -not $manifest.build_provenance) {
        throw 'Release manifest identity or schema requires review.'
    }

    $expectedFiles = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    $expectedDirectories = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $privateNames = @('.git', '.codex', '.venv', 'node_modules', 'release-bundle')
    $manifestFiles = @($manifest.files)
    if ($manifestFiles.Count -eq 0) { throw 'Release manifest contains no files.' }
    foreach ($entry in $manifestFiles) {
        $relative = [string]$entry.path
        $hash = [string]$entry.packaged_sha256
        if (-not $relative -or $relative -match '(^/|/$|//|\\|:|(^|/)\.{1,2}(/|$))' -or
            $hash -notmatch '^[0-9a-fA-F]{64}$') {
            throw 'Release manifest contains an unsafe path or invalid packaged hash.'
        }
        $parts = $relative.Split('/')
        foreach ($part in $parts) {
            if ($privateNames -contains $part.ToLowerInvariant()) {
                throw "Private producer path requires review: $relative"
            }
        }
        if ($expectedFiles.ContainsKey($relative)) {
            throw "Release manifest repeats a path: $relative"
        }
        $expectedFiles.Add($relative, $hash.ToLowerInvariant())
        $directory = ''
        for ($index = 0; $index -lt ($parts.Length - 1); $index++) {
            if ($directory) { $directory += '/' }
            $directory += $parts[$index]
            $null = $expectedDirectories.Add($directory)
        }
    }

    $observedFiles = @($Inventory | Where-Object {
        $_.type -eq 'file' -and $_.path -cne 'RELEASE_MANIFEST.json'
    })
    $observedDirectories = @($Inventory | Where-Object { $_.type -eq 'directory' })
    if ($observedFiles.Count -ne $expectedFiles.Count) {
        throw 'Producer file inventory does not match the release manifest.'
    }
    foreach ($item in $observedFiles) {
        $relative = [string]$item.path
        foreach ($part in $relative.Split('/')) {
            if ($privateNames -contains $part.ToLowerInvariant()) {
                throw "Private producer path requires review: $relative"
            }
        }
        if (-not $expectedFiles.ContainsKey($relative)) {
            throw "Producer file is absent from release manifest: $relative"
        }
        if ([string]$item.sha256 -ine $expectedFiles[$relative]) {
            throw "Producer file hash differs from release manifest: $relative"
        }
    }
    if ($observedDirectories.Count -ne $expectedDirectories.Count) {
        throw 'Producer directory inventory does not match the release manifest.'
    }
    foreach ($item in $observedDirectories) {
        $relative = [string]$item.path
        foreach ($part in $relative.Split('/')) {
            if ($privateNames -contains $part.ToLowerInvariant()) {
                throw "Private producer path requires review: $relative"
            }
        }
        if (-not $expectedDirectories.Contains($relative)) {
            throw "Producer directory is absent from release manifest: $relative"
        }
    }
}

function Assert-SetupInventory($Expected, $Observed, [string]$Label) {
    $expectedJson = ConvertTo-Json -InputObject @($Expected) -Depth 6 -Compress
    $observedJson = ConvertTo-Json -InputObject @($Observed) -Depth 6 -Compress
    if ($expectedJson -cne $observedJson) { throw "Inventory drift: $Label" }
}

function Save-SetupReceipt([string]$Phase) {
    $script:installReceipt.phase = $Phase
    $script:installReceipt.events += [pscustomobject]@{ phase = $Phase; at = [DateTime]::UtcNow.ToString('o') }
    Assert-SetupDirectory $backupRoot
    if (Test-Path -LiteralPath $script:installReceiptPath) {
        $item = Get-Item -LiteralPath $script:installReceiptPath -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not $script:installReceiptHash -or
            (Get-FileHash -LiteralPath $script:installReceiptPath -Algorithm SHA256).Hash -ine $script:installReceiptHash) {
            throw 'Install receipt drift; retain state for inspection.'
        }
    } elseif ($script:installReceiptHash) {
        throw 'Install receipt disappeared; retain state for inspection.'
    }
    $staged = $script:installReceiptPath + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes(($script:installReceipt | ConvertTo-Json -Depth 12))
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { $expectedHash = [BitConverter]::ToString($hasher.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $hasher.Dispose() }
    $stream = [IO.File]::Open($staged, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($bytes, 0, $bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
    if ($script:installReceiptHash) {
        [IO.File]::Replace($staged, $script:installReceiptPath, [NullString]::Value)
    } else {
        [IO.File]::Move($staged, $script:installReceiptPath)
    }
    $observedHash = (Get-FileHash -LiteralPath $script:installReceiptPath -Algorithm SHA256).Hash
    if ($observedHash -ine $expectedHash) { throw 'Install receipt postwrite hash mismatch; retain state for inspection.' }
    $script:installReceiptHash = $expectedHash
}

function Assert-SetupShortcutResult($Result, [string[]]$Statuses = @('applied')) {
    if (@($Result).Count -ne 1 -or $Result.status -cnotin $Statuses -or -not $Result.receipt_path) {
        throw 'Shortcut helper did not return one applied receipt.'
    }
    $path = [IO.Path]::GetFullPath([string]$Result.receipt_path)
    Assert-SetupDirectory ([IO.Path]::GetDirectoryName($path))
    $item = Get-Item -LiteralPath $path -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Shortcut receipt must be an ordinary file.'
    }
    $receipt = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    if ($receipt.schema_version -ne 1 -or $receipt.runtime -ine $installDir -or
        $receipt.operation -cne 'install' -or $receipt.status -cne $Result.status -or
        @($receipt.entries).Count -ne 6) {
        throw 'Shortcut receipt scope or completion mismatch.'
    }
    if (-not $receipt.desktop -or -not $receipt.start_menu) { throw 'Shortcut receipt folders missing.' }
    $expectedPaths = @()
    foreach ($folder in @($receipt.desktop, $receipt.start_menu)) {
        foreach ($name in @('AnisGuard', 'AnisGuard - Remove Shield', 'AnisGuard - Visual Work Tree')) {
            $expectedPaths += Join-Path $folder "$name.lnk"
        }
    }
    for ($index = 0; $index -lt $expectedPaths.Count; $index++) {
        $entry = $receipt.entries[$index]
        foreach ($field in @('path', 'action', 'before_sha256', 'post_sha256')) {
            if ($entry.PSObject.Properties.Name -cnotcontains $field) { throw 'Shortcut receipt entry field missing.' }
        }
        $preparingFailure = $receipt.status -in @('failed', 'preparing')
        if ($entry.path -ine $expectedPaths[$index] -or $entry.action -notin @('replace', 'detach', 'preserve') -or
            ($null -ne $entry.before_sha256 -and $entry.before_sha256 -cnotmatch '^[0-9a-f]{64}$') -or
            (-not $preparingFailure -and $entry.action -eq 'replace' -and $entry.post_sha256 -cnotmatch '^[0-9a-f]{64}$') -or
            (-not $preparingFailure -and $entry.action -eq 'detach' -and $null -ne $entry.post_sha256)) {
            throw 'Shortcut receipt target or hash mismatch.'
        }
    }
    return $path
}

function Get-SetupShortcutFailure($Exception) {
    $data = $Exception.Data
    if (-not $data.Contains('anisguard_shortcut_failure_schema')) { return $null }
    $statuses = @('preparing', 'pending', 'failed', 'applied', 'reversed', 'recovery_requires_inspection')
    $status = $data['anisguard_shortcut_status']
    $path = $data['anisguard_shortcut_receipt_path']
    $hash = $data['anisguard_shortcut_receipt_sha256']
    $stage = $data['anisguard_shortcut_failure_stage']
    if ($data['anisguard_shortcut_failure_schema'] -ne 1 -or $path -isnot [string] -or
        $status -cnotin $statuses -or $hash -isnot [string] -or $hash -cnotmatch '^[0-9a-f]{64}$' -or
        $stage -cnotin @('apply', 'cleanup') -or $data['anisguard_shortcut_runtime'] -ine $installDir) {
        throw 'Shortcut failure metadata invalid.'
    }
    if ((Get-FileHash -LiteralPath $shortcutScript -Algorithm SHA256).Hash -ine $shortcutHelperHash) {
        throw 'Shortcut failure helper drift; receipt link refused.'
    }
    if ([string]::IsNullOrWhiteSpace($shortcutApplicationData) -or [string]::IsNullOrWhiteSpace($shortcutDesktop)) {
        throw 'Shortcut failure receipt location unavailable.'
    }
    $fullPath = [IO.Path]::GetFullPath($path)
    $directory = [IO.Path]::GetDirectoryName($fullPath)
    $expectedRoot = [IO.Path]::GetFullPath((Join-Path $shortcutApplicationData 'AnisGuard/shortcut-recovery'))
    if ([IO.Path]::GetFileName($fullPath) -cne 'receipt.json' -or
        [IO.Path]::GetFileName($directory) -cnotmatch '^[0-9a-f]{32}$' -or
        [IO.Path]::GetDirectoryName($directory) -ine $expectedRoot) {
        throw 'Shortcut failure receipt location mismatch.'
    }
    $result = [pscustomobject]@{ receipt_path = $fullPath; status = $status }
    $verifiedPath = Assert-SetupShortcutResult $result $statuses
    $receipt = Get-Content -LiteralPath $verifiedPath -Raw | ConvertFrom-Json
    $expectedStart = Join-Path $shortcutApplicationData 'Microsoft/Windows/Start Menu/Programs/AnisGuard'
    if ($receipt.desktop -ine $shortcutDesktop -or $receipt.start_menu -ine $expectedStart -or
        (Get-FileHash -LiteralPath $verifiedPath -Algorithm SHA256).Hash -ine $hash) {
        throw 'Shortcut failure receipt scope or hash mismatch.'
    }
    return [pscustomobject]@{ receipt_path = $verifiedPath; sha256 = $hash; status = $status;
        unresolved = ($stage -eq 'cleanup' -or $status -notin @('failed', 'reversed') -or
            @($receipt.recovery_errors).Count -gt 0 -or @($receipt.staging_cleanup_errors).Count -gt 0) }
}

# Reject overlapping stages and unresolved links before changing either app.
Assert-SetupDirectory $sourceDir
Assert-SetupDirectory $installDir -AllowAbsent
Assert-SetupDirectory $backupRoot -AllowAbsent
if ((Test-SetupOverlap $sourceDir $installDir) -or (Test-SetupOverlap $sourceDir $backupRoot)) {
    throw 'Release stage must be disjoint from the install and recovery paths.'
}
if (Test-Path -LiteralPath $backupRoot) {
    foreach ($pendingReceipt in Get-ChildItem -LiteralPath $backupRoot -Filter 'Install-AnisGuard-*.json' -Force) {
        if ($pendingReceipt.PSIsContainer -or ($pendingReceipt.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unresolved install receipt requires inspection.'
        }
        $pendingState = Get-Content -LiteralPath $pendingReceipt.FullName -Raw | ConvertFrom-Json
        if ($pendingState.kind -cne 'anisguard_app_install' -or $pendingState.schema_version -ne 1 -or
            $pendingState.install_dir -ine $installDir -or $pendingState.phase -notin @('complete', 'restored')) {
            throw "Pending install requires inspection: $($pendingReceipt.FullName)"
        }
    }
}
$sourceInventory = @(Get-SetupInventory $sourceDir)
Assert-SetupReleaseManifest $sourceInventory
$expectedInstalled = @($sourceInventory | Where-Object { $_.path -notin @('Setup-AnisGuard.ps1', 'Setup-AnisGuard.bat') })
$hadPreviousInstall = Test-Path -LiteralPath $installDir
$previousInventory = @()
if ($hadPreviousInstall) { $previousInventory = @(Get-SetupInventory $installDir) }

Write-Host ""
Write-Host "====================================================="
Write-Host " AnisGuard Pro Setup"
Write-Host "====================================================="
Write-Host ""

# ---- Machine detection -------------------------------------------------------
Write-Host "[SYSTEM CHECK]"
$psVer = $PSVersionTable.PSVersion
Write-Host "  PowerShell : $psVer"
$winVer = (Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue).Caption
if ($winVer) { Write-Host "  Windows    : $winVer" }

# Python detection (skip 0-byte Windows 11 Microsoft Store AppExecutionAlias stubs)
$pythonExe = $null
foreach ($cand in @("py", "python")) {
    if ($pythonExe) { break }
    $cmd = Get-Command $cand -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -and ($_.Source -notlike "*\Microsoft\WindowsApps\*") } |
        Select-Object -First 1
    if (-not $cmd) { continue }
    try {
        $global:LASTEXITCODE = 0
        if ($cand -eq "py") {
            $null = & $cmd.Source -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" 2>&1
        } else {
            $null = & $cmd.Source -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" 2>&1
        }
        if ($LASTEXITCODE -eq 0) { $pythonExe = $cmd.Source }
    } catch {}
}
if ($pythonExe) {
    Write-Host "  Python     : FOUND ($pythonExe) - full desktop mode available"
} else {
    Write-Host "  Python     : not installed - will use built-in PowerShell server (no install needed)"
}

# Browser detection
$edgePath = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
if (Test-Path $edgePath) { Write-Host "  Browser    : Microsoft Edge found" }
else { Write-Host "  Browser    : Edge not found - default browser will be used" }

Write-Host ""
Write-Host "  Mode: $(if ($pythonExe) { 'Python (full)' } else { 'PowerShell built-in (no dependencies needed)' })"
Write-Host ""
# ---- End machine detection ---------------------------------------------------

Write-Host "[1/4] Removing Windows security block on all files..."
# Files copied from USB or internet carry a Zone.Identifier that silently
# blocks VBScript and batch files. Unblocking is the fix.
try {
    Get-ChildItem -LiteralPath $sourceDir -Recurse -File -ErrorAction SilentlyContinue |
        Unblock-File -ErrorAction SilentlyContinue
    Write-Host "      Done."
} catch {
    Write-Host "      Warning: could not unblock some files ($_). Continuing."
}

Write-Host "[2/4] Installing a clean current version to $installDir ..."
$transactionId = [Guid]::NewGuid().ToString('N')
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$candidateBackup = Join-Path $backupRoot "AnisGuard-$timestamp-$transactionId"
$failedInstall = Join-Path $backupRoot "Failed-AnisGuard-$timestamp-$transactionId"
$incomingInstall = Join-Path $backupRoot "New-AnisGuard-$timestamp-$transactionId"
$script:installReceiptPath = Join-Path $backupRoot "Install-AnisGuard-$timestamp-$transactionId.json"
$script:installReceiptHash = $null
foreach ($destination in @($candidateBackup, $failedInstall, $incomingInstall, $script:installReceiptPath)) {
    if (Test-Path -LiteralPath $destination) { throw "Install recovery destination already exists: $destination" }
}
New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
$script:installReceipt = [ordered]@{ schema_version = 1; kind = 'anisguard_app_install';
    transaction_id = $transactionId; source_dir = $sourceDir; install_dir = $installDir;
    previous_app = $(if ($hadPreviousInstall) { $candidateBackup } else { $null });
    failed_app = $failedInstall; incoming_app = $incomingInstall; receipt_path = $script:installReceiptPath; phase = 'prepared';
    source_inventory = @($sourceInventory); previous_inventory = @($previousInventory);
    expected_installed = @($expectedInstalled); installed_inventory = @(); failed_inventory = @();
    shortcut_receipt_path = $null; shortcut_receipt_sha256 = $null;
    shortcut_recovery_status = 'not_started'; app_recovery_status = 'not_required';
    error = $null; recovery_errors = @(); events = @(); no_launch = [bool]$NoLaunch }
Save-SetupReceipt 'prepared'
$previousInstallBackup = $null
$createdInstallDir = $false
$createdIncomingDir = $false
$shortcutResult = $null
$shortcutReceiptPath = $null
$shortcutApplied = $false
$shortcutScript = Join-Path $installDir 'Create-Desktop-Shortcuts.ps1'
try {
    Assert-SetupInventory $sourceInventory @(Get-SetupInventory $sourceDir) 'release before install'
    if ($hadPreviousInstall) {
        Assert-SetupInventory $previousInventory @(Get-SetupInventory $installDir) 'previous app before rename'
        Save-SetupReceipt 'prior_move_pending'
        # Atomic no-merge moves refuse an existing target even after preflight.
        [IO.Directory]::Move($installDir, $candidateBackup)
        $previousInstallBackup = $candidateBackup
        Save-SetupReceipt 'prior_moved'
        Assert-SetupInventory $previousInventory @(Get-SetupInventory $previousInstallBackup) 'previous app backup'
    }
    Save-SetupReceipt 'copying'
    [IO.Directory]::CreateDirectory($incomingInstall) | Out-Null
    $createdIncomingDir = $true
    Get-ChildItem -LiteralPath $sourceDir -Force | Where-Object {
        $_.Name -notin @('Setup-AnisGuard.bat', 'Setup-AnisGuard.ps1')
    } | ForEach-Object {
        if ($_.PSIsContainer) {
            Copy-Item -LiteralPath $_.FullName -Destination $incomingInstall -Recurse -Force
        } else {
            Copy-Item -LiteralPath $_.FullName -Destination $incomingInstall -Force
        }
    }
    Assert-SetupInventory $sourceInventory @(Get-SetupInventory $sourceDir) 'release after copy'
    $script:installReceipt.installed_inventory = @(Get-SetupInventory $incomingInstall)
    Assert-SetupInventory $expectedInstalled $script:installReceipt.installed_inventory 'copied app'
    Get-ChildItem -LiteralPath $incomingInstall -Recurse -File -Force | Unblock-File -ErrorAction SilentlyContinue
    Save-SetupReceipt 'app_move_pending'
    [IO.Directory]::Move($incomingInstall, $installDir)
    $createdIncomingDir = $false
    $createdInstallDir = $true
    Save-SetupReceipt 'app_verified'

    Write-Host "[3/4] Creating the one Desktop and Start Menu launcher..."
    if (-not (Test-Path -LiteralPath $shortcutScript)) { throw 'Create-Desktop-Shortcuts.ps1 is missing from the release.' }
    $shortcutHelperHash = (Get-FileHash -LiteralPath $shortcutScript -Algorithm SHA256).Hash
    Save-SetupReceipt 'shortcuts_pending'
    $shortcutResult = & $shortcutScript
    $shortcutReceiptPath = Assert-SetupShortcutResult $shortcutResult
    $shortcutApplied = $true
    $script:installReceipt.shortcut_recovery_status = 'applied'
    $script:installReceipt.shortcut_receipt_path = $shortcutReceiptPath
    $script:installReceipt.shortcut_receipt_sha256 = (Get-FileHash -LiteralPath $shortcutReceiptPath -Algorithm SHA256).Hash.ToLowerInvariant()
    Save-SetupReceipt 'shortcuts_applied'
    Assert-SetupInventory $expectedInstalled @(Get-SetupInventory $installDir) 'app after shortcuts'
    Assert-SetupInventory $sourceInventory @(Get-SetupInventory $sourceDir) 'release after shortcuts'
    if ($previousInstallBackup) {
        Assert-SetupInventory $previousInventory @(Get-SetupInventory $previousInstallBackup) 'previous app before completion'
    }
    Save-SetupReceipt 'complete'
} catch {
    $installError = $_
    $script:installReceipt.error = $installError.Exception.Message
    $recoveryErrors = @()
    $script:installReceipt.app_recovery_status = 'pending'
    try {
        $shortcutFailure = Get-SetupShortcutFailure $installError.Exception
        if ($shortcutFailure) {
            $shortcutReceiptPath = $shortcutFailure.receipt_path
            $script:installReceipt.shortcut_receipt_path = $shortcutReceiptPath
            $script:installReceipt.shortcut_receipt_sha256 = $shortcutFailure.sha256
            $script:installReceipt.shortcut_recovery_status = $shortcutFailure.status
            if ($shortcutFailure.unresolved) {
                $recoveryErrors += 'Shortcut recovery requires inspection; live user changes are retained.'
            }
        }
    } catch {
        $script:installReceipt.shortcut_recovery_status = 'unverified_failure'
        $recoveryErrors += $_.Exception.Message
    }
    try { Save-SetupReceipt 'recovery_pending' } catch { $recoveryErrors += $_.Exception.Message }
    try {
        if ($shortcutApplied) {
            if ((Get-FileHash -LiteralPath $shortcutScript -Algorithm SHA256).Hash -ine $shortcutHelperHash) {
                throw 'Shortcut helper drift; reverse refused.'
            }
            if ((Get-FileHash -LiteralPath $shortcutReceiptPath -Algorithm SHA256).Hash -ine $script:installReceipt.shortcut_receipt_sha256) {
                throw 'Shortcut receipt drift; reverse refused.'
            }
            $reversed = & $shortcutScript -RecoverReceipt $shortcutReceiptPath
            if (@($reversed).Count -ne 1 -or $reversed.status -cne 'reversed' -or $reversed.receipt_path -ine $shortcutReceiptPath) {
                throw 'Shortcut reversal did not verify completion.'
            }
            $script:installReceipt.shortcut_recovery_status = 'reversed'
        }
        $failedSource = if ($createdInstallDir) { $installDir } elseif ($createdIncomingDir) { $incomingInstall } else { $null }
        if ($failedSource -and (Test-Path -LiteralPath $failedSource)) {
            $script:installReceipt.failed_inventory = @(Get-SetupInventory $failedSource)
            Save-SetupReceipt 'failed_app_move_pending'
            [IO.Directory]::Move($failedSource, $failedInstall)
            Save-SetupReceipt 'failed_app_preserved'
        }
        if ($previousInstallBackup) {
            Assert-SetupInventory $previousInventory @(Get-SetupInventory $previousInstallBackup) 'previous app before recovery'
            Save-SetupReceipt 'prior_restore_pending'
            [IO.Directory]::Move($previousInstallBackup, $installDir)
            Assert-SetupInventory $previousInventory @(Get-SetupInventory $installDir) 'restored previous app'
        } elseif (Test-Path -LiteralPath $installDir) {
            throw 'Install destination appeared; retained without overwrite.'
        }
        $script:installReceipt.app_recovery_status = $(if ($previousInstallBackup) { 'restored' } else { 'absent_restored' })
    } catch {
        $script:installReceipt.app_recovery_status = 'requires_inspection'
        $recoveryErrors += $_.Exception.Message
    }
    $script:installReceipt.recovery_errors = @($recoveryErrors)
    try { Save-SetupReceipt $(if ($recoveryErrors.Count) { 'recovery_requires_inspection' } else { 'restored' }) }
    catch { $recoveryErrors += $_.Exception.Message }
    if ($recoveryErrors.Count) {
        throw "Installation failed: $($installError.Exception.Message). Recovery requires inspection: $($recoveryErrors -join '; '). Install receipt: $script:installReceiptPath"
    }
    throw $installError
}

Write-Host "[4/4] $(if ($NoLaunch) { 'Installation verified; launch deferred.' } else { 'Launching AnisGuard...' })"
Write-Host ""
Write-Host "====================================================="
Write-Host " Setup complete!"
Write-Host " Installed to: $installDir"
Write-Host " One AnisGuard shortcut: Desktop and Start Menu"
if ($previousInstallBackup) { Write-Host " Previous app copy: $previousInstallBackup (recovery backup)" }
Write-Host " Install receipt: $script:installReceiptPath"
Write-Host " From now on: double-click 'AnisGuard' on your Desktop."
Write-Host "====================================================="
if (-not $NoLaunch) {
    Start-Sleep -Milliseconds 800
    $serverTarget = Join-Path $installDir 'server.ps1'
    if (Test-Path -LiteralPath $serverTarget) {
        Start-Process 'powershell.exe' -WindowStyle Hidden -ArgumentList @('-ExecutionPolicy', 'Bypass', '-NoProfile', '-WindowStyle', 'Hidden', '-File', "`"$serverTarget`"")
    } else {
        Write-Host '[!] Could not auto-launch - open AnisGuard from your Desktop manually.'
    }
}
