# Exact-project readback only; this path never starts native workers.
function Read-AnisGuardSettingsFile([string]$Path) {
    try {
        $bytes = Read-SafeBytes $Path ''
        if ($null -eq $bytes) { return @{state='missing';path=$Path;values=[pscustomobject]@{};sha256=$null} }
        $value = Read-UniqueJson ($utf8.GetString($bytes).TrimStart([char]0xfeff))
        if (-not (Test-AnisGuardJsonObject $value)) { throw 'Expected a JSON object.' }
        return @{state='read';path=$Path;values=$value;sha256=(Get-Hash $bytes)}
    } catch { return @{state='unreadable';path=$Path;values=[pscustomobject]@{};error=[string]$_} }
}

function Get-AnisGuardSavedSettings($Config, $Contract) {
    $workflowProperty = if ($Config -is [Collections.IDictionary]) { $Config.Contains('workflow') } else { $null -ne $Config.PSObject.Properties['workflow'] }
    $workflowPreference = Get-AnisGuardObjectValue $Config 'workflow'
    if ($workflowProperty -and -not (Test-AnisGuardJsonObject $workflowPreference)) { throw 'Saved workflow preference must be an object.' }
    $resolved = Resolve-AnisGuardWorkflow $workflowPreference (Get-AnisGuardObjectValue $Config 'cb-reasoning')
    $global = Resolve-AnisGuardGlobalContext (Get-AnisGuardObjectValue $Config 'global_context')
    $evidence = Resolve-AnisGuardEvidencePreference $Config $Contract
    $values = [ordered]@{workflow_depth=$resolved.depth;workflow_profile=$resolved.profile}
    foreach ($key in $resolved.effective_settings.Keys) { $values[$key]=$resolved.effective_settings[$key] }
    $values.context_limit_percent=[int]$evidence.percent; $values.global_context_mode=$global.mode
    $values.evidence_selection_mode=$evidence.mode
    if ($evidence.continuity_explicit) { $values.continuity_packet_max_bytes=$evidence.continuity_packet_max_bytes }
    return [pscustomobject]$values
}

function Assert-AnisGuardAppliedSettings($Config, $Contract) {
    foreach ($key in @('context_limit_percent','continuity_packet_max_bytes')) {
        $property = $Config.PSObject.Properties[$key]
        if ($property -and $property.Value -isnot [int] -and $property.Value -isnot [long]) {
            throw "$key must be an integer."
        }
    }
    $revisionProperty = $Config.PSObject.Properties['live_settings_revision']
    if ($revisionProperty) {
        $revision = $revisionProperty.Value
        if (($revision -isnot [int] -and $revision -isnot [long]) -or $revision -lt 0 -or $revision -ge 2147483648) {
            throw 'Invalid live settings revision.'
        }
    }

    $overrides = [ordered]@{}
    foreach ($control in $Contract.controls) {
        $property = $Config.PSObject.Properties[[string]$control.id]
        if ($property) { $overrides[[string]$control.id] = $property.Value }
    }
    $preference = [ordered]@{overrides=$overrides}
    $depthProperty = $Config.PSObject.Properties['workflow_depth']
    $profileProperty = $Config.PSObject.Properties['workflow_profile']
    if ($depthProperty) {
        $preference['depth'] = $depthProperty.Value
    } elseif ($profileProperty) {
        if ($profileProperty.Value -isnot [string]) { throw 'Unknown applied workflow profile.' }
        $profile = @($Contract.profiles | Where-Object { [string]$_.id -ceq $profileProperty.Value })
        if ($profile.Count -ne 1) { throw 'Unknown applied workflow profile.' }
        $preference['depth'] = $profile[0].preset_value
    }
    $null = Resolve-AnisGuardWorkflow $preference
    $null = Resolve-AnisGuardEvidencePreference $Config $Contract -Applied
    $globalProperty = $Config.PSObject.Properties['global_context_mode']
    if ($globalProperty) {
        $global = [ordered]@{mode=$globalProperty.Value}
        $null = Resolve-AnisGuardGlobalContext $global
    } else {
        $null = Resolve-AnisGuardGlobalContext $null
    }
}

