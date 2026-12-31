param(
    [switch]$Analyze
)

$ErrorActionPreference = "Stop"

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$excludedParts = @(
    ".agents",
    ".codex",
    ".git",
    ".venv",
    ".runtime",
    "build",
    "dist",
    "node_modules",
    "release-bundle"
)
$scripts = @(
    Get-ChildItem -LiteralPath $repoRoot -Filter "*.ps1" -File -Recurse |
        Where-Object {
            $relative = $_.FullName.Substring($repoRoot.Length).TrimStart("/", "\")
            $parts = $relative -split "[\\/]"
            -not ($parts | Where-Object { $excludedParts -contains $_ })
        } |
        Sort-Object FullName
)

$checked = 0
$failed = 0
if ($Analyze) {
    Import-Module PSScriptAnalyzer -RequiredVersion "1.25.0" -ErrorAction Stop
}
foreach ($script in $scripts) {
    $path = $script.FullName
    $relativePath = $path.Substring($repoRoot.Length).TrimStart("/", "\")
    $checked++
    $tokens = $null
    $errors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile(
        $path,
        [ref]$tokens,
        [ref]$errors
    )
    if ($errors.Count -gt 0) {
        Write-Host "PowerShell parse errors in $relativePath" -ForegroundColor Red
        foreach ($parseError in $errors) {
            Write-Host "  line $($parseError.Extent.StartLineNumber): $($parseError.Message)" -ForegroundColor Red
        }
        $failed++
    }
    if ($Analyze) {
        $analysis = @(Invoke-ScriptAnalyzer -Path $path -Severity Error)
        if ($analysis.Count -gt 0) {
            Write-Host "PSScriptAnalyzer errors in $relativePath" -ForegroundColor Red
            $analysis | Format-Table RuleName, Line, Message -AutoSize
            $failed++
        }
    }
}

if ($failed -gt 0) {
    throw "$failed PowerShell file(s) failed validation."
}

Write-Host "PowerShell syntax passed for $checked maintained scripts."
if ($Analyze) {
    Write-Host "PSScriptAnalyzer error-severity policy passed for $checked maintained scripts."
}
