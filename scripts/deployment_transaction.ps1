param([string]$RequestFile, [switch]$LibraryOnly)
# Native Windows PowerShell 5.1 transaction adapter; no Python dependency.
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false, $true)
$pathComparison = if ([IO.Path]::DirectorySeparatorChar -eq '\') { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }
$runtime = Split-Path $PSScriptRoot -Parent
$recoveryName = '.anisguard-deployment-recovery'
$receiptOperation = 'deploy_project_files_powershell'
$projectFiles = @('AGENTS.md','CLAUDE.md','.copilotignore','.aiexclude','.gitignore','.agents/shield_config.json','.agents/mcp_config.json')
foreach ($name in @('core_memory','episodic_memory','archival_memory','work_journal','project_patterns','pattern_archive')) { $projectFiles += ".agents/memory/$name.md" }
$globalFiles = @('global_core.md','global_episodic.md','global_archival.md')
function Get-Hash([byte[]]$Bytes) {
    if ($null -eq $Bytes) { return $null }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($Bytes))).Replace("-", "").ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function Assert-SafePath([string]$Path, [string]$Root = "") {
    $full = [IO.Path]::GetFullPath($Path)
    if ($Root -and -not $full.Equals($Root, $pathComparison) -and -not $full.StartsWith($Root.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar, $pathComparison)) {
        throw "Outside the reviewed target: $full"
    }
    $cursor = $full
    while ($cursor) {
        $item = Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
        if ($null -ne $item -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.LinkType -eq "HardLink")) {
            throw "Linked path requires manual review: $cursor"
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
    return $full
}
function Read-SafeBytes([string]$Path, [string]$Root) {
    [void](Assert-SafePath $Path $Root)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Expected a regular file: $Path" }
    if ((Get-Item -LiteralPath $Path -Force).Length -gt 8388608) { throw "File exceeds the 8 MiB preview limit: $Path" }
    return ,([IO.File]::ReadAllBytes($Path))
}
function Write-DeploymentAtomic([string]$Path, [byte[]]$Bytes) {
    [void](Assert-SafePath $Path)
    $temporary = Join-Path ([IO.Path]::GetDirectoryName($Path)) (".anisguard-deploy-" + [Guid]::NewGuid().ToString("N") + ".tmp")
    try {
        $stream = New-Object IO.FileStream($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $stream.Write($Bytes, 0, $Bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}
function Save-DeploymentReceipt([string]$Directory, $Value) {
    Write-DeploymentAtomic (Join-Path $Directory "receipt.json") ($utf8.GetBytes((ConvertTo-Json -InputObject $Value -Depth 100) + "`n"))
}

function Read-UniqueJson([string]$Text) {
    # ConvertFrom-Json silently accepts duplicate names on some supported hosts.
    # Check names within each object before allowing a structured rewrite.
    $tokens = @([regex]::Matches($Text, '"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^{}\[\]:,\s]+'))
    $stack = New-Object 'System.Collections.Generic.List[object]'
    for ($i = 0; $i -lt $tokens.Count; $i++) {
        $value = $tokens[$i].Value
        if ($value -eq '{') { $stack.Add((New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal))) }
        elseif ($value -eq '[') { $stack.Add($null) }
        elseif ($value -eq '}' -or $value -eq ']') {
            if ($stack.Count -gt 0) { $stack.RemoveAt($stack.Count - 1) }
        } elseif ($value.StartsWith('"') -and $i + 1 -lt $tokens.Count -and $tokens[$i + 1].Value -eq ':' -and $stack.Count -gt 0) {
            $names = $stack[$stack.Count - 1]
            if ($null -ne $names) {
                $key = (ConvertFrom-Json ('{"value":' + $value + '}')).value
                if (-not $names.Add($key)) { throw "Ambiguous duplicate JSON key: $key" }
            }
        }
    }
    return (ConvertFrom-Json -InputObject $Text -ErrorAction Stop)
}
function Write-TransactionFile([string]$Path, [byte[]]$Bytes) {
    [void](Assert-SafePath $Path)
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    Write-DeploymentAtomic $Path $Bytes
}
function Get-BytesState([string]$Path, [byte[]]$Bytes) {
    if ($null -ne $Bytes -and $Bytes.Length -gt 8388608) { throw "File exceeds the 8 MiB preview limit: $Path" }
    return [ordered]@{ sha256 = (Get-Hash $Bytes); readonly = [bool]($null -ne $Bytes -and ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReadOnly)) }
}
function Get-FileState([string]$Path) {
    return Get-BytesState $Path (Read-SafeBytes $Path '')
}
function Test-SameState($A, $B) { return $A.sha256 -eq $B.sha256 -and [bool]$A.readonly -eq [bool]$B.readonly }
function Get-JsonHash($Value) { return Get-Hash ($utf8.GetBytes((ConvertTo-Json -InputObject $Value -Depth 50 -Compress))) }
function Resolve-DeploymentScriptPath([string]$Name) {
    $direct = Join-Path $runtime $Name
    if ([IO.File]::Exists($direct) -or $Name.Contains('/') -or $Name.Contains('\')) { return $direct }
    $nested = Join-Path $runtime ('scripts/windows/' + $Name)
    if ([IO.File]::Exists($nested)) { return $nested }
    return $direct
}
function Get-SourceIdentity {
    $names = @('Deploy-Shield.ps1','scripts/deployment_transaction.ps1','gem-core.exe')
    $names += @(Get-ChildItem -LiteralPath $runtime -Filter '*_contract.json' | Sort-Object Name | ForEach-Object { $_.Name })
    $result = [ordered]@{}
    foreach ($name in $names) { $p = Resolve-DeploymentScriptPath $name; if ([IO.File]::Exists($p)) { $result[$name] = Get-Hash ([IO.File]::ReadAllBytes($p)) } }
    return $result
}
function Copy-PlanInput([string]$Source, [string]$Staged, [string]$Scope) {
    $bytes = Read-SafeBytes $Source ''
    $state = Get-BytesState $Source $bytes
    if ($null -ne $bytes) { Write-TransactionFile $Staged $bytes }
    return [ordered]@{ path=$Source; scope=$Scope; before=$state; before_base64=$(if ($null -ne $bytes) { [Convert]::ToBase64String($bytes) } else { $null }); staged=$Staged }
}
function Get-ConfigFlag($Config, [string]$Key, [bool]$Default) {
    $p = $Config.PSObject.Properties[$Key]; if ($p) { return [bool]$p.Value }; return $Default
}
function Invoke-Renderer($Arguments, [string]$transactionUserRoot, [string]$Scratch) {
    $argsPath = Join-Path $Scratch 'arguments.json'
    Write-TransactionFile $argsPath ($utf8.GetBytes((ConvertTo-Json -InputObject @($Arguments))))
    $quotedArgs = $argsPath.Replace("'", "''")
    $quotedScript = (Resolve-DeploymentScriptPath 'Deploy-Shield.ps1').Replace("'", "''")
    $code = "try { `$v = @(Get-Content -LiteralPath '$quotedArgs' -Raw | ConvertFrom-Json); `$a = @{}; for (`$i=0; `$i -lt `$v.Count; `$i++) { `$key = `$v[`$i].TrimStart('-'); if (`$i+1 -lt `$v.Count -and -not `$v[`$i+1].StartsWith('-')) { `$i++; `$a[`$key]=`$v[`$i] } else { `$a[`$key]=`$true } }; & '$quotedScript' @a; if (`$LASTEXITCODE) { exit `$LASTEXITCODE } } catch { [Console]::Error.WriteLine(`$_); exit 1 }"
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = (Get-Process -Id $PID).Path
    $info.Arguments = '-NoProfile -ExecutionPolicy Bypass -OutputFormat Text -EncodedCommand ' + [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code))
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.EnvironmentVariables['HOME'] = $transactionUserRoot
    $info.EnvironmentVariables['USERPROFILE'] = $transactionUserRoot
    $info.EnvironmentVariables['XDG_CONFIG_HOME'] = (Join-Path $transactionUserRoot '.config')
    $info.EnvironmentVariables['XDG_CACHE_HOME'] = (Join-Path $transactionUserRoot '.cache')
    $info.EnvironmentVariables['XDG_DATA_HOME'] = (Join-Path $transactionUserRoot '.local/share')
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $info
    try {
        [void]$process.Start()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(60000)) { $process.Kill(); $process.WaitForExit(); throw 'Preview renderer exceeded 60 seconds; real project files preserved.' }
        $output = $stdout.GetAwaiter().GetResult()
        $errors = $stderr.GetAwaiter().GetResult()
        if ($process.ExitCode -ne 0) { throw "Preview renderer failed; real project files preserved: $output $errors" }
    } finally { $process.Dispose() }
}
function Assert-ManagedInput([string]$Path, [string]$Before) {
    $text = $utf8.GetString([Convert]::FromBase64String($Before)).TrimStart([char]0xfeff)
    if ($Path.EndsWith('.json')) { $null = Read-UniqueJson $text }
    $markers = @{
        'AGENTS.md'=@('<!-- ANISGUARD:BEGIN -->','<!-- ANISGUARD:END -->');
        'CLAUDE.md'=@('<!-- ANISGUARD:CLAUDE:BEGIN -->','<!-- ANISGUARD:CLAUDE:END -->');
        '.copilotignore'=@('# ANISGUARD:COPILOTIGNORE:BEGIN','# ANISGUARD:COPILOTIGNORE:END');
        '.aiexclude'=@('# ANISGUARD:AIEXCLUDE:BEGIN','# ANISGUARD:AIEXCLUDE:END')
    }
    $pair = $markers[[IO.Path]::GetFileName($Path)]
    if ($null -eq $pair -or (-not $text.Contains($pair[0]) -and -not $text.Contains($pair[1]))) { return }
    if ([regex]::Matches($text,[regex]::Escape($pair[0])).Count -ne 1 -or [regex]::Matches($text,[regex]::Escape($pair[1])).Count -ne 1 -or $text.IndexOf($pair[0]) -gt $text.IndexOf($pair[1])) { throw "Ambiguous managed markers; manual review required: $Path" }
}
function Invoke-StagedRotation([string]$Repo, $LimitValue) {
    $textLimit = [string]$LimitValue
    if ($textLimit -notmatch '^[0-9]+$' -or [long]$textLimit -lt 1 -or [long]$textLimit -gt 2147483647) { throw 'Episode limit must be a positive integer.' }
    $limit = [int]$textLimit
    $epPath = Join-Path $Repo '.agents/memory/episodic_memory.md'
    $arcPath = Join-Path $Repo '.agents/memory/archival_memory.md'
    $epBytes = Read-SafeBytes $epPath $Repo
    $arcBytes = Read-SafeBytes $arcPath $Repo
    if ($null -eq $epBytes -and $null -eq $arcBytes) { return }
    if ($null -eq $epBytes -or $null -eq $arcBytes) { throw 'Both episodic and archival files are required for rotation.' }
    $text = $utf8.GetString($epBytes)
    $archive = $utf8.GetString($arcBytes)
    $episodes = [regex]::Matches($text, '(?m)^### Episode[ \t]')
    $rotate = [Math]::Max(0, $episodes.Count - $limit)
    if ($rotate -eq 0 -and $epBytes.Length -gt 51200) {
        $rotate = [Math]::Min([Math]::Max(1, [Math]::Floor($episodes.Count / 2)), [Math]::Max(0, $episodes.Count - 1))
    }
    if ($rotate -eq 0) { return }
    $split = $episodes[[int]$rotate].Index
    $moved = $text.Substring($episodes[0].Index, $split - $episodes[0].Index)
    $kept = $text.Substring(0, $episodes[0].Index) + $text.Substring($split)
    $newline = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $archive += $newline + '## Archived Episodes (Reviewed Rotation)' + $newline + $newline + $moved
    Write-TransactionFile $arcPath ($utf8.GetBytes($archive))
    Write-TransactionFile $epPath ($utf8.GetBytes($kept))
}
function Invoke-CheckpointLocked($CheckpointEntries, [scriptblock]$CheckpointBody) {
    $checkpointDirectories = @($CheckpointEntries | Where-Object {
        ($_.path -replace '\\','/') -like '*/.agents/memory/*' -and -not (Test-SameState $_.before $_.after)
    } | ForEach-Object { [IO.Path]::GetDirectoryName($_.path) } | Sort-Object -Unique)
    $checkpointLocks = New-Object 'System.Collections.Generic.List[string]'
    try {
        foreach ($checkpointMemoryDirectory in $checkpointDirectories) {
            [void](Assert-SafePath $checkpointMemoryDirectory)
            [void][IO.Directory]::CreateDirectory($checkpointMemoryDirectory)
            $checkpointLeasePath = Assert-SafePath (Join-Path $checkpointMemoryDirectory '.checkpoint.lock')
            try { $null = New-Item -ItemType Directory -Path $checkpointLeasePath -ErrorAction Stop }
            catch { throw "Memory checkpoint busy or recovery required: $checkpointLeasePath" }
            $checkpointLocks.Add($checkpointLeasePath)
            if (Test-Path -LiteralPath (Join-Path $checkpointMemoryDirectory '.memory-consolidation.pending')) { throw "Native memory recovery required: $checkpointMemoryDirectory" }
        }
        & $CheckpointBody
    } finally { foreach ($checkpointLeasePath in $checkpointLocks) { [IO.Directory]::Delete($checkpointLeasePath) } }
}
function New-DeploymentPlan($Request) {
    $root = Assert-SafePath ([string]$Request.root)
    $repos = @($Request.repos | Sort-Object -Unique)
    if ($repos.Count -eq 0) { throw 'Select at least one project.' }
    $sources = Get-SourceIdentity
    $transactionUserRoot = Assert-SafePath ([string]$Request.home)
    $scratch = Join-Path ([IO.Path]::GetTempPath()) ('anisguard-preview-' + [Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($scratch)
    try {
        $entries = New-Object 'System.Collections.Generic.List[object]'
        $map = [ordered]@{}
        $selection = @()
        $projects = Join-Path $scratch 'projects'
        $fakeHome = Join-Path $scratch 'home'
        [void][IO.Directory]::CreateDirectory($fakeHome)
        for ($i=0; $i -lt $repos.Count; $i++) {
            $repo = Assert-SafePath ([string]$repos[$i]) $root
            if (-not [IO.Directory]::Exists($repo)) { throw "Project disappeared: $repo" }
            $mirror = Join-Path $projects ([string]$i)
            [void][IO.Directory]::CreateDirectory($mirror)
            if (Test-Path -LiteralPath (Join-Path $repo '.git')) { [void][IO.Directory]::CreateDirectory((Join-Path $mirror '.git')) }
            $map[$mirror] = $repo
            $selection += $mirror
            foreach ($name in $projectFiles) { $entries.Add((Copy-PlanInput (Join-Path $repo $name) (Join-Path $mirror $name) 'project')) }
        }
        $globalRoot = Join-Path $transactionUserRoot '.anisguard/memory/global'
        if (Get-ConfigFlag $Request.config 'cb-globalmemory' $false) {
            foreach ($name in $globalFiles) { $entries.Add((Copy-PlanInput (Join-Path $globalRoot $name) (Join-Path (Join-Path $fakeHome '.anisguard/memory/global') $name) 'shared_workstation_memory')) }
        }
        $selectedFile = Join-Path $scratch 'selected.txt'
        Write-TransactionFile $selectedFile ($utf8.GetBytes(($selection -join "`n") + "`n"))
        $configFile = Join-Path $scratch 'config.json'
        Write-TransactionFile $configFile ($utf8.GetBytes((ConvertTo-Json $Request.config -Depth 30)))
        $mapFile = Join-Path $scratch 'logical-paths.json'
        Write-TransactionFile $mapFile ($utf8.GetBytes((ConvertTo-Json @{ repositories=$map; global_root=$globalRoot } -Depth 30)))
        $args = @('-TargetDirectory',$projects,'-NonInteractive','-RepoListFile',$selectedFile,'-WorkflowConfigFile',$configFile,'-RenderMap',$mapFile)
        if ($Request.identity_firewall) { $args += '-ApplyIdentityFirewall' }
        foreach ($pair in @(@('cb-aiexclude','-DropAiExclude',$true),@('cb-copilotignore','-DropCopilotIgnore',$true),@('cb-claudemd','-DropClaudeMd',$false),@('cb-globalmemory','-EnableGlobalMemory',$false))) {
            if (Get-ConfigFlag $Request.config $pair[0] $pair[2]) { $args += $pair[1] }
        }
        if (Get-ConfigFlag $Request.config 'cb-repomemory' (Get-ConfigFlag $Request.config 'cb-globalhook' $true)) { $args += '-DeployCognitiveMemory' }
        $slider = $Request.config.PSObject.Properties['slider-context']
        $args += @('-ContextLimitPercent',$(if ($slider) { [string]$slider.Value } else { '20' }))
        Invoke-Renderer $args $fakeHome $scratch
        if (Get-ConfigFlag $Request.config 'cb-rotate' $true) {
            $episodeLimit = $Request.config.PSObject.Properties['slider-episodes']
            $limit = if ($episodeLimit) { $episodeLimit.Value } else { 50 }
            foreach ($mirror in $selection) { Invoke-StagedRotation $mirror $limit }
        }
        foreach ($entry in $entries) {
            $bytes = Read-SafeBytes $entry.staged ''
            if ($null -eq $bytes -and $null -ne $entry.before_base64) { throw "Unexpected renderer deletion: $($entry.path)" }
            $entry.after = [ordered]@{ sha256=(Get-Hash $bytes); readonly=[bool]$entry.before.readonly }
            $entry.after_base64 = if ($null -ne $bytes) { [Convert]::ToBase64String($bytes) } else { $null }
            $entry.Remove('staged')
            if (-not (Test-SameState $entry.before $entry.after) -and $null -ne $entry.before_base64) { Assert-ManagedInput $entry.path $entry.before_base64 }
        }
        if ((Get-JsonHash (Get-SourceIdentity)) -ne (Get-JsonHash $sources)) { throw 'Source changed during preview; retry.' }
        if ($Request.config_path) {
            $currentConfigHash = Get-Hash (Read-SafeBytes ([string]$Request.config_path) '')
            if ([string]$currentConfigHash -ne [string]$Request.config_hash) { throw 'Saved choices changed during preparation; review again.' }
        }
        $plan = [ordered]@{ schema_version=1; operation=$receiptOperation; root=$root; repos=$repos; home=$transactionUserRoot; sources=$sources; config=$Request.config; identity_firewall=[bool]$Request.identity_firewall; files=@($entries.ToArray() | Sort-Object { [int](($_.path -replace '\\','/').EndsWith('/episodic_memory.md')) }) }
        $plan.preview_id = Get-JsonHash $plan
        return $plan
    } finally { [IO.Directory]::Delete($scratch, $true) }
}
function New-ManualExclusionsPlan($Request) {
    $root = Assert-SafePath ([string]$Request.root)
    if (-not [IO.Directory]::Exists($root)) { throw 'Manual exclusion target must be an existing directory.' }
    $transactionUserRoot = Assert-SafePath ([string]$Request.home)
    $definitions = @(
        @{name='.copilotignore';begin='# ANISGUARD:COPILOTIGNORE:BEGIN';end='# ANISGUARD:COPILOTIGNORE:END';body="# AnisGuard - Neutral Workspace Protocol`n.git/`nnode_modules/`ndist/`nbuild/`narchive/`n.agents/`n*.log`n"},
        @{name='.aiexclude';begin='# ANISGUARD:AIEXCLUDE:BEGIN';end='# ANISGUARD:AIEXCLUDE:END';body="# AnisGuard - AI Exclusion Rules`n.git/`nnode_modules/`ndist/`nbuild/`narchive/`n.agents/memory/work_journal.md`n.agents/memory/dev_vault.md`n*.log`n"}
    )
    $entries = New-Object 'System.Collections.Generic.List[object]'
    foreach ($definition in $definitions) {
        $path = Assert-SafePath (Join-Path $root $definition.name) $root
        $beforeBytes = Read-SafeBytes $path $root
        if ($null -ne $beforeBytes -and $beforeBytes.Length -gt 262144) { throw "Manual exclusion review is limited to 256 KiB per file: $path" }
        $before = Get-BytesState $path $beforeBytes
        $beforeBase64 = if ($null -ne $beforeBytes) { [Convert]::ToBase64String($beforeBytes) } else { $null }
        if ($null -ne $beforeBase64) { Assert-ManagedInput $path $beforeBase64 }
        $existing = if ($null -ne $beforeBytes) { $utf8.GetString($beforeBytes) } else { '' }
        $pattern = '(?s)' + [regex]::Escape($definition.begin) + '.*?' + [regex]::Escape($definition.end) + '\s*'
        $remaining = [regex]::Replace($existing, $pattern, '').TrimStart("`n")
        $content = $definition.begin + "`n" + $definition.body.TrimEnd() + "`n" + $definition.end + "`n"
        if (-not [string]::IsNullOrEmpty($remaining)) { $content += "`n" + $remaining }
        $afterBytes = $utf8.GetBytes($content)
        $entries.Add([ordered]@{
            path=$path;scope='project';before=$before;before_base64=$beforeBase64
            after=[ordered]@{sha256=(Get-Hash $afterBytes);readonly=[bool]$before.readonly}
            after_base64=[Convert]::ToBase64String($afterBytes)
        })
    }
    $sources = Get-SourceIdentity
    $plan = [ordered]@{schema_version=1;operation='manual_exclusions';root=$root;repos=@($root);home=$transactionUserRoot;sources=$sources;files=@($entries.ToArray())}
    $plan.preview_id = Get-JsonHash $plan
    return $plan
}
function Get-PublicManualExclusionsPreview($Plan) {
    $changes = @()
    foreach ($entry in $Plan.files) {
        if (Test-SameState $entry.before $entry.after) { continue }
        $beforeText = if ($null -ne $entry.before_base64) { $utf8.GetString([Convert]::FromBase64String($entry.before_base64)) } else { '' }
        $afterText = $utf8.GetString([Convert]::FromBase64String($entry.after_base64))
        $changes += [ordered]@{path=$entry.path;before=$entry.before;after=$entry.after;diff=("BEFORE:`n" + $beforeText + "`nAFTER:`n" + $afterText)}
    }
    return [ordered]@{success=$true;schema_version=1;operation='manual_exclusions';repo=$Plan.root;preview_id=$Plan.preview_id;changes=$changes;receipt_root=(Join-Path $Plan.root $recoveryName);recovery_scope='Only the reviewed .copilotignore and .aiexclude bytes.';git_initialization='separate_action_not_included'}
}
function Get-PublicPreview($Plan) {
    $changes = @()
    foreach ($entry in $Plan.files) {
        if (Test-SameState $entry.before $entry.after) { continue }
        $beforeText = if ($null -ne $entry.before_base64) { $utf8.GetString([Convert]::FromBase64String($entry.before_base64)) } else { '' }
        $afterText = if ($null -ne $entry.after_base64) { $utf8.GetString([Convert]::FromBase64String($entry.after_base64)) } else { '' }
        $changes += [ordered]@{ path=$entry.path; scope=$entry.scope; before=$entry.before; after=$entry.after; diff=("BEFORE:`n" + $beforeText + "`nAFTER:`n" + $afterText) }
    }
    return [ordered]@{ success=$true; schema_version=1; preview_id=$Plan.preview_id; repos=$Plan.repos; changes=$changes; receipt_root=(Join-Path $Plan.root $recoveryName); recovery_scope='Previewed text files including reviewed memory rotation; indexes, schedules and running clients are separate.'; followups=@{ indexing='Rebuild eligible indexes; repositories at least 500 MB are skipped'; scheduler='Separate reviewed current-user scheduler snapshot; its receipt never widens file restoration'; rotation=(Get-ConfigFlag $Plan.config 'cb-rotate' $true); rotation_in_file_receipt=$true; running_client_verified=$false } }
}
function Assert-Preimages($Entries) {
    foreach ($entry in $Entries) {
        if (-not (Test-SameState (Get-FileState $entry.path) $entry.before)) { throw "Changed since preview; preserved: $($entry.path)" }
        if ($entry.before.readonly -and -not (Test-SameState $entry.before $entry.after)) { throw "Read-only target requires manual review: $($entry.path)" }
    }
}
function Apply-DeploymentPlan($Plan, [string]$Expected) {
    return Invoke-CheckpointLocked $Plan.files { Apply-DeploymentFiles $Plan $Expected }
}
function Apply-DeploymentFiles($Plan, [string]$Expected) {
    if (-not $Expected -or $Expected -ne $Plan.preview_id) { throw 'Preview no longer matches selections, saved choices, source or files; review again.' }
    if ((Get-JsonHash (Get-SourceIdentity)) -ne (Get-JsonHash $Plan.sources)) { throw 'Deployment source changed after preview; review again.' }
    Assert-Preimages $Plan.files
    $parent = Assert-SafePath (Join-Path $Plan.root $recoveryName)
    $directory = Join-Path $parent ([Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($directory)
    $receipt = [ordered]@{ schema_version=1; operation=$Plan.operation; state='pending'; root=$Plan.root; repos=$Plan.repos; home=$Plan.home; preview_id=$Expected; files=@() }
    if ($Plan.scheduler_followup) {
        $receipt.scheduler_followup=Get-DeploymentSchedulerLink $Plan.scheduler_followup $Plan.root
        if ($receipt.scheduler_followup.user_root -cne $Plan.home) { throw 'Scheduler recovery belongs to another user root.' }
    }
    $ordinal = 0
    foreach ($entry in $Plan.files) {
        if (Test-SameState $entry.before $entry.after) { continue }
        $item = [ordered]@{ path=$entry.path; scope=$entry.scope; before=$entry.before; after=$entry.after; payload=[string]$ordinal }
        $receipt.files += $item
        if ($null -ne $entry.before_base64) { Write-TransactionFile (Join-Path $directory "$ordinal.before") ([Convert]::FromBase64String($entry.before_base64)) }
        Write-TransactionFile (Join-Path $directory "$ordinal.after") ([Convert]::FromBase64String($entry.after_base64))
        $ordinal++
    }
    Save-DeploymentReceipt $directory $receipt
    try {
        Assert-Preimages $Plan.files
        foreach ($entry in $Plan.files) {
            if (Test-SameState $entry.before $entry.after) { continue }
            Assert-Preimages @($entry)
            Write-TransactionFile $entry.path ([Convert]::FromBase64String($entry.after_base64))
            if (-not (Test-SameState (Get-FileState $entry.path) $entry.after)) { throw "Post-write verification failed: $($entry.path)" }
        }
        $receipt.state = 'applied'
    } catch { $receipt.state='failed'; $receipt.reason=[string]$_; throw "Apply incomplete; recovery receipt: ${directory}: $_" }
    finally { Save-DeploymentReceipt $directory $receipt }
    return $directory
}
function Get-DeploymentSchedulerLink($Value, [string]$Root) {
    if ($Value -is [Collections.IDictionary]) { $keys=@($Value.Keys) }
    elseif ($Value -is [PSCustomObject]) { $keys=@($Value.PSObject.Properties.Name) }
    else { throw 'Invalid linked scheduler receipt metadata.' }
    $fields=@('schema_version','state','root','user_root','preview_id','receipt_dir')
    if ($keys.Count -ne $fields.Count -or @($keys | Where-Object { $_ -cnotin $fields }).Count -or
        ($Value.schema_version -isnot [int] -and $Value.schema_version -isnot [long]) -or $Value.schema_version -ne 1 -or
        $Value.root -isnot [string] -or $Value.root -cne $Root -or $Value.user_root -isnot [string] -or
        $Value.preview_id -isnot [string] -or $Value.preview_id -cnotmatch '^[a-f0-9]{64}$' -or
        $Value.receipt_dir -isnot [string] -or $Value.state -cnotin @('pending','not_started','applied','failed','reversed','reverse_failed')) {
        throw 'Invalid linked scheduler receipt metadata.'
    }
    $linkUserRoot=Assert-SafePath $Value.user_root
    $directory=Assert-SafePath $Value.receipt_dir
    if ($linkUserRoot -cne $Value.user_root -or $directory -cne $Value.receipt_dir -or
        [IO.Path]::GetDirectoryName($directory) -cne (Join-Path $linkUserRoot '.anisguard/scheduler-v1/receipts') -or
        [IO.Path]::GetFileName($directory) -cnotmatch '^[a-f0-9]{32}$') {
        throw 'Linked scheduler receipt escaped its exact user scope.'
    }
    return $Value
}
function Read-DeploymentSchedulerReceipt($Request) {
    $root=Assert-SafePath ([string]$Request.root)
    $directory=Assert-SafePath ([string]$Request.receipt_dir)
    if ([IO.Path]::GetDirectoryName($directory) -cne (Join-Path $root $recoveryName)) { throw 'Scheduler link must belong to this deployment receipt.' }
    $path=Join-Path $directory 'receipt.json'
    $before=Get-FileState $path
    $receipt=Read-UniqueJson ($utf8.GetString((Read-SafeBytes $path $directory)))
    if ($receipt -isnot [PSCustomObject] -or $receipt.files -isnot [Array] -or $receipt.repos -isnot [Array] -or
        ($receipt.schema_version -isnot [int] -and $receipt.schema_version -isnot [long]) -or
        $receipt.schema_version -ne 1 -or $receipt.operation -cne $receiptOperation -or $receipt.root -cne $root -or
        $receipt.home -cne (Assert-SafePath ([string]$Request.home)) -or
        $receipt.state -cnotin @('pending','applied','failed','reversing','reverse_failed','reversed')) { throw 'Invalid deployment receipt for scheduler recovery.' }
    if (-not (Test-SameState (Get-FileState $path) $before)) { throw 'Deployment receipt changed while reading scheduler recovery.' }
    return @{root=$root;directory=$directory;path=$path;before=$before;receipt=$receipt}
}
function Set-DeploymentSchedulerFollowup($Request) {
    $value=Read-DeploymentSchedulerReceipt $Request
    $link=Get-DeploymentSchedulerLink $Request.scheduler_followup $value.root
    if ($link.user_root -cne $value.receipt.home) { throw 'Scheduler recovery belongs to another user root.' }
    $previous=$value.receipt.PSObject.Properties['scheduler_followup']
    if ($previous) {
        $previousLink=Get-DeploymentSchedulerLink $previous.Value $value.root
        foreach ($name in @('schema_version','root','user_root','preview_id','receipt_dir')) {
            if ($previousLink.$name -cne $link.$name) { throw 'Scheduler recovery link drifted; preserved.' }
        }
        $previous.Value=$link
    } else { $value.receipt | Add-Member -MemberType NoteProperty -Name scheduler_followup -Value $link }
    if (-not (Test-SameState (Get-FileState $value.path) $value.before)) { throw 'Deployment receipt changed before linking recovery.' }
    Save-DeploymentReceipt $value.directory $value.receipt
    return @{success=$true;scheduler_followup=$link}
}
function Get-DeploymentSchedulerFollowup($Request) {
    $value=Read-DeploymentSchedulerReceipt $Request
    $link=Get-DeploymentSchedulerLink $value.receipt.scheduler_followup $value.root
    if ($link.user_root -cne $value.receipt.home -or $link.state -cnotin @('applied','failed','reverse_failed')) { throw 'No unfinished scheduler changes are linked to this receipt.' }
    return @{success=$true;link=$link;receipt_hash=$value.before.sha256}
}
function Reverse-Deployment($Request) {
    $root = Assert-SafePath ([string]$Request.root)
    $directory = Assert-SafePath ([string]$Request.receipt_dir)
    if ([IO.Path]::GetDirectoryName($directory) -ne (Join-Path $root $recoveryName)) { throw 'Receipt must belong to this exact target.' }
    $receipt = Read-UniqueJson ($utf8.GetString((Read-SafeBytes (Join-Path $directory 'receipt.json') $directory)))
    if ($receipt -isnot [PSCustomObject] -or $receipt.files -isnot [System.Array] -or $receipt.repos -isnot [System.Array]) { throw 'Malformed receipt.' }
    if ($receipt.schema_version -ne 1 -or $receipt.operation -notin @($receiptOperation,'manual_exclusions') -or $receipt.root -ne $root -or @('pending','applied','failed','reversing','reverse_failed') -notcontains $receipt.state) { throw 'Receipt not eligible for reversal.' }
    if ($receipt.home -ne $Request.home) { throw 'Receipt belongs to another user root.' }
    $schedulerLink=$receipt.PSObject.Properties['scheduler_followup']
    if ($schedulerLink) {
        $link=Get-DeploymentSchedulerLink $schedulerLink.Value $root
        if ($link.user_root -cne $receipt.home) { throw 'Scheduler recovery belongs to another user root.' }
        if ($link.state -ceq 'pending') { throw 'Scheduler follow-up is pending; review recovery after it finishes.' }
    }
    $allowed = @()
    if ($receipt.operation -ceq 'manual_exclusions') {
        if ($receipt.repos.Count -ne 1 -or $receipt.repos[0] -cne $root) { throw 'Manual exclusion receipt escaped its selected folder.' }
        foreach ($name in @('.copilotignore','.aiexclude')) { $allowed += (Join-Path $root $name) }
    } else {
        foreach ($repo in $receipt.repos) { [void](Assert-SafePath $repo $root); foreach ($name in $projectFiles) { $allowed += (Join-Path $repo $name) } }
        foreach ($name in $globalFiles) { $allowed += (Join-Path (Join-Path $Request.home '.anisguard/memory/global') $name) }
    }
    $restore = @(); $seen = @()
    foreach ($entry in $receipt.files) {
        if ($entry.path -isnot [string] -or $entry.payload -isnot [string]) { throw 'Malformed receipt entry.' }
        foreach ($state in @($entry.before,$entry.after)) {
            if ($state -isnot [PSCustomObject] -or $state.readonly -isnot [bool]) { throw 'Malformed receipt file state.' }
            if ($null -ne $state.sha256 -and [string]$state.sha256 -notmatch '^[a-f0-9]{64}$') { throw 'Malformed receipt hash.' }
        }
        if ($allowed -notcontains $entry.path -or $seen -contains $entry.path -or [string]$entry.payload -notmatch '^\d+$') { throw 'Unexpected receipt target or payload.' }
        $seen += $entry.path
        $before = if ($null -ne $entry.before.sha256) { Read-SafeBytes (Join-Path $directory ($entry.payload + '.before')) $directory } else { $null }
        $after = Read-SafeBytes (Join-Path $directory ($entry.payload + '.after')) $directory
        if ((Get-Hash $before) -ne $entry.before.sha256 -or (Get-Hash $after) -ne $entry.after.sha256) { throw 'Receipt payload hash mismatch.' }
        $state = Get-FileState $entry.path
        if ((Test-SameState $state $entry.before) -and $receipt.state -ne 'applied') { continue }
        if (-not (Test-SameState $state $entry.after)) { throw "Changed after apply; reverse refused: $($entry.path)" }
        $restore += @{ entry=$entry; before=$before; current=$after }
    }
    $id = Get-JsonHash $receipt
    $result = [ordered]@{ success=$true; preview_id=$id; receipt_dir=$directory; paths=@($restore | ForEach-Object { $_.entry.path }); reversed=$false; scope='File restoration only; indexes, schedules, later memory changes and client processes are not restored. Reviewed rotation bytes are restored.' }
    if ($schedulerLink) { $result.scheduler_followup=$link }
    if ($Request.action -eq 'reverse-preview') { return $result }
    if ([string]$Request.preview_id -ne $id) { throw 'Reverse receipt changed after preview.' }
    return Invoke-CheckpointLocked @($restore | ForEach-Object { $_.entry }) {
    $displaced = Join-Path $directory ('reverse-' + [Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($displaced)
    Save-DeploymentReceipt $displaced @{ state='pending'; source=$directory; preview_id=$id }
    $receipt.state = 'reversing'; Save-DeploymentReceipt $directory $receipt
    try {
        foreach ($item in $restore) {
            $entry = $item.entry
            if (-not (Test-SameState (Get-FileState $entry.path) $entry.after)) { throw "Target drifted during reverse: $($entry.path)" }
            Write-TransactionFile (Join-Path $displaced $entry.payload) $item.current
            if ($null -eq $item.before) {
                if ((Get-Hash (Read-SafeBytes (Join-Path $displaced $entry.payload) $displaced)) -ne $entry.after.sha256 -or -not (Test-SameState (Get-FileState $entry.path) $entry.after)) { throw 'Displaced bytes or target changed during reverse.' }
                [void](Assert-SafePath $entry.path)
                [IO.File]::Delete($entry.path)
            }
            else { Write-TransactionFile $entry.path $item.before }
            if (-not (Test-SameState (Get-FileState $entry.path) $entry.before)) { throw "Reverse verification failed: $($entry.path)" }
        }
        $receipt.state = 'reversed'
    } catch { $receipt.state='reverse_failed'; throw }
    finally { Save-DeploymentReceipt $directory $receipt; Save-DeploymentReceipt $displaced @{state=$receipt.state;source=$directory;preview_id=$id} }
    $result.reversed=$true; return $result
    }
}
if ($LibraryOnly) { return }
try {
    $request = Read-UniqueJson ($utf8.GetString((Read-SafeBytes $RequestFile '')))
    if (@('preview','apply','reverse-preview','reverse','scheduler-followup','set-scheduler-followup') -notcontains $request.action) { throw 'Unknown deployment transaction action.' }
    if ($request.action -eq 'scheduler-followup') { $result=Get-DeploymentSchedulerFollowup $request }
    elseif ($request.action -eq 'set-scheduler-followup') { $result=Set-DeploymentSchedulerFollowup $request }
    elseif ($request.action -like 'reverse*') { $result = Reverse-Deployment $request }
    else {
        $plan = if ($request.operation -ceq 'manual_exclusions') { New-ManualExclusionsPlan $request } else { New-DeploymentPlan $request }
        if ($request.action -eq 'preview') {
            if ($plan.operation -ceq 'manual_exclusions') { $result = Get-PublicManualExclusionsPreview $plan }
            else { $result = Get-PublicPreview $plan }
        } else {
            if ($request.scheduler_followup) { $plan.scheduler_followup=Get-DeploymentSchedulerLink $request.scheduler_followup $plan.root }
            $result = @{ success=$true; receipt_dir=(Apply-DeploymentPlan $plan ([string]$request.preview_id)); files_applied=$true; running_client_verified=$false }
        }
    }
    [Console]::WriteLine((ConvertTo-Json -InputObject $result -Depth 50 -Compress))
} catch { [Console]::WriteLine((ConvertTo-Json @{success=$false;error=[string]$_} -Compress)); exit 1 }