function Get-AnisGuardSettingsRows($Saved, $Applied, $Contract) {
    $labels = [ordered]@{workflow_depth='Exploration depth';workflow_profile='Workflow profile'}
    foreach ($control in $Contract.controls) { $labels[$control.id]=$control.label }
    $labels.context_limit_percent='Local evidence allowance (%)';$labels.global_context_mode='Workstation context mode'
    $labels.evidence_selection_mode='Evidence selection mode'
    $labels.continuity_packet_max_bytes='Conversation continuity cap (bytes)'
    $labels.continuity_budget_source='Conversation budget basis'
    $rows=@()
    foreach ($key in $labels.Keys) {
        $wanted=Get-AnisGuardObjectValue $Saved.values $key
        $actual=Get-AnisGuardObjectValue $Applied.values $key
        $comparison='unknown'
        if ($Saved.state -ne 'unreadable' -and $Applied.state -ne 'unreadable') {
            $comparison=if ($null -eq $actual) {'not_written'} else {'differs'}
            $sameType=($actual -is [string] -and $wanted -is [string]) -or ($actual -is [ValueType] -and $wanted -is [ValueType] -and $actual -isnot [bool] -and $wanted -isnot [bool])
            if ($null -ne $wanted -and $sameType -and $actual -ceq $wanted) { $comparison='matches' }
        }
        $rows += [ordered]@{key=$key;label=$labels[$key];saved=$wanted;applied=$(if ($actual -is [string] -or $actual -is [ValueType]) {$actual} else {$null});comparison=$comparison}
    }
    return $rows
}

function Read-AnisGuardManagedCodex([string]$Text) {
    # Only the generated managed block is inspected; no full TOML parser is
    # available in the Python-free backend. Never upgrade this to parse proof.
    if ($Text.Contains(('"'*3)) -or $Text.Contains(("'"*3))) { throw 'Multiline TOML requires separate validation.' }
    $begin=[regex]::Escape($runtimeManagedBegin);$end=[regex]::Escape($runtimeManagedEnd)
    if ([regex]::Matches($Text,$begin).Count -ne 1 -or [regex]::Matches($Text,$end).Count -ne 1) { throw 'A unique managed Codex block was not found.' }
    $matches=[regex]::Matches($Text,('(?m)^'+$begin+'\r?$[\s\S]*?^'+$end+'\r?$'))
    if ($matches.Count -ne 1) { throw 'Ambiguous managed Codex block.' }
    $block=$matches[0].Value
    $values=@{}
    foreach ($key in @('command','cwd','ANISGUARD_REPO_ROOT','ANISGUARD_HELA_MODE')) {
        $found=[regex]::Matches($block, ('(?:^|[\s,{])'+$key+' = ("(?:\\.|[^"\\])*")'),[Text.RegularExpressions.RegexOptions]::Multiline)
        if ($found.Count -ne 1) { throw 'Expected one generated startup value.' }
        $values[$key]=ConvertFrom-Json $found[0].Groups[1].Value
    }
    $argsMatches=[regex]::Matches($block, '(?m)^\s*args\s*=\s*(\[[^\r\n]*\])\s*$')
    if ($argsMatches.Count -ne 1) { throw 'Expected one generated startup argument list.' }
    $values['args']=ConvertFrom-Json $argsMatches[0].Groups[1].Value
    $enabledMatches=[regex]::Matches($block, '(?m)^\s*enabled\s*=\s*([^\r\n#]+)')
    if ($enabledMatches.Count -gt 1) { throw 'Ambiguous generated activation setting.' }
    $enabledText=if ($enabledMatches.Count -eq 1) {$enabledMatches[0].Groups[1].Value.Trim()} else {'true'}
    $values['enabled']=if ($enabledText -ceq 'true') {$true} elseif ($enabledText -ceq 'false') {$false} else {$enabledText}
    $disabledMatches=[regex]::Matches($block, '(?m)^\s*disabled\s*=\s*([^\r\n#]+)')
    if ($disabledMatches.Count -gt 1) { throw 'Ambiguous generated disabled setting.' }
    $disabledText=if ($disabledMatches.Count -eq 1) {$disabledMatches[0].Groups[1].Value.Trim()} else {'false'}
    $values['disabled']=if ($disabledText -ceq 'true') {$true} elseif ($disabledText -ceq 'false') {$false} else {$disabledText}
    return [pscustomobject]@{command=$values.command;args=@($values.args);enabled=$values.enabled;disabled=$values.disabled;cwd=$values.cwd;env=[pscustomobject]@{ANISGUARD_REPO_ROOT=$values.ANISGUARD_REPO_ROOT;ANISGUARD_HELA_MODE=$values.ANISGUARD_HELA_MODE}}
}

