# Loaded only inside the runtime HTTP operation. Shares file recovery mechanics,
# with a separate receipt operation and a strict client-file allowlist.
. (Join-Path $PSScriptRoot 'deployment_transaction.ps1') -LibraryOnly
$recoveryName = '.anisguard-runtime-recovery'
$receiptOperation = 'runtime_client_files_powershell'
$projectFiles = @('.agents/mcp_config.json', '.codex/config.toml', '.mcp.json')
$globalFiles = @()

function Get-SourceIdentity {
    $result = [ordered]@{}
    foreach ($name in @('server.ps1','scripts/runtime_transaction.ps1','scripts/deployment_transaction.ps1','workflow_contract.json','gem-core.exe')) {
        $path = Join-Path $runtime $name
        $result[$name] = Get-FileState $path
    }
    return $result
}

function ConvertTo-ReviewedCodex([string]$Text, [string]$Block) {
    $begin = [regex]::Escape($runtimeManagedBegin)
    $end = [regex]::Escape($runtimeManagedEnd)
    if ($Text.Contains($runtimeManagedBegin) -or $Text.Contains($runtimeManagedEnd)) {
        if ($Text.Contains(('"' * 3)) -or $Text.Contains(("'" * 3))) { throw 'Multiline TOML and managed markers require manual review.' }
        if ([regex]::Matches($Text,$begin).Count -ne 1 -or [regex]::Matches($Text,$end).Count -ne 1 -or $Text.IndexOf($runtimeManagedBegin) -gt $Text.IndexOf($runtimeManagedEnd)) { throw 'Ambiguous managed MCP markers; manual review required.' }
        $pattern = '(?m)^' + $begin + '\r?$[\s\S]*?^' + $end + '\r?$(?:\n)?'
        if ([regex]::Matches($Text,$pattern).Count -ne 1) { throw 'Managed markers must occupy complete lines.' }
        $outside = [regex]::Replace($Text,$pattern,'')
        if ($outside -match 'anisguard') { throw 'Unmanaged Codex anisguard entry requires manual review.' }
        # MatchEvaluator preserves literal dollar signs and backslashes in paths.
        return [regex]::Replace($Text,$pattern,[Text.RegularExpressions.MatchEvaluator]{ param($match) $Block })
    }
    if ($Text -match 'anisguard') { throw 'Unmanaged Codex anisguard entry requires manual review.' }
    return $Text + $(if ($Text -and -not $Text.EndsWith("`n")) { "`n" } else { '' }) + $Block
}

function New-RuntimeEntry([string]$Repo, [string]$Client, $Resolved, [string]$GlobalRoot) {
    $target = Get-AnisGuardRuntimeTarget $Repo $Client
    $before = Read-SafeBytes $target $Repo
    $state = Get-BytesState $target $before
    $text = if ($null -ne $before) { $utf8.GetString($before).TrimStart([char]0xfeff) } else { '' }
    $mode = Get-AnisGuardRepositoryHeLaProcessMode $Repo
    if ($Client -eq 'codex') {
        $block = Get-AnisGuardCodexBlock $Repo $Resolved.command $GlobalRoot $mode
        $updated = ConvertTo-ReviewedCodex $text $block
    } else {
        $data = if ($null -ne $before) { Read-UniqueJson $text } else { [pscustomobject]@{} }
        if (-not (Test-AnisGuardJsonObject $data)) { throw 'MCP configuration must contain an object.' }
        $property = $data.PSObject.Properties['mcpServers']
        if ($property) { $servers=$property.Value } else { $servers=[pscustomobject]@{}; $data | Add-Member NoteProperty mcpServers $servers }
        if (-not (Test-AnisGuardJsonObject $servers)) { throw 'mcpServers must contain an object.' }
        if ($Client -eq 'claude') {
            $existing = $servers.PSObject.Properties['anisguard-memory']
            if ($existing -and -not (Test-AnisGuardClaudeServer $existing.Value $Repo)) { throw 'Unmanaged anisguard-memory entry requires manual review.' }
            $payload = Get-AnisGuardClaudePayload $Repo $Resolved.command $GlobalRoot $mode
            if ($existing) { $payload = Merge-AnisGuardClaudeServer $existing.Value $payload }
        } else { $payload = Get-AnisGuardAntigravityPayload $Repo $Resolved.command $GlobalRoot $mode }
        $servers | Add-Member NoteProperty 'anisguard-memory' $payload -Force
        $updated = (ConvertTo-Json $data -Depth 100 -WarningAction Stop) + "`n"
    }
    $after = $utf8.GetBytes($updated)
    if ($after.Length -gt 8388608) { throw "Proposed client file exceeds the 8 MiB limit." }
    return [ordered]@{path=$target;scope=$Client;before=$state;after=[ordered]@{sha256=(Get-Hash $after);readonly=$state.readonly};before_base64=$(if ($null -ne $before) {[Convert]::ToBase64String($before)} else {$null});after_base64=[Convert]::ToBase64String($after)}
}

