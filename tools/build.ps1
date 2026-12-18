# Build a single-file, self-contained BasaltLauncher.exe with PyInstaller.
#
#   python -m pip install pyinstaller psutil
#   powershell -ExecutionPolicy Bypass -File tools\build.ps1
#
# Output: dist\BasaltLauncher.exe
# The exe bundles the Python runtime and the web/ assets; the engine still needs
# its own Python with numpy/jinja2/... (reported by Settings -> self-check).
# psutil is bundled into the launcher itself for richer telemetry (network
# throughput, CPU frequency, disk I/O rates); without it the monitor page
# degrades gracefully and shows "需要 psutil".
param(
    [switch]$Console,   # build with a console window (useful for debugging)
    [switch]$Package    # also produce dist\BasaltLauncher-v<version>-windows-x64.zip
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location $repo
try {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw 'python not found on PATH'
    }
    $versionFile = & python tools\make_version_info.py
    if (-not (Test-Path -LiteralPath $versionFile)) { throw "version file not generated" }
    $pyArgs = @(
        '-m', 'PyInstaller',
        '--noconfirm', '--clean', '--onefile',
        '--name', 'BasaltLauncher',
        '--icon', 'web\icon.ico',
        '--version-file', $versionFile,
        '--add-data', 'web;web',
        '--hidden-import', 'winreg',
        '--hidden-import', 'clr',
        '--hidden-import', 'webview.platforms.edgechromium',
        '--collect-all', 'webview',
        '--collect-all', 'pythonnet',
        '--collect-all', 'psutil',
        '--exclude-module', 'tkinter',
        '--exclude-module', 'unittest',
        '--exclude-module', 'pydoc',
        'app.py'
    )
    if (-not $Console) { $pyArgs = $pyArgs[0..4] + @('--windowed') + $pyArgs[5..($pyArgs.Count - 1)] }

    Write-Host "building: python $($pyArgs -join ' ')"
    & python @pyArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

    $exe = Join-Path $repo 'dist\BasaltLauncher.exe'
    if (-not (Test-Path $exe)) { throw "expected $exe" }
    $size = (Get-Item $exe).Length / 1MB
    Write-Host ('built: {0} ({1:N1} MB)' -f $exe, $size)

    if ($Package) {
        & (Join-Path $PSScriptRoot 'package.ps1') -Exe $exe
    }
} finally {
    Pop-Location
}
