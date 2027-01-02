<#
.SYNOPSIS
Reviews, applies, or reverses Windows deactivation of managed AnisGuard behavior.
#>
param(
    [string]$TargetDirectory,
    [switch]$NonInteractive,
    [switch]$ForceTarget,
    [switch]$SweepStrays,
    [switch]$DryRun,
    [string]$ExpectedPreviewId,
    [string]$RepoListFile,
    [string]$ReverseReceipt,
    [string]$UserRoot = "$env:USERPROFILE",
    [string]$PlanFile,
    [switch]$ReviewJsonStdin,
    [switch]$LibraryOnly
)

# Windows PowerShell 5.1 fallback: no Python dependency. Receipts restore files;
# stopping user-wide schedules is disclosed separately from client processes.
$ErrorActionPreference = "Stop"
# Imported parameters are captured because dot-sourcing binds them in this scope.
$removeArguments=@{target=$TargetDirectory;home=$UserRoot;library=[bool]$LibraryOnly;dry=[bool]$DryRun;expected=$ExpectedPreviewId;plan=$PlanFile;json=[bool]$ReviewJsonStdin;reverse=$ReverseReceipt}
. (Join-Path $PSScriptRoot 'Enable-AutoShield.ps1') -LibraryOnly
$TargetDirectory=$removeArguments.target;$UserRoot=$removeArguments.home;$LibraryOnly=$removeArguments.library;$DryRun=$removeArguments.dry;$ExpectedPreviewId=$removeArguments.expected;$PlanFile=$removeArguments.plan;$ReviewJsonStdin=$removeArguments.json;$ReverseReceipt=$removeArguments.reverse
$script:removeRuntime=$script:autoRuntime
$script:removeRecentReceipt=$null
$script:removeReceiptHashes=@{}
$recoveryName = ".anisguard-deactivation-recovery"
$utf8 = New-Object System.Text.UTF8Encoding($false, $true)
$pathComparison = if ([IO.Path]::DirectorySeparatorChar -eq '\') { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }
$skipNames = @("node_modules", "dist", "build", "out", "bin", "obj", "target", "vendor", "venv", "__pycache__", "webview", "webview-ui", "AppData", "Temp", "tmp", "Windows", "Program Files", "Program Files (x86)", "ProgramData", "archive", "bower_components")
$manifests = @("package.json", "requirements.txt", "pyproject.toml", "Cargo.toml", "go.mod", "composer.json", "Gemfile", "pom.xml", "build.gradle")
$blocks = @(
    @("AGENTS.md", "<!-- ANISGUARD:BEGIN -->", "<!-- ANISGUARD:END -->"),
    @(".agents/AGENTS.md", "<!-- ANISGUARD:BEGIN -->", "<!-- ANISGUARD:END -->"),
    @("CLAUDE.md", "<!-- ANISGUARD:CLAUDE:BEGIN -->", "<!-- ANISGUARD:CLAUDE:END -->"),
    @(".copilotignore", "# ANISGUARD:COPILOTIGNORE:BEGIN", "# ANISGUARD:COPILOTIGNORE:END"),
    @(".aiexclude", "# ANISGUARD:AIEXCLUDE:BEGIN", "# ANISGUARD:AIEXCLUDE:END"),
    @(".agents/mcp_config.json", "", ""),
    @(".mcp.json", "", ""),
    @(".codex/config.toml", "# BEGIN ANISGUARD MANAGED MCP", "# END ANISGUARD MANAGED MCP"),
    @(".agents/hooks.json", "", "")
)
$maxFiles = 32 * $blocks.Count

function Write-Result($Value) {
    Write-Output ("[DEACTIVATION_RESULT] " + (ConvertTo-Json -InputObject $Value -Depth 100 -Compress))
}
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
    return ,(Read-SchedulerBytes $Path)
}
function Write-DeactivationAtomic([string]$Path, [byte[]]$Bytes, $Mode=$null) {
    [void](Assert-SafePath $Path)
    $temporary = Join-Path ([IO.Path]::GetDirectoryName($Path)) (".anisguard-deactivate-" + [Guid]::NewGuid().ToString("N") + ".tmp")
    try {
        $stream = New-Object IO.FileStream($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $stream.Write($Bytes, 0, $Bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
        if ($null -ne $Mode -and $env:OS -ne 'Windows_NT') { [IO.File]::SetUnixFileMode($temporary,[IO.UnixFileMode][int]$Mode) }
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
        if ($null -ne $Mode -and $env:OS -eq 'Windows_NT') { [IO.File]::SetAttributes($Path,[IO.FileAttributes][int]$Mode) }
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}
function Save-DeactivationReceipt([string]$Directory, $Value) {
    $path=Join-Path $Directory 'receipt.json'
    if($script:removeReceiptHashes.ContainsKey($path) -and (Get-Hash (Read-SafeBytes $path $Directory)) -ne $script:removeReceiptHashes[$path]){Stop-Scheduler 'receipt_drift'}
    $bytes=ConvertTo-SchedulerBytes $Value
    Write-SchedulerAtomic $path $bytes
    $script:removeReceiptHashes[$path]=Get-Hash $bytes
}
function Read-UniqueJson([string]$Text) {return Read-SchedulerJson $Text}
function Test-Project([string]$Path) {
    if (Test-Path -LiteralPath (Join-Path $Path ".git")) { return $true }
    foreach ($name in $manifests) {
        if (Test-Path -LiteralPath (Join-Path $Path $name) -PathType Leaf) { return $true }
    }
    return $false
}
function Find-DeactivationProjects([string]$Root) {
    if ($RepoListFile) {
        $selected = @()
        foreach ($line in [IO.File]::ReadAllLines($RepoListFile)) {
            if ([string]::IsNullOrWhiteSpace($line)) { continue }
            $project = Assert-SafePath $line.Trim() $Root
            if (-not (Test-Path -LiteralPath $project -PathType Container) -or -not (Test-Project $project)) {
                throw "Every selected repository must be an existing project inside the target."
            }
            $selected += $project
        }
        if ($selected.Count -eq 0) { throw "At least one selected repository is required." }
        return @($selected | Sort-Object -Unique)
    }
    if ($ForceTarget) { return @($Root) }
    $found = New-Object 'System.Collections.Generic.List[string]'
    $queue = New-Object 'System.Collections.Generic.Queue[object]'
    $queue.Enqueue(@{path = $Root; depth = 0})
    while ($queue.Count -gt 0) {
        $current = $queue.Dequeue()
        if (Test-Project $current.path) {
            $found.Add((Assert-SafePath $current.path $Root))
            continue
        }
        if ($current.depth -ge 6) { continue }
        foreach ($child in @(Get-ChildItem -LiteralPath $current.path -Directory -Force -ErrorAction Stop)) {
            if ($child.Name.StartsWith('.') -or $skipNames -contains $child.Name -or ($child.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
            $queue.Enqueue(@{path = $child.FullName; depth = $current.depth + 1})
        }
    }
    if ($found.Count -eq 0) { throw "No coding projects found; no files or background schedules changed." }
    return @($found | Sort-Object)
}
function Remove-ManagedTextBlock([byte[]]$Bytes, [string]$Begin, [string]$End, [string]$Path) {
    $text = $utf8.GetString($Bytes)
    if (-not $text.Contains($Begin) -and -not $text.Contains($End)) { return ,$Bytes }
    if ([regex]::Matches($text, [regex]::Escape($Begin)).Count -ne 1 -or [regex]::Matches($text, [regex]::Escape($End)).Count -ne 1) {
        throw "Unbalanced or ambiguous managed markers: $Path"
    }
    $hasBom = $text.Length -gt 0 -and $text[0] -eq [char]0xfeff
    if ($hasBom) { $text = $text.Substring(1) }
    $pattern = '(?m)^' + [regex]::Escape($Begin) + '\r?\n[\s\S]*?^' + [regex]::Escape($End) + '(?:\r?\n|$)'
    if ([regex]::Matches($text, $pattern).Count -ne 1) { throw "Malformed managed block requires manual review: $Path" }
    $updated = [regex]::Replace($text, $pattern, '')
    if ($hasBom) { $updated = [string][char]0xfeff + $updated }
    return ,($utf8.GetBytes($updated))
}
function Remove-AnisGuardMcpEntry([byte[]]$Bytes, [string]$Project, [string]$Path) {
    $config=Read-UniqueJson ($utf8.GetString($Bytes).TrimStart([char]0xfeff))
    if(-not (Test-SchedulerObject $config)){Stop-Scheduler 'invalid_mcp_object'}
    $servers=Get-SchedulerProperty $config 'mcpServers'
    if($null -eq $servers){return ,$Bytes}
    if(-not (Test-SchedulerObject $servers)){Stop-Scheduler 'invalid_mcp_servers'}
    $entry=Get-SchedulerProperty $servers 'anisguard-memory'
    if($null -eq $entry){return ,$Bytes}
    $expected=Join-Path $script:removeRuntime 'gem-core.exe'
    if(-not (Test-SchedulerObject $entry) -or $entry.command -cne $expected -or $entry.args -isnot [Array] -or $entry.args.Count -ne 1 -or $entry.args[0] -cne 'mcp' -or $entry.cwd -cne $Project -or $entry.env.ANISGUARD_REPO_ROOT -cne $Project){Stop-Scheduler 'unowned_mcp_binding'}
    Remove-SchedulerProperty $servers 'anisguard-memory'
    return ,(ConvertTo-SchedulerBytes $config)
}

function Remove-AnisGuardClaudeServer([byte[]]$Bytes, [string]$Project, [string]$Path) {
    # Windows connects Claude Code through this file only; its hooks need Linux.
    $text=$utf8.GetString($Bytes).TrimStart([char]0xfeff)
    # Projects keep this file for their own servers. A broken one must not stop an
    # emergency deactivation unless AnisGuard may be inside it.
    if($text.IndexOf('anisguard',[StringComparison]::OrdinalIgnoreCase) -lt 0){return ,$Bytes}
    $config=Read-UniqueJson $text
    if(-not (Test-SchedulerObject $config)){Stop-Scheduler 'invalid_mcp_object'}
    $servers=Get-SchedulerProperty $config 'mcpServers'
    if($null -eq $servers){return ,$Bytes}
    if(-not (Test-SchedulerObject $servers)){Stop-Scheduler 'invalid_mcp_servers'}
    $entry=Get-SchedulerProperty $servers 'anisguard-memory'
    if($null -eq $entry){return ,$Bytes}
    $command=if(Test-SchedulerObject $entry){[string]$entry.command}else{''}
    $name=($command -split '[\\/]')[-1]
    if(@('gem-core','gem-core.exe') -cnotcontains $name -or $entry.args -isnot [Array] -or $entry.args.Count -ne 1 -or $entry.args[0] -cne 'mcp' -or -not (Test-SchedulerObject $entry.env) -or $entry.env.ANISGUARD_REPO_ROOT -cne $Project -or $entry.env.ANISGUARD_RUNTIME_ROOT -cne [IO.Path]::GetDirectoryName($command) -or (([string]$entry.env.GEM_CORE_INDEX_PATH) -split '[\\/]')[-1] -cne 'anisguard-claude-index.bin'){Stop-Scheduler 'unowned_mcp_binding'}
    Remove-SchedulerProperty $servers 'anisguard-memory'
    return ,(ConvertTo-SchedulerBytes $config)
}

function Remove-AnisGuardAntigravityHook([byte[]]$Bytes) {
    # Windows writes this one named group; the other hooks need Linux.
    $text=$utf8.GetString($Bytes).TrimStart([char]0xfeff);$name='anisguard-owner-control-v1'
    if($text.IndexOf($name,[StringComparison]::Ordinal) -lt 0){return ,$Bytes}
    $config=Read-UniqueJson $text
    if(-not (Test-SchedulerObject $config)){Stop-Scheduler 'invalid_hooks_object'}
    if($null -eq (Get-SchedulerProperty $config $name)){return ,$Bytes}
    Remove-SchedulerProperty $config $name
    return ,(ConvertTo-SchedulerBytes $config)
}

function Get-DeactivationMode([string]$Path) {
    if(-not [IO.File]::Exists($Path)){return $null}
    if($env:OS -eq 'Windows_NT'){return [int][IO.File]::GetAttributes($Path)}
    return [int][IO.File]::GetUnixFileMode($Path)
}
function Get-DeactivationSources {
    $sources=Get-SchedulerSourceHashes $script:removeRuntime
    $removeScriptPath = Resolve-SchedulerScriptPath $script:removeRuntime 'Remove-Shield.ps1'
    $sources['Remove-Shield.ps1']=Get-Hash (Read-SchedulerBytes $removeScriptPath)
    return $sources
}
function Get-DeactivationRepos([string]$Root,$Repos=$null) {
    if($null -eq $Repos){$Repos=@(Find-DeactivationProjects $Root)}
    if($Repos -isnot [Array] -or $Repos.Count -lt 1 -or $Repos.Count -gt 32){Stop-Scheduler 'invalid_repository_selection'}
    $selected=@(foreach($repo in $Repos){
        if($repo -isnot [string]){Stop-Scheduler 'invalid_repository_selection'}
        $path=Assert-SchedulerPath $repo $Root
        if(-not [IO.Directory]::Exists($path)){Stop-Scheduler 'repository_unavailable'}
        $path
    })
    $sorted=@($selected | Sort-Object -Unique)
    if($sorted.Count -ne $selected.Count){Stop-Scheduler 'duplicate_repository'}
    return ,$sorted
}
function Get-DeactivationFiles([string]$Root,[string[]]$Repos) {
    $files=New-Object 'Collections.Generic.List[object]';$changes=New-Object 'Collections.Generic.List[object]'
    foreach($project in $Repos){foreach($block in $blocks){
        if(@('.mcp.json','.codex/config.toml','.agents/hooks.json') -ccontains $block[0]){
            # A shared client file. AnisGuard never writes through a link, so it
            # cannot hold its entries and must not stop deactivation.
            $shared=Join-Path $project $block[0]
            $linked=@($shared,[IO.Path]::GetDirectoryName($shared)) | ForEach-Object {Get-Item -LiteralPath $_ -Force -ErrorAction SilentlyContinue} | Where-Object {$_.Attributes -band [IO.FileAttributes]::ReparsePoint}
            if($linked){continue}
        }
        $path=Assert-SchedulerPath (Join-Path $project $block[0]) $Root
        $before=Read-SafeBytes $path $Root;$mode=Get-DeactivationMode $path;$after=$null
        if($null -ne $before){$after=if($block[1]){Remove-ManagedTextBlock $before $block[1] $block[2] $path}elseif($block[0] -eq '.mcp.json'){Remove-AnisGuardClaudeServer $before $project $path}elseif($block[0] -eq '.agents/hooks.json'){Remove-AnisGuardAntigravityHook $before}else{Remove-AnisGuardMcpEntry $before $project $path}}
        $item=[ordered]@{path=$path;pre_hash=(Get-Hash $before);post_hash=(Get-Hash $after);mode=$mode;changed=((Get-Hash $before) -ne (Get-Hash $after))}
        $files.Add($item)
        if($item.changed){
            if((Get-Item -LiteralPath $path -Force).IsReadOnly -or ($env:OS -ne 'Windows_NT' -and ([int]$mode -band 146) -eq 0)){Stop-Scheduler 'readonly_target'}
            $change=Copy-SchedulerValue $item;$change.before=$before;$change.after=$after;$changes.Add($change)
        }
    }}
    if($changes.Count -gt 0){
        $recovery=Assert-SchedulerPath (Join-Path $Root $recoveryName) $Root
        if((Test-Path -LiteralPath $recovery) -and -not [IO.Directory]::Exists($recovery)){Stop-Scheduler 'invalid_file_recovery_root'}
    }
    return @{files=$files.ToArray();changes=$changes.ToArray()}
}
function Get-DeactivationSchedulerScope([string]$Root,[string[]]$Repos,[string]$ReviewUserRoot,$Transport) {
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    $snapshot=Get-SchedulerSnapshot $ReviewUserRoot $Transport
    $owner=Read-SchedulerOwnership $snapshot $ReviewUserRoot $identity
    if($snapshot.task.exists -and $null -eq $owner){Stop-Scheduler 'unknown_task_collision'}
    $scheduleRoot=$Root;$scheduleRepos=$Repos
    if($null -ne $owner){
        $scheduleRoot=Assert-SchedulerPath $owner.root
        if(-not [IO.Directory]::Exists($scheduleRoot)){Stop-Scheduler 'owned_scope_unavailable'}
        $manifestPath=Join-Path (Get-SchedulerStore $ReviewUserRoot) ('runs/'+$owner.run_id+'/manifest.json')
        $bytes=Read-SchedulerBytes $manifestPath
        if($null -eq $bytes -or (Get-Hash $bytes) -ne $owner.manifest_hash){Stop-Scheduler 'owned_manifest_drift'}
        $manifest=Read-SchedulerJson ($utf8.GetString($bytes))
        Assert-SchedulerFields $manifest @('generated_by','schema_version','run_id','root','repos','user_root','user_identity','runtime','platform','config','sources','jobs')
        if($manifest.generated_by -ne 'anisguard-scheduler-run-v1' -or $manifest.schema_version -ne 1 -or $manifest.platform -ne 'windows'){Stop-Scheduler 'owned_manifest_invalid'}
        foreach($key in @('root','runtime','user_root','user_identity','run_id')){if((Get-SchedulerJsonHash (Get-SchedulerProperty $manifest $key)) -ne (Get-SchedulerJsonHash (Get-SchedulerProperty $owner $key))){Stop-Scheduler 'owned_manifest_scope_mismatch'}}
        $scheduleRepos=Get-DeactivationRepos $scheduleRoot $manifest.repos
    }
    $plan=Prepare-SchedulerTransaction $scheduleRoot $scheduleRepos @{} $script:removeRuntime $ReviewUserRoot $false 'windows_task' $Transport
    if($plan.before_hash -ne (Get-SchedulerJsonHash $snapshot)){Stop-Scheduler 'scheduler_state_drift'}
    return $plan
}
function Get-CliReviewIdentity($Plan) {
    $copy=Copy-SchedulerValue $Plan
    foreach($key in @('preview_id','payload_hash','created_at','valid_until')){Remove-SchedulerProperty $copy $key}
    if($null -ne $copy.scheduler_plan){foreach($key in @('created_at','valid_until','receipt_id','receipt_dir')){Remove-SchedulerProperty $copy.scheduler_plan $key}}
    return Get-SchedulerJsonHash $copy
}
function New-CliReviewRecord([string]$Kind,[string]$Root,[string]$ReviewUserRoot,$Repos,$Files,$Schedule=$null,[string]$Receipt='',[bool]$Audit=$false,$Transport=$null,$Now=$null) {
    $time=Get-SchedulerNow $Now;$identity=Invoke-SchedulerTransport $Transport 'identity'
    $record=[ordered]@{generated_by='anisguard-cli-review-v1';schema_version=1;kind=$Kind;runtime=$script:removeRuntime;root=$Root;user_root=$ReviewUserRoot;user_identity=$identity;repos=@($Repos);sweep_strays=$Audit;files=@($Files);scheduler_plan=$Schedule;source_receipt=$(if($Receipt){$Receipt}else{$null});source_receipt_hash=$(if($Receipt){Get-Hash (Read-SafeBytes (Join-Path $Receipt 'receipt.json') $Receipt)}else{$null});sources=(Get-DeactivationSources);created_at=$time.ToUniversalTime().ToString('o');valid_until=$time.AddSeconds(600).ToUniversalTime().ToString('o')}
    if($null -ne $Schedule){$record.scheduler_plan.created_at=$record.created_at;$record.scheduler_plan.valid_until=$record.valid_until}
    $record.preview_id=Get-CliReviewIdentity $record
    $record.payload_hash=Get-SchedulerJsonHash $record
    if((ConvertTo-SchedulerBytes $record).Length -gt 524288){Stop-Scheduler 'review_too_large'}
    return $record
}
function Get-DeactivationAudit([string]$Root,[bool]$Requested) {
    $result=@{requested=$Requested;artifacts=@();truncated=$false;deleted=$false;scope=$Root;policy='report_only; artifacts_preserved'}
    if(-not $Requested){return $result}
    $queue=New-Object 'Collections.Generic.Queue[string]';$queue.Enqueue($Root);$visited=0;$total=0
    while($queue.Count -gt 0){
        if(++$visited -gt 4096){$result.truncated=$true;break}
        foreach($item in @(Get-ChildItem -LiteralPath $queue.Dequeue() -Force -ErrorAction Stop)){
            if($item.Attributes -band [IO.FileAttributes]::ReparsePoint){continue}
            if($item.PSIsContainer){if($skipNames -notcontains $item.Name -and $item.Name -ne $recoveryName){$queue.Enqueue($item.FullName)}}
            elseif(@('.copilotignore','.aiexclude','CLAUDE.md','.copilot_rules.md','shield_config.json','skills.json','Sync-GlobalMemory.sh','Sync-GlobalMemory.ps1') -contains $item.Name){
                $total+=$utf8.GetByteCount($item.FullName)
                if($result.artifacts.Count -ge 512 -or $total -gt 65536){$result.truncated=$true;break}
                $result.artifacts+=,$item.FullName
            }
        }
        if($result.truncated){break}
    }
    return $result
}
function Get-DeactivationPublicPreview($Plan) {
    $result=@{success=$true;preview=$true;preview_id=$Plan.preview_id;valid_until=$Plan.valid_until;target=$Plan.root;repos=$Plan.repos;files=$Plan.files;changed_files=@($Plan.files | Where-Object {$_.changed}).Count;deactivated=$false;files_applied=$false;scheduler_applied=$false;outcome='preview';recovery_scope='repository files only';schedule_scope='current user; separate scheduler receipt';client_processes='not terminated';unmanaged_bindings='preserved';side_effects='none';real_os_acceptance=$false;sweep_strays=$Plan.sweep_strays;stray_audit=(Get-DeactivationAudit $Plan.root $Plan.sweep_strays)}
    if($Plan.kind -eq 'deactivation'){$result.scheduler=Get-SchedulerPublicPreview $Plan.scheduler_plan;$result.schedule_consequence='Stops the verified current-user Auto-Shield schedule; its root can differ from the file target.'}
    else{$source=Read-DeactivationReceipt $Plan.root $Plan.source_receipt;$result.source_receipt=$Plan.source_receipt;$result.schedule_restoration='not included; separately review schedulerUndo';$result.schedulerUndo=Get-DeactivationSchedulerUndo $source.value}
    return $result
}
function Assert-DeactivationFilesUnchanged([string]$Root,$Files) {
    foreach($item in $Files){if((Get-Hash (Read-SafeBytes $item.path $Root)) -ne $item.pre_hash -or (Get-DeactivationMode $item.path) -ne $item.mode){Stop-Scheduler 'file_state_drift'}}
}
function Assert-CliReviewRecord($Plan,[string]$Expected,[string]$Root,[string]$ReviewUserRoot,$Transport,$Now=$null) {
    Assert-CliRequestFields $Plan @('generated_by','schema_version','kind','runtime','root','user_root','user_identity','repos','sweep_strays','files','scheduler_plan','source_receipt','source_receipt_hash','sources','created_at','valid_until','preview_id','payload_hash')
    if($Plan.generated_by -ne 'anisguard-cli-review-v1' -or $Plan.schema_version -ne 1 -or $Plan.kind -notin @('deactivation','file_reverse') -or $Plan.root -cne $Root -or $Plan.user_root -cne $ReviewUserRoot -or $Plan.runtime -cne $script:removeRuntime -or $Plan.sweep_strays -isnot [bool]){Stop-Scheduler 'invalid_original_review'}
    $copy=Copy-SchedulerValue $Plan;$payload=$copy.payload_hash;Remove-SchedulerProperty $copy 'payload_hash'
    if($payload -ne (Get-SchedulerJsonHash $copy) -or $Expected -cnotmatch '^[a-f0-9]{64}$' -or $Expected -ne $Plan.preview_id -or (Get-CliReviewIdentity $Plan) -ne $Expected){Stop-Scheduler 'review_hash_mismatch'}
    $created=Get-SchedulerNow $Plan.created_at;$until=Get-SchedulerNow $Plan.valid_until;$time=Get-SchedulerNow $Now
    if($until -ne $created.AddSeconds(600) -or $time -lt $created -or $time -ge $until){Stop-Scheduler 'preview_expired'}
    if((Get-SchedulerJsonHash $Plan.user_identity) -ne (Get-SchedulerJsonHash (Invoke-SchedulerTransport $Transport 'identity'))){Stop-Scheduler 'user_identity_drift'}
    if((Get-SchedulerJsonHash $Plan.sources) -ne (Get-SchedulerJsonHash (Get-DeactivationSources))){Stop-Scheduler 'source_drift'}
    $selected=Get-DeactivationRepos $Root $Plan.repos
    if($Plan.files -isnot [Array] -or $Plan.files.Count -gt $maxFiles){Stop-Scheduler 'invalid_review_files'}
    $seen=New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal)
    foreach($item in $Plan.files){
        Assert-CliRequestFields $item @('path','pre_hash','post_hash','mode','changed')
        $paths=@(foreach($repo in $selected){foreach($block in $blocks){Join-Path $repo $block[0]}})
        if($item.path -cnotin $paths -or -not $seen.Add($item.path) -or $item.changed -isnot [bool]){Stop-Scheduler 'invalid_review_file_scope'}
        foreach($key in @('pre_hash','post_hash')){$hash=Get-SchedulerProperty $item $key;if($null -ne $hash -and ($hash -isnot [string] -or $hash -cnotmatch '^[a-f0-9]{64}$')){Stop-Scheduler 'invalid_review_file_hash'}}
        if($null -ne $item.mode -and (($item.mode -isnot [int] -and $item.mode -isnot [long]) -or $item.mode -lt 0 -or $item.mode -gt 65535)){Stop-Scheduler 'invalid_review_file_mode'}
    }
    Assert-DeactivationFilesUnchanged $Root $Plan.files
    if($Plan.kind -eq 'deactivation'){
        if($null -ne $Plan.source_receipt -or $null -ne $Plan.source_receipt_hash -or -not (Test-SchedulerObject $Plan.scheduler_plan) -or $Plan.scheduler_plan.enable -ne $false -or $Plan.scheduler_plan.runtime -ne $script:removeRuntime -or $Plan.scheduler_plan.user_root -ne $ReviewUserRoot){Stop-Scheduler 'invalid_deactivation_review'}
        $actual=Get-DeactivationFiles $Root $selected
        if((Get-SchedulerJsonHash $actual.files) -ne (Get-SchedulerJsonHash $Plan.files)){Stop-Scheduler 'managed_content_drift'}
        [void](Preflight-SchedulerTransaction $Plan.scheduler_plan $Plan.scheduler_plan.preview_id $null $Transport $Now)
        # Re-derive ownership scope rather than accept a caller-selected schedule root.
        $scope=Get-DeactivationSchedulerScope $Root $selected $ReviewUserRoot $Transport
        if(@($Plan.files | Where-Object {$_.changed}).Count -gt 0 -or $Plan.scheduler_plan.before.ownership.exists){[void](Assert-DeactivationRecoveryTarget $Root $Plan.user_identity.uid_or_sid)}
        if($scope.root -ne $Plan.scheduler_plan.root -or (Get-SchedulerJsonHash $scope.repos) -ne (Get-SchedulerJsonHash $Plan.scheduler_plan.repos) -or $scope.before_hash -ne $Plan.scheduler_plan.before_hash){Stop-Scheduler 'owned_scope_drift'}
    } else {
        if($null -ne $Plan.scheduler_plan -or $Plan.sweep_strays){Stop-Scheduler 'invalid_file_reverse_review'}
        $source=Read-DeactivationReceipt $Root $Plan.source_receipt
        if((Get-Hash $source.bytes) -ne $Plan.source_receipt_hash){Stop-Scheduler 'source_receipt_drift'}
        $actual=Get-DeactivationReverseFiles $Root $source.value $source.directory
        if((Get-SchedulerJsonHash $actual.files) -ne (Get-SchedulerJsonHash $Plan.files)){Stop-Scheduler 'restoration_state_drift'}
    }
    return @{success=$true;outcome='preflight';preview_id=$Expected;valid_until=$Plan.valid_until;files_applied=$false;scheduler_applied=$false;side_effects='none_preflight_only'}
}
function Get-DeactivationSchedulerLink($Plan,[string]$State) {
    return @{schema_version=1;state=$State;root=$Plan.root;user_root=$Plan.user_root;preview_id=$Plan.preview_id;receipt_dir=$Plan.receipt_dir}
}
function Get-DeactivationSchedulerUndo($Receipt) {
    $link=Get-SchedulerProperty $Receipt 'scheduler_followup'
    if($null -eq $link){return $null}
    Assert-CliRequestFields $link @('schema_version','state','root','user_root','preview_id','receipt_dir')
    $scope=$Receipt.scheduler_scope;Assert-CliRequestFields $scope @('root','repos','user_root','before_hash')
    if($link.schema_version -ne 1 -or $link.state -cnotin @('pending','not_started','applied','failed','reversed','reverse_failed') -or $link.root -ne $scope.root -or $link.user_root -ne $scope.user_root -or $link.preview_id -cnotmatch '^[a-f0-9]{64}$' -or $scope.before_hash -cnotmatch '^[a-f0-9]{64}$'){Stop-Scheduler 'invalid_scheduler_link'}
    [void](Get-DeactivationRepos (Assert-SchedulerPath $scope.root) $scope.repos)
    $directory=Assert-SchedulerPath $link.receipt_dir
    if([IO.Path]::GetDirectoryName($directory) -ne (Join-Path (Get-SchedulerStore $link.user_root) 'receipts') -or [IO.Path]::GetFileName($directory) -cnotmatch '^[a-f0-9]{32}$'){Stop-Scheduler 'invalid_scheduler_receipt_scope'}
    return @{root=$link.root;user_root=$link.user_root;receipt_dir=$directory;state=$link.state;separate_review_required=$true;files_restore_schedules=$false}
}
function Read-DeactivationReceipt([string]$Root,[string]$Directory) {
    $directory=Assert-SchedulerPath $Directory $Root
    if([IO.Path]::GetDirectoryName($directory) -ne (Join-Path $Root $recoveryName) -or [IO.Path]::GetFileName($directory) -cnotmatch '^[a-f0-9]{32}$' -or -not [IO.Directory]::Exists($directory)){Stop-Scheduler 'invalid_file_receipt_scope'}
    $bytes=Read-SafeBytes (Join-Path $directory 'receipt.json') $directory
    if($null -eq $bytes){Stop-Scheduler 'file_receipt_unavailable'}
    $value=Read-SchedulerJson ($utf8.GetString($bytes))
    Assert-CliRequestFields $value @('generated_by','schema','operation','state','target','preview_id','files','scheduler_followup','scheduler_scope') @('error','scheduler_failure')
    if($value.generated_by -ne 'anisguard-deactivation-receipt-v1' -or $value.schema -ne 1 -or $value.operation -ne 'deactivate' -or $value.target -cne $Root -or $value.state -notin @('pending','applied','failed','reversed') -or $value.preview_id -cnotmatch '^[a-f0-9]{64}$' -or $value.files -isnot [Array] -or $value.files.Count -gt $maxFiles){Stop-Scheduler 'unknown_file_receipt'}
    $seen=New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal);$i=0
    foreach($item in $value.files){
        Assert-CliRequestFields $item @('path','pre_hash','post_hash','mode','before_payload','after_payload')
        $path=Assert-SchedulerPath $item.path $Root
        $allowed=@(foreach($block in $blocks){$block[0].Replace('/',[string][IO.Path]::DirectorySeparatorChar)})
        if(-not $seen.Add($path) -or @($allowed | Where-Object {$path.EndsWith([IO.Path]::DirectorySeparatorChar+$_,$pathComparison)}).Count -lt 1 -or $item.before_payload -ne "$i.before" -or $item.after_payload -ne "$i.after" -or $item.pre_hash -cnotmatch '^[a-f0-9]{64}$' -or $item.post_hash -cnotmatch '^[a-f0-9]{64}$'){Stop-Scheduler 'invalid_file_recovery_record'}
        foreach($pair in @(@('before_payload','pre_hash'),@('after_payload','post_hash'))){$payload=Read-SafeBytes (Join-Path $directory (Get-SchedulerProperty $item $pair[0])) $directory;if($null -eq $payload -or (Get-Hash $payload) -ne (Get-SchedulerProperty $item $pair[1])){Stop-Scheduler 'recovery_payload_drift'}}
        $i++
    }
    [void](Get-DeactivationSchedulerUndo $value)
    return @{value=$value;bytes=$bytes;directory=$directory}
}
function Get-DeactivationReverseFiles([string]$Root,$Receipt,[string]$Directory) {
    if($null -ne $Receipt.scheduler_followup -and $Receipt.scheduler_followup.state -eq 'pending'){Stop-Scheduler 'scheduler_recovery_pending'}
    $files=@();$changes=@();$repos=@()
    foreach($item in $Receipt.files){
        $current=Read-SafeBytes $item.path $Root;$hash=Get-Hash $current
        if($hash -ne $item.pre_hash -and $hash -ne $item.post_hash){Stop-Scheduler 'file_reverse_drift'}
        if((Get-DeactivationMode $item.path) -ne $item.mode){Stop-Scheduler 'file_mode_drift'}
        $file=[ordered]@{path=$item.path;pre_hash=$hash;post_hash=$item.pre_hash;mode=$item.mode;changed=($hash -ne $item.pre_hash)};$files+=,$file
        $parent=[IO.Path]::GetDirectoryName($item.path);if(@('.agents','.codex') -contains [IO.Path]::GetFileName($parent)){$parent=[IO.Path]::GetDirectoryName($parent)};$repos+=,$parent
        if($file.changed){$change=Copy-SchedulerValue $file;$change.before=$current;$change.after=Read-SafeBytes (Join-Path $Directory $item.before_payload) $Directory;$changes+=,$change}
    }
    if($repos.Count -eq 0){$repos=@($Root)}
    return @{files=$files;changes=$changes;repos=@($repos | Sort-Object -Unique)}
}
function Assert-DeactivationRecoveryTarget([string]$Root,[string]$Sid) {
    $base=Assert-SchedulerPath (Join-Path $Root $recoveryName) $Root
    if((Test-Path -LiteralPath $base) -and -not [IO.Directory]::Exists($base)){Stop-Scheduler 'invalid_file_recovery_root'}
    if([IO.Directory]::Exists($base)){
        if(@(Get-ChildItem -LiteralPath $base -Force).Count -ge 256){Stop-Scheduler 'file_recovery_capacity'}
        # Existing-directory validation is read-only. Absent directories remain
        # absent until explicit apply creates the pending file recovery receipt.
        New-SchedulerPrivateDirectory $base $Sid
    }
    return $base
}
function New-DeactivationRecoveryDirectory([string]$Root,[string]$Sid) {
    $base=Assert-DeactivationRecoveryTarget $Root $Sid
    New-SchedulerPrivateDirectory $base $Sid
    return $base
}
function Apply-DeactivationReview($Plan,[string]$Expected,[string]$Root,[string]$ReviewUserRoot,$Transport,$Now=$null) {
    [void](Assert-CliReviewRecord $Plan $Expected $Root $ReviewUserRoot $Transport $Now)
    $actual=Get-DeactivationFiles $Root $Plan.repos;$schedule=$Plan.scheduler_plan
    $owned=$schedule.before.ownership.exists
    if($actual.changes.Count -eq 0 -and -not $owned){return @{success=$true;outcome='no_changes';no_change=$true;files_applied=$false;scheduler_applied=$false;registered=$false;enabled=$false;running=$false;receipt_dir=$null;scheduler_receipt_dir=$null;source_only=$true;side_effects='none';real_os_acceptance=$false}}
    $base=New-DeactivationRecoveryDirectory $Root $Plan.user_identity.uid_or_sid;$lock=Enter-SchedulerLock $base $Plan.user_identity.uid_or_sid
    $directory=$null;$receipt=$null;$schedulerResult=$null;$filesWritten=0
    try {
        [void](Assert-CliReviewRecord $Plan $Expected $Root $ReviewUserRoot $Transport $Now)
        $directory=Join-Path $base ([Guid]::NewGuid().ToString('N'));New-SchedulerPrivateDirectory $directory $Plan.user_identity.uid_or_sid;$script:removeRecentReceipt=$directory
        $receipt=@{generated_by='anisguard-deactivation-receipt-v1';schema=1;operation='deactivate';state='pending';target=$Root;preview_id=$Expected;files=@();scheduler_followup=$(if($owned){Get-DeactivationSchedulerLink $schedule 'not_started'}else{$null});scheduler_scope=@{root=$schedule.root;repos=$schedule.repos;user_root=$schedule.user_root;before_hash=$schedule.before_hash}}
        for($i=0;$i -lt $actual.changes.Count;$i++){$change=$actual.changes[$i];Write-SchedulerAtomic (Join-Path $directory "$i.before") $change.before;Write-SchedulerAtomic (Join-Path $directory "$i.after") $change.after;$receipt.files+=,@{path=$change.path;pre_hash=$change.pre_hash;post_hash=$change.post_hash;mode=$change.mode;before_payload="$i.before";after_payload="$i.after"}}
        Save-DeactivationReceipt $directory $receipt
        # Scheduler refusal leaves every repository file at its reviewed preimage.
        if($owned){
            $receipt.scheduler_followup=Get-DeactivationSchedulerLink $schedule 'pending';Save-DeactivationReceipt $directory $receipt
            $schedulerResult=Apply-SchedulerTransaction $schedule $schedule.preview_id $Transport $Now
            if(-not $schedulerResult.success){
                $receipt.scheduler_failure=$schedulerResult
                if($schedulerResult.receipt_dir -eq $schedule.receipt_dir -and $schedulerResult.state -in @('failed','reverse_failed')){$receipt.scheduler_followup=Get-DeactivationSchedulerLink $schedule $schedulerResult.state}
                Stop-Scheduler 'scheduler_disable_failed'
            }
            $receipt.scheduler_followup=if($schedulerResult.no_change){$null}else{Get-DeactivationSchedulerLink $schedule 'applied'};Save-DeactivationReceipt $directory $receipt
        }
        Assert-DeactivationFilesUnchanged $Root $Plan.files
        foreach($change in $actual.changes){
            Assert-DeactivationFilesUnchanged $Root @($change)
            Write-DeactivationAtomic $change.path $change.after $change.mode
            $filesWritten++
            if((Get-Hash (Read-SafeBytes $change.path $Root)) -ne $change.post_hash -or (Get-DeactivationMode $change.path) -ne $change.mode){Stop-Scheduler 'file_post_hash_mismatch'}
        }
        $receipt.state='applied';Save-DeactivationReceipt $directory $receipt
        return @{success=$true;outcome='applied';deactivated=($filesWritten -gt 0);files_applied=($filesWritten -gt 0);scheduler_applied=($owned -and $schedulerResult.scheduler_applied);changed_files=$filesWritten;receipt_dir=$directory;scheduler_receipt_dir=$(if($owned){$schedulerResult.receipt_dir}else{$null});schedulerUndo=(Get-DeactivationSchedulerUndo $receipt);schedule_restoration='not included in file undo';client_processes='not terminated';registered=$false;enabled=$false;running=$false;source_only=$true;real_os_acceptance=$false}
    } catch {
        $code=$_.Exception.Message;if($code -cnotmatch '^[a-z_]+$'){$code='deactivation_io_failure'}
        if($null -ne $receipt){
            # The adapter always persists its pending receipt before an OS mutation.
            # An absent planned receipt proves a pre-mutation refusal; an existing
            # unreadable/pending receipt stays pending and blocks automatic file undo.
            if($receipt.scheduler_followup -and $receipt.scheduler_followup.state -eq 'pending' -and -not (Test-Path -LiteralPath (Join-Path $schedule.receipt_dir 'receipt.json'))){$receipt.scheduler_followup=Get-DeactivationSchedulerLink $schedule 'not_started'}
            $receipt.state='failed';$receipt.error=$code;Save-DeactivationReceipt $directory $receipt
        }
        return @{success=$false;outcome='failed';error=$code;receipt_dir=$directory;files_applied=($filesWritten -gt 0);files_may_have_changed=($filesWritten -gt 0);scheduler_applied=($null -ne $schedulerResult -and $schedulerResult.scheduler_applied);scheduler_receipt_dir=$(if($null -ne $receipt -and $receipt.scheduler_followup){$receipt.scheduler_followup.receipt_dir}else{$null});scheduler_failure=$schedulerResult;real_os_acceptance=$false}
    } finally {Exit-SchedulerLock $lock}
}
function Apply-DeactivationFileReverse($Plan,[string]$Expected,[string]$Root,[string]$ReviewUserRoot,$Transport,$Now=$null) {
    [void](Assert-CliReviewRecord $Plan $Expected $Root $ReviewUserRoot $Transport $Now)
    $source=Read-DeactivationReceipt $Root $Plan.source_receipt;$actual=Get-DeactivationReverseFiles $Root $source.value $source.directory
    if($actual.changes.Count -eq 0){return @{success=$true;reversed=$false;no_change=$true;changed_files=0;files_applied=$false;scheduler_applied=$false;receipt_dir=$source.directory;schedule_restoration='not included';schedulerUndo=(Get-DeactivationSchedulerUndo $source.value)}}
    $base=New-DeactivationRecoveryDirectory $Root $Plan.user_identity.uid_or_sid;$lock=Enter-SchedulerLock $base $Plan.user_identity.uid_or_sid;$written=0
    try {
        [void](Assert-CliReviewRecord $Plan $Expected $Root $ReviewUserRoot $Transport $Now)
        $reverseDir=Join-Path $source.directory ('reverse-'+[Guid]::NewGuid().ToString('N'));New-SchedulerPrivateDirectory $reverseDir $Plan.user_identity.uid_or_sid;$script:removeRecentReceipt=$reverseDir
        $reverse=@{schema=1;operation='reverse_deactivation';state='pending';source_receipt=$source.directory;preview_id=$Expected;files=@()}
        for($i=0;$i -lt $actual.changes.Count;$i++){$change=$actual.changes[$i];Write-SchedulerAtomic (Join-Path $reverseDir "$i.displaced") $change.before;$reverse.files+=,@{path=$change.path;displaced_hash=$change.pre_hash;restored_hash=$change.post_hash;mode=$change.mode}}
        Save-DeactivationReceipt $reverseDir $reverse
        try {
            foreach($change in $actual.changes){Assert-DeactivationFilesUnchanged $Root @($change);Write-DeactivationAtomic $change.path $change.after $change.mode;$written++;if((Get-Hash (Read-SafeBytes $change.path $Root)) -ne $change.post_hash){Stop-Scheduler 'file_reverse_post_hash_mismatch'}}
            if((Get-Hash (Read-SafeBytes (Join-Path $source.directory 'receipt.json') $source.directory)) -ne $Plan.source_receipt_hash){Stop-Scheduler 'source_receipt_drift'}
            $script:removeReceiptHashes[(Join-Path $source.directory 'receipt.json')]=$Plan.source_receipt_hash
            $source.value.state='reversed';Save-DeactivationReceipt $source.directory $source.value;$reverse.state='reversed'
        } catch {$reverse.state='failed';$reverse.error='file_reverse_failed';throw}
        finally{Save-DeactivationReceipt $reverseDir $reverse}
        return @{success=$true;reversed=$true;changed_files=$written;files_applied=$true;scheduler_applied=$false;receipt_dir=$source.directory;reverse_receipt_dir=$reverseDir;schedule_restoration='not included; separately review schedulerUndo';schedulerUndo=(Get-DeactivationSchedulerUndo $source.value);real_os_acceptance=$false}
    } catch {
        return @{success=$false;reversed=$false;outcome='reverse_failed';error='file_reverse_failed';files_applied=($written -gt 0);files_may_have_changed=($written -gt 0);scheduler_applied=$false;receipt_dir=$source.directory;reverse_receipt_dir=$reverseDir;schedule_restoration='not included';real_os_acceptance=$false}
    } finally {Exit-SchedulerLock $lock}
}
function Invoke-DeactivationReviewRequest($Request,$Transport=$null,$Now=$null) {
    $action=Get-SchedulerProperty $Request 'action'
    $fields=@{preview=@('action','target','user_root');'reverse-preview'=@('action','target','user_root','receipt_dir');preflight=@('action','target','user_root','expected_id','plan');apply=@('action','target','user_root','expected_id','plan');'reverse-apply'=@('action','target','user_root','expected_id','plan')}
    if($action -isnot [string] -or -not $fields.ContainsKey($action)){Stop-Scheduler 'unknown_action'}
    Assert-CliRequestFields $Request $fields[$action] $(if($action -eq 'preview'){@('repos','sweep_strays')}else{@()})
    $root=Assert-SchedulerPath $Request.target;$ReviewUserRoot=Assert-SchedulerPath $Request.user_root
    foreach($path in @($root,$ReviewUserRoot)){if(-not [IO.Directory]::Exists($path)){Stop-Scheduler 'directory_unavailable'}}
    if($action -eq 'preview'){
        $audit=Get-SchedulerProperty $Request 'sweep_strays' $false;if($audit -isnot [bool]){Stop-Scheduler 'invalid_stray_audit_preference'}
        $repos=Get-DeactivationRepos $root (Get-SchedulerProperty $Request 'repos')
    }
    if($null -eq $Transport){$Transport=New-SchedulerComTransport}
    $private=$null
    if($action -eq 'preview'){
        $files=Get-DeactivationFiles $root $repos
        $schedule=Get-DeactivationSchedulerScope $root $repos $ReviewUserRoot $Transport
        if($files.changes.Count -gt 0 -or $schedule.before.ownership.exists){[void](Assert-DeactivationRecoveryTarget $root $schedule.user_identity.uid_or_sid)}
        $private=New-CliReviewRecord 'deactivation' $root $ReviewUserRoot $repos $files.files $schedule '' $audit $Transport $Now
        $public=Get-DeactivationPublicPreview $private
    } elseif($action -eq 'reverse-preview'){
        $source=Read-DeactivationReceipt $root $Request.receipt_dir;$actual=Get-DeactivationReverseFiles $root $source.value $source.directory
        $private=New-CliReviewRecord 'file_reverse' $root $ReviewUserRoot $actual.repos $actual.files $null $source.directory $false $Transport $Now
        $public=Get-DeactivationPublicPreview $private
    } elseif($action -eq 'preflight'){$public=Assert-CliReviewRecord $Request.plan $Request.expected_id $root $ReviewUserRoot $Transport $Now}
    elseif($action -eq 'apply') {if($Request.plan.kind -ne 'deactivation'){Stop-Scheduler 'review_kind_mismatch'};$public=Apply-DeactivationReview $Request.plan $Request.expected_id $root $ReviewUserRoot $Transport $Now}
    else{if($Request.plan.kind -ne 'file_reverse'){Stop-Scheduler 'review_kind_mismatch'};$public=Apply-DeactivationFileReverse $Request.plan $Request.expected_id $root $ReviewUserRoot $Transport $Now}
    return @{packet_kind='anisguard_deactivation_review';schema_version=1;success=($public.success -ne $false);action=$action;public=$public;private_plan=$private}
}
if(-not $LibraryOnly){
    try {
        if($ReviewJsonStdin){$InformationPreference='Ignore';$packet=Invoke-DeactivationReviewRequest (Read-CliReviewStdin);[Console]::Out.WriteLine((ConvertTo-SchedulerCanonical $packet));if(-not $packet.success){exit 1};exit 0}
        if(-not $TargetDirectory){Stop-Scheduler 'explicit_target_required'}
        if($ExpectedPreviewId){
            if(-not $PlanFile -or $DryRun){Stop-Scheduler 'original_review_file_required'}
            $plan=Read-CliReviewFile $PlanFile $UserRoot
            $action=if($ReverseReceipt){'reverse-apply'}else{'apply'}
            $request=@{action=$action;target=$TargetDirectory;user_root=$UserRoot;expected_id=$ExpectedPreviewId;plan=$plan}
        } else {
            $request=if($ReverseReceipt){@{action='reverse-preview';target=$TargetDirectory;user_root=$UserRoot;receipt_dir=$ReverseReceipt}}else{@{action='preview';target=$TargetDirectory;user_root=$UserRoot;sweep_strays=[bool]$SweepStrays}}
            $packet=Invoke-DeactivationReviewRequest $request
            if($PlanFile){[void](Save-CliReviewFile $PlanFile $packet.private_plan);$packet.public.review_file=$PlanFile}
            Write-Result $packet.public
            if($DryRun -or $NonInteractive){exit 0}
            if((Read-Host 'Apply exactly this file and current-user schedule preview? (Y/N)') -notmatch '^[Yy]$'){Stop-Scheduler 'cancelled'}
            $request=@{action=$(if($ReverseReceipt){'reverse-apply'}else{'apply'});target=$TargetDirectory;user_root=$UserRoot;expected_id=$packet.private_plan.preview_id;plan=$packet.private_plan}
        }
        $packet=Invoke-DeactivationReviewRequest $request;Write-Result $packet.public;if(-not $packet.success){exit 1}
    } catch {
        $code=$_.Exception.Message;if($code -cnotmatch '^[a-z_]+$'){$code='deactivation_transport_or_io_failure'}
        [Console]::Error.WriteLine('Deactivation request refused: '+$code)
        $failure=@{success=$false;outcome='refused_or_failed';error=$code;receipt_dir=$script:removeRecentReceipt;files_may_have_changed=[bool]$script:removeRecentReceipt;real_os_acceptance=$false}
        if($ReviewJsonStdin){[Console]::Out.WriteLine((ConvertTo-SchedulerCanonical @{packet_kind='anisguard_deactivation_review';schema_version=1;success=$false;action='refused';public=$failure;private_plan=$null}))}else{Write-Result $failure};exit 1
    }
}
