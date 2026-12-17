param(
    [Parameter(Mandatory = $true)][ValidateSet("PreToolUse", "PostInvocation")][string]$Event,
    [Parameter(Mandatory = $true)][string]$Repo,
    [int]$MaxInvocations = 0
)

# Documented Antigravity hook handler. It reads stdin only and never opens the
# transcript path, calls a network service, or changes repository files.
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

function Resolve-HookPath([string]$value, [string]$root) {
    if ([IO.Path]::IsPathRooted($value)) { return [IO.Path]::GetFullPath($value) }
    return [IO.Path]::GetFullPath((Join-Path $root $value))
}

function Test-HookWithin([string]$value, [string]$root) {
    $rootValue = [IO.Path]::GetFullPath($root).TrimEnd('\', '/')
    $canonicalRoot = $rootValue + [IO.Path]::DirectorySeparatorChar
    $canonicalValue = [IO.Path]::GetFullPath($value)
    return $canonicalValue.Equals($rootValue, [StringComparison]::OrdinalIgnoreCase) -or $canonicalValue.StartsWith($canonicalRoot, [StringComparison]::OrdinalIgnoreCase)
}

function Test-HookNestedReparsePoint([string]$value, [string]$root) {
    $rootValue = [IO.Path]::GetFullPath($root).TrimEnd('\', '/')
    $canonicalValue = [IO.Path]::GetFullPath($value)
    if (-not (Test-HookWithin $canonicalValue $rootValue) -or $canonicalValue.Equals($rootValue, [StringComparison]::OrdinalIgnoreCase)) {
        return $false
    }
    $relative = $canonicalValue.Substring($rootValue.Length).TrimStart('\', '/')
    $current = $rootValue
    foreach ($segment in ($relative -split '[\\/]')) {
        if ([string]::IsNullOrWhiteSpace($segment)) { continue }
        $current = Join-Path $current $segment
        if (-not (Test-Path -LiteralPath $current)) { break }
        $item = Get-Item -LiteralPath $current -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { return $true }
    }
    return $false
}

function Invoke-PreToolUse($payload) {
    $toolCall = Get-HookProperty $payload "toolCall"
    if (-not $toolCall) {
        return [ordered]@{ decision = "force_ask"; reason = "AnisGuard could not validate the proposed tool call; owner review is required." }
    }
    $name = [string](Get-HookProperty $toolCall "name")
    $arguments = Get-HookProperty $toolCall "args"
    $ownerReview = @(
        "write_to_file", "replace_file_content", "multi_replace_file_content",
        "run_command", "manage_task", "schedule", "invoke_subagent",
        "define_subagent", "send_message"
    )
    if ($ownerReview -notcontains $name) {
        return [ordered]@{ decision = "allow" }
    }

    if (@("write_to_file", "replace_file_content", "multi_replace_file_content") -contains $name) {
        $target = [string](Get-HookProperty $arguments "TargetFile")
        if (-not [string]::IsNullOrWhiteSpace($target)) {
            try {
                $resolvedTarget = Resolve-HookPath $target $Repo
                if (-not (Test-HookWithin $resolvedTarget $Repo)) {
                    return [ordered]@{ decision = "deny"; reason = "AnisGuard blocked a write outside this repository boundary." }
                }
                if (Test-HookNestedReparsePoint $resolvedTarget $Repo) {
                    return [ordered]@{ decision = "deny"; reason = "AnisGuard blocked a write through a nested reparse point; manual review is required." }
                }
            } catch {
                return [ordered]@{ decision = "force_ask"; reason = "AnisGuard could not resolve the write target; owner review is required." }
            }
        }
        return [ordered]@{ decision = "force_ask"; reason = "Repository writes require explicit owner review, even when a permission was cached." }
    }

    if ($name -eq "run_command") {
        $cwd = [string](Get-HookProperty $arguments "Cwd")
        if (-not [string]::IsNullOrWhiteSpace($cwd)) {
            try {
                $resolvedCwd = Resolve-HookPath $cwd $Repo
                if (-not (Test-HookWithin $resolvedCwd $Repo)) {
                    return [ordered]@{ decision = "deny"; reason = "AnisGuard blocked a command whose working directory is outside this repository." }
                }
                if (Test-HookNestedReparsePoint $resolvedCwd $Repo) {
                    return [ordered]@{ decision = "deny"; reason = "AnisGuard blocked a command through a nested reparse point; manual review is required." }
                }
            } catch {
                return [ordered]@{ decision = "force_ask"; reason = "AnisGuard could not resolve the command directory; owner review is required." }
            }
        }
        $commandLine = [string](Get-HookProperty $arguments "CommandLine")
        $broadDestructive = @(
            '(?i)(^|[;&|]\s*)rm\s+(?:-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\s+(?:--\s+)?(?:/|~|\$HOME)(?:\s|$)',
            '(?i)\bRemove-Item\b[^\r\n]*(?:-Recurse\b[^\r\n]*-Force|-Force\b[^\r\n]*-Recurse)[^\r\n]*(?:[A-Za-z]:\\|\$HOME\b|~(?:\s|$))'
        )
        foreach ($pattern in $broadDestructive) {
            if ($commandLine -match $pattern) {
                return [ordered]@{ decision = "deny"; reason = "AnisGuard blocked an unambiguously broad destructive command." }
            }
        }
        return [ordered]@{ decision = "force_ask"; reason = "Commands require explicit owner review, even when a permission was cached." }
    }

    return [ordered]@{ decision = "force_ask"; reason = "Persistent or delegated agent actions require explicit owner review." }
}

try {
    $raw = [Console]::In.ReadToEnd()
    if ($raw.Length -gt $maxInputChars) { throw "hook payload exceeds the bounded input limit" }
    $payload = $raw | ConvertFrom-Json -ErrorAction Stop
} catch {
    if ($Event -eq "PreToolUse") {
        Emit-HookJson ([ordered]@{ decision = "force_ask"; reason = "AnisGuard could not validate the hook payload; owner review is required." })
    } else {
        Emit-HookJson ([pscustomobject]@{})
    }
    exit 0
}

if ($Event -eq "PreToolUse") {
    Emit-HookJson (Invoke-PreToolUse $payload)
    exit 0
}

$invocationNum = Get-HookProperty $payload "invocationNum"
$parsedInvocation = 0L
$hasInvocation = $null -ne $invocationNum -and [Int64]::TryParse([string]$invocationNum, [ref]$parsedInvocation)
if ($MaxInvocations -gt 0 -and $hasInvocation -and ($parsedInvocation + 1) -ge $MaxInvocations) {
    Emit-HookJson ([ordered]@{ injectSteps = @(); terminationBehavior = "terminate" })
} else {
    Emit-HookJson ([pscustomobject]@{})
}
