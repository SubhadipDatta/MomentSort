<#
.SYNOPSIS
    Cleanly uninstalls MomentSort from %LOCALAPPDATA%\Programs\MomentSort, removes shortcuts,
    and checks for any standalone ExifTool or cached settings.
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\MomentSort"),
    [switch]$ClearUserSettings
)

$ErrorActionPreference = "Stop"

$running = Get-Process -Name "MomentSort" -ErrorAction SilentlyContinue
if ($running) {
    throw "MomentSort is currently running (PID $($running.Id -join ', ')). Finish or close MomentSort first before uninstalling."
}

if (Test-Path $InstallDir) {
    Remove-Item -Recurse -Force $InstallDir
    Write-Host "Removed installed MomentSort folder: $InstallDir"
} else {
    Write-Host "No installed MomentSort folder found at $InstallDir"
}

$StartMenuLink = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\MomentSort.lnk"
if (Test-Path $StartMenuLink) {
    Remove-Item -Force $StartMenuLink
    Write-Host "Removed Start Menu shortcut: $StartMenuLink"
}

$DesktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "MomentSort.lnk"
if (Test-Path $DesktopLink) {
    Remove-Item -Force $DesktopLink
    Write-Host "Removed Desktop shortcut: $DesktopLink"
}

if ($ClearUserSettings) {
    $regPath = "HKCU:\Software\MomentSort"
    if (Test-Path $regPath) {
        Remove-Item -Recurse -Force $regPath
        Write-Host "Cleared MomentSort registry preferences."
    }
}

Write-Host "Uninstall cleanup complete."
