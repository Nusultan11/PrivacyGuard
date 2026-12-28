# Accept only preselected public text or safe aggregates from the caller's pipeline.
param(
    [string[]]$Queries,
    [ValidateSet('codex', 'claude-code', 'antigravity')][string]$Client = 'codex'
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$manifest = Join-Path $PSScriptRoot '../../.mcp.json'
$server = (Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json).mcpServers.'context-mode'
$launch = $server.args
if ($server.command -ne 'docker' -or $launch[0] -ne 'run' -or
    $launch[-1] -notmatch '^pg-context-mode:\d+\.\d+\.\d+$') {
    throw 'Missing or invalid Context Mode manifest'
}
if ($Client -eq 'codex') { $launch += '--codex' }
if (!$Queries.Count -or $Queries.Count -gt 12 -or $args.Count -or
    @($Queries | Where-Object { [string]::IsNullOrWhiteSpace($_) -or $_.Length -gt 256 -or $_ -eq '--codex' }).Count) {
    throw 'Invalid search queries'
}
$input | docker @launch @Queries
if ($LASTEXITCODE) { throw 'Context Mode failed. Check original evidence with native tools.' }
