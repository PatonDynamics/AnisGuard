param([string]$RequestFile, [switch]$JsonStdin, [switch]$LibraryOnly, [string]$RunManifest, [string]$JobId)
# Zero-Python Windows scheduler adapter. Transport is injected for source tests.
# COM registration flags and XML order follow Microsoft's Task Scheduler schema:
# https://learn.microsoft.com/en-us/windows/win32/taskschd/taskfolder-registertask
# https://learn.microsoft.com/en-us/windows/desktop/taskschd/task-scheduler-schema
$ErrorActionPreference = 'Stop'
$script:schedulerUtf8 = New-Object Text.UTF8Encoding($false, $true)
$script:schedulerTaskName = 'AnisGuard Auto-Shield'
$script:schedulerComparison = if ([IO.Path]::DirectorySeparatorChar -eq '\') {[StringComparison]::OrdinalIgnoreCase} else {[StringComparison]::Ordinal}
$script:schedulerLifetimeSeconds = 600

function Stop-Scheduler([string]$Code) { throw [InvalidOperationException]::new($Code) }
function Get-SchedulerProperty($Value, [string]$Name, $Default=$null) {
    if ($Value -is [Collections.IDictionary]) { if ($Value.Contains($Name)) {return ,$Value[$Name]} }
    elseif ($null -ne $Value) { $p=$Value.PSObject.Properties[$Name]; if ($p) {return ,$p.Value} }
    return ,$Default
}
function Test-SchedulerObject($Value) { return $null -ne $Value -and ($Value -is [Collections.IDictionary] -or $Value -is [PSCustomObject]) }
function Get-SchedulerKeys($Value) {
    if ($Value -is [Collections.IDictionary]) { return @($Value.Keys) }
    return @($Value.PSObject.Properties | ForEach-Object {$_.Name})
}
function ConvertTo-SchedulerCanonical($Value) {
    if ($null -eq $Value) { return 'null' }
    if ($Value -is [string]) { return (ConvertTo-Json -InputObject $Value -Compress) }
    if ($Value -is [bool]) { if ($Value) {return 'true'}; return 'false' }
    if ($Value -is [int] -or $Value -is [long]) { return $Value.ToString([Globalization.CultureInfo]::InvariantCulture) }
    if ($Value -is [double] -or $Value -is [single]) {if([double]::IsInfinity([double]$Value) -or [double]::IsNaN([double]$Value)){Stop-Scheduler 'unsupported_json_value'};return $Value.ToString('R',[Globalization.CultureInfo]::InvariantCulture)}
    if ($Value -is [decimal]) {return $Value.ToString('G',[Globalization.CultureInfo]::InvariantCulture)}
    if (Test-SchedulerObject $Value) {
        $keys=[string[]]@(Get-SchedulerKeys $Value); [Array]::Sort($keys,[StringComparer]::Ordinal)
        $pairs=@(foreach ($key in $keys) { (ConvertTo-SchedulerCanonical $key)+':'+(ConvertTo-SchedulerCanonical (Get-SchedulerProperty $Value $key)) })
        return '{'+($pairs -join ',')+'}'
    }
    if ($Value -is [Collections.IEnumerable]) { return '['+(@(foreach ($item in $Value) {ConvertTo-SchedulerCanonical $item}) -join ',')+']' }
    Stop-Scheduler 'unsupported_json_value'
}
function ConvertTo-SchedulerBytes($Value) { return ,$script:schedulerUtf8.GetBytes((ConvertTo-SchedulerCanonical $Value)+"`n") }
function Get-SchedulerHash([byte[]]$Bytes) {
    $sha=[Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($Bytes))).Replace('-','').ToLowerInvariant() } finally {$sha.Dispose()}
}
function Get-SchedulerJsonHash($Value) {return Get-SchedulerHash (ConvertTo-SchedulerBytes $Value)}
function Read-SchedulerJsonString([string]$Token) {
    if ($Token.Length -lt 2 -or $Token[0] -ne '"' -or $Token[$Token.Length-1] -ne '"') {Stop-Scheduler 'invalid_json'}
    $builder=New-Object Text.StringBuilder
    for ($i=1;$i -lt $Token.Length-1;$i++) {
        $c=$Token[$i]
        if ([int]$c -lt 32) {Stop-Scheduler 'invalid_json'}
        if ($c -ne '\') {[void]$builder.Append($c);continue}
        $i++;if ($i -ge $Token.Length-1) {Stop-Scheduler 'invalid_json'}
        switch -CaseSensitive ($Token[$i]) {
            '"' {[void]$builder.Append('"')}
            '\' {[void]$builder.Append('\')}
            '/' {[void]$builder.Append('/')}
            'b' {[void]$builder.Append([char]8)}
            'f' {[void]$builder.Append([char]12)}
            'n' {[void]$builder.Append([char]10)}
            'r' {[void]$builder.Append([char]13)}
            't' {[void]$builder.Append([char]9)}
            'u' {
                if ($i+4 -ge $Token.Length-1) {Stop-Scheduler 'invalid_json'}
                $hex=$Token.Substring($i+1,4);if ($hex -cnotmatch '^[0-9a-fA-F]{4}$') {Stop-Scheduler 'invalid_json'}
                [void]$builder.Append([char][Convert]::ToInt32($hex,16));$i+=4
            }
            default {Stop-Scheduler 'invalid_json'}
        }
    }
    return $builder.ToString()
}
function Read-SchedulerJsonValue($Cursor,[int]$Depth=0) {
    if ($Depth -gt 96 -or $Cursor.index -ge $Cursor.tokens.Count) {Stop-Scheduler 'invalid_json'}
    $token=$Cursor.tokens[$Cursor.index++].Value
    if ($token -eq '{') {
        $result=New-Object Collections.Specialized.OrderedDictionary ([StringComparer]::Ordinal);$keys=New-Object 'Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal)
        if ($Cursor.index -lt $Cursor.tokens.Count -and $Cursor.tokens[$Cursor.index].Value -eq '}') {$Cursor.index++;return $result}
        while ($Cursor.index -lt $Cursor.tokens.Count) {
            $key=Read-SchedulerJsonString $Cursor.tokens[$Cursor.index++].Value
            if (-not $keys.Add($key)) {Stop-Scheduler 'duplicate_json_key'}
            if ($Cursor.index -ge $Cursor.tokens.Count -or $Cursor.tokens[$Cursor.index++].Value -ne ':') {Stop-Scheduler 'invalid_json'}
            $result[$key]=Read-SchedulerJsonValue $Cursor ($Depth+1)
            if ($Cursor.index -ge $Cursor.tokens.Count) {Stop-Scheduler 'invalid_json'}
            $end=$Cursor.tokens[$Cursor.index++].Value
            if ($end -eq '}') {return $result};if ($end -ne ',') {Stop-Scheduler 'invalid_json'}
        }
        Stop-Scheduler 'invalid_json'
    }
    if ($token -eq '[') {
        $items=New-Object 'Collections.Generic.List[object]'
        if ($Cursor.index -lt $Cursor.tokens.Count -and $Cursor.tokens[$Cursor.index].Value -eq ']') {$Cursor.index++;return ,@()}
        while ($Cursor.index -lt $Cursor.tokens.Count) {
            $items.Add((Read-SchedulerJsonValue $Cursor ($Depth+1)))
            if ($Cursor.index -ge $Cursor.tokens.Count) {Stop-Scheduler 'invalid_json'}
            $end=$Cursor.tokens[$Cursor.index++].Value
            if ($end -eq ']') {return ,$items.ToArray()};if ($end -ne ',') {Stop-Scheduler 'invalid_json'}
        }
        Stop-Scheduler 'invalid_json'
    }
    if ($token.StartsWith('"')) {return Read-SchedulerJsonString $token}
    switch -CaseSensitive ($token) {'true' {return $true};'false' {return $false};'null' {return $null}}
    if ($token -cmatch '^-?(0|[1-9][0-9]*)$') {$number=[long]0;if ([long]::TryParse($token,[ref]$number)) {return $number};Stop-Scheduler 'invalid_json'}
    if ($token -cmatch '^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$') {try{$number=[double]::Parse($token,[Globalization.CultureInfo]::InvariantCulture)}catch{Stop-Scheduler 'invalid_json'};if([double]::IsInfinity($number) -or [double]::IsNaN($number)){Stop-Scheduler 'invalid_json'};return $number}
    Stop-Scheduler 'invalid_json'
}
function Read-SchedulerJson([string]$Text) {
    # PowerShell's ConvertFrom-Json can coerce ISO strings to DateTime and unwrap arrays.
    # The bounded adapter parser preserves JSON types on both Windows PowerShell 5.1 and PS7.
    if ($Text.Length -gt 8388608) {Stop-Scheduler 'private_file_too_large'}
    $tokens=@([regex]::Matches($Text,'"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^{}\[\]:,\s]+'))
    $last=0;foreach ($token in $tokens) {if ($Text.Substring($last,$token.Index-$last) -cmatch '[^ \t\r\n]') {Stop-Scheduler 'invalid_json'};$last=$token.Index+$token.Length}
    if ($Text.Substring($last) -cmatch '[^ \t\r\n]') {Stop-Scheduler 'invalid_json'}
    $cursor=@{tokens=$tokens;index=0};$result=Read-SchedulerJsonValue $cursor
    if ($cursor.index -ne $tokens.Count) {Stop-Scheduler 'invalid_json'}
    return ,$result
}
function Copy-SchedulerValue($Value) {return Read-SchedulerJson (ConvertTo-SchedulerCanonical $Value)}
function Remove-SchedulerProperty($Value,[string]$Name) {if ($Value -is [Collections.IDictionary]) {$Value.Remove($Name)} else {$Value.PSObject.Properties.Remove($Name)}}
function Assert-SchedulerPath([string]$Path,[string]$Scope='') {
    if ([string]::IsNullOrWhiteSpace($Path) -or -not [IO.Path]::IsPathRooted($Path)) {Stop-Scheduler 'absolute_path_required'}
    $full=[IO.Path]::GetFullPath($Path)
    if ($Scope -and -not $full.Equals($Scope,$script:schedulerComparison) -and -not $full.StartsWith($Scope.TrimEnd('\','/')+[IO.Path]::DirectorySeparatorChar,$script:schedulerComparison)) {Stop-Scheduler 'scope_escape'}
    $cursor=$full
    while ($cursor) {
        $item=Get-Item -LiteralPath $cursor -Force -ErrorAction SilentlyContinue
        if ($null -ne $item -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.LinkType -eq 'HardLink')) {Stop-Scheduler 'linked_path'}
        $next=[IO.Path]::GetDirectoryName($cursor);if ($next -eq $cursor) {break};$cursor=$next
    }
    return $full
}
function Read-SchedulerBytes([string]$Path) {
    [void](Assert-SchedulerPath $Path)
    if (-not [IO.File]::Exists($Path)) {if (Test-Path -LiteralPath $Path) {Stop-Scheduler 'not_regular_file'};return $null}
    if ((Get-Item -LiteralPath $Path -Force).Length -gt 8388608) {Stop-Scheduler 'private_file_too_large'}
    return ,[IO.File]::ReadAllBytes($Path)
}
function New-SchedulerPrivateDirectory([string]$Path,[string]$Sid) {
    [void](Assert-SchedulerPath $Path)
    $exists=[IO.Directory]::Exists($Path)
    if (-not $exists) {[void][IO.Directory]::CreateDirectory($Path)}
    if ($env:OS -eq 'Windows_NT') {
        if (-not $exists) {
            $acl=New-Object Security.AccessControl.DirectorySecurity
            $acl.SetAccessRuleProtection($true,$false)
            $identity=New-Object Security.Principal.SecurityIdentifier($Sid)
            $acl.SetOwner($identity)
            foreach ($principal in @($identity,(New-Object Security.Principal.SecurityIdentifier('S-1-5-18')))) {
                $rule=New-Object Security.AccessControl.FileSystemAccessRule($principal,[Security.AccessControl.FileSystemRights]::FullControl,[Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit',[Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow)
                $acl.AddAccessRule($rule)
            }
            Set-Acl -LiteralPath $Path -AclObject $acl
        } else {
            $acl=Get-Acl -LiteralPath $Path
            $allowedOwners=@($Sid)
            $winTokenOwner=[Security.Principal.WindowsIdentity]::GetCurrent().Owner
            if ($null -ne $winTokenOwner -and $winTokenOwner.Value -eq 'S-1-5-32-544') {$allowedOwners+='S-1-5-32-544'}
            if ($allowedOwners -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -or -not $acl.AreAccessRulesProtected) {Stop-Scheduler 'private_acl_unverified'}
            foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin @($Sid,'S-1-5-18')) {Stop-Scheduler 'private_acl_unverified'}}
        }
    } elseif (-not $exists) {[IO.File]::SetUnixFileMode($Path,[IO.UnixFileMode]'UserRead,UserWrite,UserExecute')}
    elseif (([int][IO.File]::GetUnixFileMode($Path) -band 63) -ne 0) {Stop-Scheduler 'private_permissions_unverified'}
}
function Write-SchedulerAtomic([string]$Path,[byte[]]$Bytes) {
    [void](Assert-SchedulerPath $Path)
    $temporary=Join-Path ([IO.Path]::GetDirectoryName($Path)) ('.scheduler-'+[Guid]::NewGuid().ToString('N')+'.tmp')
    try {
        $stream=New-Object IO.FileStream($temporary,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
        try {$stream.Write($Bytes,0,$Bytes.Length);$stream.Flush($true)} finally {$stream.Dispose()}
        if ($env:OS -ne 'Windows_NT') {[IO.File]::SetUnixFileMode($temporary,[IO.UnixFileMode]'UserRead,UserWrite')}
        if ([IO.File]::Exists($Path)) {[IO.File]::Replace($temporary,$Path,[NullString]::Value)} else {[IO.File]::Move($temporary,$Path)}
    } finally {if ([IO.File]::Exists($temporary)) {[IO.File]::Delete($temporary)}}
}
function Get-SchedulerStore([string]$UserRoot) {return Assert-SchedulerPath (Join-Path $UserRoot '.anisguard/scheduler-v1') $UserRoot}
function Get-SchedulerFileSnapshot([string]$Path) {
    $bytes=Read-SchedulerBytes $Path
    return [ordered]@{exists=($null -ne $bytes);base64=$(if ($null -ne $bytes) {[Convert]::ToBase64String($bytes)} else {$null});sha256=$(if ($null -ne $bytes) {Get-SchedulerHash $bytes} else {$null});readonly=[bool]($null -ne $bytes -and ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReadOnly))}
}
function Invoke-SchedulerTransport($Transport,[string]$Action,[object[]]$Arguments=@()) {
    $callback=Get-SchedulerProperty $Transport $Action
    if ($callback -isnot [scriptblock]) {Stop-Scheduler 'transport_action_unavailable'}
    return (& $callback @Arguments)
}
function ConvertTo-SchedulerXml([string]$Text) {
    if ($Text.Length -gt 1048576) {Stop-Scheduler 'task_xml_too_large'}
    $settings=New-Object Xml.XmlReaderSettings;$settings.DtdProcessing=[Xml.DtdProcessing]::Prohibit;$settings.XmlResolver=$null
    $reader=[Xml.XmlReader]::Create((New-Object IO.StringReader($Text)),$settings)
    $xml=New-Object Xml.XmlDocument;$xml.PreserveWhitespace=$true;$xml.XmlResolver=$null
    try {$xml.Load($reader)} catch {Stop-Scheduler 'invalid_task_xml'} finally {$reader.Dispose()}
    if ($xml.DocumentElement.LocalName -ne 'Task' -or $xml.DocumentElement.NamespaceURI -ne 'http://schemas.microsoft.com/windows/2004/02/mit/task') {Stop-Scheduler 'invalid_task_xml'}
    return ,$xml
}
function Get-SchedulerTaskBindingHash($Task) {
    if (-not $Task.exists) {return Get-SchedulerJsonHash @{exists=$false}}
    # Enabled is recorded independently: COM's Enabled setter changes the XML field too.
    $xml=ConvertTo-SchedulerXml $Task.xml
    $node=$xml.SelectSingleNode('/*[local-name()="Task"]/*[local-name()="Settings"]/*[local-name()="Enabled"]')
    if ($null -ne $node) {$node.InnerText='false'}
    return Get-SchedulerJsonHash @{exists=$true;xml=$xml.OuterXml;sddl=$Task.sddl;principal=$Task.principal;security=$Task.security}
}
function Assert-SchedulerTaskRecoverable($Task,[string]$Sid) {
    if (-not $Task.exists) {return}
    if ($Task.enabled -isnot [bool] -or $Task.state -notin @(1,3) -or $Task.instances -ne 0) {Stop-Scheduler 'task_running_or_state_unsupported'}
    if ($Task.security.complete -ne $true -or $Task.security.owner_group_dacl_sacl -ne $true -or $Task.security.sacl -notin @('captured','attested_absent')) {Stop-Scheduler 'task_security_unrecoverable'}
    if ([string]::IsNullOrWhiteSpace($Task.sddl) -or $Task.sddl -notmatch 'O:' -or $Task.sddl -notmatch 'G:' -or $Task.sddl -notmatch 'D:' -or ($Task.security.sacl -eq 'captured' -and $Task.sddl -notmatch 'S:') -or ($Task.security.sacl -eq 'attested_absent' -and $Task.sddl -match 'S:')) {Stop-Scheduler 'task_security_unrecoverable'}
    if ($Task.principal.user_id -ne $Sid -or $Task.principal.logon_type -ne 3 -or $Task.principal.run_level -ne 0 -or $Task.principal.group_id -or $Task.principal.requires_credentials -ne $false) {Stop-Scheduler 'task_principal_unrecoverable'}
    $xml=ConvertTo-SchedulerXml $Task.xml
    if ($xml.SelectNodes('//*[local-name()="RegistrationTrigger"]').Count) {Stop-Scheduler 'registration_trigger_unsupported'}
    $principals=$xml.SelectNodes('/*[local-name()="Task"]/*[local-name()="Principals"]/*[local-name()="Principal"]')
    if ($principals.Count -ne 1 -or $principals[0].UserId -ne $Sid -or $principals[0].LogonType -ne 'InteractiveToken' -or ($principals[0].RunLevel -and $principals[0].RunLevel -ne 'LeastPrivilege') -or $principals[0].GroupId) {Stop-Scheduler 'task_principal_unrecoverable'}
}
function Get-SchedulerSnapshot([string]$UserRoot,$Transport,[switch]$AllowRunning) {
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    $task=Invoke-SchedulerTransport $Transport 'snapshot' @($script:schedulerTaskName)
    if (-not (Test-SchedulerObject $task) -or $task.exists -isnot [bool]) {Stop-Scheduler 'invalid_task_snapshot'}
    if (-not $AllowRunning) {Assert-SchedulerTaskRecoverable $task ([string]$identity.uid_or_sid)}
    $ownership=Get-SchedulerFileSnapshot (Join-Path (Get-SchedulerStore $UserRoot) 'ownership.json')
    if ($ownership.readonly) {Stop-Scheduler 'ownership_readonly'}
    return [ordered]@{task=(Copy-SchedulerValue $task);ownership=$ownership}
}
function Read-SchedulerOwnership($Snapshot,[string]$UserRoot,$Identity) {
    if (-not $Snapshot.ownership.exists) {return $null}
    $value=Read-SchedulerJson ($script:schedulerUtf8.GetString([Convert]::FromBase64String($Snapshot.ownership.base64)))
    if ($value.generated_by -ne 'anisguard-scheduler-ownership-v1' -or $value.schema_version -ne 1 -or $value.user_root -ne $UserRoot -or $value.user_identity.uid_or_sid -ne $Identity.uid_or_sid -or $value.platform -ne 'windows' -or $value.mechanism -ne 'windows_task' -or $value.run_id -cnotmatch '^[a-f0-9]{32}$') {Stop-Scheduler 'invalid_ownership'}
    $copy=Copy-SchedulerValue $value;$hash=$copy.payload_hash;Remove-SchedulerProperty $copy 'payload_hash'
    if ($hash -ne (Get-SchedulerJsonHash $copy)) {Stop-Scheduler 'ownership_hash_mismatch'}
    if ($value.task_hash -ne (Get-SchedulerTaskBindingHash $Snapshot.task) -or [bool]$value.enabled -ne [bool]$Snapshot.task.enabled) {Stop-Scheduler 'owned_task_drift'}
    return $value
}
function Resolve-SchedulerScriptPath([string]$Runtime,[string]$Name) {
    $direct=Join-Path $Runtime $Name
    if ([IO.File]::Exists($direct) -or $Name.Contains('/') -or $Name.Contains('\')) {return $direct}
    $nested=Join-Path $Runtime ('scripts/windows/'+$Name)
    if ([IO.File]::Exists($nested)) {return $nested}
    return $direct
}
function Get-SchedulerSourceHashes([string]$Runtime) {
    $required=@('scripts/scheduler_transaction.ps1','scripts/deployment_transaction.ps1','Enable-AutoShield.ps1','Deploy-Shield.ps1','workflow_contract.json','global_context_contract.json')
    $names=@($required)+@(Get-ChildItem -LiteralPath $Runtime -Filter '*_contract.json' -File | ForEach-Object {$_.Name})
    if ([IO.File]::Exists((Join-Path $Runtime 'gem-core.exe'))) {$names+='gem-core.exe'}
    $result=[ordered]@{}
    foreach ($name in @($names | Sort-Object -Unique)) {
        $path=Assert-SchedulerPath (Resolve-SchedulerScriptPath $Runtime $name) $Runtime
        if (-not [IO.File]::Exists($path) -or (Get-Item -LiteralPath $path -Force).Length -gt 134217728) {Stop-Scheduler 'source_unavailable'}
        $result[$name]=Get-SchedulerHash ([IO.File]::ReadAllBytes($path))
    }
    return $result
}
function ConvertTo-SchedulerInteger($Value,[int]$Minimum,[int]$Maximum) {
    if ($Value -is [string] -and $Value -cmatch '^[0-9]+$') {$parsed=0;if (-not [int]::TryParse($Value,[ref]$parsed)) {Stop-Scheduler 'invalid_config_integer'};$Value=$parsed}
    if (($Value -isnot [int] -and $Value -isnot [long]) -or $Value -lt $Minimum -or $Value -gt $Maximum) {Stop-Scheduler 'invalid_config_integer'}
    return [int]$Value
}
function Resolve-SchedulerConfig($Config,[string]$Runtime) {
    if (-not (Test-SchedulerObject $Config)) {Stop-Scheduler 'invalid_config_object'}
    foreach ($key in @('cb-aiexclude','cb-copilotignore','cb-claudemd','cb-repomemory','cb-globalmemory','cb-globalhook','cb-reasoning','cb-autosweep')) {if ((Get-SchedulerKeys $Config) -contains $key -and (Get-SchedulerProperty $Config $key) -isnot [bool]) {Stop-Scheduler 'invalid_config_boolean'}}
    $result=[ordered]@{}
    foreach ($key in @('cb-aiexclude','cb-copilotignore','cb-claudemd')) {$result[$key]=Get-SchedulerProperty $Config $key $true}
    $legacy=Get-SchedulerProperty $Config 'cb-globalhook' $true
    foreach ($key in @('cb-repomemory','cb-globalmemory')) {$result[$key]=Get-SchedulerProperty $Config $key $legacy}
    $result['slider-context']=ConvertTo-SchedulerInteger (Get-SchedulerProperty $Config 'slider-context' 20) 0 100
    $workflow=Read-SchedulerJson ($script:schedulerUtf8.GetString((Read-SchedulerBytes (Join-Path $Runtime 'workflow_contract.json'))))
    $raw=Get-SchedulerProperty $Config 'workflow'
    if ($null -ne $raw -and -not (Test-SchedulerObject $raw)) {Stop-Scheduler 'invalid_workflow'}
    $depth=Get-SchedulerProperty $raw 'depth'
    if ($null -eq $depth) {$old=Get-SchedulerProperty $Config 'cb-reasoning';$depth=if ($old -is [bool]) {if ($old) {70}else{30}} else {$workflow.depth.default_value}}
    $depth=ConvertTo-SchedulerInteger $depth ([int]$workflow.depth.minimum) ([int]$workflow.depth.maximum)
    $overrides=Get-SchedulerProperty $raw 'overrides' ([pscustomobject]@{});if ($null -eq $overrides) {$overrides=[pscustomobject]@{}}
    if (-not (Test-SchedulerObject $overrides)) {Stop-Scheduler 'invalid_workflow_overrides'}
    $normalized=[ordered]@{}
    foreach ($key in @(Get-SchedulerKeys $overrides)) {
        $control=@($workflow.controls | Where-Object {$_.id -ceq $key -and $_.enforcement_status -in @('available','implemented','contract_defined')})
        if ($control.Count -ne 1) {Stop-Scheduler 'unknown_workflow_override'}
        $value=Get-SchedulerProperty $overrides $key
        if ($control[0].type -eq 'integer') {$value=ConvertTo-SchedulerInteger $value $control[0].minimum $control[0].maximum}
        elseif ($control[0].type -in @('enum','select')) {if ($value -isnot [string] -or @($control[0].values) -cnotcontains $value) {Stop-Scheduler 'invalid_workflow_override'}}
        else {Stop-Scheduler 'unsupported_workflow_override'}
        $normalized[$key]=$value
    }
    $result.workflow=[ordered]@{depth=$depth;overrides=$normalized}
    $global=Read-SchedulerJson ($script:schedulerUtf8.GetString((Read-SchedulerBytes (Join-Path $Runtime 'global_context_contract.json'))))
    $rawGlobal=Get-SchedulerProperty $Config 'global_context';$mode=$global.default_mode
    if ($rawGlobal -is [string]) {$mode=$rawGlobal} elseif ($null -ne $rawGlobal) {if (-not (Test-SchedulerObject $rawGlobal)) {Stop-Scheduler 'invalid_global_context'};$mode=Get-SchedulerProperty $rawGlobal 'mode' $mode}
    if ($mode -isnot [string] -or @($global.modes.id) -cnotcontains $mode) {Stop-Scheduler 'invalid_global_context'}
    $result.global_context=@{mode=$mode}
    if ((Get-SchedulerKeys $Config) -contains 'evidence-selection-mode') {$mode=Get-SchedulerProperty $Config 'evidence-selection-mode';if ($mode -isnot [string] -or @($workflow.evidence_packet.selection.modes) -cnotcontains $mode) {Stop-Scheduler 'invalid_evidence_mode'};$result['evidence-selection-mode']=$mode}
    if ((Get-SchedulerKeys $Config) -contains 'continuity-packet-bytes') {$result['continuity-packet-bytes']=ConvertTo-SchedulerInteger (Get-SchedulerProperty $Config 'continuity-packet-bytes') $workflow.evidence_packet.continuity.minimum_bytes $workflow.evidence_packet.continuity.maximum_bytes}
    return $result
}
function Assert-SchedulerFields($Value,[string[]]$Fields) {if (-not (Test-SchedulerObject $Value)) {Stop-Scheduler 'invalid_payload_object'};foreach ($key in @(Get-SchedulerKeys $Value)) {if ($key -cnotin $Fields) {Stop-Scheduler 'unknown_payload_field'}}}
function Get-SchedulerNow($Now) {if ($null -eq $Now) {return [DateTimeOffset]::UtcNow};try {return [DateTimeOffset]::Parse([string]$Now,[Globalization.CultureInfo]::InvariantCulture)}catch{Stop-Scheduler 'invalid_time'}}
function Get-SchedulerPlanIdentity($Plan) {
    $copy=Copy-SchedulerValue $Plan
    foreach ($key in @('preview_id','created_at','valid_until','receipt_id','receipt_dir')) {Remove-SchedulerProperty $copy $key}
    return Get-SchedulerJsonHash $copy
}
function Prepare-SchedulerTransaction([string]$Root,[string[]]$Repos,$Config,[string]$Runtime,[string]$UserRoot,[bool]$Enable,[string]$Mechanism='windows_task',$Transport=$null,$Now=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    if ($Mechanism -ne 'windows_task') {Stop-Scheduler 'unsupported_mechanism'}
    $Root=Assert-SchedulerPath $Root;$Runtime=Assert-SchedulerPath $Runtime;$UserRoot=Assert-SchedulerPath $UserRoot
    foreach ($path in @($Root,$Runtime,$UserRoot)) {if (-not [IO.Directory]::Exists($path)) {Stop-Scheduler 'directory_unavailable'}}
    if ($Repos.Count -gt 32) {Stop-Scheduler 'too_many_repositories'}
    $selected=@(@(foreach ($repo in $Repos) {$p=Assert-SchedulerPath $repo $Root;if (-not [IO.Directory]::Exists($p)) {Stop-Scheduler 'repository_unavailable'};$p}) | Sort-Object -Unique)
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    if ($identity.uid_or_sid -cnotmatch '^S-1-[0-9-]+$') {Stop-Scheduler 'invalid_user_identity'}
    $before=Get-SchedulerSnapshot $UserRoot $Transport
    $owned=Read-SchedulerOwnership $before $UserRoot $identity
    if ($before.task.exists -and $null -eq $owned) {Stop-Scheduler 'unknown_task_collision'}
    if ($null -ne $owned -and $owned.root -ne $Root) {Stop-Scheduler 'different_owned_scope'}
    $configValue=if($Enable){Resolve-SchedulerConfig $Config $Runtime}else{[ordered]@{}};$sources=Get-SchedulerSourceHashes $Runtime
    $jobs=if($Enable){,@([ordered]@{job_id='autosweep';kind='only_new_deploy';scope=$Root})}else{,@()}
    $seed=[ordered]@{root=$Root;repos=$selected;user_root=$UserRoot;user_identity=$identity;runtime=$Runtime;enable=$Enable;mechanism=$Mechanism;platform='windows';config=$configValue;sources=$sources;jobs=$jobs;before_hash=(Get-SchedulerJsonHash $before)}
    $run=(Get-SchedulerJsonHash $seed).Substring(0,32)
    $manifest=if($Enable){[ordered]@{generated_by='anisguard-scheduler-run-v1';schema_version=1;run_id=$run;root=$Root;repos=$selected;user_root=$UserRoot;user_identity=$identity;runtime=$Runtime;platform='windows';config=$configValue;sources=$sources;jobs=$jobs}}else{$null}
    $time=Get-SchedulerNow $Now
    $plan=[ordered]@{generated_by='anisguard-scheduler-v1';schema_version=1;operation='scheduler_update';platform='windows';root=$Root;repos=$selected;user_root=$UserRoot;user_identity=$identity;runtime=$Runtime;enable=$Enable;mechanism=$Mechanism;config=$configValue;sources=$sources;manifest=$manifest;run_id=$run;before=$before;before_hash=(Get-SchedulerJsonHash $before);created_at=$time.ToUniversalTime().ToString('o');valid_until=$time.AddSeconds($script:schedulerLifetimeSeconds).ToUniversalTime().ToString('o');identity_serialization='powershell_sorted_json_utf8_lf_v1'}
    $plan.receipt_id=[Guid]::NewGuid().ToString('N')
    $plan.receipt_dir=Join-Path (Get-SchedulerStore $UserRoot) ('receipts/'+$plan.receipt_id)
    $plan.preview_id=Get-SchedulerPlanIdentity $plan
    return $plan
}
function Get-SchedulerMaintenanceHealth {
    # The Windows manifest admits only autosweep; never imply a librarian task.
    return @{schema_version=1;mode='report_only';supported=$false;reason='windows_scheduler_has_no_librarian_job';planned=$false;registered=$false;repo_scope=$null;schedule=@{mechanism=$null;expression=$null;timezone='scheduler_environment_not_observed';last_run=$null;next_run=$null;run_history_observed=$false};candidate_changes=$null;failures=$null;report_command=$null;reversal=@{report_changes_memory=$false;schedule_requires_reviewed_receipt=$true;already_executed_jobs_reversible=$false}}
}
function Get-SchedulerPublicPreview($Plan) {
    $store=Get-SchedulerStore $Plan.user_root
    $manifestPath=if($Plan.enable){Join-Path $store ('runs/'+$Plan.run_id+'/manifest.json')}else{$null}
    $jobs=@(if($Plan.enable){foreach($job in $Plan.manifest.jobs){[ordered]@{job_id=$job.job_id;kind=$job.kind;scope=$job.scope;command=@('powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',(Join-Path $Plan.runtime 'scripts/scheduler_transaction.ps1'),'-RunManifest',$manifestPath,'-JobId',$job.job_id);command_form='fixed_adapter_equivalent_argv'}}})
    $task=$Plan.before.task
    $prior=@{task=@{task_name=$script:schedulerTaskName;task_path='\AnisGuard Auto-Shield';exists=[bool]$task.exists;binding_sha256=(Get-SchedulerTaskBindingHash $task);xml_sha256=$(if($task.exists){Get-SchedulerHash ($script:schedulerUtf8.GetBytes($task.xml))}else{$null});security_sha256=$(if($task.exists){Get-SchedulerHash ($script:schedulerUtf8.GetBytes($task.sddl))}else{$null});complete_security_required=$true};ownership=@{path=(Join-Path $store 'ownership.json');sha256=$Plan.before.ownership.sha256};enabled=[bool]$task.enabled;active=($task.state -eq 4 -or $task.instances -gt 0);running=($task.state -eq 4 -or $task.instances -gt 0);instances=[int]$task.instances;unrelated_tasks_disclosed=$false}
    return [ordered]@{success=$true;schema_version=1;preview_id=$Plan.preview_id;valid_until=$Plan.valid_until;platform='windows';mechanism='windows_task';root=$Plan.root;repos=$Plan.repos;user_root=$Plan.user_root;user_identity=$Plan.user_identity;enable=$Plan.enable;enabled=$Plan.enable;config=$Plan.config;source_hashes=$Plan.sources;sources=$Plan.sources;before_hash=$Plan.before_hash;run_id=$Plan.run_id;manifest_path=$manifestPath;recovery_root=(Join-Path $store 'receipts');receipt_root=(Join-Path $store 'receipts');receipt_dir=$Plan.receipt_dir;jobs=$jobs;prior_schedule=$prior;maintenance=(Get-SchedulerMaintenanceHealth);saved_settings_consumed=$Plan.enable;project_discovery=@{kind='only_new_parent_discovery';root=$Plan.root;includes_future_projects=$true;immediate_deployment_repos=$Plan.repos};policy='reviewed_settings_snapshot_until_explicit_apply';is_memory_tier=$false;side_effects='none_preview_only';scope='current user; only-new parent sweep';external_writer_cas=$false;already_executed_jobs_reversible=$false;schedule=@{task_name=$script:schedulerTaskName;start_boundary='2000-01-01T00:00:00';calendar_days_interval=1;repetition_interval='PT1H';repetition_duration='P1D';start_when_available=$false;creation_disabled=$true;logon='current_user_interactive_token'};limits=@('Settings remain frozen until explicit apply.','Registration is disabled before verification; enabling may coincide with a normal due hour.','Complete prior task XML, owner/group/DACL/SACL and enabled state are required for restoration.','No reversal of sweeps already executed.','Real Windows timing and permissions require acceptance.');prior_state_redacted=$true;running_client_verified=$false}
}
function Preflight-SchedulerTransaction($Plan,[string]$ExpectedId,$CurrentConfig=$null,$Transport=$null,$Now=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    Assert-SchedulerFields $Plan @('generated_by','schema_version','operation','platform','root','repos','user_root','user_identity','runtime','enable','mechanism','config','sources','manifest','run_id','before','before_hash','created_at','valid_until','identity_serialization','receipt_id','receipt_dir','preview_id')
    if ($Plan.repos -isnot [Array] -or $Plan.repos.Count -gt 32) {Stop-Scheduler 'invalid_plan_repositories'}
    if ($Plan.generated_by -ne 'anisguard-scheduler-v1' -or $Plan.schema_version -ne 1 -or $Plan.operation -ne 'scheduler_update' -or $Plan.platform -ne 'windows' -or $Plan.mechanism -ne 'windows_task' -or $Plan.enable -isnot [bool] -or $Plan.run_id -cnotmatch '^[a-f0-9]{32}$') {Stop-Scheduler 'invalid_plan'}
    if ($ExpectedId -cnotmatch '^[a-f0-9]{64}$' -or $ExpectedId -ne $Plan.preview_id -or (Get-SchedulerPlanIdentity $Plan) -ne $ExpectedId) {Stop-Scheduler 'preview_id_mismatch'}
    $time=Get-SchedulerNow $Now;$created=Get-SchedulerNow $Plan.created_at;$until=Get-SchedulerNow $Plan.valid_until
    if ($until -ne $created.AddSeconds($script:schedulerLifetimeSeconds) -or $time -lt $created -or $time -ge $until) {Stop-Scheduler 'preview_expired'}
    if ($Plan.receipt_id -cnotmatch '^[a-f0-9]{32}$' -or $Plan.receipt_dir -ne (Join-Path (Get-SchedulerStore $Plan.user_root) ('receipts/'+$Plan.receipt_id))) {Stop-Scheduler 'invalid_planned_receipt'}
    foreach ($path in @($Plan.root,$Plan.runtime,$Plan.user_root)) {[void](Assert-SchedulerPath $path);if (-not [IO.Directory]::Exists($path)) {Stop-Scheduler 'directory_unavailable'}}
    foreach ($repo in $Plan.repos) {[void](Assert-SchedulerPath $repo $Plan.root)}
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    if ((Get-SchedulerJsonHash $identity) -ne (Get-SchedulerJsonHash $Plan.user_identity)) {Stop-Scheduler 'user_identity_drift'}
    if ((Get-SchedulerJsonHash (Get-SchedulerSourceHashes $Plan.runtime)) -ne (Get-SchedulerJsonHash $Plan.sources)) {Stop-Scheduler 'source_drift'}
    if ($Plan.enable) {
        if ((Get-SchedulerJsonHash (Resolve-SchedulerConfig $Plan.config $Plan.runtime)) -ne (Get-SchedulerJsonHash $Plan.config)) {Stop-Scheduler 'config_payload_mismatch'}
        if ($null -ne $CurrentConfig -and (Get-SchedulerJsonHash (Resolve-SchedulerConfig $CurrentConfig $Plan.runtime)) -ne (Get-SchedulerJsonHash $Plan.config)) {Stop-Scheduler 'consumed_config_drift'}
    } elseif ($null -ne $Plan.manifest -or -not (Test-SchedulerObject $Plan.config) -or @(Get-SchedulerKeys $Plan.config).Count) {Stop-Scheduler 'invalid_disable_payload'}
    $current=Get-SchedulerSnapshot $Plan.user_root $Transport
    if ((Get-SchedulerJsonHash $current) -ne $Plan.before_hash -or (Get-SchedulerJsonHash $Plan.before) -ne $Plan.before_hash) {Stop-Scheduler 'scheduler_state_drift'}
    $owner=Read-SchedulerOwnership $current $Plan.user_root $identity
    if ($current.task.exists -and $null -eq $owner) {Stop-Scheduler 'unknown_task_collision'}
    if ($Plan.enable) {
        $manifest=$Plan.manifest
        Assert-SchedulerFields $manifest @('generated_by','schema_version','run_id','root','repos','user_root','user_identity','runtime','platform','config','sources','jobs')
        foreach ($job in $manifest.jobs) {Assert-SchedulerFields $job @('job_id','kind','scope')}
        if ($manifest.generated_by -ne 'anisguard-scheduler-run-v1' -or $manifest.schema_version -ne 1 -or $manifest.run_id -ne $Plan.run_id -or $manifest.root -ne $Plan.root -or $manifest.runtime -ne $Plan.runtime -or $manifest.user_root -ne $Plan.user_root -or (Get-SchedulerJsonHash $manifest.config) -ne (Get-SchedulerJsonHash $Plan.config) -or (Get-SchedulerJsonHash $manifest.sources) -ne (Get-SchedulerJsonHash $Plan.sources) -or (Get-SchedulerJsonHash $manifest.repos) -ne (Get-SchedulerJsonHash $Plan.repos) -or (Get-SchedulerJsonHash $manifest.user_identity) -ne (Get-SchedulerJsonHash $Plan.user_identity) -or $manifest.platform -ne 'windows' -or @($manifest.jobs).Count -ne 1 -or $manifest.jobs[0].job_id -ne 'autosweep' -or $manifest.jobs[0].kind -ne 'only_new_deploy' -or $manifest.jobs[0].scope -ne $Plan.root) {Stop-Scheduler 'manifest_payload_mismatch'}
    }
    return @{success=$true;preview_id=$ExpectedId;read_only=$true;config_current_observed=($Plan.enable -and $null -ne $CurrentConfig)}
}
function Enter-SchedulerLock([string]$Store,[string]$Sid) {
    New-SchedulerPrivateDirectory $Store $Sid
    $path=Join-Path $Store 'lock';[void](Assert-SchedulerPath $path $Store)
    $token=[Guid]::NewGuid().ToString('N');$bytes=$script:schedulerUtf8.GetBytes($token)
    try {$stream=New-Object IO.FileStream($path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None);try{$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}}catch{Stop-Scheduler 'scheduler_lock_held'}
    return @{path=$path;hash=(Get-SchedulerHash $bytes)}
}
function Exit-SchedulerLock($Lock) {if ((Get-SchedulerHash (Read-SchedulerBytes $Lock.path)) -ne $Lock.hash) {Stop-Scheduler 'scheduler_lock_changed'};[IO.File]::Delete($Lock.path)}
function New-SchedulerTaskXml($Plan,[string]$ManifestPath) {
    $sid=[Security.SecurityElement]::Escape([string]$Plan.user_identity.uid_or_sid)
    $code="& '"+(Join-Path $Plan.runtime 'scripts/scheduler_transaction.ps1').Replace("'","''")+"' -RunManifest '"+$ManifestPath.Replace("'","''")+"' -JobId 'autosweep'"
    $arguments='-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand '+[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code))
    $escaped=[Security.SecurityElement]::Escape($arguments)
    return '<?xml version="1.0" encoding="UTF-16"?><Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"><RegistrationInfo><Description>AnisGuard reviewed scheduler run '+$Plan.manifest.run_id+'</Description></RegistrationInfo><Triggers><CalendarTrigger><Enabled>true</Enabled><StartBoundary>2000-01-01T00:00:00</StartBoundary><Repetition><Interval>PT1H</Interval><Duration>P1D</Duration><StopAtDurationEnd>false</StopAtDurationEnd></Repetition><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers><Principals><Principal id="Author"><UserId>'+$sid+'</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals><Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>false</StartWhenAvailable><Enabled>false</Enabled></Settings><Actions Context="Author"><Exec><Command>powershell.exe</Command><Arguments>'+$escaped+'</Arguments></Exec></Actions></Task>'
}
function Assert-SchedulerRegisteredDefinition([string]$Text,$Plan,[string]$ManifestPath) {
    $xml=ConvertTo-SchedulerXml $Text;$expected=ConvertTo-SchedulerXml (New-SchedulerTaskXml $Plan $ManifestPath)
    $triggers=$xml.SelectNodes('/*[local-name()="Task"]/*[local-name()="Triggers"]/*')
    $actions=$xml.SelectNodes('/*[local-name()="Task"]/*[local-name()="Actions"]/*')
    if ($triggers.Count -ne 1 -or $triggers[0].LocalName -ne 'CalendarTrigger' -or $actions.Count -ne 1 -or $actions[0].LocalName -ne 'Exec') {Stop-Scheduler 'registered_definition_unverified'}
    $paths=@('Triggers/CalendarTrigger/Enabled','Triggers/CalendarTrigger/StartBoundary','Triggers/CalendarTrigger/Repetition/Interval','Triggers/CalendarTrigger/Repetition/Duration','Triggers/CalendarTrigger/Repetition/StopAtDurationEnd','Triggers/CalendarTrigger/ScheduleByDay/DaysInterval','Settings/MultipleInstancesPolicy','Settings/StartWhenAvailable','Settings/Enabled','Actions/Exec/Command','Actions/Exec/Arguments')
    foreach ($path in $paths) {
        $xpath='/*[local-name()="Task"]'+(@(foreach($part in $path.Split('/')){'/*[local-name()="'+$part+'"]'}) -join '')
        $observed=$xml.SelectNodes($xpath);$wanted=$expected.SelectSingleNode($xpath)
        if ($observed.Count -ne 1 -or $observed[0].InnerText -cne $wanted.InnerText) {Stop-Scheduler 'registered_definition_unverified'}
    }
    if ($triggers[0].SelectNodes('*[local-name()="EndBoundary"]').Count -or $triggers[0].SelectNodes('*[local-name()="RandomDelay" and text()!="PT0S"]').Count -or $actions[0].SelectNodes('*[local-name()="WorkingDirectory" and string-length(text())>0]').Count) {Stop-Scheduler 'registered_definition_unverified'}
}
function Save-SchedulerReceipt([string]$Directory,$Receipt) {Write-SchedulerAtomic (Join-Path $Directory 'receipt.json') (ConvertTo-SchedulerBytes $Receipt)}
function Save-SchedulerObservation([string]$Directory,$Receipt,[string]$UserRoot,$Transport,$Observed=$null) {
    $state=if($null -eq $Observed){Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning}else{$Observed}
    if ($null -eq $Observed) {$expected=if($null -ne $Receipt.post_hash){$Receipt.post_hash}else{$Receipt.before_hash};if((Get-SchedulerJsonHash $state) -ne $expected){$Receipt.recovery_state_owned=$false;$Receipt.drift_refused=$true}}
    $bytes=ConvertTo-SchedulerBytes $state;Write-SchedulerAtomic (Join-Path $Directory 'after.json') $bytes
    $Receipt.payload_hashes.'after.json'=Get-SchedulerHash $bytes;$Receipt.post_hash=Get-SchedulerJsonHash $state
    return $state
}
function Assert-SchedulerOwnershipPreserved($Before,$After) {
    if ((Get-SchedulerJsonHash $Before.ownership) -ne (Get-SchedulerJsonHash $After.ownership)) {Stop-Scheduler 'step_transition_unverified'}
}
function Assert-SchedulerTaskPreserved($Before,$After) {
    if ((Get-SchedulerJsonHash $Before.task) -ne (Get-SchedulerJsonHash $After.task)) {Stop-Scheduler 'step_transition_unverified'}
}
function Assert-SchedulerEnabledTransition($Before,$After,[bool]$Enabled) {
    Assert-SchedulerOwnershipPreserved $Before $After
    if (-not $After.task.exists -or $After.task.enabled -ne $Enabled -or (Get-SchedulerTaskBindingHash $Before.task) -ne (Get-SchedulerTaskBindingHash $After.task) -or ($Enabled -and $After.task.state -notin @(3,4)) -or (-not $Enabled -and ($After.task.state -ne 1 -or $After.task.instances -ne 0))) {Stop-Scheduler 'step_transition_unverified'}
}
function Assert-SchedulerRemovedTransition($Before,$After) {
    Assert-SchedulerOwnershipPreserved $Before $After
    if ($After.task.exists -or $After.task.enabled -or $After.task.state -ne 0 -or $After.task.instances -ne 0) {Stop-Scheduler 'step_transition_unverified'}
}
function Assert-SchedulerOwnershipTransition($Before,$After,$Expected) {
    Assert-SchedulerTaskPreserved $Before $After
    if ((Get-SchedulerJsonHash $After.ownership) -ne (Get-SchedulerJsonHash $Expected)) {Stop-Scheduler 'step_transition_unverified'}
}
function Get-SchedulerExpectedFile([byte[]]$Bytes) {
    return @{exists=($null -ne $Bytes);base64=$(if($null -ne $Bytes){[Convert]::ToBase64String($Bytes)}else{$null});sha256=$(if($null -ne $Bytes){Get-SchedulerHash $Bytes}else{$null});readonly=$false}
}
function Invoke-SchedulerStep([string]$Directory,$Receipt,[string]$Operation,[scriptblock]$Action,[string]$UserRoot,$Transport,[scriptblock]$Verify) {
    $current=Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning
    $currentHash=Get-SchedulerJsonHash $current;$expectedHash=if($null -ne $Receipt.post_hash){$Receipt.post_hash}else{$Receipt.before_hash}
    $step=[ordered]@{operation=$Operation;state='pending';before_hash=$currentHash;after_hash=$null;error=$null}
    $Receipt.steps+=@($step);Save-SchedulerReceipt $Directory $Receipt
    if (-not $Receipt.recovery_state_owned -or $currentHash -ne $expectedHash) {
        $Receipt.recovery_state_owned=$false;$Receipt.drift_refused=$true;$step.state='failed';$step.error='scheduler_state_drift'
        $null=Save-SchedulerObservation $Directory $Receipt $UserRoot $Transport $current
        $step.after_hash=$currentHash;Save-SchedulerReceipt $Directory $Receipt;Stop-Scheduler 'scheduler_state_drift'
    }
    if ($null -eq $Verify) {Stop-Scheduler 'step_verifier_required'}
    try {
        $immediate=Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning
        if ((Get-SchedulerJsonHash $immediate) -ne $currentHash) {$Receipt.recovery_state_owned=$false;$Receipt.drift_refused=$true;Stop-Scheduler 'scheduler_state_drift'}
        & $Action
        $after=Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning
        try {& $Verify $current $after} catch {$Receipt.recovery_state_owned=$false;throw}
        $null=Save-SchedulerObservation $Directory $Receipt $UserRoot $Transport $after
        $step.after_hash=Get-SchedulerJsonHash $after;$step.state='applied'
    } catch {
        $step.state='failed';$step.error='operation_failed'
        try {
            $after=Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning
            if ($Receipt.recovery_state_owned -and (Get-SchedulerJsonHash $after) -ne $currentHash) {try {& $Verify $current $after} catch {$Receipt.recovery_state_owned=$false}}
            $null=Save-SchedulerObservation $Directory $Receipt $UserRoot $Transport $after;$step.after_hash=Get-SchedulerJsonHash $after
        } catch {$Receipt.post_hash=$null;$Receipt.payload_hashes.'after.json'=$null;$Receipt.recovery_state_owned=$false}
        throw
    } finally {Save-SchedulerReceipt $Directory $Receipt}
}
function Assert-SchedulerRunFile([string]$Path,[byte[]]$Bytes) {
    $before=Read-SchedulerBytes $Path
    if ($null -ne $before -and (Get-SchedulerHash $before) -ne (Get-SchedulerHash $Bytes)) {Stop-Scheduler 'run_payload_collision'}
    if ($null -eq $before) {Write-SchedulerAtomic $Path $Bytes}
}
function Apply-SchedulerTransaction($Plan,[string]$ExpectedId,$Transport=$null,$Now=$null,$CurrentConfig=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    $null=Preflight-SchedulerTransaction $Plan $ExpectedId $CurrentConfig $Transport $Now
    if (-not $Plan.enable -and -not $Plan.before.task.exists -and -not $Plan.before.ownership.exists) {return @{success=$true;no_change=$true;state='unchanged';receipt_dir=$null;scheduler_applied=$false;files_applied=$false;real_os_acceptance=$false;already_executed_jobs_reversible=$false;registered=$false;enabled=$false;running=$false;source_only=$true}}
    $store=Get-SchedulerStore $Plan.user_root;$lock=Enter-SchedulerLock $store $Plan.user_identity.uid_or_sid;$directory=$null;$receipt=$null
    try {
        $null=Preflight-SchedulerTransaction $Plan $ExpectedId $CurrentConfig $Transport $Now
        $priorOwner=Read-SchedulerOwnership $Plan.before $Plan.user_root $Plan.user_identity
        $runDir=if($Plan.enable){Join-Path $store ('runs/'+$Plan.run_id)}else{$null};$receiptRoot=Join-Path $store 'receipts'
        if ($Plan.enable) {New-SchedulerPrivateDirectory (Join-Path $store 'runs') $Plan.user_identity.uid_or_sid;New-SchedulerPrivateDirectory $runDir $Plan.user_identity.uid_or_sid}
        New-SchedulerPrivateDirectory $receiptRoot $Plan.user_identity.uid_or_sid
        $directory=$Plan.receipt_dir
        if (Test-Path -LiteralPath $directory) {Stop-Scheduler 'planned_receipt_already_used'}
        New-SchedulerPrivateDirectory $directory $Plan.user_identity.uid_or_sid
        $beforeBytes=ConvertTo-SchedulerBytes $Plan.before;Write-SchedulerAtomic (Join-Path $directory 'before.json') $beforeBytes
        $receipt=[ordered]@{generated_by='anisguard-scheduler-receipt-v1';schema_version=1;operation='scheduler_update';root=$Plan.root;repos=$Plan.repos;user_root=$Plan.user_root;user_identity=$Plan.user_identity;platform='windows';mechanism='windows_task';preview_id=$ExpectedId;run_id=$(if($Plan.enable){$Plan.run_id}else{$priorOwner.run_id});state='pending';before_hash=$Plan.before_hash;post_hash=$null;payload_hashes=@{'before.json'=(Get-SchedulerHash $beforeBytes);'after.json'=$null;'displaced.json'=$null};recovery_state_owned=$true;drift_refused=$false;steps=@();created_at=(Get-SchedulerNow $Now).ToUniversalTime().ToString('o');error=$null}
        Save-SchedulerReceipt $directory $receipt
        if ($Plan.enable) {
            Assert-SchedulerRunFile (Join-Path $runDir 'manifest.json') (ConvertTo-SchedulerBytes $Plan.manifest)
            Assert-SchedulerRunFile (Join-Path $runDir 'workflow.json') (ConvertTo-SchedulerBytes $Plan.config)
            $xml=New-SchedulerTaskXml $Plan (Join-Path $runDir 'manifest.json')
            $sddl=if ($Plan.before.task.exists) {$Plan.before.task.sddl} else {'O:'+$Plan.user_identity.uid_or_sid+'G:'+$Plan.user_identity.uid_or_sid+'D:P(A;;FA;;;'+$Plan.user_identity.uid_or_sid+')(A;;FA;;;SY)'}
            Invoke-SchedulerStep $directory $receipt 'register_disabled' { $null=Invoke-SchedulerTransport $Transport 'register' @($script:schedulerTaskName,$xml,$sddl,[bool]$Plan.before.task.exists) } $Plan.user_root $Transport {param($a,$b);Assert-SchedulerOwnershipPreserved $a $b;Assert-SchedulerTaskRecoverable $b.task $Plan.user_identity.uid_or_sid;if($b.task.enabled -or $b.task.sddl -ne $sddl){Stop-Scheduler 'step_transition_unverified'};Assert-SchedulerRegisteredDefinition $b.task.xml $Plan (Join-Path $runDir 'manifest.json')}
            Invoke-SchedulerStep $directory $receipt 'restore_security' { $null=Invoke-SchedulerTransport $Transport 'set_security' @($script:schedulerTaskName,$sddl) } $Plan.user_root $Transport {param($a,$b);Assert-SchedulerOwnershipPreserved $a $b;Assert-SchedulerTaskPreserved $a $b}
            $registered=Get-SchedulerSnapshot $Plan.user_root $Transport
            if (-not $registered.task.exists -or $registered.task.enabled -or $registered.task.sddl -ne $sddl) {Stop-Scheduler 'registered_state_unverified'}
            Assert-SchedulerRegisteredDefinition $registered.task.xml $Plan (Join-Path $runDir 'manifest.json')
            $ownership=[ordered]@{generated_by='anisguard-scheduler-ownership-v1';schema_version=1;user_root=$Plan.user_root;user_identity=$Plan.user_identity;run_id=$Plan.manifest.run_id;manifest_hash=(Get-SchedulerJsonHash $Plan.manifest);workflow_hash=(Get-SchedulerJsonHash $Plan.config);platform='windows';mechanism='windows_task';root=$Plan.root;runtime=$Plan.runtime;enabled=$true;task_hash=(Get-SchedulerTaskBindingHash $registered.task)}
            $ownership.payload_hash=Get-SchedulerJsonHash $ownership
            Invoke-SchedulerStep $directory $receipt 'write_ownership' {Write-SchedulerAtomic (Join-Path $store 'ownership.json') (ConvertTo-SchedulerBytes $ownership)} $Plan.user_root $Transport {param($a,$b);Assert-SchedulerOwnershipTransition $a $b (Get-SchedulerExpectedFile (ConvertTo-SchedulerBytes $ownership))}
            if ((Get-SchedulerJsonHash (Get-SchedulerSourceHashes $Plan.runtime)) -ne (Get-SchedulerJsonHash $Plan.sources)) {Stop-Scheduler 'source_drift'}
            Invoke-SchedulerStep $directory $receipt 'enable_task' {$null=Invoke-SchedulerTransport $Transport 'set_enabled' @($script:schedulerTaskName,$true)} $Plan.user_root $Transport {param($a,$b);Assert-SchedulerEnabledTransition $a $b $true}
        } else {
            if ($Plan.before.task.exists) {Invoke-SchedulerStep $directory $receipt 'remove_task' {$null=Invoke-SchedulerTransport $Transport 'remove' @($script:schedulerTaskName)} $Plan.user_root $Transport {param($a,$b);Assert-SchedulerRemovedTransition $a $b}}
            $ownership=Copy-SchedulerValue $priorOwner;$ownership.enabled=$false;$ownership.task_hash=Get-SchedulerTaskBindingHash @{exists=$false}
            Remove-SchedulerProperty $ownership 'payload_hash';$ownership.payload_hash=Get-SchedulerJsonHash $ownership
            Invoke-SchedulerStep $directory $receipt 'write_ownership' {Write-SchedulerAtomic (Join-Path $store 'ownership.json') (ConvertTo-SchedulerBytes $ownership)} $Plan.user_root $Transport {param($a,$b);Assert-SchedulerOwnershipTransition $a $b (Get-SchedulerExpectedFile (ConvertTo-SchedulerBytes $ownership))}
        }
        $post=Save-SchedulerObservation $directory $receipt $Plan.user_root $Transport
        if (-not $receipt.recovery_state_owned) {Stop-Scheduler 'scheduler_state_drift'}
        $null=Read-SchedulerOwnership $post $Plan.user_root $Plan.user_identity
        if ([bool]$post.task.exists -ne $Plan.enable -or [bool]$post.task.enabled -ne $Plan.enable) {Stop-Scheduler 'post_state_unverified'}
        $receipt.state='applied';Save-SchedulerReceipt $directory $receipt
        return @{success=$true;state='applied';scheduler_applied=$true;files_applied=$false;real_os_acceptance=$false;already_executed_jobs_reversible=$false;receipt_dir=$directory;registered=[bool]$post.task.exists;enabled=[bool]$post.task.enabled;running=($post.task.state -eq 4);run_id=$receipt.run_id;executed_jobs_reversed=$false}
    } catch {
        if ($null -ne $receipt) {$receipt.state='failed';$receipt.error='apply_failed';try{$null=Save-SchedulerObservation $directory $receipt $Plan.user_root $Transport}catch{$receipt.post_hash=$null;$receipt.payload_hashes.'after.json'=$null};Save-SchedulerReceipt $directory $receipt}
        if ($null -ne $receipt) {return @{success=$false;state='failed';outcome='apply_failed';receipt_dir=$directory;error='apply_failed';recovery_requires_inspection=($null -eq $receipt.post_hash -or -not $receipt.recovery_state_owned)}}
        throw
    } finally {Exit-SchedulerLock $lock}
}
function Reverse-SchedulerTransaction([string]$Root,[string]$ReceiptDir,[string]$ExpectedId='',[string]$UserRoot,$Transport=$null,$Now=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    $Root=Assert-SchedulerPath $Root;$UserRoot=Assert-SchedulerPath $UserRoot;$store=Get-SchedulerStore $UserRoot
    $ReceiptDir=Assert-SchedulerPath $ReceiptDir (Join-Path $store 'receipts')
    if ([IO.Path]::GetFileName($ReceiptDir) -cnotmatch '^[a-f0-9]{32}$' -or [IO.Path]::GetDirectoryName($ReceiptDir) -ne (Join-Path $store 'receipts')) {Stop-Scheduler 'invalid_receipt_path'}
    $receipt=Read-SchedulerJson ($script:schedulerUtf8.GetString((Read-SchedulerBytes (Join-Path $ReceiptDir 'receipt.json'))))
    if ($receipt.generated_by -ne 'anisguard-scheduler-receipt-v1' -or $receipt.schema_version -ne 1 -or $receipt.operation -ne 'scheduler_update' -or $receipt.root -ne $Root -or $receipt.user_root -ne $UserRoot -or $receipt.platform -ne 'windows' -or $receipt.mechanism -ne 'windows_task' -or $receipt.state -notin @('pending','applied','failed','reversing','reverse_failed')) {Stop-Scheduler 'receipt_not_reversible'}
    if ($receipt.recovery_state_owned -ne $true -or $receipt.drift_refused -eq $true) {Stop-Scheduler 'recovery_state_requires_inspection'}
    $identity=Invoke-SchedulerTransport $Transport 'identity';if ((Get-SchedulerJsonHash $identity) -ne (Get-SchedulerJsonHash $receipt.user_identity)) {Stop-Scheduler 'user_identity_drift'}
    $beforeBytes=Read-SchedulerBytes (Join-Path $ReceiptDir 'before.json');$afterBytes=Read-SchedulerBytes (Join-Path $ReceiptDir 'after.json')
    if ($null -eq $beforeBytes -or $null -eq $afterBytes -or (Get-SchedulerHash $beforeBytes) -ne $receipt.payload_hashes.'before.json' -or (Get-SchedulerHash $afterBytes) -ne $receipt.payload_hashes.'after.json') {Stop-Scheduler 'recovery_payload_mismatch'}
    $before=Read-SchedulerJson ($script:schedulerUtf8.GetString($beforeBytes));$after=Read-SchedulerJson ($script:schedulerUtf8.GetString($afterBytes))
    if ((Get-SchedulerJsonHash $before) -ne $receipt.before_hash -or (Get-SchedulerJsonHash $after) -ne $receipt.post_hash) {Stop-Scheduler 'recovery_hash_mismatch'}
    Assert-SchedulerTaskRecoverable $before.task $identity.uid_or_sid
    $current=Get-SchedulerSnapshot $UserRoot $Transport
    if ((Get-SchedulerJsonHash $current) -ne $receipt.post_hash) {Stop-Scheduler 'reverse_state_drift'}
    $id=Get-SchedulerJsonHash @{receipt=$receipt;current_state_hash=(Get-SchedulerJsonHash $current)}
    $priorOwner=Read-SchedulerOwnership $before $UserRoot $identity
    if ($before.task.exists -and ($null -eq $priorOwner -or $priorOwner.root -ne $Root)) {Stop-Scheduler 'prior_ownership_unverified'}
    $taskRestore=@{task_name=$script:schedulerTaskName;task_path='\AnisGuard Auto-Shield';exists=[bool]$before.task.exists;binding_sha256=(Get-SchedulerTaskBindingHash $before.task);xml_sha256=$(if($before.task.exists){Get-SchedulerHash ($script:schedulerUtf8.GetBytes($before.task.xml))}else{$null});security_sha256=$(if($before.task.exists){Get-SchedulerHash ($script:schedulerUtf8.GetBytes($before.task.sddl))}else{$null});complete_security_required=$true;prior_enabled=[bool]$before.task.enabled;prior_running=($before.task.state -eq 4);prior_instances=[int]$before.task.instances;command=$(if($null -ne $priorOwner){@{executable='powershell.exe';adapter=(Join-Path $priorOwner.runtime 'scripts/scheduler_transaction.ps1');manifest_path=(Join-Path $store ('runs/'+$priorOwner.run_id+'/manifest.json'));job_id='autosweep'}}else{$null})}
    $result=@{success=$true;preview_id=$id;receipt_dir=$ReceiptDir;root=$Root;reversed=$false;prior_state_redacted=$true;executed_jobs_reversed=$false;restoration=@{task=$taskRestore;ownership=@{path=(Join-Path $store 'ownership.json');exists=[bool]$before.ownership.exists;sha256=$before.ownership.sha256};whole_state_drift_required=$true;unrelated_tasks_disclosed=$false}}
    if ([string]::IsNullOrEmpty($ExpectedId)) {return $result}
    if ($ExpectedId -ne $id) {Stop-Scheduler 'reverse_preview_id_mismatch'}
    $lock=Enter-SchedulerLock $store $identity.uid_or_sid
    try {
        $live=Get-SchedulerSnapshot $UserRoot $Transport
        $receiptBytes=Read-SchedulerBytes (Join-Path $ReceiptDir 'receipt.json')
        if ((Get-SchedulerJsonHash $live) -ne $receipt.post_hash -or (Get-SchedulerJsonHash (Read-SchedulerJson ($script:schedulerUtf8.GetString($receiptBytes)))) -ne (Get-SchedulerJsonHash $receipt)) {Stop-Scheduler 'reverse_state_drift'}
        $history=@();$oldDisplaced=Read-SchedulerBytes (Join-Path $ReceiptDir 'displaced.json')
        if ($null -ne $oldDisplaced) {if ((Get-SchedulerHash $oldDisplaced) -ne $receipt.payload_hashes.'displaced.json') {Stop-Scheduler 'recovery_payload_mismatch'};$previous=Read-SchedulerJson ($script:schedulerUtf8.GetString($oldDisplaced));$history=@($previous.snapshots)}
        if ($history.Count -ge 32) {Stop-Scheduler 'reverse_history_limit'}
        $displaced=ConvertTo-SchedulerBytes @{snapshots=@($history)+@($live)};Write-SchedulerAtomic (Join-Path $ReceiptDir 'displaced.json') $displaced
        $receipt.payload_hashes.'displaced.json'=Get-SchedulerHash $displaced;$receipt.state='reversing';Save-SchedulerReceipt $ReceiptDir $receipt
        if ($before.task.exists) {
            Invoke-SchedulerStep $ReceiptDir $receipt 'restore_prior_task' {$null=Invoke-SchedulerTransport $Transport 'register' @($script:schedulerTaskName,$before.task.xml,$before.task.sddl,[bool]$live.task.exists)} $UserRoot $Transport {param($a,$b);Assert-SchedulerOwnershipPreserved $a $b;Assert-SchedulerTaskRecoverable $b.task $identity.uid_or_sid;if($b.task.enabled -or (Get-SchedulerTaskBindingHash $b.task) -ne (Get-SchedulerTaskBindingHash $before.task)){Stop-Scheduler 'step_transition_unverified'}}
            Invoke-SchedulerStep $ReceiptDir $receipt 'restore_security' {$null=Invoke-SchedulerTransport $Transport 'set_security' @($script:schedulerTaskName,$before.task.sddl)} $UserRoot $Transport {param($a,$b);Assert-SchedulerOwnershipPreserved $a $b;Assert-SchedulerTaskPreserved $a $b}
            $disabledPrior=Get-SchedulerSnapshot $UserRoot $Transport
            if ($disabledPrior.task.enabled -or (Get-SchedulerTaskBindingHash $disabledPrior.task) -ne (Get-SchedulerTaskBindingHash $before.task)) {Stop-Scheduler 'restored_definition_unverified'}
            Invoke-SchedulerStep $ReceiptDir $receipt 'restore_enabled' {$null=Invoke-SchedulerTransport $Transport 'set_enabled' @($script:schedulerTaskName,[bool]$before.task.enabled)} $UserRoot $Transport {param($a,$b);Assert-SchedulerEnabledTransition $a $b ([bool]$before.task.enabled)}
        } elseif ($live.task.exists) {Invoke-SchedulerStep $ReceiptDir $receipt 'remove_task' {$null=Invoke-SchedulerTransport $Transport 'remove' @($script:schedulerTaskName)} $UserRoot $Transport {param($a,$b);Assert-SchedulerRemovedTransition $a $b}}
        Invoke-SchedulerStep $ReceiptDir $receipt 'restore_prior_ownership' {
            $path=Join-Path $store 'ownership.json'
            if ($before.ownership.exists) {Write-SchedulerAtomic $path ([Convert]::FromBase64String($before.ownership.base64))} elseif ([IO.File]::Exists($path)) {[IO.File]::Delete($path)}
        } $UserRoot $Transport {param($a,$b);Assert-SchedulerOwnershipTransition $a $b $before.ownership}
        $restored=Save-SchedulerObservation $ReceiptDir $receipt $UserRoot $Transport
        if (-not $receipt.recovery_state_owned) {Stop-Scheduler 'scheduler_state_drift'}
        if ((Get-SchedulerJsonHash $restored) -ne $receipt.before_hash) {Stop-Scheduler 'restoration_unverified'}
        $receipt.state='reversed';$receipt.reversed_at=(Get-SchedulerNow $Now).ToUniversalTime().ToString('o');Save-SchedulerReceipt $ReceiptDir $receipt
        $result.reversed=$true;$result.state='reversed';return $result
    } catch {$receipt.state='reverse_failed';$receipt.error='reverse_failed';try{$null=Save-SchedulerObservation $ReceiptDir $receipt $UserRoot $Transport}catch{$receipt.post_hash=$null;$receipt.payload_hashes.'after.json'=$null};Save-SchedulerReceipt $ReceiptDir $receipt;return @{success=$false;state='reverse_failed';outcome='reverse_failed';receipt_dir=$ReceiptDir;error='reverse_failed';recovery_requires_inspection=($null -eq $receipt.post_hash -or -not $receipt.recovery_state_owned)}}
    finally {Exit-SchedulerLock $lock}
}
function Get-SchedulerInspection([string]$UserRoot,$Transport=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    $UserRoot=Assert-SchedulerPath $UserRoot;$identity=Invoke-SchedulerTransport $Transport 'identity';$snapshot=Get-SchedulerSnapshot $UserRoot $Transport -AllowRunning
    $owned=$false;$reason=$null;try {$owner=Read-SchedulerOwnership $snapshot $UserRoot $identity;$owned=$null -ne $owner}catch{$reason='ownership_unverified'}
    return @{success=$true;platform='windows';mechanism='windows_task';state=$(if($owned){'owned'}elseif($snapshot.task.exists){'unmanaged_collision'}else{'not_registered'});registered=[bool]$snapshot.task.exists;enabled=[bool]$snapshot.task.enabled;running=($snapshot.task.state -eq 4 -or $snapshot.task.instances -gt 0);ownership_verified=$owned;reason=$reason;run_id=$(if($owned){$owner.run_id}else{$null});maintenance=(Get-SchedulerMaintenanceHealth);saved_choice_observed=$false;recovered=$false;read_only=$true;client_loaded=$false}
}
function Invoke-SchedulerRunManifest([string]$Path,[string]$JobId,$Transport=$null) {
    if ($null -eq $Transport) {$Transport=New-SchedulerComTransport}
    $Path=Assert-SchedulerPath $Path;$bytes=Read-SchedulerBytes $Path;$manifest=Read-SchedulerJson ($script:schedulerUtf8.GetString($bytes))
    Assert-SchedulerFields $manifest @('generated_by','schema_version','run_id','root','repos','user_root','user_identity','runtime','platform','config','sources','jobs')
    foreach ($job in $manifest.jobs) {Assert-SchedulerFields $job @('job_id','kind','scope')}
    if ($manifest.generated_by -ne 'anisguard-scheduler-run-v1' -or $manifest.schema_version -ne 1 -or $manifest.platform -ne 'windows' -or $manifest.run_id -cnotmatch '^[a-f0-9]{32}$' -or $JobId -ne 'autosweep') {Stop-Scheduler 'invalid_run_manifest'}
    $store=Get-SchedulerStore $manifest.user_root;$runDir=Join-Path $store ('runs/'+$manifest.run_id)
    if ($Path -ne (Join-Path $runDir 'manifest.json')) {Stop-Scheduler 'invalid_run_manifest_path'}
    $identity=Invoke-SchedulerTransport $Transport 'identity'
    $owner=Read-SchedulerJson ($script:schedulerUtf8.GetString((Read-SchedulerBytes (Join-Path $store 'ownership.json'))))
    $live=Get-SchedulerSnapshot $manifest.user_root $Transport -AllowRunning
    $null=Read-SchedulerOwnership $live $manifest.user_root $identity
    if (-not $live.task.exists -or -not $live.task.enabled) {Stop-Scheduler 'run_task_not_enabled'}
    $ownerCopy=Copy-SchedulerValue $owner;$payloadHash=$ownerCopy.payload_hash;Remove-SchedulerProperty $ownerCopy 'payload_hash'
    if ($owner.generated_by -ne 'anisguard-scheduler-ownership-v1' -or $owner.schema_version -ne 1 -or -not $owner.enabled -or $payloadHash -ne (Get-SchedulerJsonHash $ownerCopy) -or $owner.run_id -ne $manifest.run_id -or $owner.manifest_hash -ne (Get-SchedulerHash $bytes) -or $owner.root -ne $manifest.root -or $owner.runtime -ne $manifest.runtime -or $owner.user_root -ne $manifest.user_root -or (Get-SchedulerJsonHash $owner.user_identity) -ne (Get-SchedulerJsonHash $identity) -or $owner.platform -ne 'windows' -or $owner.mechanism -ne 'windows_task' -or (Get-SchedulerJsonHash $identity) -ne (Get-SchedulerJsonHash $manifest.user_identity)) {Stop-Scheduler 'run_ownership_unverified'}
    if ((Get-SchedulerJsonHash (Get-SchedulerSourceHashes $manifest.runtime)) -ne (Get-SchedulerJsonHash $manifest.sources)) {Stop-Scheduler 'source_drift'}
    $config=Resolve-SchedulerConfig $manifest.config $manifest.runtime
    $workflowPath=Join-Path $runDir 'workflow.json';$workflowBytes=Read-SchedulerBytes $workflowPath
    if ($owner.workflow_hash -ne (Get-SchedulerHash $workflowBytes) -or (Get-SchedulerJsonHash (Read-SchedulerJson ($script:schedulerUtf8.GetString($workflowBytes)))) -ne (Get-SchedulerJsonHash $config) -or (Get-SchedulerJsonHash $config) -ne (Get-SchedulerJsonHash $manifest.config) -or @($manifest.jobs).Count -ne 1 -or $manifest.jobs[0].job_id -ne $JobId -or $manifest.jobs[0].kind -ne 'only_new_deploy' -or $manifest.jobs[0].scope -ne $manifest.root) {Stop-Scheduler 'run_payload_mismatch'}
    $arguments=@('-NonInteractive','-OnlyNew','-TargetDirectory',$manifest.root,'-ContextLimitPercent',[string]$config.'slider-context','-WorkflowConfigFile',$workflowPath)
    foreach ($pair in @(@('cb-aiexclude','-DropAiExclude'),@('cb-copilotignore','-DropCopilotIgnore'),@('cb-claudemd','-DropClaudeMd'),@('cb-repomemory','-DeployCognitiveMemory'),@('cb-globalmemory','-EnableGlobalMemory'))) {if (Get-SchedulerProperty $config $pair[0]) {$arguments+=$pair[1]}}
    $deployPath=Resolve-SchedulerScriptPath $manifest.runtime 'Deploy-Shield.ps1'
    $code=Invoke-SchedulerTransport $Transport 'run' @([ordered]@{command=$deployPath;arguments=$arguments;working_directory=$manifest.runtime;user_root=$manifest.user_root})
    if ($code -isnot [int] -or $code -ne 0) {Stop-Scheduler 'scheduled_job_failed'}
    return @{success=$true;job_id='autosweep';run_id=$manifest.run_id;settings_source='reviewed_run_manifest';exit_code=$code}
}
function Write-SchedulerLogChunk($Stream,[byte[]]$Bytes,[ref]$CallBytes) {
    if ($CallBytes.Value+$Bytes.Length -gt 262144) {Stop-Scheduler 'scheduled_diagnostic_output_limit'}
    if ($Stream.Length+$Bytes.Length -gt 8388608) {Stop-Scheduler 'scheduled_diagnostic_log_limit'}
    $Stream.Write($Bytes,0,$Bytes.Length);$CallBytes.Value+=$Bytes.Length
}
function Invoke-SchedulerLoggedProcess($Job,[scriptblock]$StartProcess=$null,[int]$TimeoutSeconds=600) {
    # Fixed existing diagnostic location. Never truncate, rotate or select a caller log.
    $logRoot=Assert-SchedulerPath (Join-Path $Job.user_root '.anisguard') $Job.user_root
    if (-not [IO.Directory]::Exists($logRoot)) {Stop-Scheduler 'scheduled_diagnostic_directory_unavailable'}
    $logPath=Assert-SchedulerPath (Join-Path $logRoot 'autoshield.log') $logRoot
    if ((Test-Path -LiteralPath $logPath) -and (-not [IO.File]::Exists($logPath) -or ((Get-Item -LiteralPath $logPath -Force).Attributes -band [IO.FileAttributes]::ReadOnly))) {Stop-Scheduler 'scheduled_diagnostic_log_unsafe'}
    $stream=New-Object IO.FileStream($logPath,[IO.FileMode]::Append,[IO.FileAccess]::Write,[IO.FileShare]::Read)
    $process=$null;$callBytes=0
    try {
        Write-SchedulerLogChunk $stream ($script:schedulerUtf8.GetBytes("`n[AnisGuard reviewed autosweep "+[DateTimeOffset]::UtcNow.ToString('o')+"]`n")) ([ref]$callBytes)
        $pairs=@();foreach ($value in $Job.arguments) {$pairs+="'"+([string]$value).Replace("'","''")+"'"}
        $code="[Console]::OutputEncoding=New-Object Text.UTF8Encoding(`$false); & '"+$Job.command.Replace("'","''")+"' "+($pairs -join ' ')+"; if (`$LASTEXITCODE) {exit `$LASTEXITCODE}"
        $info=New-Object Diagnostics.ProcessStartInfo;$info.FileName='powershell.exe';$info.Arguments='-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand '+[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code));$info.WorkingDirectory=$Job.working_directory;$info.UseShellExecute=$false;$info.CreateNoWindow=$true
        $info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true;$info.StandardOutputEncoding=$script:schedulerUtf8;$info.StandardErrorEncoding=$script:schedulerUtf8
        $process=if($null -ne $StartProcess){& $StartProcess $info}else{[Diagnostics.Process]::Start($info)}
        if ($null -eq $process) {Stop-Scheduler 'scheduled_process_unavailable'}
        $watch=[Diagnostics.Stopwatch]::StartNew();$exitedAt=$null
        $pipes=@(foreach ($reader in @($process.StandardOutput.BaseStream,$process.StandardError.BaseStream)) {$buffer=New-Object byte[] 4096;@{reader=$reader;buffer=$buffer;pending=$reader.ReadAsync($buffer,0,$buffer.Length);done=$false}})
        while (@($pipes | Where-Object {-not $_.done}).Count) {
            if ($watch.Elapsed.TotalSeconds -gt $TimeoutSeconds) {Stop-Scheduler 'scheduled_job_timeout'}
            if ($process.HasExited -and $null -eq $exitedAt) {$exitedAt=$watch.Elapsed.TotalSeconds}
            if ($null -ne $exitedAt -and $watch.Elapsed.TotalSeconds-$exitedAt -gt 2) {Stop-Scheduler 'scheduled_pipe_not_closed'}
            foreach ($pipe in $pipes) {
                if ($pipe.done -or -not $pipe.pending.IsCompleted) {continue}
                $count=$pipe.pending.GetAwaiter().GetResult()
                if ($count -eq 0) {$pipe.done=$true;continue}
                $bytes=New-Object byte[] $count;[Buffer]::BlockCopy($pipe.buffer,0,$bytes,0,$count)
                Write-SchedulerLogChunk $stream $bytes ([ref]$callBytes)
                $pipe.pending=$pipe.reader.ReadAsync($pipe.buffer,0,$pipe.buffer.Length)
            }
            if (@($pipes | Where-Object {-not $_.done}).Count) {Start-Sleep -Milliseconds 10}
        }
        if (-not $process.WaitForExit([Math]::Max(1,[int](($TimeoutSeconds-$watch.Elapsed.TotalSeconds)*1000)))) {Stop-Scheduler 'scheduled_job_timeout'}
        $exitCode=[int]$process.ExitCode
        Write-SchedulerLogChunk $stream ($script:schedulerUtf8.GetBytes('[exit '+$exitCode+"]`n")) ([ref]$callBytes)
        $stream.Flush($true)
        # A renamed/replaced log must not silently redirect subsequent diagnostics.
        [void](Assert-SchedulerPath $logPath $logRoot)
        if (-not [IO.File]::Exists($logPath) -or (Get-Item -LiteralPath $logPath -Force).Length -ne $stream.Length) {Stop-Scheduler 'scheduled_diagnostic_log_changed'}
        return $exitCode
    } finally {
        if ($null -ne $process) {try {if (-not $process.HasExited) {$process.Kill();[void]$process.WaitForExit(5000)}} finally {$process.Dispose()}}
        $stream.Dispose()
    }
}
function New-SchedulerComTransport($Service=$null,[string]$Sid='') {
    if ($null -eq $Service) {if ($env:OS -ne 'Windows_NT') {Stop-Scheduler 'windows_com_unavailable'};$Service=New-Object -ComObject 'Schedule.Service';$Service.Connect()}
    if (-not $Sid) {$Sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value}
    $folder=$Service.GetFolder('\')
    $identity={return @{uid_or_sid=$Sid}}.GetNewClosure()
    $snapshot={param($Name)
        # Enumeration failure is never translated into absence.
        try {$matches=@($folder.GetTasks(1) | Where-Object {$_.Name -ieq $Name})} catch {Stop-Scheduler 'task_enumeration_failed'}
        if (@($matches | Where-Object {$_.Name -cne $Name}).Count) {Stop-Scheduler 'task_name_case_collision'}
        if ($matches.Count -eq 0) {return @{exists=$false;enabled=$false;state=0;instances=0}}
        if ($matches.Count -ne 1) {Stop-Scheduler 'ambiguous_task_name'}
        $task=$matches[0];$principal=$task.Definition.Principal
        # Do not fall back to flags 7: that would hide SACL state.
        try {$sddl=$task.GetSecurityDescriptor(15)} catch {Stop-Scheduler 'task_security_inspection_failed'}
        return @{exists=$true;xml=[string]$task.Xml;sddl=[string]$sddl;enabled=[bool]$task.Enabled;state=[int]$task.State;instances=[int]$task.GetInstances(0).Count;principal=@{user_id=[string]$principal.UserId;group_id=[string]$principal.GroupId;logon_type=[int]$principal.LogonType;run_level=[int]$principal.RunLevel;requires_credentials=([int]$principal.LogonType -ne 3)};security=@{complete=$true;owner_group_dacl_sacl=$true;sacl=$(if ([string]$sddl -match 'S:') {'captured'} else {'attested_absent'})}}
    }.GetNewClosure()
    $register={param($Name,$Xml,$Sddl,$Exists)
        # 8 disables creation; 16 preserves principal ACEs; 32 ignores registration triggers.
        $flags=$(if($Exists){4}else{2}) -bor 8 -bor 16 -bor 32
        $null=$folder.RegisterTask($Name,$Xml,$flags,$Sid,$null,3,$Sddl)
    }.GetNewClosure()
    $setSecurity={param($Name,$Sddl);$folder.GetTask($Name).SetSecurityDescriptor($Sddl,16)}.GetNewClosure()
    $setEnabled={param($Name,$Enabled);$folder.GetTask($Name).Enabled=[bool]$Enabled}.GetNewClosure()
    $remove={param($Name);$folder.DeleteTask($Name,0)}.GetNewClosure()
    $run={param($Job);return Invoke-SchedulerLoggedProcess $Job}.GetNewClosure()
    return @{identity=$identity;snapshot=$snapshot;register=$register;set_security=$setSecurity;set_enabled=$setEnabled;remove=$remove;run=$run}
}
function Invoke-SchedulerJsonRequest($Request,$Transport=$null) {
    if (-not (Test-SchedulerObject $Request)) {Stop-Scheduler 'invalid_request'}
    $action=Get-SchedulerProperty $Request 'action'
    $fields=@{preview=@('root','repos','config','runtime','user_root','enable','mechanism','now');'public-preview'=@('plan');preflight=@('plan','expected_id','current_config','now');apply=@('plan','expected_id','current_config','now');reverse=@('root','receipt_dir','expected_id','user_root','now');inspect=@('user_root');run=@('manifest_path','job_id')}
    if ($action -isnot [string] -or -not $fields.ContainsKey($action)) {Stop-Scheduler 'unknown_action'}
    foreach ($key in @(Get-SchedulerKeys $Request)) {if ($key -cne 'action' -and $key -cnotin $fields[$action]) {Stop-Scheduler 'unknown_request_field'}}
    if ($action -eq 'preview' -and ($Request.enable -isnot [bool] -or $Request.repos -isnot [Array])) {Stop-Scheduler 'invalid_preview_request'}
    switch -CaseSensitive ($action) {
        'preview' {$plan=Prepare-SchedulerTransaction $Request.root @($Request.repos) $Request.config $Request.runtime $Request.user_root ([bool]$Request.enable) (Get-SchedulerProperty $Request 'mechanism' 'windows_task') $Transport $Request.now;return @{success=$true;plan=$plan;preview=(Get-SchedulerPublicPreview $plan)}}
        'public-preview' {return Get-SchedulerPublicPreview $Request.plan}
        'preflight' {return Preflight-SchedulerTransaction $Request.plan $Request.expected_id $Request.current_config $Transport $Request.now}
        'apply' {return Apply-SchedulerTransaction $Request.plan $Request.expected_id $Transport $Request.now $Request.current_config}
        'reverse' {return Reverse-SchedulerTransaction $Request.root $Request.receipt_dir $Request.expected_id $Request.user_root $Transport $Request.now}
        'inspect' {return Get-SchedulerInspection $Request.user_root $Transport}
        'run' {return Invoke-SchedulerRunManifest $Request.manifest_path $Request.job_id $Transport}
        default {Stop-Scheduler 'unknown_action'}
    }
}
if (-not $LibraryOnly) {
    try {
        [Console]::InputEncoding=$script:schedulerUtf8
        [Console]::OutputEncoding=$script:schedulerUtf8
        if ($RunManifest) {$result=Invoke-SchedulerRunManifest $RunManifest $JobId}
        else {
            if ($JsonStdin -and $RequestFile) {Stop-Scheduler 'ambiguous_request_transport'}
            $text=if($JsonStdin){$builder=New-Object Text.StringBuilder;$chunk=New-Object char[] 4096;while (($read=[Console]::In.Read($chunk,0,$chunk.Length)) -gt 0) {if ($builder.Length+$read -gt 8388608) {Stop-Scheduler 'request_too_large'};[void]$builder.Append($chunk,0,$read)};$builder.ToString()}elseif($RequestFile){$script:schedulerUtf8.GetString((Read-SchedulerBytes (Assert-SchedulerPath $RequestFile)))}else{Stop-Scheduler 'request_required'}
            if ($text.Length -gt 8388608) {Stop-Scheduler 'request_too_large'}
            $result=Invoke-SchedulerJsonRequest (Read-SchedulerJson $text)
        }
        [Console]::Out.WriteLine((ConvertTo-SchedulerCanonical $result))
        if ((Get-SchedulerProperty $result 'success') -eq $false) {exit 1}
    } catch {
        $code=$_.Exception.Message;if ($code -cnotmatch '^[a-z_]+$') {$code='scheduler_transport_or_io_failure'}
        [Console]::Error.WriteLine('Scheduler request refused: '+$code)
        [Console]::Out.WriteLine((ConvertTo-SchedulerCanonical @{success=$false;error=$code}));exit 1
    }
}
