# Deploy the repo's source files into the runnable workspace.
#
#   repo:      <repo>\                        (this git checkout)
#   workspace: C:\AI-Models\basalt-launcher   (launcher + data, no .git)
#
# Only source files are copied; the workspace keeps data\, *.lnk and anything
# else it has. Files that are repo-only (docs, tools, ...) are removed from the
# workspace if they are still there.
param(
    [string]$Target = "C:\AI-Models\basalt-launcher"
)

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
if (-not $repo -or -not (Test-Path (Join-Path $repo 'app.py'))) {
    throw "cannot locate the repo root from $PSScriptRoot"
}

$workspace = [System.IO.Path]::GetFullPath($Target)
if (-not (Test-Path -LiteralPath $workspace)) { throw "workspace not found: $workspace" }
if (Test-Path -LiteralPath (Join-Path $workspace '.git')) {
    throw "$workspace looks like a git repository (has .git). Refusing to deploy into a repo."
}
if ($workspace.TrimEnd('\') -eq $repo.TrimEnd('\')) {
    throw 'target is the repo itself; pass the workspace path'
}

Write-Host "repo      $repo"
Write-Host "workspace $workspace"
Write-Host ""

foreach ($dir in @('launcher', 'web')) {
    $src = Join-Path $repo $dir
    $dst = Join-Path $workspace $dir
    if (-not (Test-Path -LiteralPath $src)) { continue }
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
    Write-Host "  dir  $dir"
}

foreach ($file in @('app.py', 'requirements.txt', 'README.md', 'LICENSE',
                    'start.bat', 'run.ps1', 'allow-firewall.ps1')) {
    $src = Join-Path $repo $file
    if (-not (Test-Path -LiteralPath $src)) { continue }
    Copy-Item -LiteralPath $src -Destination (Join-Path $workspace $file) -Force
    Write-Host "  file $file"
}

foreach ($stale in @('docs', 'tools', 'README.en.md', '.gitignore')) {
    $path = Join-Path $workspace $stale
    if (Test-Path -LiteralPath $path) {
        Remove-Item -LiteralPath $path -Recurse -Force
        Write-Host "  rm   $stale"
    }
}

Write-Host ""
Write-Host "deployed to $workspace"
