<#
.SYNOPSIS
Creates a Desktop shortcut for the BlingHire One-Click Demo Dashboard.
#>
$ErrorActionPreference = "Stop"

$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$targetBat = Join-Path $projectDir "Run_Demo_Dashboard.bat"
$desktopPath = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktopPath "BlingHire Demo Runner.lnk"

$wshShell = New-Object -ComObject WScript.Shell
$shortcut = $wshShell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $targetBat
$shortcut.WorkingDirectory = $projectDir
$shortcut.Description = "Launch the BlingHire Automated E2E Demo Dashboard"
$shortcut.IconLocation = "$env:SystemRoot\System32\SHELL32.dll,137"
$shortcut.Save()

Write-Host "Desktop shortcut created: $shortcutPath"