function Get-AnisGuardSettingsBinding([string]$Repo, [string]$Client, [string]$Command, $Mode) {
    $path=Get-AnisGuardRuntimeTarget $Repo $Client
    $result=[ordered]@{client=$Client;path=$path;state='missing';hela_mode=$null;evidence_level=$(if ($Client -eq 'codex') {'managed_block_only'} else {'parsed_json'})}
    try {
        $bytes=Read-SafeBytes $path $Repo
        if ($null -eq $bytes) { return $result }
        $text=$utf8.GetString($bytes).TrimStart([char]0xfeff)
        if ($Client -eq 'codex') { $entry=Read-AnisGuardManagedCodex $text }
        else {
            $data=Read-UniqueJson $text
            if (-not (Test-AnisGuardJsonObject $data)) { throw 'Expected a client configuration object.' }
            $servers=Get-AnisGuardObjectValue $data 'mcpServers'
            if ($null -ne $servers -and -not (Test-AnisGuardJsonObject $servers)) { throw 'mcpServers must be an object.' }
            $entry=Get-AnisGuardObjectValue $servers 'anisguard-memory'
            if ($null -eq $entry) { return $result }
        }
        if (-not (Test-AnisGuardJsonObject $entry) -or -not (Test-AnisGuardJsonObject $entry.env)) { throw 'Client entry and environment must be objects.' }
        $result.hela_mode=if (@('off','read_only','learn') -ccontains $entry.env.ANISGUARD_HELA_MODE) {$entry.env.ANISGUARD_HELA_MODE} else {$null}
        $result.scope_matches=$entry.env.ANISGUARD_REPO_ROOT -ceq $Repo
        $result.command_matches=$entry.command -ceq $Command
        if ($entry -is [Collections.IDictionary]) {
            $arguments=$entry['args']
        } else {
            $argumentProperty=$entry.PSObject.Properties['args']
            if ($null -ne $argumentProperty) {$arguments=$argumentProperty.Value} else {$arguments=$null}
        }
        $result.args_matches=($arguments -is [System.Array] -and $arguments.Count -eq 1 -and $arguments[0] -is [string] -and $arguments[0] -ceq 'mcp')
        $enabledProperty=if ($entry -is [Collections.IDictionary]) {$entry.Contains('enabled')} else {$null -ne $entry.PSObject.Properties['enabled']}
        $enabled=if ($enabledProperty) {Get-AnisGuardObjectValue $entry 'enabled'} else {$true}
        $disabledProperty=if ($entry -is [Collections.IDictionary]) {$entry.Contains('disabled')} else {$null -ne $entry.PSObject.Properties['disabled']}
        $disabled=if ($disabledProperty) {Get-AnisGuardObjectValue $entry 'disabled'} else {$false}
        $result.enabled_matches=($enabled -is [bool] -and $enabled -and $disabled -is [bool] -and -not $disabled)
        $result.cwd_matches=$entry.cwd -ceq $Repo
        $result.mode_matches=$null -ne $Mode -and $result.hela_mode -ceq $Mode
        $result.state=if ($result.scope_matches -and $result.command_matches -and $result.args_matches -and $result.enabled_matches -and $result.cwd_matches -and $result.mode_matches) {'scope_path_mode_match'} else {'differs_or_incomplete'}
    } catch { $result.state='unreadable';$result.error=[string]$_ }
    return $result
}

