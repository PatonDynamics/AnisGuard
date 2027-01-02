[CmdletBinding()]
param(
    [string]$PackagePath,
    [string]$NativeBinaryPath,
    [switch]$RequireNativeMcp
)

<#
.SYNOPSIS
Native Windows contract harness for AnisGuard source and candidate packages.

.DESCRIPTION
Runs only on Windows. Every server test receives a newly created temporary
profile, state directory, workspace, port, and MCP index. It does not install
AnisGuard, create shortcuts, start a browser, write the real profile, or claim
that an IDE loaded AnisGuard. Pass -PackagePath to exercise an extracted ZIP as
well as the source tree. The HTTP and MCP checks both require the engine.
Pass -NativeBinaryPath to use gem-core.exe from an extracted Windows candidate.
Pass -RequireNativeMcp in CI/release acceptance to make a missing MCP probe fatal.
#>

$ErrorActionPreference = "Stop"

if ($env:OS -ne "Windows_NT") {
    throw "Test-AnisGuardWindows.ps1 must run on native Windows; PowerShell-on-Linux is a separate portability check."
}

function Assert-AnisGuardTest([bool]$condition, [string]$message) {
    if (-not $condition) { throw $message }
}

function Get-AnisGuardTestHash([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return "missing" }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-AnisGuardFreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    $listener.Stop()
    return $port
}

function Wait-AnisGuardHttp([int]$port, [int]$timeoutSeconds = 20) {
    $deadline = [DateTime]::UtcNow.AddSeconds($timeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/" -TimeoutSec 2
            if ($response.StatusCode -eq 200) { return $response }
        } catch {}
        Start-Sleep -Milliseconds 300
    }
    throw "AnisGuard PowerShell server did not respond on port $port within $timeoutSeconds seconds."
}

function Invoke-AnisGuardTestApi(
    [int]$port,
    [string]$path,
    [string]$method = "GET",
    $body = $null,
    [string]$token = $null
) {
    $headers = @{}
    if ($token) { $headers["X-AnisGuard-Token"] = $token }
    $uri = "http://127.0.0.1:$port$path"
    try {
        if ($method -eq "GET") {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -Headers $headers -TimeoutSec 12
        } else {
            $json = if ($null -eq $body) { "{}" } else { $body | ConvertTo-Json -Depth 12 -Compress }
            $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -Method $method -Headers $headers -ContentType "application/json" -Body $json -TimeoutSec 12
        }
        return @{ status = [int]$response.StatusCode; body = $response.Content | ConvertFrom-Json }
    } catch [System.Net.WebException] {
        $webResponse = $_.Exception.Response
        if ($null -eq $webResponse) { throw }
        $content = $null
        if ($_.ErrorDetails -and -not [string]::IsNullOrWhiteSpace($_.ErrorDetails.Message)) {
            $content = $_.ErrorDetails.Message
        } else {
            $stream = $webResponse.GetResponseStream()
            if ($null -ne $stream) {
                if ($stream.CanSeek) { $stream.Position = 0 }
                $reader = New-Object System.IO.StreamReader($stream)
                try { $content = $reader.ReadToEnd() } finally { $reader.Dispose() }
            }
        }
        $parsedBody = if ([string]::IsNullOrWhiteSpace($content)) { $null } else { $content | ConvertFrom-Json }
        return @{ status = [int]$webResponse.StatusCode; body = $parsedBody }
    }
}

function Start-AnisGuardTestServer([string]$root, [string]$testHome, [string]$state, [int]$port, [string]$logDirectory) {
    $server = Join-Path $root "server.ps1"
    Assert-AnisGuardTest (Test-Path -LiteralPath $server -PathType Leaf) "server.ps1 is missing from $root"
    $powershellExecutable = (Get-Command powershell.exe -ErrorAction Stop).Source
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $powershellExecutable
    $psi.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$server`""
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.EnvironmentVariables["ANISGUARD_USER_HOME"] = $testHome
    $psi.EnvironmentVariables["ANISGUARD_STATE_DIR"] = $state
    $psi.EnvironmentVariables["ANISGUARD_PORT"] = [string]$port
    $psi.EnvironmentVariables["ANISGUARD_NO_BROWSER"] = "1"
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $psi
    [void]$process.Start()
    return $process
}

function Stop-AnisGuardTestProcess($process) {
    if ($null -eq $process) { return }
    try {
        if (-not $process.HasExited) {
            $process.Kill()
            $process.WaitForExit(8000) | Out-Null
        }
    } finally {
        $process.Dispose()
    }
}

function Get-AnisGuardTestToken($initialResponse) {
    $match = [regex]::Match($initialResponse.Content, 'window\.__ANISGUARD_TOKEN__="([a-f0-9]{32})"')
    Assert-AnisGuardTest $match.Success "The test server did not inject its per-launch API token."
    return $match.Groups[1].Value
}

function New-AnisGuardRuntimeFixture([string]$workspace) {
    $repo = Join-Path $workspace "runtime-repository"
    New-Item -ItemType Directory -Force -Path (Join-Path $repo ".codex"), (Join-Path $repo ".agents") | Out-Null
    Set-Content -LiteralPath (Join-Path $repo "package.json") -Value '{"name":"windows-runtime-fixture"}' -NoNewline
    Set-Content -LiteralPath (Join-Path $repo ".codex\config.toml") -Value "[profile]`nname = `"keep-me`"`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $repo ".agents\mcp_config.json") -Value '{"mcpServers":{"other":{"command":"keep"}}}' -NoNewline
    return $repo
}

