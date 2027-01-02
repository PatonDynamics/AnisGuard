param(
    [string]$TargetDirectory = "$env:USERPROFILE",
    [switch]$Disable,
    [switch]$RunSweep,
    [string]$RunManifest,
    [string]$JobId,
    [switch]$DryRun,
    [switch]$Inspect,
    [string]$ReverseReceipt,
    [string]$ExpectedPreviewId,
    [string]$PlanFile,
    [string]$UserRoot = "$env:USERPROFILE",
    [switch]$ReviewJsonStdin,
    [switch]$LibraryOnly
)
# Auto-Shield remains an hourly only-new sweep. Registration consumes one
# reviewed immutable settings snapshot; invocation never reloads saved choices.
$ErrorActionPreference='Stop'
$autoArguments=@{library=[bool]$LibraryOnly;manifest=$RunManifest;job=$JobId}
$script:autoRuntime=$PSScriptRoot
if ((Split-Path -Leaf $PSScriptRoot) -ieq 'windows' -and (Split-Path -Leaf (Split-Path -Parent $PSScriptRoot)) -ieq 'scripts' -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\server.ps1') -PathType Leaf)) {
    $script:autoRuntime=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
}
. (Join-Path $script:autoRuntime 'scripts/scheduler_transaction.ps1') -LibraryOnly
$LibraryOnly=$autoArguments.library;$RunManifest=$autoArguments.manifest;$JobId=$autoArguments.job
[Console]::InputEncoding=$script:schedulerUtf8
[Console]::OutputEncoding=$script:schedulerUtf8

