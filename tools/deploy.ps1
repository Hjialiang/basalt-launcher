# Deploy the repo's source files into the runnable workspace.
#
#   repo:      <repo>\                        (this git checkout)
#   workspace: C:\AI-Models\basalt-launcher   (launcher + data, no .git)
#
# Only source files are copied; the workspace keeps data\, *.lnk and anything
# else it has. Files that are repo-only (docs, tools, ...) are removed from the
# workspace if they are still there.
param(
    [string]$Target = "C:\AI-Models\basalt-launcher",
    [switch]$Exe          # 发布形态：只放单文件 exe，不放 Python 源码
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

if ($Exe) {
    $built = Join-Path $repo 'dist\BasaltLauncher.exe'
    if (-not (Test-Path -LiteralPath $built)) { throw "build first: $built not found (tools\build.ps1)" }
    $running = Get-Process -Name 'BasaltLauncher' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($workspace, 'OrdinalIgnoreCase') }
    if ($running) {
        Write-Host "  stop running launcher ($($running.Id -join ','))"
        $running | Stop-Process -Force
        Start-Sleep -Seconds 3
    }
    Copy-Item -LiteralPath $built -Destination (Join-Path $workspace 'BasaltLauncher.exe') -Force
    Write-Host '  exe  BasaltLauncher.exe'
    foreach ($f in @('README.md', 'LICENSE', 'requirements.txt', 'allow-firewall.ps1')) {
        $src = Join-Path $repo $f
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $workspace $f) -Force }
    }
    # 发布形态不保留源码与开发脚本
    foreach ($stale in @('app.py', 'launcher', 'web', 'run.ps1', 'docs', 'tools', 'README.en.md', '.gitignore')) {
        $path = Join-Path $workspace $stale
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Recurse -Force
            Write-Host "  rm   $stale"
        }
    }
    Write-Host ''
    Write-Host "published exe to $workspace"
    return
}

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