function Test-AnisGuardSpatialAndSkills([int]$port, [string]$repo, [string]$token) {
    $scope = [uri]::EscapeDataString($repo)
    $graph = Invoke-AnisGuardTestApi $port "/api/hela-graph?dir=$scope&view=spatial" 'GET' $null $token
    Assert-AnisGuardTest ($graph.status -eq 501 -and $graph.body.spatial.status -ceq 'unavailable' -and $graph.body.spatial.dimensions -eq 64) 'HeLa graph must report its Windows spatial limit.'
    $source = Join-Path $repo 'source.py'
    [IO.File]::WriteAllText($source, "def render_map():`n    return 'verified source map'`n")
    $nativePath = $source.Replace('\','/')
    $hex = -join ([Text.Encoding]::UTF8.GetBytes($nativePath) | ForEach-Object { $_.ToString('x2') })
    $state = Join-Path $repo '.agents\anisguard-hela-state-v2.txt'
    $records = @(
        'ANISGUARD_HELA_STATE_V2', 'retrievals 1', 'nodes 1',
        "node node-1234567890123456 $hex 1 source 1 1 1 1 0",
        'edges 0', 'accesses 0', 'events 0'
    ) -join "`n"
    [IO.File]::WriteAllText($state, $records + "`n")
    $boundGraph = Invoke-AnisGuardTestApi $port "/api/hela-graph?dir=$scope&view=spatial" 'GET' $null $token
    Assert-AnisGuardTest ($boundGraph.status -eq 200 -and $boundGraph.body.spatial.status -ceq 'available' -and
        $boundGraph.body.spatial.qualified_nodes -eq 1 -and
        $boundGraph.body.nodes[0].data.placement_basis -ceq 'source_line' -and
        $boundGraph.body.anchor_maintenance -eq $false) 'HeLa graph must cluster the selected, verified source passage.'
    $selection = @{ dir = $repo; selection = '.'; graph_id = ('a' * 64); node_ids = @('source.py') }
    $spatial = Invoke-AnisGuardTestApi $port '/api/project-flow/spatial' 'POST' $selection $token
    Assert-AnisGuardTest ($spatial.status -eq 501 -and $spatial.body.spatial.dimensions -eq 64 -and -not $spatial.body.runtime_verified) 'Source Map must report its Windows source verification limit.'

    $skill = Join-Path $repo '.agents\skills\fixture'
    $refs = Join-Path $skill 'references'
    New-Item -Path $refs -ItemType Directory -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $skill 'SKILL.md'), "# Fixture`n- Read the fixture")
    [IO.File]::WriteAllText((Join-Path $refs 'notes.md'), '1. Verify the result')
    $inventory = Invoke-AnisGuardTestApi $port "/api/learning-lab/skills-bench?dir=$scope" 'GET' $null $token
    $skillRows = @($inventory.body.skills)
    Assert-AnisGuardTest ($inventory.status -eq 200 -and $skillRows.Count -eq 1 -and $skillRows[0].skill -ceq 'fixture' -and $skillRows[0].module_count -eq 2 -and $skillRows[0].instruction_list_items -eq 2) 'SkillsBench must return actual Windows repository skill metadata.'
    $comparison = Invoke-AnisGuardTestApi $port '/api/learning-lab/skills-bench/compare' 'POST' @{ repo_scope = $repo } $token
    Assert-AnisGuardTest ($comparison.status -eq 501 -and $comparison.body.status -ceq 'unavailable') 'SkillsBench comparison must report the unavailable verification gates.'

    $source = Join-Path $repo 'source.py'
    [IO.File]::WriteAllText($source, ((1..90 | ForEach-Object { "# line $_" }) -join "`n"))
    $sha = Get-AnisGuardTestHash $source
    $tree = Invoke-AnisGuardTestApi $port "/api/work-tree?dir=$scope"
    Assert-AnisGuardTest ($tree.status -eq 200 -and @($tree.body.entries | Where-Object { $_.path -ceq 'source.py' }).Count -eq 1) 'The existing Work Tree GET must still list observed files.'
    $legacy = Invoke-AnisGuardTestApi $port "/api/work-tree/source?dir=$scope&path=source.py&sha256=$sha" 'GET' $null $token
    Assert-AnisGuardTest ($legacy.status -eq 200 -and $legacy.body.start_line -eq 1 -and $legacy.body.end_line -eq 61) 'The unanchored Work Tree excerpt must retain its original limits.'
    $anchored = Invoke-AnisGuardTestApi $port "/api/work-tree/source?dir=$scope&path=source.py&sha256=$sha&line=72" 'GET' $null $token
    Assert-AnisGuardTest ($anchored.status -eq 200 -and $anchored.body.start_line -eq 52 -and $anchored.body.end_line -eq 90 -and $anchored.body.text.Contains('# line 72')) 'The Work Tree must open the requested verified source line.'
}

