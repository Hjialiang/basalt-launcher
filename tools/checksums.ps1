# Generate SHA256SUMS.txt for the built artifacts.
#
#   powershell -ExecutionPolicy Bypass -File tools\checksums.ps1
#
# Optional signing (either one, if the tool is available):
#   gpg  --detach-sign --armor dist\SHA256SUMS.txt        (needs your secret key)
#   minisign -Sm dist\SHA256SUMS.txt                      (needs your key)
# Nothing is signed automatically: the key must stay with the maintainer.
param(
    [string]$Path = (Join-Path (Split-Path -Parent $PSScriptRoot) 'dist')
)

$ErrorActionPreference = 'Stop'
$dir = if ([System.IO.Path]::IsPathRooted($Path)) { $Path } else { Join-Path (Get-Location) $Path }
$dir = [System.IO.Path]::GetFullPath($dir)
if (-not (Test-Path -LiteralPath $dir)) { throw "no such directory: $dir" }

$files = Get-ChildItem -LiteralPath $dir -File |
    Where-Object { $_.Extension -in '.exe', '.zip', '.msi' } |
    Sort-Object Name
if (-not $files) { throw "no artifacts in $dir" }

$lines = foreach ($f in $files) {
    $hash = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    '{0}  {1}' -f $hash, $f.Name
}

$out = Join-Path $dir 'SHA256SUMS.txt'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($out, ($lines -join "`n") + "`n", $utf8)

Write-Host "wrote $out"
$lines | ForEach-Object { Write-Host "  $_" }

$signed = $false
if (Get-Command gpg -ErrorAction SilentlyContinue) {
    Write-Host 'gpg found: sign with  gpg --detach-sign --armor SHA256SUMS.txt'
}
if (Get-Command minisign -ErrorAction SilentlyContinue) {
    Write-Host 'minisign found: sign with  minisign -Sm SHA256SUMS.txt'
}
if (-not $signed) {
    Write-Host 'SHA256SUMS.txt is not signed yet (signing needs the private key, which stays with you).'
}