function New-RuntimePlan([string]$Root, $Repos, $Clients, $Resolved, [string]$GlobalRoot) {
    if (-not $Resolved.available) { throw $Resolved.reason }
    $root = Assert-SafePath $Root
    $sources = Get-SourceIdentity
    $entries = @()
    foreach ($repo in @($Repos | Sort-Object -Unique)) {
        [void](Assert-SafePath $repo $root)
        $shield = Join-Path $repo '.agents/shield_config.json'
        $bytes = Read-SafeBytes $shield $repo
        if ($null -ne $bytes) { $null = Read-UniqueJson ($utf8.GetString($bytes).TrimStart([char]0xfeff)) }
        $state = Get-BytesState $shield $bytes
        $encoded = if ($null -ne $bytes) {[Convert]::ToBase64String($bytes)} else {$null}
        $entries += [ordered]@{path=$shield;scope='dependency';before=$state;after=$state;before_base64=$encoded;after_base64=$encoded}
        foreach ($client in @($Clients | Sort-Object -Unique)) { $entries += New-RuntimeEntry $repo $client $Resolved $GlobalRoot }
    }
    if ((Get-JsonHash $sources) -ne (Get-JsonHash (Get-SourceIdentity))) { throw 'Runtime source changed during preview.' }
    $plan = [ordered]@{schema_version=1;operation=$receiptOperation;root=$root;repos=@($Repos | Sort-Object -Unique);clients=@($Clients | Sort-Object -Unique);home=$userRoot;sources=$sources;global_memory_root=$GlobalRoot;files=$entries;config=[pscustomobject]@{}}
    $plan.preview_id = Get-JsonHash $plan
    return $plan
}

function Invoke-ReviewedRuntime($Params, [string]$Operation, $Repos, $Clients, $Resolved, [string]$GlobalRoot) {
    if ($Operation -in @('apply','reverse') -and -not $Params.preview_id) { throw 'Review exact changes first; preview_id is required.' }
    if ($Operation -like 'reverse*') {
        if (-not $Params.receipt_dir) { throw 'A runtime recovery receipt is required.' }
        $result = Reverse-Deployment ([pscustomobject]@{root=$Params.dir;receipt_dir=$Params.receipt_dir;preview_id=$Params.preview_id;home=$userRoot;action=$Operation})
        $result.scope = 'Restore receipt-bound client files. Running clients require a fresh connection check.'
    } else {
        $plan = New-RuntimePlan $Params.dir $Repos $Clients $Resolved $GlobalRoot
        if ($Operation -eq 'preview') {
            $result = Get-PublicPreview $plan
            $result.recovery_scope = 'Selected client configuration files only. No global client settings or running processes are changed.'
            $result.followups = @{running_client_verified=$false}
            # The Claude Code hooks need Linux; this server connects memory only.
            if (@($plan.clients) -contains 'claude') { $result.followups.claude_code_hooks = 'memory_server_only' }
            $result.clients = $plan.clients
        } else {
            $result = [ordered]@{success=$true;receipt_dir=(Apply-DeploymentPlan $plan $Params.preview_id);files_applied=$true;restart_required=$true}
        }
    }
    $result.kind='runtime'; $result.running_client_verified=$false
    return $result
}