function Test-AnisGuardPowerShellServer([string]$root, [string]$testRoot, [string]$label) {
    $testHome = Join-Path $testRoot "$label-home"
    $state = Join-Path $testRoot "$label-state"
    $workspace = Join-Path $testRoot "$label-workspace"
    New-Item -ItemType Directory -Force -Path $testHome, $state, $workspace, (Join-Path $testHome "AppData\Roaming"), (Join-Path $testHome ".gemini\config") | Out-Null
    Set-Content -LiteralPath (Join-Path $testHome ".gemini\config\config.json") -Value '{"userSettings":{"preserved":"keep"}}' -NoNewline
    $plugin = Join-Path $testHome ".gemini\config\plugins\demo"
    New-Item -ItemType Directory -Force -Path $plugin | Out-Null
    Set-Content -LiteralPath (Join-Path $plugin "plugin.json") -Value '{"name":"demo-plugin","version":"1.2.3","description":"Short metadata","instructions":"not returned"}' -NoNewline
    Set-Content -LiteralPath (Join-Path $plugin "installed_version.json") -Value '{"version":"1.2.3"}' -NoNewline

    $liveConfig = Join-Path $env:USERPROFILE ".anisguard\config.json"
    $liveConfigBefore = Get-AnisGuardTestHash $liveConfig
    $port = Get-AnisGuardFreePort
    $process = $null
    try {
        $process = Start-AnisGuardTestServer $root $testHome $state $port $testRoot
        $initial = Wait-AnisGuardHttp $port
        $token = Get-AnisGuardTestToken $initial
        $presence = Invoke-AnisGuardTestApi $port "/api/presence"
        Assert-AnisGuardTest ($presence.status -eq 200 -and $presence.body.presence.state -eq "offline") "Initial presence must be offline."
        $heartbeat = @{ session_id = "native-windows"; state = "active"; client = "desktop"; repo_scope = $workspace }
        $deniedHeartbeat = Invoke-AnisGuardTestApi $port "/api/presence" "POST" $heartbeat
        Assert-AnisGuardTest ($deniedHeartbeat.status -eq 403) "Presence heartbeat without a token must be refused."
        $active = Invoke-AnisGuardTestApi $port "/api/presence" "POST" $heartbeat $token
        Assert-AnisGuardTest ($active.status -eq 200 -and $active.body.presence.is_active -and $active.body.presence.repo_scope -eq $workspace) "Authenticated presence must report the active workspace."
        $closed = Invoke-AnisGuardTestApi $port "/api/presence?token=$token" "POST" @{ session_id = "native-windows"; action = "closing" }
        Assert-AnisGuardTest ($closed.status -eq 200 -and $closed.body.presence.state -eq "offline") "The presence close callback must clear its own lease."
        $encodedWorkspace = [uri]::EscapeDataString($workspace)
        $status = Invoke-AnisGuardTestApi $port "/api/status?dir=$encodedWorkspace"
        Assert-AnisGuardTest ($status.status -eq 200) "${label}: /api/status failed"
        Assert-AnisGuardTest ($status.body.host_system -eq "windows") "${label}: fallback did not report Windows host contract"
        Assert-AnisGuardTest ($status.body.plugin_context_inventory_available -eq $true) "${label}: capability catalogue status is missing"

        $inventory = Invoke-AnisGuardTestApi $port "/api/plugin-context/inventory"
        Assert-AnisGuardTest ($inventory.status -eq 200) "${label}: capability catalogue failed"
        Assert-AnisGuardTest ($inventory.body.read_only -eq $true -and $inventory.body.mutations_available -eq $false) "${label}: capability catalogue is not read-only"
        $pluginContract = Get-Content -LiteralPath (Join-Path $root "plugin_context_contract.json") -Raw | ConvertFrom-Json
        Assert-AnisGuardTest ($inventory.body.adapter_map.adapter_map_version -eq $pluginContract.adapter_map_version) "${label}: capability catalogue adapter map version drifted"
        foreach ($limitName in @("max_items", "metadata_bytes_per_file", "hash_bytes_per_file", "directory_children_per_item", "collision_groups", "traversal_depth")) {
            Assert-AnisGuardTest ($inventory.body.limits.$limitName -eq $pluginContract.limits.$limitName) "${label}: catalogue limit $limitName drifted from the shared contract"
        }
        $demo = @($inventory.body.items | Where-Object { $_.name -eq "demo" } | Select-Object -First 1)
        Assert-AnisGuardTest ($demo.Count -eq 1 -and $demo[0].sha256 -and $demo[0].source_role -eq "installed_plugins" -and $demo[0].catalog_state -eq "installed_third_party" -and $demo[0].installed_version -eq "1.2.3") "${label}: catalogue provenance/version evidence is incomplete"
        Assert-AnisGuardTest ($inventory.body.catalog_summary.state_counts.installed_third_party -eq 1) "${label}: catalogue state summary is incomplete"
        Assert-AnisGuardTest ($inventory.body.collision_reporting.state -eq "candidate_only") "${label}: catalogue collision reporting changed"
        Assert-AnisGuardTest ($demo[0].catalogue_metadata.fields.description.value -eq "Short metadata" -and (($inventory.body | ConvertTo-Json -Depth 16) -notmatch "not returned")) "${label}: catalogue returned manifest body content"
        $inventoryPost = Invoke-AnisGuardTestApi $port "/api/plugin-context/inventory" "POST" @{} $token
        Assert-AnisGuardTest ($inventoryPost.status -eq 405) "${label}: catalogue exposed a POST route"

        $runtimeRepo = New-AnisGuardRuntimeFixture $workspace
        Test-AnisGuardSpatialAndSkills $port $runtimeRepo $token
        $originalCodex = Get-Content -LiteralPath (Join-Path $runtimeRepo ".codex\config.toml") -Raw
        $request = @{ dir = $workspace; repos = @($runtimeRepo); clients = @("antigravity", "codex", "claude") }
        $preview = Invoke-AnisGuardTestApi $port "/api/runtime/preview" "POST" $request $token
        Assert-AnisGuardTest ($preview.status -eq 200 -and $preview.body.success -eq $true) "${label}: runtime preview failed"
        Assert-AnisGuardTest ((Get-Content -LiteralPath (Join-Path $runtimeRepo ".codex\config.toml") -Raw) -eq $originalCodex) "${label}: runtime preview changed the repository"
        $unconfirmed = Invoke-AnisGuardTestApi $port "/api/runtime/apply" "POST" $request $token
        Assert-AnisGuardTest ($unconfirmed.status -eq 400 -and $unconfirmed.body.error -match "confirm: APPLY") "${label}: runtime apply lacked confirmation protection"

        $applyRequest = @{ dir = $workspace; repos = @($runtimeRepo); clients = @("antigravity", "codex", "claude"); confirm = "APPLY"; preview_id = $preview.body.preview_id }
        $applied = Invoke-AnisGuardTestApi $port "/api/runtime/apply" "POST" $applyRequest $token
        Assert-AnisGuardTest ($applied.status -eq 200 -and $applied.body.success -eq $true) "${label}: runtime apply failed"
        $managedCodex = Get-Content -LiteralPath (Join-Path $runtimeRepo ".codex\config.toml") -Raw
        Assert-AnisGuardTest ($managedCodex -match "BEGIN ANISGUARD MANAGED MCP" -and $managedCodex -match "keep-me") "${label}: runtime apply did not preserve user Codex content"
        $mcpConfig = Get-Content -LiteralPath (Join-Path $runtimeRepo ".agents\mcp_config.json") -Raw | ConvertFrom-Json
        Assert-AnisGuardTest ($mcpConfig.mcpServers.other.command -eq "keep" -and $mcpConfig.mcpServers."anisguard-memory".args[0] -eq "mcp") "${label}: runtime apply did not preserve Antigravity content"
        $claudeTarget = Join-Path $runtimeRepo ".mcp.json"
        $claudeConfig = Get-Content -LiteralPath $claudeTarget -Raw | ConvertFrom-Json
        Assert-AnisGuardTest ($claudeConfig.mcpServers."anisguard-memory".env.ANISGUARD_REPO_ROOT -eq $runtimeRepo) "${label}: runtime apply did not bind Claude Code to the repository"
        $request.receipt_dir = $applied.body.receipt_dir
        $undoPreview = Invoke-AnisGuardTestApi $port "/api/runtime/reverse-preview" "POST" $request $token
        Assert-AnisGuardTest ($undoPreview.status -eq 200 -and $undoPreview.body.preview_id) "${label}: runtime restoration preview failed"
        $request.preview_id = $undoPreview.body.preview_id
        $reversed = Invoke-AnisGuardTestApi $port "/api/runtime/reverse" "POST" $request $token
        Assert-AnisGuardTest ($reversed.status -eq 200 -and $reversed.body.success -eq $true) "${label}: runtime reverse failed"
        Assert-AnisGuardTest ((Get-Content -LiteralPath (Join-Path $runtimeRepo ".codex\config.toml") -Raw) -eq $originalCodex) "${label}: runtime reverse did not restore the original Codex file"
        Assert-AnisGuardTest (-not (Test-Path -LiteralPath $claudeTarget)) "${label}: runtime reverse left the Claude Code file behind"
        $afterMcp = Get-Content -LiteralPath (Join-Path $runtimeRepo ".agents\mcp_config.json") -Raw | ConvertFrom-Json
        Assert-AnisGuardTest ($null -eq $afterMcp.mcpServers."anisguard-memory" -and $afterMcp.mcpServers.other.command -eq "keep") "${label}: runtime reverse did not preserve Antigravity content"

        Assert-AnisGuardTest ((Get-AnisGuardTestHash $liveConfig) -eq $liveConfigBefore) "${label}: native Windows server modified the real AnisGuard preference file"
        return [ordered]@{ state = "verified"; server = "server.ps1"; profile = "temporary"; runtime_apply_reverse = "verified"; plugin_context = "verified"; presence = "verified"; spatial_and_skills = "verified" }
    } finally {
        Stop-AnisGuardTestProcess $process
    }
}

