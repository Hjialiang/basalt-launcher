# Start Basalt Launcher in the foreground (console visible, useful for errors)
param(
    [switch]$NoWindow,
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root 'runtime\python\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

$pyArgs = @('-m', 'launcher.main')
if ($NoWindow) { $pyArgs += '--no-window' }
if ($Port -gt 0) { $pyArgs += @('--port', "$Port") }

Push-Location $root
try {
    & $py @pyArgs
} finally {
    Pop-Location
}
