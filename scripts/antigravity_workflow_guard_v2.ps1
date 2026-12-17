param(
    [Parameter(Mandatory = $true)][ValidateSet("PreToolUse", "PostInvocation")][string]$Event,
    [Parameter(Mandatory = $true)][string]$Repo,
    [Alias("SoftBudget")][ValidateRange(0, 128)][int]$CheckpointInterval = 0
)

# Version 2 separates owner approval from exploration depth. PreToolUse is
# delegated byte-for-byte to the preserved v1 policy script. PostInvocation
# emits only a non-terminating ephemeral checkpoint and never reads transcript
# or workspace content.
$ErrorActionPreference = "Stop"
$maxInputChars = 262144

function Emit-HookJson($value) {
    [Console]::Out.WriteLine(($value | ConvertTo-Json -Compress -Depth 10))
}

function Get-HookProperty($object, [string]$name) {
    if ($null -eq $object) { return $null }
    $property = $object.PSObject.Properties[$name]
    if ($property) { return $property.Value }
    return $null
}

$raw = [Console]::In.ReadToEnd()
if ($raw.Length -gt $maxInputChars) {
    if ($Event -eq "PreToolUse") {
        Emit-HookJson ([ordered]@{ decision = "force_ask"; reason = "AnisGuard could not validate the hook payload; owner review is required." })
    } else {
        Emit-HookJson ([pscustomobject]@{})
    }
    exit 0
}

if ($Event -eq "PreToolUse") {
    $preservedGuard = Join-Path $PSScriptRoot "antigravity_hook_guard.ps1"
    if (-not (Test-Path -LiteralPath $preservedGuard -PathType Leaf)) {
        Emit-HookJson ([ordered]@{ decision = "force_ask"; reason = "AnisGuard preserved owner guard is unavailable; owner review is required." })
        exit 0
    }
    try {
        $output = $raw | & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $preservedGuard -Event PreToolUse -Repo $Repo
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($output -join ""))) { throw "owner guard failed" }
        [Console]::Out.WriteLine(($output -join [Environment]::NewLine))
    } catch {
        Emit-HookJson ([ordered]@{ decision = "force_ask"; reason = "AnisGuard preserved owner guard could not be executed; owner review is required." })
    }
    exit 0
}

try {
    $payload = $raw | ConvertFrom-Json -ErrorAction Stop
} catch {
    Emit-HookJson ([pscustomobject]@{})
    exit 0
}

$invocationNum = Get-HookProperty $payload "invocationNum"
$parsedInvocation = 0L
$hasInvocation = $null -ne $invocationNum -and [Int64]::TryParse([string]$invocationNum, [ref]$parsedInvocation)
$completed = $parsedInvocation + 1
if ($CheckpointInterval -gt 0 -and $hasInvocation -and $completed -gt 0 -and ($completed % $CheckpointInterval) -eq 0) {
    $message = "AnisGuard workflow checkpoint: summarize the current goal, evidence, gaps, contradictions, and next action. With repository memory enabled, save a meaningful compact handoff using record_memory_checkpoint at the exact repo_scope and verify the actual saved record with scoped episodic retrieval (archival if already archived); an ephemeral summary is not a durable save. Require a recorded/duplicate acknowledgement and verify every required handoff field, including next_step and latest corrections, not query echoes or Error text. A stale duplicate requires an updated factual checkpoint and readback. SAVE and verify BEFORE deliberate compaction; stop compaction on failure. Save earlier at meaningful milestones when automatic compaction cannot be intercepted. Stop early if the question is resolved; ask the owner before materially expanding scope or budget. This reminder does not itself save memory or grant new permissions."
    Emit-HookJson ([ordered]@{ injectSteps = @([ordered]@{ ephemeralMessage = $message }) })
} else {
    Emit-HookJson ([pscustomobject]@{})
}