function Read-AnisGuardMcpLine($process, [int]$timeoutMilliseconds = 12000) {
    $task = $process.StandardOutput.ReadLineAsync()
    if (-not $task.Wait($timeoutMilliseconds)) { throw "Native MCP did not respond before timeout." }
    $line = $task.Result
    if ([string]::IsNullOrWhiteSpace($line)) { throw "Native MCP closed its output stream." }
    return $line | ConvertFrom-Json
}

function ConvertTo-AnisGuardMcpJson($value) {
    if ($null -eq $value) { return "null" }
    if ($value -is [string]) { return (ConvertTo-Json -InputObject $value -Compress) }
    if ($value -is [bool]) { if ($value) { return "true" }; return "false" }
    if ($value -is [int] -or $value -is [long]) { return $value.ToString([Globalization.CultureInfo]::InvariantCulture) }
    if ($value -is [Collections.IDictionary]) {
        $pairs = @(foreach ($key in $value.Keys) {
            (ConvertTo-Json -InputObject ([string]$key) -Compress) + ":" + (ConvertTo-AnisGuardMcpJson $value[$key])
        })
        return "{" + ($pairs -join ",") + "}"
    }
    if ($value -is [Collections.IEnumerable]) {
        $items = @(foreach ($item in $value) { ConvertTo-AnisGuardMcpJson $item })
        return "[" + ($items -join ",") + "]"
    }
    return (ConvertTo-Json -InputObject $value -Depth 16 -Compress)
}

function Write-AnisGuardMcpLine($process, [string]$line) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $bytes = $utf8NoBom.GetBytes($line + "`n")
    $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $process.StandardInput.BaseStream.Flush()
}

function Invoke-AnisGuardMcpRequest($process, $request) {
    Write-AnisGuardMcpLine $process (ConvertTo-AnisGuardMcpJson $request)
    return Read-AnisGuardMcpLine $process
}

function Invoke-AnisGuardMcpTool($process, [int]$id, [string]$name, $arguments) {
    return Invoke-AnisGuardMcpRequest $process ([ordered]@{
        jsonrpc = "2.0"; id = $id; method = "tools/call"; params = @{ name = $name; arguments = $arguments }
    })
}

function Get-AnisGuardMcpContentJson($response) {
    Assert-AnisGuardTest ($response.result.content.Count -gt 0) "Native MCP response lacked content."
    return $response.result.content[0].text | ConvertFrom-Json
}

