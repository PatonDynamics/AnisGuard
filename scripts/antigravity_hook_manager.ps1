param(
    [Parameter(Mandatory = $true)][ValidateSet("inspect", "preview", "apply", "preview-reverse", "reverse")][string]$Operation,
    [Parameter(Mandatory = $true)][string]$Repo,
    [Parameter(Mandatory = $true)][string]$RuntimeRoot,
    [Parameter(Mandatory = $true)][string]$ReceiptRoot,
    [int]$LoopCap = 0,
    [Alias("SoftBudget")][ValidateRange(-1, 128)][int]$CheckpointInterval = -1,
    [AllowEmptyString()][string]$ExpectedPreHash = "",
    [AllowEmptyString()][string]$ExpectedPostHash = "",
    [AllowEmptyString()][string]$ReceiptId = ""
)

$ErrorActionPreference = "Stop"
$managedHook = "anisguard-owner-control-v1"
$matcher = "write_to_file|replace_file_content|multi_replace_file_content|run_command|manage_task|schedule|invoke_subagent|define_subagent|send_message"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-HookAtomic([string]$Path, [byte[]]$Bytes) {
    $parent = Split-Path $Path -Parent
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $temporary = Join-Path $parent (".anisguard-hooks-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [IO.File]::WriteAllBytes($temporary, $Bytes)
        if (Test-Path $Path) {
            $backup = "$temporary.bak"
            try { [IO.File]::Replace($temporary, $Path, $backup) }
            finally { if (Test-Path $backup) { Remove-Item -LiteralPath $backup -Force } }
        } else {
            [IO.File]::Move($temporary, $Path)
        }
    } finally {
        if (Test-Path $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
}

function ConvertTo-HookBytes($value) {
    return $utf8.GetBytes(($value | ConvertTo-Json -Depth 20) + [Environment]::NewLine)
}

function Write-HookJson([string]$Path, $value) {
    Write-HookAtomic $Path (ConvertTo-HookBytes $value)
}

function Get-HookHashBytes([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($Bytes))).Replace("-", "").ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-HookHashFile([string]$Path) {
    if (-not (Test-Path $Path -PathType Leaf)) { return $null }
    return Get-HookHashBytes ([IO.File]::ReadAllBytes($Path))
}

function Get-HookProperty($object, [string]$name) {
    if ($null -eq $object) { return $null }
    $property = $object.PSObject.Properties[$name]
    if ($property) { return $property.Value }
    return $null
}

function ConvertTo-HookNormalized($Value) {
    if ($null -eq $Value) { return $null }
    if ($Value -is [System.Collections.IDictionary]) {
        $normalized = [ordered]@{}
        foreach ($key in @($Value.Keys | Sort-Object)) {
            $normalized[[string]$key] = ConvertTo-HookNormalized $Value[$key]
        }
        return $normalized
    }
    if ($Value -is [PSCustomObject]) {
        $normalized = [ordered]@{}
        foreach ($property in @($Value.PSObject.Properties | Sort-Object Name)) {
            $normalized[$property.Name] = ConvertTo-HookNormalized $property.Value
        }
        return $normalized
    }
    if ($Value -is [System.Collections.IEnumerable] -and $Value -isnot [string]) {
        return @($Value | ForEach-Object { ConvertTo-HookNormalized $_ })
    }
    return $Value
}

function ConvertTo-HookCanonicalJson($Value) {
    return ((ConvertTo-HookNormalized $Value) | ConvertTo-Json -Compress -Depth 20)
}

function Get-HookCheckpointInterval {
    if ($LoopCap -lt 0 -or $LoopCap -gt 128) { throw "checkpoint interval must be an integer from 0 to 128" }
    if ($CheckpointInterval -ge 0) {
        if ($LoopCap -ne 0 -and $LoopCap -ne $CheckpointInterval) { throw "legacy loop cap and checkpoint interval disagree" }
        return $CheckpointInterval
    }
    return $LoopCap
}

function Get-HookHandlerPaths {
    $handler = [IO.Path]::GetFullPath((Join-Path $RuntimeRoot "scripts\antigravity_workflow_guard_v2.ps1"))
    $preservedGuard = [IO.Path]::GetFullPath((Join-Path $RuntimeRoot "scripts\antigravity_hook_guard.ps1"))
    foreach ($path in @($handler, $preservedGuard)) {
        if (-not (Test-Path $path -PathType Leaf)) { throw "Antigravity hook handler missing: $path" }
    }
    return @($handler, $preservedGuard)
}

function Get-HookHandlerHashes {
    $hashes = [ordered]@{}
    foreach ($path in (Get-HookHandlerPaths)) { $hashes[$path] = Get-HookHashFile $path }
    return $hashes
}

function Get-HookDefinition([string]$Root, [int]$Budget) {
    if ($Budget -lt 0 -or $Budget -gt 128) { throw "checkpoint interval must be an integer from 0 to 128" }
    $handler = (Get-HookHandlerPaths)[0]
    if ($handler.Contains('"') -or $Root.Contains('"')) { throw "hook command paths cannot contain a double quote" }
    $preCommand = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$handler`" -Event PreToolUse -Repo `"$Root`""
    $definition = [ordered]@{
        enabled = $true
        PreToolUse = @([ordered]@{
            matcher = $matcher
            hooks = @([ordered]@{ type = "command"; command = $preCommand; timeout = 5 })
        })
    }
    if ($Budget -gt 0) {
        $postCommand = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$handler`" -Event PostInvocation -Repo `"$Root`" -CheckpointInterval $Budget"
        $definition["PostInvocation"] = @([ordered]@{ type = "command"; command = $postCommand; timeout = 5 })
    }
    return $definition
}

function Read-HookDocument([string]$Target) {
    if (-not (Test-Path $Target)) { return @{ document = [pscustomobject]@{}; bytes = $null } }
    if (-not (Test-Path $Target -PathType Leaf)) { throw "hooks.json must be a regular file" }
    $bytes = [IO.File]::ReadAllBytes($Target)
    try { $document = $utf8.GetString($bytes) | ConvertFrom-Json -ErrorAction Stop }
    catch { throw "existing hooks.json is invalid JSON" }
    if ($document -isnot [PSCustomObject] -and $document -isnot [System.Collections.IDictionary]) { throw "hooks.json must contain an object" }
    return @{ document = $document; bytes = $bytes }
}

function Read-HookReceipt([string]$Path) {
    try { return Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json -ErrorAction Stop }
    catch { return $null }
}

function Find-HookAppliedReceipt([string]$Root, [string]$Target) {
    if (-not (Test-Path $ReceiptRoot -PathType Container)) { return $null }
    $matches = @()
    Get-ChildItem -LiteralPath $ReceiptRoot -Directory -Filter "hook-*" -ErrorAction SilentlyContinue | ForEach-Object {
        $path = Join-Path $_.FullName "receipt.json"
        if (Test-Path $path) {
            $receipt = Read-HookReceipt $path
            if ($receipt -and $receipt.state -eq "applied" -and $receipt.repo -eq $Root -and $receipt.target -eq $Target -and -not $receipt.operation) {
                $matches += [pscustomobject]@{ directory = $_.FullName; receipt = $receipt }
            }
        }
    }
    if ($matches.Count -eq 0) { return $null }
    return $matches | Sort-Object { $_.receipt.created_at } -Descending | Select-Object -First 1
}

function Repair-HookPendingReceipts([string]$Root, [string]$Target) {
    if (-not (Test-Path $ReceiptRoot -PathType Container)) { return $null }
    $pending = @()
    Get-ChildItem -LiteralPath $ReceiptRoot -Directory -Filter "hook-*" -ErrorAction SilentlyContinue | ForEach-Object {
        $path = Join-Path $_.FullName "receipt.json"
        if (Test-Path $path) {
            $receipt = Read-HookReceipt $path
            if ($receipt -and $receipt.state -eq "pending" -and $receipt.repo -eq $Root -and $receipt.target -eq $Target) {
                $pending += [pscustomobject]@{ path = $path; receipt = $receipt }
            }
        }
    }
    foreach ($item in @($pending | Sort-Object { $_.receipt.created_at })) {
        $receipt = $item.receipt
        $currentHash = Get-HookHashFile $Target
        if ($currentHash -eq $receipt.post_hash) {
            $receipt.state = "applied"
            $receipt | Add-Member -MemberType NoteProperty -Name "recovered_at" -Value ([DateTime]::UtcNow.ToString("o")) -Force
            Write-HookJson $item.path $receipt
            if ($receipt.operation -eq "reverse" -and $receipt.original_receipt_id -match '^hook-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$') {
                $originalPath = Join-Path (Join-Path $ReceiptRoot $receipt.original_receipt_id) "receipt.json"
                $original = Read-HookReceipt $originalPath
                if ($original -and $original.state -eq "applied") {
                    $original.state = "reversed"
                    $original | Add-Member -MemberType NoteProperty -Name "recovered_reverse_receipt_id" -Value $receipt.receipt_id -Force
                    Write-HookJson $originalPath $original
                }
            }
        } elseif ($currentHash -eq $receipt.pre_hash) {
            $receipt.state = "cancelled"
            $receipt | Add-Member -MemberType NoteProperty -Name "cancel_reason" -Value "recovered with no target change observed" -Force
            Write-HookJson $item.path $receipt
        } else {
            return "pending hook receipt $($receipt.receipt_id) does not match its pre-state or post-state"
        }
    }
    return $null
}

function Get-HookPreview {
    $root = [IO.Path]::GetFullPath($Repo)
    if (-not (Test-Path $root -PathType Container)) { throw "repository must be an existing directory" }
    $agents = Join-Path $root ".agents"
    $target = Join-Path $agents "hooks.json"
    if (Test-Path $agents) {
        $agentsItem = Get-Item -LiteralPath $agents -Force
        if ($agentsItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "symlinked .agents targets require manual review" }
    }
    if (Test-Path $target) {
        $targetItem = Get-Item -LiteralPath $target -Force
        if ($targetItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "symlinked hooks.json targets require manual review" }
    }
    $recoveryError = Repair-HookPendingReceipts $root $target
    if ($recoveryError) { throw $recoveryError }
    $read = Read-HookDocument $target
    $document = $read.document
    $before = $read.bytes
    $preHash = if ($null -ne $before) { Get-HookHashBytes $before } else { $null }
    $interval = Get-HookCheckpointInterval
    $definition = Get-HookDefinition $root $interval
    $handlerHashes = Get-HookHandlerHashes
    $existingProperty = $document.PSObject.Properties[$managedHook]
    if ($existingProperty) {
        $existingJson = $existingProperty.Value | ConvertTo-Json -Depth 20 -Compress
        $plannedJson = $definition | ConvertTo-Json -Depth 20 -Compress
        if ($existingJson -eq $plannedJson) {
            $active = Find-HookAppliedReceipt $root $target
            if (-not $active -or $active.receipt.post_hash -ne $preHash) {
                return [ordered]@{ available = $false; repo = $root; target = $target; reason = "existing $managedHook entry is not bound to an AnisGuard receipt"; collision = $true }
            }
            $receiptHashes = Get-HookProperty $active.receipt "handler_sha256"
            $currentHandlerJson = $handlerHashes | ConvertTo-Json -Depth 10 -Compress
            $receiptHandlerJson = $receiptHashes | ConvertTo-Json -Depth 10 -Compress
            if ($currentHandlerJson -ne $receiptHandlerJson) {
                return [ordered]@{ available = $false; repo = $root; target = $target; reason = "versioned hook handler bytes drifted from the active receipt"; handler_drift = $true }
            }
            $legacy = if ($CheckpointInterval -lt 0) { $LoopCap } else { $null }
            return [ordered]@{ available = $true; repo = $root; target = $target; action = "already_configured"; change_required = $false; pre_hash = $preHash; post_hash = $preHash; managed_hook = $managedHook; checkpoint_interval = $interval; legacy_loop_cap_migrated = $legacy; reversible = $true }
        }
        $active = Find-HookAppliedReceipt $root $target
        if (-not $active -or $active.receipt.post_hash -ne $preHash) {
            return [ordered]@{ available = $false; repo = $root; target = $target; reason = "existing $managedHook entry is not bound to an AnisGuard receipt"; collision = $true }
        }
        $action = "replace_receipted_entry"
        $existingProperty.Value = $definition
    } else {
        $action = "add_managed_entry"
        $document | Add-Member -MemberType NoteProperty -Name $managedHook -Value $definition
    }
    $after = ConvertTo-HookBytes $document
    $preserved = @($document.PSObject.Properties.Name | Where-Object { $_ -ne $managedHook } | Sort-Object)
    $legacy = if ($CheckpointInterval -lt 0) { $LoopCap } else { $null }
    return [ordered]@{ available = $true; repo = $root; target = $target; action = $action; change_required = $true; pre_hash = $preHash; post_hash = (Get-HookHashBytes $after); managed_hook = $managedHook; preserved_hook_names = $preserved; managed_definition = $definition; handler_sha256 = $handlerHashes; checkpoint_interval = $interval; legacy_loop_cap_migrated = $legacy; reversible = $true }
}

function Get-HookStatus {
    $root = [IO.Path]::GetFullPath($Repo)
    if (-not (Test-Path $root -PathType Container)) { throw "repository must be an existing directory" }
    $target = Join-Path $root ".agents\hooks.json"
    $read = Read-HookDocument $target
    $interval = Get-HookCheckpointInterval
    $definition = Get-HookDefinition $root $interval
    $existingProperty = $read.document.PSObject.Properties[$managedHook]
    $matches = $false
    if ($existingProperty) {
        $matches = (ConvertTo-HookCanonicalJson $existingProperty.Value) -eq (ConvertTo-HookCanonicalJson $definition)
    }
    $currentHash = if ($null -eq $read.bytes) { $null } else { Get-HookHashBytes $read.bytes }
    $active = Find-HookAppliedReceipt $root $target
    $receiptBound = [bool]($active -and $active.receipt.post_hash -eq $currentHash)
    $handlersMatch = $false
    if ($receiptBound) {
        $handlersMatch = (ConvertTo-HookCanonicalJson $active.receipt.handler_sha256) -eq (ConvertTo-HookCanonicalJson (Get-HookHandlerHashes))
    }
    $state = if (-not $existingProperty) {
        "missing_managed_hook"
    } elseif (-not $matches) {
        "differs_from_saved_preference"
    } elseif (-not $receiptBound) {
        "matching_definition_without_active_receipt"
    } elseif (-not $handlersMatch) {
        "handler_drift"
    } else {
        "current_receipted_definition"
    }
    return [ordered]@{
        state = $state
        path = $target
        managed_hook = $managedHook
        checkpoint_interval = $interval
        matches_saved_preference = $matches
        receipt_bound = $receiptBound
        handlers_match_receipt = $handlersMatch
        receipt_id = if ($active) { $active.receipt.receipt_id } else { $null }
        read_only_probe = $true
    }
}

function Get-HookReversePreview {
    $root = [IO.Path]::GetFullPath($Repo)
    if (-not (Test-Path $root -PathType Container)) { throw "repository must be an existing directory" }
    $target = Join-Path $root ".agents\hooks.json"
    $recoveryError = Repair-HookPendingReceipts $root $target
    if ($recoveryError) { throw $recoveryError }
    $active = Find-HookAppliedReceipt $root $target
    if (-not $active) { return [ordered]@{ available = $true; repo = $root; target = $target; action = "nothing_receipted"; change_required = $false } }
    $currentHash = Get-HookHashFile $target
    if ($currentHash -ne $active.receipt.post_hash) { return [ordered]@{ available = $false; repo = $root; target = $target; receipt_id = $active.receipt.receipt_id; reason = "hooks.json changed after apply; automatic reverse refused"; drift = $true } }
    return [ordered]@{ available = $true; repo = $root; target = $target; receipt_id = $active.receipt.receipt_id; action = "restore_exact_pre_state"; change_required = $true; current_hash = $currentHash; restore_hash = $active.receipt.pre_hash; before_present = [bool]$active.receipt.before_present; receipt_path = (Join-Path $active.directory "receipt.json") }
}

try {
    if ($Operation -eq "inspect") {
        $result = Get-HookStatus
    } elseif ($Operation -eq "preview") {
        $result = Get-HookPreview
    } elseif ($Operation -eq "apply") {
        $plan = Get-HookPreview
        if (-not $plan.available -or -not $plan.change_required) { $result = $plan }
        else {
            $expectedPre = if ([string]::IsNullOrEmpty($ExpectedPreHash)) { $null } else { $ExpectedPreHash }
            if ($plan.pre_hash -ne $expectedPre -or $plan.post_hash -ne $ExpectedPostHash) { throw "preview hashes no longer match; preview again" }
            $read = Read-HookDocument $plan.target
            $interval = Get-HookCheckpointInterval
            $definition = Get-HookDefinition $plan.repo $interval
            $property = $read.document.PSObject.Properties[$managedHook]
            if ($property) { $property.Value = $definition } else { $read.document | Add-Member -MemberType NoteProperty -Name $managedHook -Value $definition }
            $after = ConvertTo-HookBytes $read.document
            if ((Get-HookHashBytes $after) -ne $ExpectedPostHash) { throw "planned hook bytes changed; preview again" }
            $stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
            $id = "hook-$stamp-$([guid]::NewGuid().ToString('N').Substring(0,8))"
            $directory = Join-Path $ReceiptRoot $id
            New-Item -ItemType Directory -Path $directory -Force | Out-Null
            if ($null -ne $read.bytes) { Write-HookAtomic (Join-Path $directory "before.json") $read.bytes }
            Write-HookAtomic (Join-Path $directory "after.json") $after
            $legacy = if ($CheckpointInterval -lt 0) { $LoopCap } else { $null }
            $receipt = [ordered]@{ receipt_id = $id; state = "pending"; created_at = [DateTime]::UtcNow.ToString("o"); repo = $plan.repo; target = $plan.target; before_present = ($null -ne $read.bytes); pre_hash = $expectedPre; post_hash = $ExpectedPostHash; managed_hook = $managedHook; checkpoint_interval = $interval; legacy_loop_cap_migrated = $legacy; handler_sha256 = $plan.handler_sha256 }
            Write-HookJson (Join-Path $directory "receipt.json") $receipt
            Write-HookAtomic $plan.target $after
            if ((Get-HookHashFile $plan.target) -ne $ExpectedPostHash) { throw "post-write hash verification failed" }
            $receipt.state = "applied"; $receipt["applied_at"] = [DateTime]::UtcNow.ToString("o")
            Write-HookJson (Join-Path $directory "receipt.json") $receipt
            $plan["applied"] = $true; $plan["receipt_id"] = $id; $result = $plan
        }
    } elseif ($Operation -eq "preview-reverse") {
        $result = Get-HookReversePreview
    } else {
        $plan = Get-HookReversePreview
        if (-not $plan.available -or -not $plan.change_required) { $result = $plan }
        elseif ($ReceiptId -notmatch '^hook-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$' -or $plan.receipt_id -ne $ReceiptId) { throw "reverse receipt does not match the preview" }
        else {
            $originalDirectory = Join-Path $ReceiptRoot $ReceiptId
            $originalPath = Join-Path $originalDirectory "receipt.json"
            $receipt = Read-HookReceipt $originalPath
            if (-not $receipt -or $receipt.state -ne "applied") { throw "receipt is not in an applied state" }
            $current = [IO.File]::ReadAllBytes($receipt.target)
            if ((Get-HookHashBytes $current) -ne $receipt.post_hash) { throw "hooks.json drifted before reverse" }
            $stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
            $reverseId = "hook-$stamp-$([guid]::NewGuid().ToString('N').Substring(0,8))"
            $reverseDirectory = Join-Path $ReceiptRoot $reverseId
            New-Item -ItemType Directory -Path $reverseDirectory -Force | Out-Null
            Write-HookAtomic (Join-Path $reverseDirectory "displaced-current.json") $current
            $reverseReceipt = [ordered]@{ receipt_id = $reverseId; state = "pending"; operation = "reverse"; created_at = [DateTime]::UtcNow.ToString("o"); original_receipt_id = $ReceiptId; repo = $receipt.repo; target = $receipt.target; pre_hash = $receipt.post_hash; post_hash = $receipt.pre_hash }
            Write-HookJson (Join-Path $reverseDirectory "receipt.json") $reverseReceipt
            if ($receipt.before_present) {
                $before = [IO.File]::ReadAllBytes((Join-Path $originalDirectory "before.json"))
                if ((Get-HookHashBytes $before) -ne $receipt.pre_hash) { throw "recovery payload hash mismatch" }
                Write-HookAtomic $receipt.target $before
            } else {
                [IO.File]::Move($receipt.target, (Join-Path $reverseDirectory "removed-target.json"))
            }
            if ((Get-HookHashFile $receipt.target) -ne $receipt.pre_hash) { throw "reverse post-state hash verification failed" }
            $reverseReceipt.state = "applied"; $reverseReceipt["applied_at"] = [DateTime]::UtcNow.ToString("o")
            Write-HookJson (Join-Path $reverseDirectory "receipt.json") $reverseReceipt
            $receipt.state = "reversed"; $receipt | Add-Member -MemberType NoteProperty -Name "reversed_at" -Value ([DateTime]::UtcNow.ToString("o")); $receipt | Add-Member -MemberType NoteProperty -Name "reverse_receipt_id" -Value $reverseId
            Write-HookJson $originalPath $receipt
            $plan["reversed"] = $true; $plan["reverse_receipt_id"] = $reverseId; $result = $plan
        }
    }
} catch {
    $result = [ordered]@{ available = $false; repo = $Repo; reason = $_.Exception.Message }
}

[Console]::Out.WriteLine(($result | ConvertTo-Json -Compress -Depth 20))
