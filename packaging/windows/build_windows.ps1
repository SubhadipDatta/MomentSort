<#
.SYNOPSIS
    Builds the Windows standalone MomentSort package and (if Inno Setup is installed)
    the Windows Setup .exe installer.
#>
param(
    [switch]$FetchExifTool
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $RepoRoot

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment not found at $Python. Create it and install requirements-dev.txt first."
}

if ($FetchExifTool -or -not (Test-Path (Join-Path $RepoRoot "vendor\exiftool\exiftool.exe"))) {
    & (Join-Path $RepoRoot "scripts\fetch_exiftool.ps1")
}

Write-Host "Running pytest before building..."
& $Python -m pytest -v
if ($LASTEXITCODE -ne 0) {
    throw "Tests failed. Aborting build."
}

Write-Host "Building MomentSort with PyInstaller..."
$AddDataArgs = @()
if (Test-Path (Join-Path $RepoRoot "assets")) {
    $AddDataArgs += "--add-data"
    $AddDataArgs += "assets;assets"
}
if (Test-Path (Join-Path $RepoRoot "docs")) {
    $AddDataArgs += "--add-data"
    $AddDataArgs += "docs;docs"
}
if (Test-Path (Join-Path $RepoRoot "vendor\exiftool\exiftool.exe")) {
    $AddDataArgs += "--add-data"
    $AddDataArgs += "vendor\exiftool;vendor\exiftool"
}
$IconArgs = @()
$IconPath = Join-Path $RepoRoot "assets\momentsort.ico"
if (Test-Path $IconPath) {
    $IconArgs += "--icon"
    $IconArgs += $IconPath
}
$ExtraBins = @()
$BasePrefix = (& $Python -c "import sys; print(sys.base_prefix)").Trim()
$CondaLibBin = Join-Path $BasePrefix "Library\bin"
if (Test-Path $CondaLibBin) {
    foreach ($dllName in @("libcrypto-3-x64.dll", "libssl-3-x64.dll", "ffi-8.dll", "liblzma.dll", "libbz2.dll", "libexpat.dll", "libmpdec-4.dll")) {
        $dllPath = Join-Path $CondaLibBin $dllName
        if (Test-Path $dllPath) {
            $ExtraBins += "--add-binary"
            $ExtraBins += "${dllPath};."
        }
    }
}

& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --onedir `
    --name MomentSort `
    --paths src `
    @ExtraBins `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    @IconArgs `
    @AddDataArgs `
    src\momentsort\__main__.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed."
}

Write-Host "Standalone build created at: $RepoRoot\dist\MomentSort\MomentSort.exe"

$Iscc = Get-Command "iscc.exe" -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    if (Test-Path $DefaultIscc) {
        $Iscc = Get-Item $DefaultIscc
    }
}

if ($Iscc) {
    Write-Host "Compiling Windows installer with Inno Setup..."
    & $Iscc (Join-Path $PSScriptRoot "momentsort.iss")
    Write-Host "Installer created inside: $RepoRoot\packaging\windows\Output\"
} else {
    Write-Host "Inno Setup (ISCC.exe) not found. Install Inno Setup 6 to compile momentsort.iss into a Setup .exe."
}
