# 打包发布版本：BasaltLauncher-v<版本>-windows-x64.zip
#
#   powershell -ExecutionPolicy Bypass -File tools\package.ps1
#   powershell -ExecutionPolicy Bypass -File tools\package.ps1 -Exe dist\BasaltLauncher.exe
#
# 压缩包结构（data / engines 为空目录，启动器首次运行会直接使用）：
#   BasaltLauncher\
#   ├─ BasaltLauncher.exe
#   ├─ data\
#   └─ engines\
param(
    [string]$Exe = "",
    [string]$OutDir = "",
    [string]$Version = "",
    [string]$Platform = "windows-x64"
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not $Exe) { $Exe = Join-Path $repo 'dist\BasaltLauncher.exe' }
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist' }
if (-not $Version) {
    $init = Join-Path $repo 'launcher\__init__.py'
    $match = Select-String -LiteralPath $init -Pattern '__version__\s*=\s*"([^"]+)"'
    if (-not $match) { throw "cannot read version from $init" }
    $Version = $match.Matches[0].Groups[1].Value
}
if (-not (Test-Path -LiteralPath $Exe)) { throw "no exe at ${Exe}: build it first" }
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }

$name = "BasaltLauncher-v$Version-$Platform"
$zip = Join-Path $OutDir "$name.zip"
$root = Join-Path ([System.IO.Path]::GetTempPath()) "$name-root"
$stage = Join-Path $root 'BasaltLauncher'

Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $stage -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stage 'data') | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stage 'engines') | Out-Null
Copy-Item -LiteralPath $Exe -Destination (Join-Path $stage 'BasaltLauncher.exe')

Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $stage, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)

Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue

$archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
try {
    $entries = $archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') } | Sort-Object
} finally {
    $archive.Dispose()
}
foreach ($required in @('BasaltLauncher/BasaltLauncher.exe',
                        'BasaltLauncher/data/', 'BasaltLauncher/engines/')) {
    if ($entries -notcontains $required) { throw "zip is missing $required`n$($entries -join "`n")" }
}

$size = (Get-Item -LiteralPath $zip).Length / 1MB
Write-Host ('packaged: {0} ({1:N2} MB)' -f $zip, $size)
Write-Host ('  version {0} · {1}' -f $Version, $Platform)
Write-Host ('  entries: {0}' -f ($entries -join ', '))
Write-Output $zip
