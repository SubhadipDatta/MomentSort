<#
.SYNOPSIS
    Builds the Windows standalone MomentSort package (x64 or arm64) and optional
    Setup .exe / portable release ZIP.
#>
param(
    [switch]$FetchExifTool,
    [switch]$SkipTests,
    [switch]$PackageZip,
    [ValidateSet("auto", "x64", "arm64")]
    [string]$Arch = "auto"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $RepoRoot

if ($Arch -eq "auto") {
    $procArch = $env:PROCESSOR_ARCHITECTURE
    if ($procArch -eq "ARM64" -or $env:PROCESSOR_ARCHITEW6432 -eq "ARM64") {
        $Arch = "arm64"
    } else {
        $Arch = "x64"
    }
}

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $sysPy = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($sysPy) {
        $Python = $sysPy.Source
    } else {
        throw "Python environment not found at $Python and python.exe is not on PATH."
    }
}

if ($FetchExifTool -or -not (Test-Path (Join-Path $RepoRoot "vendor\exiftool\exiftool.exe"))) {
    & (Join-Path $RepoRoot "scripts\fetch_exiftool.ps1")
}

if (-not $SkipTests) {
    Write-Host "Running pytest before building..."
    & $Python -m pytest -v
    if ($LASTEXITCODE -ne 0) {
        throw "Tests failed. Aborting build."
    }
}

Write-Host "Building MomentSort ($Arch) with PyInstaller..."
$AddDataArgs = @()
if (Test-Path (Join-Path $RepoRoot "assets")) {
    $AddDataArgs += "--add-data"
    $AddDataArgs += "assets;assets"
}
if (Test-Path (Join-Path $RepoRoot "docs\MomentSort_User_Guide.pdf")) {
    $AddDataArgs += "--add-data"
    $AddDataArgs += "docs\MomentSort_User_Guide.pdf;docs"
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

if ($PackageZip) {
    $ZipOut = Join-Path $RepoRoot "dist\MomentSort-windows-$Arch.zip"
    if (Test-Path $ZipOut) {
        Remove-Item -Force $ZipOut
    }
    Compress-Archive -Path "$RepoRoot\dist\MomentSort\*" -DestinationPath $ZipOut -CompressionLevel Optimal
    Write-Host "Portable ZIP archive created: $ZipOut"
}

$Iscc = Get-Command "iscc.exe" -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    if (Test-Path $DefaultIscc) {
        $Iscc = Get-Item $DefaultIscc
    }
}

if ($Iscc -and $Arch -eq "x64") {
    Write-Host "Compiling Windows installer with Inno Setup..."
    & $Iscc (Join-Path $PSScriptRoot "momentsort.iss")
    Write-Host "Installer created inside: $RepoRoot\packaging\windows\Output\"
} elseif (-not $Iscc) {
    Write-Host "Inno Setup (ISCC.exe) not found. Skipping Setup .exe creation."
}
