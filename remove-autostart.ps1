# Removes the Windows Startup shortcut created by install-autostart.ps1.
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Sports Intelligence.lnk'
if (Test-Path $lnk) { Remove-Item $lnk; Write-Host "Auto-start removed." } else { Write-Host "Auto-start was not installed." }