function Test-AnisGuardNativeMcp([string]$root, [string]$testRoot, [string]$label, [string]$binaryOverride = "") {
    $ledgerPath = Join-Path $root "capability_ledger.json"
    Assert-AnisGuardTest (Test-Path -LiteralPath $ledgerPath -PathType Leaf) "${label}: capability ledger is missing."
    $ledger = Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
    $expectedNativeVersion = [string]$ledger.registry.mcp.native.version
    Assert-AnisGuardTest ($expectedNativeVersion -match '^\d+\.\d+\.\d+$') "${label}: capability ledger native version is invalid."
    $binary = if ([string]::IsNullOrWhiteSpace($binaryOverride)) { Join-Path $root "gem-core.exe" } else { [IO.Path]::GetFullPath($binaryOverride) }
    if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) {
        if ($RequireNativeMcp) { throw "${label}: gem-core.exe is missing." }
        return [ordered]@{ state = "unavailable"; reason = "gem-core.exe missing" }
    }
    $repo = Join-Path $testRoot "$label-native-repository"
    $memory = Join-Path $repo ".agents\memory"
    $foreign = Join-Path $testRoot "$label-foreign"
    $probeHome = Join-Path $testRoot "$label-owner-home"
    $global = Join-Path $probeHome ".anisguard\memory\global"
    New-Item -ItemType Directory -Force -Path $memory, $foreign, $global | Out-Null
    Set-Content -LiteralPath (Join-Path $memory "core_memory.md") -Value "# Core Memory`n`n- Local core: windows-local-core-marker.`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $memory "episodic_memory.md") -Value "# Episodic Memory`n`n## Episodes`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $memory "archival_memory.md") -Value "# Archival Memory`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $memory "work_journal.md") -Value "# Work Journal`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $memory "project_patterns.md") -Value "# Project Patterns`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $memory "pattern_archive.md") -Value "# Pattern Archive`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $repo ".agents\shield_config.json") -Value '{"global_context_mode":"session_bootstrap"}' -NoNewline
    Set-Content -LiteralPath (Join-Path $repo "service.py") -Value "def windows_orion_destination():`n    return 'windows-local-source-marker bridge calibration target'`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $repo "associated.py") -Value "def hidden_route():`n    return 'bridge calibration windows-hidden-association'`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $repo "associated_b.py") -Value "def alternate_route():`n    return 'bridge calibration windows-secondary-association'`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $global "global_core.md") -Value "# Global Core`n`n### Global Context windows-practice`n- Context-Type: operating_playbook`n- Scope: system_workflow`n- Status: active`n- Summary: Shared contract windows-global-core-marker.`n- Observed-at: 2026-08-31T00:00:00Z`n- Source: windows_acceptance`n- Confidence: verified`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $global "global_episodic.md") -Value "# Global Episodic`n`n### Global Context windows-change`n- Context-Type: system_change`n- Scope: system_workflow`n- Status: active`n- Summary: Shared episode windows-global-episode-marker.`n- Observed-at: 2026-08-30T00:00:00Z`n- Source: windows_acceptance`n- Confidence: verified`n" -NoNewline
    Set-Content -LiteralPath (Join-Path $global "global_archival.md") -Value "# Global Archival`n`n### Global Context windows-retired`n- Context-Type: operating_playbook`n- Scope: system_workflow`n- Status: retired`n- Summary: Shared archive windows-global-archive-marker.`n- Observed-at: 2026-08-29T00:00:00Z`n- Source: windows_acceptance`n- Confidence: verified`n" -NoNewline

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $binary
    $psi.Arguments = "mcp"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.CreateNoWindow = $true
    $psi.WorkingDirectory = $repo
    $psi.EnvironmentVariables["USERPROFILE"] = $probeHome
    $psi.EnvironmentVariables["HOME"] = $probeHome
    $psi.EnvironmentVariables["ANISGUARD_REPO_ROOT"] = $repo
    $psi.EnvironmentVariables["ANISGUARD_GLOBAL_MEMORY_ROOT"] = "~/.anisguard/memory/global"
    $psi.EnvironmentVariables["GEM_CORE_INDEX_PATH"] = (Join-Path $testRoot "$label-index.bin")
    $psi.EnvironmentVariables["ANISGUARD_HELA_STATE_PATH"] = (Join-Path $repo ".agents\anisguard-hela-state-v2.txt")
    $psi.EnvironmentVariables["ANISGUARD_HELA_MODE"] = "learn"
    $psi.EnvironmentVariables["ANISGUARD_HELA_RETENTION_PROFILE"] = "long_rotation"
    $psi.EnvironmentVariables["ANISGUARD_MCP_PROFILE"] = "full"
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $psi
    try {
        # On Windows PowerShell 5.1 (.NET Framework 4.8) with a UTF-8 console (chcp 65001),
        # Process.Start() creates StandardInput using Console.InputEncoding and sets
        # AutoFlush = true, which writes a 3-byte UTF-8 BOM before the first JSON-RPC line.
        $previousInputEncoding = $null
        try {
            $previousInputEncoding = [Console]::InputEncoding
            if ($previousInputEncoding.GetPreamble().Length -gt 0) {
                [Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
            }
        } catch {}
        try {
            [void]$process.Start()
        } finally {
            if ($null -ne $previousInputEncoding) {
                try { [Console]::InputEncoding = $previousInputEncoding } catch {}
            }
        }
        $initialized = Invoke-AnisGuardMcpRequest $process ([ordered]@{
            jsonrpc = "2.0"; id = 1; method = "initialize"; params = @{ protocolVersion = "2025-06-18"; capabilities = @{}; clientInfo = @{ name = "windows-contract"; version = "1" } }
        })
        Assert-AnisGuardTest ($initialized.result.serverInfo.name -eq "anisguard-memory" -and $initialized.result.serverInfo.version -eq $expectedNativeVersion) "${label}: native MCP identity/version was unexpected: $($initialized | ConvertTo-Json -Depth 6 -Compress)"
        Write-AnisGuardMcpLine $process '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}'
        $listed = Invoke-AnisGuardMcpRequest $process ([ordered]@{ jsonrpc = "2.0"; id = 2; method = "tools/list"; params = @{} })
        $queryTool = @($listed.result.tools | Where-Object { $_.name -eq "query_memory" })[0]
        $globalTool = @($listed.result.tools | Where-Object { $_.name -eq "query_global_memory" })[0]
        $globalContextTool = @($listed.result.tools | Where-Object { $_.name -eq "get_global_context" })[0]
        $lifecycleReviewTool = @($listed.result.tools | Where-Object { $_.name -eq "review_hela_lifecycle" })[0]
        $consolidationProposalTool = @($listed.result.tools | Where-Object { $_.name -eq "propose_hela_consolidation" })[0]
        $consolidationReviewTool = @($listed.result.tools | Where-Object { $_.name -eq "review_hela_consolidation" })[0]
        Assert-AnisGuardTest ((@($queryTool.inputSchema.properties.tier.enum) -join ",") -eq "all,core,episodic,archival,genesis,source") "${label}: repository tier schema drifted"
        Assert-AnisGuardTest ((@($queryTool.inputSchema.properties.retrieval_mode.enum) -join ",") -eq "adaptive,lexical,associative") "${label}: retrieval mode schema drifted"
        Assert-AnisGuardTest ((@($globalTool.inputSchema.properties.tier.enum) -join ",") -eq "all,core,episodic,archival") "${label}: global tier schema drifted"
        Assert-AnisGuardTest ($null -ne $globalContextTool -and ((@($globalContextTool.inputSchema.properties.context_type.enum) -join ",") -eq "workflow_preference,machine_capability,installed_client_fact,operating_playbook,system_change")) "${label}: typed global-context schema drifted"
        Assert-AnisGuardTest ((@($lifecycleReviewTool.inputSchema.properties.decision.enum) -join ",") -eq "retire,reactivate") "${label}: HeLa lifecycle review schema drifted"
        Assert-AnisGuardTest ((@($consolidationProposalTool.inputSchema.properties.target.enum) -join ",") -eq "core,project_pattern") "${label}: HeLa consolidation target schema drifted"
        Assert-AnisGuardTest ((@($consolidationReviewTool.inputSchema.properties.decision.enum) -join ",") -eq "approve,reject") "${label}: HeLa consolidation review schema drifted"
        $session = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 3 "begin_session" @{ repo_scope = $repo; response_mode = "full" })
        $status = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 4 "get_memory_status" @{ repo_scope = $repo })
        $checkpoint = Invoke-AnisGuardMcpTool $process 22 "record_memory_checkpoint" @{ repo_scope = $repo; kind = "fix"; summary = "Windows checkpoint confirmation reports live memory health"; evidence = "native Windows MCP parity contract"; confidence = "verified"; next_step = "retain status parity" }
        $checkpointText = [string]$checkpoint.result.content[0].text
        $sourceQuery = Invoke-AnisGuardMcpTool $process 5 "query_memory" @{ repo_scope = $repo; query = "windows local source marker"; tier = "source" }
        $globalQuery = Invoke-AnisGuardMcpTool $process 6 "query_global_memory" @{ repo_scope = $repo; query = "windows global core marker"; tier = "core" }
        $rejected = Invoke-AnisGuardMcpTool $process 7 "query_memory" @{ repo_scope = $foreign; query = "foreign scope must fail" }
        $sourceText = [string]$sourceQuery.result.content[0].text
        $globalText = [string]$globalQuery.result.content[0].text
        Assert-AnisGuardTest ($session.session_storage -eq "none") "${label}: begin_session stored unexpected state"
        Assert-AnisGuardTest ($session.global_context.mode -eq "session_bootstrap" -and $session.global_context.retrieval_performed -eq $true -and $session.global_context.repository_memory_queried -eq $false -and @($session.global_context.records).Count -ge 1 -and $session.global_context.policy.enforcement.spawn_interception -eq $false) "${label}: typed session-bootstrap boundary is incomplete"
        Assert-AnisGuardTest ($status.health_schema -eq 2 -and $status.tier_model -eq "3_repository_plus_3_global") "${label}: native health schema/tier model drifted"
        Assert-AnisGuardTest (@($status.repository_tiers.PSObject.Properties.Name).Count -eq 3 -and @($status.global_tiers.PSObject.Properties.Name).Count -eq 3) "${label}: native 3 + 3 tier health is incomplete"
        Assert-AnisGuardTest (@($status.auxiliary_surfaces.PSObject.Properties | Where-Object { $_.Value.tier -ne $false }).Count -eq 0) "${label}: auxiliary file was misreported as a tier"
        Assert-AnisGuardTest ($status.association_memory.tier -eq $false -and $status.association_memory.mode -eq "learn" -and $status.association_memory.association_retrieval_enabled -eq $true -and $status.association_memory.learning_enabled -eq $true -and $status.association_memory.learning_reason -eq "enabled_process_mode_learn") "${label}: HeLa generated state or learning reason was misreported"
        Assert-AnisGuardTest ($status.association_memory.retirement_policy -eq "reviewed_reversible_generated_state") "${label}: HeLa retirement policy boundary is incomplete"
        Assert-AnisGuardTest ($checkpointText -match '"global_memory_enabled":true' -and $checkpointText -match '"global_tier_presence":\{"core":true,"episodic":true,"archival":true\}' -and $checkpointText -match '"association_memory":\{"tier":false,"generated_state":true,"mode":"learn"' -and $checkpointText -match '"learning_enabled":true' -and $checkpointText -match '"bound_repository":') "${label}: checkpoint confirmation did not preserve live global-memory, HeLa, and server status"
        Assert-AnisGuardTest ($sourceText -match "windows-local-source-marker" -and $sourceText -notmatch "windows-local-core-marker" -and $sourceText -notmatch "windows-global-core-marker") "${label}: repository source filtering failed"
        Assert-AnisGuardTest ($globalText -match "windows-global-core-marker" -and $globalText -match "global_core.md" -and $globalText -notmatch "global_episodic.md|global_archival.md|windows-local-source-marker") "${label}: global core filtering/provenance failed"
        Assert-AnisGuardTest ($rejected.result.content[0].text -match "does not match") "${label}: native MCP did not reject foreign scope"
        foreach ($id in 8..13) {
            [void](Invoke-AnisGuardMcpTool $process $id "query_memory" @{ repo_scope = $repo; query = "bridge calibration"; tier = "source"; retrieval_mode = "associative" })
        }
        $lexical = [string](Invoke-AnisGuardMcpTool $process 14 "query_memory" @{ repo_scope = $repo; query = "orion destination"; tier = "source"; retrieval_mode = "lexical" }).result.content[0].text
        $associative = [string](Invoke-AnisGuardMcpTool $process 15 "query_memory" @{ repo_scope = $repo; query = "orion destination"; tier = "source"; retrieval_mode = "associative" }).result.content[0].text
        $learnedStatus = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 16 "get_memory_status" @{ repo_scope = $repo })
        $lifecycle = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 17 "inspect_hela_lifecycle" @{ repo_scope = $repo })
        Assert-AnisGuardTest ($lexical -match "service.py" -and $lexical -notmatch "associated.py") "${label}: lexical baseline unexpectedly promoted associated evidence"
        $assocPreview = if ($associative.Length -gt 450) { $associative.Substring(0, 450) + "..." } else { $associative }
        Assert-AnisGuardTest ($associative -match "associated.py" -and $associative -match "retrieval path associative" -and $associative -match "activated by" -and $associative -match "source=explicit_query" -and $associative -match "learning=persisted" -and $associative -match "reason=process_mode_learn") "${label}: native HeLa dual path or retrieval-policy reason did not report correctly (got=$assocPreview)"
        Assert-AnisGuardTest ($learnedStatus.association_memory.nodes -ge 2 -and $learnedStatus.association_memory.edges -ge 1 -and $learnedStatus.association_memory.records_query_text -eq $false) "${label}: native HeLa learning health is incomplete"
        Assert-AnisGuardTest ($lifecycle.schema -eq 2 -and $lifecycle.retention_profile -eq "long_rotation" -and $lifecycle.retention_by_evidence_type.repository_evidence.minimum_age_days -eq 180 -and $lifecycle.retention_by_evidence_type.core.protected -eq $true -and $lifecycle.generated_state_only -eq $true -and $lifecycle.underlying_evidence_deleted -eq $false -and $lifecycle.semantic_promotion_automatic -eq $false) "${label}: HeLa lifecycle inspection boundary is incomplete"
        Assert-AnisGuardTest ($lifecycle.hub_candidate_count -ge 1) "${label}: HeLa hub was not available for consolidation"
        $corePath = Join-Path $memory "core_memory.md"
        $coreBefore = [Convert]::ToBase64String([IO.File]::ReadAllBytes($corePath))
        $hubNodeId = [string]$lifecycle.hub_candidates[0].node_id
        $proposal = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 18 "propose_hela_consolidation" @{ repo_scope = $repo; hub_node_id = $hubNodeId; target = "core"; summary = "Windows bridge calibration routes share stable repository evidence"; evidence = "one hub and two active provenance-bound neighbors"; confidence = "verified" })
        $consolidations = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 19 "inspect_hela_consolidations" @{ repo_scope = $repo })
        Assert-AnisGuardTest ($proposal.status -eq "pending_review" -and $proposal.promotion_automatic -eq $false -and $consolidations.pending_review -eq 1) "${label}: HeLa consolidation proposal bypassed or missed review"
        $approval = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 20 "review_hela_consolidation" @{ repo_scope = $repo; candidate_id = $proposal.candidate_id; decision = "approve" })
        Assert-AnisGuardTest ($approval.sha256_bound -eq $true -and $approval.reverse_available -eq $true -and ((Get-Content -LiteralPath $corePath -Raw) -match [regex]::Escape([string]$proposal.candidate_id))) "${label}: reviewed HeLa core promotion was not receipt-bound"
        $reversal = Get-AnisGuardMcpContentJson (Invoke-AnisGuardMcpTool $process 21 "reverse_hela_consolidation" @{ repo_scope = $repo; receipt_id = $approval.receipt_id })
        $coreRestored = [Convert]::ToBase64String([IO.File]::ReadAllBytes($corePath))
        Assert-AnisGuardTest ($reversal.reversed_receipt_id -eq $approval.receipt_id -and $reversal.displaced_bytes_preserved -eq $true -and $coreRestored -eq $coreBefore) "${label}: HeLa consolidation reversal did not restore exact bytes"
        return [ordered]@{ state = "verified"; binary_sha256 = Get-AnisGuardTestHash $binary; version = $expectedNativeVersion; health_schema = 2; tier_model = "3_repository_plus_3_global"; tier_filters = "verified"; global_core_provenance = "verified"; global_context = "typed_session_bootstrap_verified"; hela_dual_path = "verified"; hela_lifecycle_inspection = "verified"; hela_consolidation = "behavior_verified"; protocol = "verified"; scope_rejection = "verified" }
    } finally {
        if ($process) {
            try { $process.StandardInput.BaseStream.Close() } catch {}
            try { if (-not $process.HasExited) { $process.Kill(); $process.WaitForExit(8000) | Out-Null } } catch {}
            $process.Dispose()
        }
    }
}

