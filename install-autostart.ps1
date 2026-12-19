# Adds a shortcut to your Windows Startup folder so the platform starts (minimized) every time you log in.
# Undo with remove-autostart.ps1, or delete "Sports Intelligence.lnk" from the Startup folder (Win+R -> shell:startup).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'Sports Intelligence.lnk'

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\start.ps1`" -AtLogin"
$s.WorkingDirectory = $root
$s.WindowStyle = 7  # minimized
$s.Description = 'Start the Sports Intelligence platform'
$s.Save()

Write-Host "Auto-start installed: $lnk"
