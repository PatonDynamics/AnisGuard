param(
    [switch]$Remove,
    [string]$RecoverReceipt
)

<#
.SYNOPSIS
Creates one supported AnisGuard launcher on the Desktop and in the Start Menu.
Only shortcuts bound to this exact runtime are managed. Unknown named collisions
block installation; -Remove preserves unknown links and all Start Menu folders.
Exact displaced bytes and transaction receipts are retained under AppData.
-RecoverReceipt reverses a transaction only while its live hashes still match.
#>

$ErrorActionPreference = 'Stop'
$scriptDir = $PSScriptRoot
if ((Split-Path -Leaf $scriptDir) -ieq 'windows' -and (Split-Path -Leaf (Split-Path -Parent $scriptDir)) -ieq 'scripts' -and (Test-Path -LiteralPath (Join-Path $scriptDir '..\..\server.ps1') -PathType Leaf)) {
    $scriptDir = [IO.Path]::GetFullPath((Join-Path $scriptDir '..\..'))
}
$desktop = [Environment]::GetFolderPath('Desktop')
$applicationData = [Environment]::GetFolderPath('ApplicationData')
$startMenu = Join-Path $applicationData 'Microsoft\Windows\Start Menu\Programs\AnisGuard'
$recoveryRoot = Join-Path $applicationData 'AnisGuard\shortcut-recovery'
$launcher = @{
    Name = 'AnisGuard'
    Target = 'powershell.exe'
    Args = "-ExecutionPolicy Bypass -NoProfile -WindowStyle Hidden -File `"$(Join-Path $scriptDir 'server.ps1')`""
    Desc = 'AnisGuard Workspace Shield'
}
$legacyLauncherNames = @('AnisGuard - Remove Shield', 'AnisGuard - Visual Work Tree')
$shortcutPaths = @()
foreach ($folder in @($desktop, $startMenu)) {
    foreach ($name in @($launcher.Name) + $legacyLauncherNames) {
        $shortcutPaths += Join-Path $folder "$name.lnk"
    }
}

function Get-ShortcutState([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "shortcut_unsafe_target: $Path"
    }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-ShortcutDirectories([string]$Path) {
    $cursor = [IO.Path]::GetFullPath($Path)
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "shortcut_unsafe_directory: $cursor"
            }
        }
        $parent = [IO.Directory]::GetParent($cursor)
        $cursor = if ($parent) { $parent.FullName } else { $null }
    }
}

function Test-ManagedShortcut($Link) {
    $systemFolder = [Environment]::GetFolderPath('System')
    $systemPowerShell = if ($systemFolder) { Join-Path $systemFolder 'WindowsPowerShell\v1.0\powershell.exe' } else { $null }
    $targetMatches = $Link.TargetPath -ieq $launcher.Target -or ($systemPowerShell -and $Link.TargetPath -ieq $systemPowerShell)
    return ($targetMatches -and $Link.Arguments -ceq $launcher.Args -and
        $Link.WorkingDirectory -ieq $scriptDir)
}

function Write-ShortcutReceipt($Receipt, [string]$Path) {
    $temp = "$Path.$([Guid]::NewGuid().ToString('N')).tmp"
    [IO.File]::WriteAllText($temp, ($Receipt | ConvertTo-Json -Depth 8), (New-Object Text.UTF8Encoding($false)))
    if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temp, $Path, [NullString]::Value) }
    else { [IO.File]::Move($temp, $Path) }
}

function Set-ShortcutFile([string]$Source, [string]$Target, $ExpectedHash) {
    if ((Get-ShortcutState $Target) -cne $ExpectedHash) { throw "shortcut_drift: $Target" }
    if ($null -ne $ExpectedHash) { [IO.File]::Replace($Source, $Target, [NullString]::Value) }
    else { [IO.File]::Move($Source, $Target) }
}

function Clear-ShortcutStages($Receipt) {
    foreach ($stage in @($Receipt.local_stages) + @($Receipt.restore_stages)) {
        Assert-ShortcutDirectories (Split-Path -Parent $stage.path)
        $live = Get-ShortcutState $stage.path
        if ($null -ne $live) {
            if ($live -cne $stage.sha256) { throw "shortcut_staging_drift: $($stage.path)" }
            [IO.File]::Delete($stage.path)
        }
    }
}

function Undo-ShortcutTransaction($Receipt, [string]$ReceiptPath) {
    $receiptDir = Split-Path -Parent $ReceiptPath
    $errors = @()
    # Post-hashes are recorded before mutation, allowing recovery after an
    # interruption between the atomic file change and its progress update.
    for ($i = $Receipt.entries.Count - 1; $i -ge 0; $i--) {
        $entry = $Receipt.entries[$i]
        if ($entry.action -eq 'preserve') { continue }
        try {
            Assert-ShortcutDirectories (Split-Path -Parent $entry.path)
            $live = Get-ShortcutState $entry.path
            if ($live -ceq $entry.before_sha256) { continue }
            if ($live -cne $entry.post_sha256) { throw "shortcut_recovery_drift: $($entry.path)" }
            if ($null -ne $live) {
                $displaced = Join-Path $receiptDir "displaced-$i-$([Guid]::NewGuid().ToString('N')).lnk"
                [IO.File]::Copy($entry.path, $displaced, $false)
                if ((Get-ShortcutState $displaced) -cne $live) { throw 'shortcut_displaced_snapshot_mismatch' }
            }
            if ($null -ne $entry.before_sha256) {
                $backup = Join-Path $receiptDir $entry.backup_file
                if ((Get-ShortcutState $backup) -cne $entry.before_sha256) { throw 'shortcut_backup_mismatch' }
                $restoreStage = @($Receipt.restore_stages | Where-Object entry_index -eq $i)
                if (-not $restoreStage.Count) {
                    $restoreStage = [pscustomobject]@{ entry_index = $i; sha256 = $entry.before_sha256;
                        path = (Join-Path (Split-Path -Parent $entry.path) ".anisguard-restore-$([Guid]::NewGuid().ToString('N')).lnk") }
                    $Receipt.restore_stages += $restoreStage
                    Write-ShortcutReceipt $Receipt $ReceiptPath
                } else { $restoreStage = $restoreStage[0] }
                $temp = $restoreStage.path
                $stageHash = Get-ShortcutState $temp
                if ($null -eq $stageHash) {
                    [IO.File]::Copy($backup, $temp, $false)
                    $stageHash = Get-ShortcutState $temp
                }
                if ($stageHash -cne $entry.before_sha256) { throw "shortcut_restore_staging_drift: $temp" }
                Set-ShortcutFile $temp $entry.path $live
            } else {
                if ((Get-ShortcutState $entry.path) -cne $live) { throw 'shortcut_recovery_drift' }
                [IO.File]::Delete($entry.path)
            }
            if ((Get-ShortcutState $entry.path) -cne $entry.before_sha256) { throw 'shortcut_restore_mismatch' }
            $entry.state = 'restored'
        } catch { $errors += $_.Exception.Message }
    }
    try { Clear-ShortcutStages $Receipt } catch { $errors += $_.Exception.Message }
    $Receipt.recovery_errors = @($errors)
    $Receipt.status = if ($errors.Count) { 'recovery_requires_inspection' } else { 'reversed' }
    Write-ShortcutReceipt $Receipt $ReceiptPath
    if ($errors.Count) { throw "shortcut_recovery_requires_inspection: $ReceiptPath; $($errors -join '; ')" }
}

function Read-ShortcutRecovery([string]$Path) {
    $fullPath = [IO.Path]::GetFullPath($Path)
    $receiptDir = Split-Path -Parent $fullPath
    if ((Split-Path -Leaf $fullPath) -cne 'receipt.json' -or
        (Split-Path -Parent $receiptDir) -ine [IO.Path]::GetFullPath($recoveryRoot) -or
        (Split-Path -Leaf $receiptDir) -notmatch '^[0-9a-f]{32}$') {
        throw 'shortcut_invalid_receipt_location'
    }
    Assert-ShortcutDirectories $receiptDir
    $null = Get-ShortcutState $fullPath
    $receipt = Get-Content -LiteralPath $fullPath -Raw | ConvertFrom-Json
    foreach ($field in @('schema_version', 'runtime', 'desktop', 'start_menu', 'operation', 'status',
        'entries', 'local_stages', 'restore_stages', 'error', 'recovery_errors', 'staging_cleanup_errors')) {
        if ($field -cnotin $receipt.PSObject.Properties.Name) { throw 'shortcut_incomplete_receipt' }
    }
    if ($receipt.schema_version -ne 1 -or $receipt.runtime -ine $scriptDir -or
        $receipt.desktop -ine $desktop -or $receipt.start_menu -ine $startMenu -or
        $receipt.operation -notin @('install', 'remove') -or
        $receipt.status -notin @('pending', 'applied', 'failed', 'recovery_requires_inspection', 'reversed')) {
        throw 'shortcut_invalid_receipt_scope'
    }
    if (@($receipt.entries).Count -ne $shortcutPaths.Count) { throw 'shortcut_invalid_receipt_entries' }
    for ($i = 0; $i -lt $shortcutPaths.Count; $i++) {
        $entry = $receipt.entries[$i]
        foreach ($field in @('path', 'action', 'before_sha256', 'post_sha256', 'backup_file', 'staged_file', 'state', 'ownership')) {
            if ($field -cnotin $entry.PSObject.Properties.Name) { throw 'shortcut_incomplete_receipt_entry' }
        }
        if ($entry.path -ine $shortcutPaths[$i] -or $entry.action -notin @('replace', 'detach', 'preserve') -or
            ($null -ne $entry.before_sha256 -and $entry.before_sha256 -cnotmatch '^[0-9a-f]{64}$') -or
            ($entry.action -eq 'replace' -and $entry.post_sha256 -cnotmatch '^[0-9a-f]{64}$') -or
            ($entry.action -eq 'detach' -and ($null -ne $entry.post_sha256 -or $null -eq $entry.before_sha256)) -or
            ($entry.action -eq 'preserve' -and $entry.post_sha256 -cne $entry.before_sha256) -or
            ($null -eq $entry.before_sha256 -and ($null -ne $entry.backup_file -or $null -ne $entry.ownership)) -or
            ($entry.action -eq 'replace' -and ($receipt.operation -ne 'install' -or $i % 3 -ne 0))) {
            throw 'shortcut_invalid_receipt_entry'
        }
        if ($entry.action -eq 'replace' -and
            (Get-ShortcutState (Join-Path $receiptDir "staged-$i.lnk")) -cne $entry.post_sha256) {
            throw 'shortcut_staged_snapshot_mismatch'
        }
        if ($null -ne $entry.before_sha256 -and $entry.action -ne 'preserve') {
            if ($entry.backup_file -cne "before-$i.lnk" -or
                (Get-ShortcutState (Join-Path $receiptDir $entry.backup_file)) -cne $entry.before_sha256) {
                throw 'shortcut_backup_mismatch'
            }
        }
    }
    if (@($receipt.local_stages).Count -gt 2) { throw 'shortcut_invalid_staging_entries' }
    $seenStages = @()
    foreach ($stage in $receipt.local_stages) {
        $stageParent = Split-Path -Parent $stage.path
        if (($stageParent -ine $desktop -and $stageParent -ine $startMenu) -or
            (Split-Path -Leaf $stage.path) -cnotmatch '^\.anisguard-stage-[0-9a-f]{32}\.lnk$' -or
            $stage.sha256 -cnotmatch '^[0-9a-f]{64}$' -or $stage.path -iin $seenStages -or
            $stage.sha256 -cnotin @($receipt.entries | Where-Object action -eq 'replace' | ForEach-Object post_sha256)) {
            throw 'shortcut_invalid_staging_entry'
        }
        $seenStages += $stage.path
    }
    if (@($receipt.restore_stages).Count -gt $shortcutPaths.Count) { throw 'shortcut_invalid_restore_stages' }
    $seenRestoreEntries = @()
    foreach ($stage in $receipt.restore_stages) {
        if (($stage.entry_index -isnot [int] -and $stage.entry_index -isnot [long]) -or
            $stage.entry_index -lt 0 -or $stage.entry_index -ge $shortcutPaths.Count -or
            $stage.entry_index -in $seenRestoreEntries) { throw 'shortcut_invalid_restore_stage' }
        $entry = $receipt.entries[$stage.entry_index]
        if ((Split-Path -Parent $stage.path) -ine (Split-Path -Parent $entry.path) -or
            (Split-Path -Leaf $stage.path) -cnotmatch '^\.anisguard-restore-[0-9a-f]{32}\.lnk$' -or
            $stage.sha256 -cnotmatch '^[0-9a-f]{64}$' -or $stage.sha256 -cne $entry.before_sha256 -or
            $entry.action -eq 'preserve') { throw 'shortcut_invalid_restore_stage' }
        $seenRestoreEntries += $stage.entry_index
    }
    return $receipt
}

if (-not $desktop -or -not $applicationData) { throw 'shortcut_profile_folder_missing' }
foreach ($folder in @($desktop, $startMenu, $recoveryRoot)) { Assert-ShortcutDirectories $folder }
function New-ShortcutFailure([string]$Message, [string]$ReceiptPath, $Receipt, [string]$Stage) {
    $failure = [IO.IOException]::new($Message)
    $failure.Data['anisguard_shortcut_failure_schema'] = 1
    $failure.Data['anisguard_shortcut_receipt_path'] = [IO.Path]::GetFullPath($ReceiptPath)
    $failure.Data['anisguard_shortcut_runtime'] = $scriptDir
    $failure.Data['anisguard_shortcut_failure_stage'] = $Stage
    $failure.Data['anisguard_shortcut_status'] = $Receipt.status
    try {
        $stored = Get-Content -LiteralPath $ReceiptPath -Raw | ConvertFrom-Json
        $failure.Data['anisguard_shortcut_status'] = $stored.status
        $failure.Data['anisguard_shortcut_receipt_sha256'] = Get-ShortcutState $ReceiptPath
    } catch {
        # The caller must refuse to link unreadable or unverified receipt data.
        $failure.Data['anisguard_shortcut_receipt_sha256'] = $null
    }
    return $failure
}

if (-not [IO.Directory]::Exists($desktop)) { throw 'shortcut_desktop_missing' }
if ($RecoverReceipt) {
    if ($Remove) { throw 'shortcut_remove_and_recover_conflict' }
    $receipt = Read-ShortcutRecovery $RecoverReceipt
    # Explicit recovery refuses the entire reverse if any live entry drifted.
    # Automatic failure recovery still restores independent matching entries.
    foreach ($entry in $receipt.entries) {
        if ($entry.action -eq 'preserve') { continue }
        Assert-ShortcutDirectories (Split-Path -Parent $entry.path)
        $live = Get-ShortcutState $entry.path
        if ($live -cne $entry.before_sha256 -and $live -cne $entry.post_sha256) {
            throw "shortcut_recovery_drift: $($entry.path)"
        }
    }
    foreach ($stage in @($receipt.local_stages) + @($receipt.restore_stages)) {
        Assert-ShortcutDirectories (Split-Path -Parent $stage.path)
        $live = Get-ShortcutState $stage.path
        if ($null -ne $live -and $live -cne $stage.sha256) { throw "shortcut_staging_drift: $($stage.path)" }
    }
    Undo-ShortcutTransaction $receipt ([IO.Path]::GetFullPath($RecoverReceipt))
    Write-Host "[LAUNCHERS] Prior shortcut bytes restored; receipt retained: $RecoverReceipt"
    return [pscustomobject]@{ receipt_path = $RecoverReceipt; status = $receipt.status }
}
if (-not $Remove -and -not (Test-Path -LiteralPath (Join-Path $scriptDir 'server.ps1') -PathType Leaf)) {
    throw 'server.ps1 is missing. Extract the complete AnisGuard release first.'
}

# COM and every existing link are inspected before displacing any shortcut.
$shell = New-Object -ComObject WScript.Shell
$entries = @()
for ($i = 0; $i -lt $shortcutPaths.Count; $i++) {
    $path = $shortcutPaths[$i]
    $before = Get-ShortcutState $path
    $managed = $false
    $metadata = $null
    if ($null -ne $before) {
        $link = $shell.CreateShortcut($path)
        $managed = Test-ManagedShortcut $link
        $metadata = @{ target = $link.TargetPath; arguments = $link.Arguments; working_directory = $link.WorkingDirectory }
        if ((Get-ShortcutState $path) -cne $before) { throw "shortcut_preflight_drift: $path" }
        if (-not $managed -and -not $Remove) { throw "shortcut_unknown_collision: $path" }
    }
    $action = if ($Remove) { if ($managed) { 'detach' } else { 'preserve' } }
        elseif ($i % 3 -eq 0) { 'replace' } elseif ($managed) { 'detach' } else { 'preserve' }
    $entries += [pscustomobject]@{ path = $path; action = $action; before_sha256 = $before;
        post_sha256 = $before; backup_file = $null; staged_file = $null; state = 'planned'; ownership = $metadata }
    Write-Host "[LAUNCHERS PREVIEW] $action : $path"
}

$receiptDir = Join-Path $recoveryRoot ([Guid]::NewGuid().ToString('N'))
Assert-ShortcutDirectories $recoveryRoot
if (Test-Path -LiteralPath $receiptDir) { throw 'shortcut_receipt_collision' }
$null = [IO.Directory]::CreateDirectory($receiptDir)
$receiptPath = Join-Path $receiptDir 'receipt.json'
$receipt = [pscustomobject]@{ schema_version = 1; runtime = $scriptDir; desktop = $desktop;
    start_menu = $startMenu; operation = $(if ($Remove) { 'remove' } else { 'install' }); status = 'preparing';
    entries = $entries; local_stages = @(); restore_stages = @(); error = $null; recovery_errors = @(); staging_cleanup_errors = @() }
Write-ShortcutReceipt $receipt $receiptPath
$localStages = @()
try {
    for ($i = 0; $i -lt $entries.Count; $i++) {
        $entry = $entries[$i]
        if ($entry.action -eq 'preserve') { continue }
        if ($null -ne $entry.before_sha256) {
            Assert-ShortcutDirectories (Split-Path -Parent $entry.path)
            $entry.backup_file = "before-$i.lnk"
            [IO.File]::Copy($entry.path, (Join-Path $receiptDir $entry.backup_file), $false)
            if ((Get-ShortcutState (Join-Path $receiptDir $entry.backup_file)) -cne $entry.before_sha256) { throw 'shortcut_snapshot_mismatch' }
        }
        $entry.post_sha256 = $null
        if ($entry.action -eq 'replace') {
            $entry.staged_file = "staged-$i.lnk"
            $stage = Join-Path $receiptDir $entry.staged_file
            $shortcut = $shell.CreateShortcut($stage)
            $shortcut.TargetPath = $launcher.Target
            $shortcut.Arguments = $launcher.Args
            $shortcut.WorkingDirectory = $scriptDir
            $shortcut.Description = $launcher.Desc
            $shortcut.Save()
            $entry.post_sha256 = Get-ShortcutState $stage
            if (-not $entry.post_sha256 -or -not (Test-ManagedShortcut ($shell.CreateShortcut($stage)))) {
                throw 'shortcut_staging_verification_failed'
            }
        }
    }
    # Bind all old and proposed hashes before live changes.
    $receipt.status = 'pending'
    Write-ShortcutReceipt $receipt $receiptPath
    foreach ($entry in $entries) {
        if ((Get-ShortcutState $entry.path) -cne $entry.before_sha256) { throw "shortcut_drift: $($entry.path)" }
    }
    if (-not $Remove) {
        Assert-ShortcutDirectories $startMenu
        $null = [IO.Directory]::CreateDirectory($startMenu)
    }
    foreach ($entry in $entries) {
        if ($entry.action -ne 'replace') { continue }
        Assert-ShortcutDirectories (Split-Path -Parent $entry.path)
        $temp = Join-Path (Split-Path -Parent $entry.path) ".anisguard-stage-$([Guid]::NewGuid().ToString('N')).lnk"
        $prepared = Join-Path $receiptDir $entry.staged_file
        $localStages += [pscustomobject]@{ path = $temp; sha256 = $entry.post_sha256 }
        $entry.staged_file = $temp
        # A process may stop immediately after Copy. Bind the destination and
        # expected bytes first so recovery can account for that exact file.
        $receipt.local_stages = @($localStages)
        Write-ShortcutReceipt $receipt $receiptPath
        [IO.File]::Copy($prepared, $temp, $false)
        if ((Get-ShortcutState $temp) -cne $entry.post_sha256) { throw 'shortcut_local_staging_mismatch' }
    }
    $receipt.local_stages = @($localStages)
    Write-ShortcutReceipt $receipt $receiptPath
    # Install both primary links before detaching ownership-proven legacy links.
    foreach ($action in @('replace', 'detach')) {
        foreach ($entry in $entries) {
            if ($entry.action -ne $action) { continue }
            Assert-ShortcutDirectories (Split-Path -Parent $entry.path)
            if ($action -eq 'replace') { Set-ShortcutFile $entry.staged_file $entry.path $entry.before_sha256 }
            else {
                if ((Get-ShortcutState $entry.path) -cne $entry.before_sha256) { throw "shortcut_drift: $($entry.path)" }
                [IO.File]::Delete($entry.path)
            }
            if ((Get-ShortcutState $entry.path) -cne $entry.post_sha256) { throw 'shortcut_post_hash_mismatch' }
            $entry.state = 'applied'
            Write-ShortcutReceipt $receipt $receiptPath
        }
    }
    $receipt.status = 'applied'
    Write-ShortcutReceipt $receipt $receiptPath
} catch {
    $failure = $_.Exception.Message
    $receipt.error = $failure
    # No live changes precede pending; a staging failure needs no reversal.
    try {
        if ($receipt.status -eq 'preparing') { $receipt.status = 'failed'; Write-ShortcutReceipt $receipt $receiptPath }
        else { Undo-ShortcutTransaction $receipt $receiptPath }
    } catch {
        throw (New-ShortcutFailure "shortcut_failed: $failure; $($_.Exception.Message)" $receiptPath $receipt 'apply')
    }
    throw (New-ShortcutFailure "shortcut_failed: $failure; receipt: $receiptPath" $receiptPath $receipt 'apply')
} finally {
    foreach ($stage in $localStages) {
        try {
            $live = Get-ShortcutState $stage.path
            if ($null -ne $live) {
                if ($live -cne $stage.sha256) { throw "shortcut_staging_drift: $($stage.path)" }
                [IO.File]::Delete($stage.path)
            }
        } catch { $receipt.staging_cleanup_errors += $_.Exception.Message }
    }
    if ($receipt.staging_cleanup_errors.Count) {
        try { Write-ShortcutReceipt $receipt $receiptPath }
        catch {
            throw (New-ShortcutFailure "shortcut_staging_cleanup_requires_inspection: $receiptPath; $($_.Exception.Message)" $receiptPath $receipt 'cleanup')
        }
        throw (New-ShortcutFailure "shortcut_staging_cleanup_requires_inspection: $receiptPath" $receiptPath $receipt 'cleanup')
    }
}

Write-Host "[LAUNCHERS] $(if ($Remove) { 'Managed shortcuts detached; Start Menu folders preserved.' } else { 'Created one AnisGuard launcher (Desktop + Start Menu).' }) Receipt: $receiptPath"
[pscustomobject]@{ receipt_path = $receiptPath; status = $receipt.status }