function Expand-AnisGuardPackage([string]$package, [string]$testRoot) {
    Assert-AnisGuardTest (Test-Path -LiteralPath $package -PathType Leaf) "Candidate ZIP does not exist: $package"
    $checkerPath = Join-Path $sourceRoot "scripts\check_public_artifacts.py"
    Assert-AnisGuardTest (Test-Path -LiteralPath $checkerPath -PathType Leaf) "Public artifact policy checker is missing: $checkerPath"
    $pythonCommand = Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1
    $pythonExecutable = $pythonCommand.Source
    $policyOutput = & $pythonExecutable $checkerPath $package 2>&1
    $policyExitCode = $LASTEXITCODE
    Assert-AnisGuardTest ($policyExitCode -eq 0) "Candidate ZIP failed the shared public-artifact policy: $($policyOutput -join ' ')"
    $destination = Join-Path $testRoot "candidate-package"
    Expand-Archive -LiteralPath $package -DestinationPath $destination -Force
    $roots = @(Get-ChildItem -LiteralPath $destination -Directory)
    Assert-AnisGuardTest ($roots.Count -eq 1) "Candidate ZIP must contain one release root."
    $root = $roots[0].FullName
    foreach ($relative in @("server.ps1", "server.py", "anisguard\platform\plugin_context.py", "plugin_context_contract.json", "scripts\local_acceptance.py", "gem-core.exe", "ui\index.html", "docs\WINDOWS_INSTALL_GUIDE.md")) {
        Assert-AnisGuardTest (Test-Path -LiteralPath (Join-Path $root $relative) -PathType Leaf) "Candidate ZIP is missing $relative"
    }
    foreach ($forbidden in @(".codex", "tests", "node_modules", "docs\NEXT_CONVERSATION_HANDOFF.md")) {
        Assert-AnisGuardTest (-not (Test-Path -LiteralPath (Join-Path $root $forbidden))) "Candidate ZIP contains forbidden local state: $forbidden"
    }
    return $root
}