function Read-AutoShieldPreferences([string]$Path) {
    $bytes=Read-SchedulerBytes (Assert-SchedulerPath $Path)
    if ($null -eq $bytes) {return [ordered]@{}}
    if ($bytes.Length -gt 524288) {Stop-Scheduler 'preferences_too_large'}
    $value=Read-SchedulerJson ($script:schedulerUtf8.GetString($bytes).TrimStart([char]0xfeff))
    if (-not (Test-SchedulerObject $value)) {Stop-Scheduler 'invalid_saved_preferences'}
    # Validate all consumed options before any schedule registration.
    [void](Resolve-SchedulerConfig $value $script:autoRuntime)
    return $value
}
function Read-CliReviewStdin {
    [Console]::InputEncoding=$script:schedulerUtf8
    [Console]::OutputEncoding=$script:schedulerUtf8
    $builder=New-Object Text.StringBuilder;$chunk=New-Object char[] 4096
    while (($read=[Console]::In.Read($chunk,0,$chunk.Length)) -gt 0) {
        if ($builder.Length+$read -gt 524288) {Stop-Scheduler 'request_too_large'}
        [void]$builder.Append($chunk,0,$read)
    }
    $text=$builder.ToString()
    if ($script:schedulerUtf8.GetByteCount($text) -gt 524288) {Stop-Scheduler 'request_too_large'}
    $value=Read-SchedulerJson $text
    if (-not (Test-SchedulerObject $value)) {Stop-Scheduler 'invalid_request'}
    return $value
}
function Assert-CliRequestFields($Value,[string[]]$Required,[string[]]$Optional=@()) {
    Assert-SchedulerFields $Value (@($Required)+@($Optional))
    foreach($field in $Required){if(@(Get-SchedulerKeys $Value) -cnotcontains $field){Stop-Scheduler 'missing_request_field'}}
}
function Assert-CliReviewFile([string]$Path,[string]$ReviewUserRoot,[string]$Sid,[bool]$Create=$false) {
    $base=Join-Path (Assert-SchedulerPath $ReviewUserRoot) '.anisguard/scheduler-reviews-v1'
    $full=Assert-SchedulerPath $Path $base
    if([IO.Path]::GetDirectoryName($full) -ne $base -or [IO.Path]::GetFileName($full) -cnotmatch '^[a-f0-9]{32}\.json$'){Stop-Scheduler 'invalid_review_file_scope'}
    if($Create){
        if([IO.Directory]::Exists($base) -and @(Get-ChildItem -LiteralPath $base -Force).Count -ge 128){Stop-Scheduler 'review_capacity_reached'}
        New-SchedulerPrivateDirectory $base $Sid
    }
    elseif(-not [IO.Directory]::Exists($base)){Stop-Scheduler 'review_file_unavailable'}
    else{New-SchedulerPrivateDirectory $base $Sid}
    if([IO.File]::Exists($full)) {
        if($env:OS -eq 'Windows_NT') {
            $acl=Get-Acl -LiteralPath $full
            $allowedOwners=@($Sid)
            $winTokenOwner=[Security.Principal.WindowsIdentity]::GetCurrent().Owner
            if($null -ne $winTokenOwner -and $winTokenOwner.Value -eq 'S-1-5-32-544'){$allowedOwners+='S-1-5-32-544'}
            if($allowedOwners -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value){Stop-Scheduler 'private_acl_unverified'}
            foreach($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){if($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin @($Sid,'S-1-5-18')){Stop-Scheduler 'private_acl_unverified'}}
        } elseif(([int][IO.File]::GetUnixFileMode($full) -band 63) -ne 0){Stop-Scheduler 'private_permissions_unverified'}
    }
    return $full
}
function Save-CliReviewFile([string]$Path,$Plan) {
    $path=Assert-CliReviewFile $Path $Plan.user_root $Plan.user_identity.uid_or_sid $true
    if(Test-Path -LiteralPath $path){Stop-Scheduler 'review_file_exists'}
    Write-SchedulerAtomic $path (ConvertTo-SchedulerBytes $Plan)
    return $path
}
function Read-CliReviewFile([string]$Path,[string]$ReviewUserRoot,$Transport=$null) {
    if($null -eq $Transport){$Transport=New-SchedulerComTransport}
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    $path=Assert-CliReviewFile $Path $ReviewUserRoot $identity.uid_or_sid
    $bytes=Read-SchedulerBytes $path
    if($null -eq $bytes -or $bytes.Length -gt 524288){Stop-Scheduler 'invalid_review_file'}
    return Read-SchedulerJson ($script:schedulerUtf8.GetString($bytes))
}
function Get-AutoShieldReviewIdentity($Record) {
    $identity=[ordered]@{}
    foreach($key in @('kind','runtime','root','user_root','user_identity','repos','files','sources','source_receipt','source_receipt_hash')){$identity[$key]=Get-SchedulerProperty $Record $key}
    $identity.scheduler_preview_id=$Record.scheduler_plan.preview_id
    return Get-SchedulerJsonHash $identity
}
function New-AutoShieldReviewRecord([string]$Kind,[string]$Root,[string]$ReviewUserRoot,$Repos,$Plan,[string]$Receipt='',$Transport=$null,$Now=$null) {
    $time=Get-SchedulerNow $Now
    $created=if($Kind -eq 'scheduler'){$Plan.created_at}else{$time.ToUniversalTime().ToString('o')}
    $until=if($Kind -eq 'scheduler'){$Plan.valid_until}else{$time.AddSeconds(600).ToUniversalTime().ToString('o')}
    $record=[ordered]@{generated_by='anisguard-cli-review-v1';schema_version=1;kind=$Kind;runtime=$script:autoRuntime;root=$Root;user_root=$ReviewUserRoot;user_identity=(Invoke-SchedulerTransport $Transport 'identity');repos=@($Repos);files=@();scheduler_plan=$Plan;source_receipt=$(if($Receipt){$Receipt}else{$null});source_receipt_hash=$(if($Receipt){Get-SchedulerHash (Read-SchedulerBytes (Join-Path $Receipt 'receipt.json'))}else{$null});sources=(Get-SchedulerSourceHashes $script:autoRuntime);created_at=$created;valid_until=$until}
    $record.preview_id=Get-AutoShieldReviewIdentity $record;$record.payload_hash=Get-SchedulerJsonHash $record
    if((ConvertTo-SchedulerBytes $record).Length -gt 524288){Stop-Scheduler 'review_too_large'}
    return $record
}
function Assert-AutoShieldReviewRecord($Record,[string]$Expected,[string]$Root,[string]$ReviewUserRoot,$Transport,$Now=$null) {
    Assert-CliRequestFields $Record @('generated_by','schema_version','kind','runtime','root','user_root','user_identity','repos','files','scheduler_plan','source_receipt','source_receipt_hash','sources','created_at','valid_until','preview_id','payload_hash')
    if($Record.generated_by -ne 'anisguard-cli-review-v1' -or $Record.schema_version -ne 1 -or $Record.kind -notin @('scheduler','scheduler_reverse') -or $Record.runtime -ne $script:autoRuntime -or $Record.root -cne $Root -or $Record.user_root -cne $ReviewUserRoot -or $Record.files -isnot [Array] -or $Record.files.Count -ne 0 -or $Record.repos -isnot [Array] -or $Record.repos.Count -lt 1 -or $Record.repos.Count -gt 32){Stop-Scheduler 'invalid_original_review'}
    foreach($repo in $Record.repos){[void](Assert-SchedulerPath $repo $Root);if(-not [IO.Directory]::Exists($repo)){Stop-Scheduler 'repository_unavailable'}}
    $copy=Copy-SchedulerValue $Record;$payload=$copy.payload_hash;Remove-SchedulerProperty $copy 'payload_hash'
    if($Expected -cnotmatch '^[a-f0-9]{64}$' -or $Expected -ne $Record.preview_id -or $Expected -ne (Get-AutoShieldReviewIdentity $Record) -or $payload -ne (Get-SchedulerJsonHash $copy)){Stop-Scheduler 'review_hash_mismatch'}
    $created=Get-SchedulerNow $Record.created_at;$until=Get-SchedulerNow $Record.valid_until;$time=Get-SchedulerNow $Now
    if($until -ne $created.AddSeconds(600) -or $time -lt $created -or $time -ge $until){Stop-Scheduler 'preview_expired'}
    if((Get-SchedulerJsonHash $Record.user_identity) -ne (Get-SchedulerJsonHash (Invoke-SchedulerTransport $Transport 'identity'))){Stop-Scheduler 'user_identity_drift'}
    if((Get-SchedulerJsonHash $Record.sources) -ne (Get-SchedulerJsonHash (Get-SchedulerSourceHashes $script:autoRuntime))){Stop-Scheduler 'source_drift'}
    if($Record.kind -eq 'scheduler') {
        $plan=$Record.scheduler_plan
        foreach($key in @('root','user_root','runtime','repos','user_identity','created_at','valid_until')){if((Get-SchedulerJsonHash (Get-SchedulerProperty $plan $key)) -ne (Get-SchedulerJsonHash (Get-SchedulerProperty $Record $key))){Stop-Scheduler 'review_scope_mismatch'}}
        if($null -ne $Record.source_receipt -or $null -ne $Record.source_receipt_hash){Stop-Scheduler 'invalid_scheduler_review'}
        $config=if($plan.enable){Read-AutoShieldPreferences (Join-Path $ReviewUserRoot '.anisguard/config.json')}else{$null}
        [void](Preflight-SchedulerTransaction $plan $plan.preview_id $config $Transport $Now)
    } else {
        $review=$Record.scheduler_plan
        if(-not (Test-SchedulerObject $review) -or $review.root -cne $Root -or $review.user_root -cne $ReviewUserRoot -or $review.receipt_dir -cne $Record.source_receipt -or $review.preview_id -cnotmatch '^[a-f0-9]{64}$'){Stop-Scheduler 'review_scope_mismatch'}
        $receiptPath=Join-Path (Assert-SchedulerPath $Record.source_receipt) 'receipt.json';$bytes=Read-SchedulerBytes $receiptPath
        if($null -eq $bytes -or (Get-SchedulerHash $bytes) -ne $Record.source_receipt_hash){Stop-Scheduler 'source_receipt_drift'}
        $current=Reverse-SchedulerTransaction $Root $Record.source_receipt '' $ReviewUserRoot $Transport $Now
        if($current.preview_id -ne $review.preview_id){Stop-Scheduler 'reverse_state_drift'}
    }
    return @{success=$true;outcome='preflight';preview_id=$Expected;valid_until=$Record.valid_until;files_applied=$false;scheduler_applied=$false;side_effects='none_preflight_only'}
}
function Invoke-AutoShieldReviewRequest($Request,$Transport=$null,$Now=$null) {
    $action=Get-SchedulerProperty $Request 'action';$record=$null
    if($action -eq 'inspect') {
        Assert-CliRequestFields $Request @('action','user_root')
        $result=Get-SchedulerInspection $Request.user_root $Transport;$result.outcome='inspect';$result.scheduler_applied=$false;$result.preview=$false
    } elseif($action -in @('preview','reverse-preview')) {
        if($action -eq 'preview'){
            Assert-CliRequestFields $Request @('action','target','user_root','enable') @('repos')
            if($Request.enable -isnot [bool]){Stop-Scheduler 'invalid_enable_preference'}
            $repos=Get-SchedulerProperty $Request 'repos' @($Request.target)
            if($repos -isnot [Array]){Stop-Scheduler 'invalid_plan_repositories'}
            $config=if($Request.enable){Read-AutoShieldPreferences (Join-Path $Request.user_root '.anisguard/config.json')}else{[ordered]@{}}
            if($null -eq $Transport){$Transport=New-SchedulerComTransport}
            $plan=Prepare-SchedulerTransaction $Request.target @($repos) $config $script:autoRuntime $Request.user_root $Request.enable 'windows_task' $Transport $Now
            $record=New-AutoShieldReviewRecord 'scheduler' $plan.root $plan.user_root $plan.repos $plan '' $Transport $Now
            $review=Get-SchedulerPublicPreview $plan
        } else {
            Assert-CliRequestFields $Request @('action','target','user_root','receipt_dir')
            if($null -eq $Transport){$Transport=New-SchedulerComTransport}
            $root=Assert-SchedulerPath $Request.target;$user=Assert-SchedulerPath $Request.user_root
            $review=Reverse-SchedulerTransaction $root $Request.receipt_dir '' $user $Transport $Now;$review.user_root=$user
            $record=New-AutoShieldReviewRecord 'scheduler_reverse' $root $user @($root) $review $review.receipt_dir $Transport $Now
        }
        $result=@{success=$true;outcome='preview';preview=$true;scheduler_applied=$false;preview_id=$record.preview_id;valid_until=$record.valid_until;plan_file=$null;plan_retained=$false;side_effects='none';scheduler=$review;policy='original_review_required; saved_choices_store_only; files_and_schedules_restore_separately'}
    } else {
        if($action -notin @('preflight','apply','reverse-apply')){Stop-Scheduler 'unknown_action'}
        Assert-CliRequestFields $Request @('action','target','user_root','expected_id','plan')
        if($null -eq $Transport){$Transport=New-SchedulerComTransport}
        $recordValue=$Request.plan;$root=Assert-SchedulerPath $Request.target;$user=Assert-SchedulerPath $Request.user_root
        $result=Assert-AutoShieldReviewRecord $recordValue $Request.expected_id $root $user $Transport $Now
        if($action -ne 'preflight'){
            if(($action -eq 'apply' -and $recordValue.kind -ne 'scheduler') -or ($action -eq 'reverse-apply' -and $recordValue.kind -ne 'scheduler_reverse')){Stop-Scheduler 'review_kind_mismatch'}
            if($recordValue.kind -eq 'scheduler'){
                $plan=$recordValue.scheduler_plan;$config=if($plan.enable){Read-AutoShieldPreferences (Join-Path $user '.anisguard/config.json')}else{$null}
                $result=Apply-SchedulerTransaction $plan $plan.preview_id $Transport $Now $config
            } else {
                $result=Reverse-SchedulerTransaction $root $recordValue.source_receipt $recordValue.scheduler_plan.preview_id $user $Transport $Now
                $result.scheduler_applied=($result.success -and $result.reversed);$result.files_applied=$false;$result.real_os_acceptance=$false
            }
            $result.review_id=$recordValue.preview_id;$result.preview=$false
        }
    }
    return @{packet_kind='anisguard_scheduler_review';schema_version=1;success=($result.success -ne $false);action=$action;public=$result;private_plan=$record}
}
if(-not $LibraryOnly) {
    try {
        if($ReviewJsonStdin) {
            $InformationPreference='Ignore'
            $result=Invoke-AutoShieldReviewRequest (Read-CliReviewStdin)
            [Console]::Out.WriteLine((ConvertTo-SchedulerCanonical $result))
            if(-not $result.success){exit 1};exit 0
        }
        if($Inspect) {
            if($ExpectedPreviewId -or $PlanFile -or $ReverseReceipt -or $RunSweep -or $Disable){Stop-Scheduler 'ambiguous_review_action'}
            $result=Invoke-AutoShieldReviewRequest @{action='inspect';user_root=$UserRoot}
            [Console]::Out.WriteLine(('[SCHEDULER_RESULT] '+(ConvertTo-SchedulerCanonical $result.public)));exit 0
        }
        if($RunSweep) {
            if(-not $RunManifest -or $JobId -cne 'autosweep'){Stop-Scheduler 'reviewed_run_manifest_required'}
            $result=Invoke-SchedulerRunManifest $RunManifest $JobId
            [Console]::Out.WriteLine((ConvertTo-SchedulerCanonical $result));if(-not $result.success){exit 1};exit 0
        }
        if($RunManifest -or $JobId){Stop-Scheduler 'run_sweep_required'}
        if($ExpectedPreviewId) {
            if(-not $PlanFile -or $DryRun){Stop-Scheduler 'original_review_file_required'}
            $plan=Read-CliReviewFile $PlanFile $UserRoot
            if($ReverseReceipt -and $ReverseReceipt -cne $plan.source_receipt){Stop-Scheduler 'review_scope_mismatch'}
            $action=if($plan.kind -eq 'scheduler_reverse'){'reverse-apply'}else{'apply'}
            $result=Invoke-AutoShieldReviewRequest @{action=$action;target=$TargetDirectory;user_root=$UserRoot;expected_id=$ExpectedPreviewId;plan=$plan}
        } else {
            $result=if($ReverseReceipt){Invoke-AutoShieldReviewRequest @{action='reverse-preview';target=$TargetDirectory;user_root=$UserRoot;receipt_dir=$ReverseReceipt}}else{Invoke-AutoShieldReviewRequest @{action='preview';target=$TargetDirectory;user_root=$UserRoot;enable=(-not [bool]$Disable)}}
            if($PlanFile){[void](Save-CliReviewFile $PlanFile $result.private_plan);$result.public.plan_file=$PlanFile;$result.public.plan_retained=$true;$result.public.side_effects='private_review_record_written'}
            Write-Host '[AUTO-SHIELD] Preview only. Apply requires the original private -PlanFile and exact -ExpectedPreviewId within 10 minutes.'
        }
        [Console]::Out.WriteLine(('[SCHEDULER_RESULT] '+(ConvertTo-SchedulerCanonical $result.public)))
        if(-not $result.success){exit 1}
    } catch {
        $code=$_.Exception.Message;if($code -cnotmatch '^[a-z_]+$'){$code='autoshield_transport_or_io_failure'}
        [Console]::Error.WriteLine('Auto-Shield request refused: '+$code)
        $failure=@{success=$false;error=$code;files_applied=$false;scheduler_applied=$false}
        if($ReviewJsonStdin){[Console]::Out.WriteLine((ConvertTo-SchedulerCanonical @{packet_kind='anisguard_scheduler_review';schema_version=1;success=$false;action='refused';public=$failure;private_plan=$null}))}
        else{[Console]::Out.WriteLine(('[SCHEDULER_RESULT] '+(ConvertTo-SchedulerCanonical $failure)))}
        exit 1
    }
}
