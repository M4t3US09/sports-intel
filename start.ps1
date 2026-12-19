# Starts the Sports Intelligence platform without Claude: API on :8000, website on :3000.
#   start.cmd            -> starts what is not already running, then opens the browser
#   start.ps1 -AtLogin   -> used by the Windows Startup entry: minimized windows, no browser
param([switch]$AtLogin)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Test-Port([int]$port) {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

$py = "C:\Users\Asus\AppData\Local\Python\pythoncore-3.15-64\python.exe"
if (-not (Test-Path $py)) {
    $cmd = Get-Command py -ErrorAction SilentlyContinue
    $py = if ($cmd) { $cmd.Source } else { "python" }
}

# First run: create backend/.env with a random login secret and automatic data refresh switched on.
$envFile = Join-Path $root "backend\.env"
if (-not (Test-Path $envFile)) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = [Convert]::ToBase64String($bytes)
    (Get-Content (Join-Path $root "backend\.env.example")) `
        -replace '^JWT_SECRET=.*', "JWT_SECRET=$secret" `
        -replace '^SCHEDULER_ENABLED=.*', 'SCHEDULER_ENABLED=true' |
        Set-Content -Encoding utf8 $envFile
}

# First run (or after copying the folder): install website dependencies and build if needed.
Push-Location (Join-Path $root "frontend")
if (-not (Test-Path "node_modules")) { npm install }
if (-not (Test-Path ".next\BUILD_ID")) { npm run build }
Pop-Location

$style = if ($AtLogin) { "Minimized" } else { "Normal" }
$started = $false
if (-not (Test-Port 8000)) {
    Start-Process powershell -WindowStyle $style -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='Sports API'; Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --port 8000"
    $started = $true
}
if (-not (Test-Port 3000)) {
    Start-Process powershell -WindowStyle $style -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='Sports Web'; Set-Location '$root\frontend'; npm start"
    $started = $true
}

# Public link for friends: Cloudflare quick tunnel. The address changes every time the tunnel starts,
# so the current one is saved to site-link.txt in this folder.
$cf = @("${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe", "$env:ProgramFiles\cloudflared\cloudflared.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
$linkFile = Join-Path $root "site-link.txt"
if ($cf -and -not (Get-Process cloudflared -ErrorAction SilentlyContinue)) {
    $log = Join-Path $root "tunnel.log"
    Remove-Item $log, $linkFile -ErrorAction SilentlyContinue
    Start-Process powershell -WindowStyle Minimized -ArgumentList "-NoExit", "-Command", "`$host.UI.RawUI.WindowTitle='Sports Tunnel'; & '$cf' tunnel --no-autoupdate --url http://localhost:3000 --logfile '$log'"
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 1
        $m = if (Test-Path $log) { Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1 }
        if ($m) { $m.Matches[0].Value | Set-Content -Encoding ascii $linkFile; break }
    }
}

if (-not $AtLogin) {
    if ($started) { Start-Sleep -Seconds 8 }
    Start-Process "http://localhost:3000"
    if (Test-Path $linkFile) { Write-Host "Link for friends: $(Get-Content $linkFile)" }
}
