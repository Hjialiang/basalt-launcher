# Allow inbound TCP for the launcher's LAN web UI (asks for admin once).
# Usage: right-click -> Run with PowerShell, then confirm the UAC prompt.
$port = 8799
$rule = "Basalt Launcher (TCP $port)"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting administrator rights... (confirm the UAC prompt)"
    Start-Process powershell -Verb RunAs -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`""
    )
    exit
}

Write-Host "Allowing TCP $port (private/domain networks)..."
netsh advfirewall firewall delete rule name="$rule" | Out-Null
netsh advfirewall firewall add rule name="$rule" dir=in action=allow protocol=TCP localport=$port profile=private,domain
if ($LASTEXITCODE -eq 0) {
    Write-Host "Done: other machines on the LAN can open http://<this-pc-ip>:$port/"
} else {
    Write-Host "Failed: please run this from an elevated PowerShell window"
}
Read-Host "Press Enter to close"
