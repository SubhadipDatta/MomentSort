<#
.SYNOPSIS
    Installs the standalone MomentSort Windows build into %LOCALAPPDATA%\Programs\MomentSort
    and creates Start Menu and Desktop shortcuts (no administrator privileges required).
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\MomentSort"),
    [switch]$NoDesktopShortcut
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$DistDir = Join-Path $RepoRoot "dist\MomentSort"
$ExeSource = Join-Path $DistDir "MomentSort.exe"

if (-not (Test-Path $ExeSource)) {
    throw "Standalone build not found at $ExeSource. Run packaging\windows\build_windows.ps1 first."
}

$running = Get-Process -Name "MomentSort" -ErrorAction SilentlyContinue
if ($running) {
    throw "MomentSort is currently running (PID $($running.Id -join ', ')). Please close MomentSort first and re-run install_windows.ps1."
}

Write-Host "Installing MomentSort into $InstallDir ..."
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
& robocopy $DistDir $InstallDir /MIR /NFL /NDL /NJH /NJS /R:3 /W:1 | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "Failed to mirror files into $InstallDir (robocopy exit code $LASTEXITCODE)."
}
$global:LASTEXITCODE = 0

$InstalledExe = Join-Path $InstallDir "MomentSort.exe"
$IconPath = Join-Path $InstallDir "_internal\assets\momentsort.ico"
if (-not (Test-Path $IconPath)) {
    $IconPath = $InstalledExe
}

$WshShell = New-Object -ComObject WScript.Shell

# Start Menu shortcut
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$StartMenuLink = Join-Path $StartMenuDir "MomentSort.lnk"
$sc = $WshShell.CreateShortcut($StartMenuLink)
$sc.TargetPath = $InstalledExe
$sc.WorkingDirectory = $InstallDir
$sc.IconLocation = $IconPath
$sc.Description = "MomentSort - Photo & Video Organizer"
$sc.Save()

# Desktop shortcut
if (-not $NoDesktopShortcut) {
    $DesktopDir = [Environment]::GetFolderPath("Desktop")
    $DesktopLink = Join-Path $DesktopDir "MomentSort.lnk"
    $dsc = $WshShell.CreateShortcut($DesktopLink)
    $dsc.TargetPath = $InstalledExe
    $dsc.WorkingDirectory = $InstallDir
    $dsc.IconLocation = $IconPath
    $dsc.Description = "MomentSort - Photo & Video Organizer"
    $dsc.Save()
}

Write-Host "MomentSort installed successfully!"
Write-Host "Executable: $InstalledExe"
Write-Host "Start Menu shortcut: $StartMenuLink"