function Get-AnisGuardSettingsState([string]$Repo) {
    . (Join-Path $PSScriptRoot 'deployment_transaction.ps1') -LibraryOnly
    $root=Assert-SafePath $Repo
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { throw 'Choose an existing project folder.' }
    $contract=Get-AnisGuardWorkflowContract
    $saved=Read-AnisGuardSettingsFile $configPath
    if ($saved.state -eq 'read') {
        try { Assert-AnisGuardSavedOptions $saved.values }
        catch {$saved.state='unreadable';$saved.values=[pscustomobject]@{};$saved.error=[string]$_}
    }
    if ($saved.state -ne 'unreadable') {
        try {
            $evidence=Resolve-AnisGuardEvidencePreference $saved.values $contract
            $saved.values=Get-AnisGuardSavedSettings $saved.values $contract
            $saved.values | Add-Member -NotePropertyName 'continuity_packet_max_bytes' -NotePropertyValue $evidence.continuity_packet_max_bytes -Force
            $saved.values | Add-Member -NotePropertyName 'continuity_budget_source' -NotePropertyValue $evidence.continuity_source -Force
            $saved.evidence_policy=@{mode_source=$evidence.mode_source;continuity_source=$evidence.continuity_source;query_selection_observed=$false}
        }
        catch {$saved.state='unreadable';$saved.values=[pscustomobject]@{};$saved.error=[string]$_}
    }
    $applied=Read-AnisGuardSettingsFile (Join-Path $root '.agents/shield_config.json')
    if ($applied.state -eq 'read') {
        try {
            Assert-AnisGuardAppliedSettings $applied.values $contract
            # Evidence policy values are derived from explicit applied fields
            # and contract defaults; keep them visible without synthesizing
            # undeclared workflow controls in the applied snapshot.
            $evidence=Resolve-AnisGuardEvidencePreference $applied.values $contract -Applied
            $applied.values | Add-Member -NotePropertyName 'evidence_selection_mode' -NotePropertyValue $evidence.mode -Force
            $applied.values | Add-Member -NotePropertyName 'continuity_packet_max_bytes' -NotePropertyValue $evidence.continuity_packet_max_bytes -Force
            $applied.values | Add-Member -NotePropertyName 'continuity_budget_source' -NotePropertyValue $evidence.continuity_source -Force
            $applied.evidence_policy=@{mode_source=$evidence.mode_source;continuity_source=$evidence.continuity_source;query_selection_observed=$false}
        } catch {$applied.state='unreadable';$applied.values=[pscustomobject]@{};$applied.error=[string]$_}
    }
    $rows=@(Get-AnisGuardSettingsRows $saved $applied $contract)
    $mode=Get-AnisGuardObjectValue $applied.values 'hela_process_mode'
    $command=Join-Path $runtime 'gem-core.exe'
    $bindings=@(foreach ($client in @('antigravity','codex')) { Get-AnisGuardSettingsBinding $root $client $command $mode })
    $guidance=@()
    if (@($rows | Where-Object {$_.comparison -in @('differs','not_written')}).Count) { $guidance+='Saved choices differ from project files. Review DEPLOY SHIELD before applying them.' }
    if (@($rows | Where-Object {$_.comparison -eq 'unknown'}).Count) { $guidance+='Some settings could not be read. Resolve that before applying changes.' }
    if (@($bindings | Where-Object {$_.state -ne 'scope_path_mode_match'}).Count) { $guidance+='Review client connections for missing or differing scope, runtime path or HeLa mode.' }
    $guidance+='This backend cannot verify an existing worker environment and exact repository scope. Restart the selected AI client after changing startup settings and run its connection check.'
    $guidance+='Project-local client files are shown here; a user-host binding may also provide the connection. Check intended scope before adding entries.'
    $guidance+='In a fresh AI session, call begin_session and get_memory_status for this exact folder. File checks do not prove client-loaded settings or useful behavior.'
    $sv=[ordered]@{};$av=[ordered]@{}
    foreach ($row in $rows) {$sv[$row.key]=$row.saved;$av[$row.key]=$row.applied}
    $saved.values=$sv;$applied.values=$av
    return [ordered]@{success=$true;repo_scope=$root;read_only=$true;checked_at=[DateTime]::UtcNow.ToString('o');scope='Local retrieval preferences and native startup settings';saved=$saved;applied=$applied;rows=$rows;bindings=$bindings;running=@{state='unavailable';workers=@();complete_scan=$false;evidence='existing_process_environment_unavailable'};restart_required=$null;guidance=$guidance;protocol_verified=$false;client_loaded=$false;behavior_accepted=$false}
}
