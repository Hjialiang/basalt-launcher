# Start Basalt Launcher in the foreground (console visible, useful for errors).
# Uses runtime\python if present, otherwise the system Python on PATH.
param(
    [switch]$NoWindow,
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

$py = Join-Path $root 'runtime\python\Scripts\python.exe'
if (-not (Test-Path $py)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host 'Python was not found. Install Python 3.10+ and make sure "python" is on PATH.'
        exit 1
    }
    $py = $cmd.Source
}

$pyArgs = @('-m', 'launcher.main')
if ($NoWindow) { $pyArgs += '--no-window' }
if ($Port -gt 0) { $pyArgs += @('--port', "$Port") }

Push-Location $root
try {
    & $py @pyArgs
} finally {
    Pop-Location
}