function Resolve-AnisGuardLongTempPath {
    $candidate = if ($env:RUNNER_TEMP -and (Test-Path -LiteralPath $env:RUNNER_TEMP -PathType Container)) {
        [IO.Path]::GetFullPath($env:RUNNER_TEMP)
    } else {
        [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    }
    if (-not $candidate.Contains('~')) { return $candidate }
    if (-not ('AnisGuardTestLongPath' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class AnisGuardTestLongPath {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetLongPathName(string shortPath, StringBuilder longPath, uint bufferLength);
    public static string Resolve(string path) {
        StringBuilder sb = new StringBuilder(4096);
        uint len = GetLongPathName(path, sb, (uint)sb.Capacity);
        return (len > 0 && len < sb.Capacity) ? sb.ToString() : path;
    }
}
'@
    }
    return [AnisGuardTestLongPath]::Resolve($candidate)
}

$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$sourceNativeTarget = Join-Path $sourceRoot "gem-core.exe"
$resolvedNative = if ([string]::IsNullOrWhiteSpace($NativeBinaryPath)) {
    $sourceNativeTarget
} else {
    [IO.Path]::GetFullPath($NativeBinaryPath)
}
if (-not (Test-Path -LiteralPath $resolvedNative -PathType Leaf)) {
    throw "The Windows contract requires gem-core.exe for its dashboard and MCP checks. Missing file: $resolvedNative. Extract the Windows candidate ZIP and pass -NativeBinaryPath with the full path to its gem-core.exe."
}
if ((Test-Path -LiteralPath $sourceNativeTarget -PathType Leaf) -and
    (Get-AnisGuardTestHash $sourceNativeTarget) -cne (Get-AnisGuardTestHash $resolvedNative)) {
    throw "The source checkout already has a different gem-core.exe at $sourceNativeTarget. Use a clean checkout to qualify the candidate with -NativeBinaryPath."
}

$testRoot = Join-Path (Resolve-AnisGuardLongTempPath) ("anisguard-windows-contract-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $testRoot | Out-Null

$stagedSourceNative = $null
try {
    if (-not (Test-Path -LiteralPath $sourceNativeTarget -PathType Leaf)) {
        [IO.File]::Copy($resolvedNative, $sourceNativeTarget, $false)
        $stagedSourceNative = $sourceNativeTarget
    }
    $results = [ordered]@{
        schema = 1
        platform = "windows_native"
        source_server = Test-AnisGuardPowerShellServer $sourceRoot $testRoot "source"
        source_native_mcp = Test-AnisGuardNativeMcp $sourceRoot $testRoot "source" $resolvedNative
        client_loaded = "not_tested_requires_fresh_client"
        behavior_accepted = "not_tested_requires_user_visible_task"
    }
    if ($PackagePath) {
        $packageRoot = Expand-AnisGuardPackage ([IO.Path]::GetFullPath($PackagePath)) $testRoot
        $results["candidate_package_server"] = Test-AnisGuardPowerShellServer $packageRoot $testRoot "package"
        $results["candidate_package_native_mcp"] = Test-AnisGuardNativeMcp $packageRoot $testRoot "package"
    }
    $results | ConvertTo-Json -Depth 12
} finally {
    if ($stagedSourceNative) {
        Remove-Item -LiteralPath $stagedSourceNative -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue
}
