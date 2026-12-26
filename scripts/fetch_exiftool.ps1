<#
.SYNOPSIS
    Downloads the official 64-bit Windows ExifTool binary into vendor/exiftool/
    so MomentSort can bundle it inside the Windows standalone build and installer.
#>
param(
    [string]$TargetDir = (Join-Path $PSScriptRoot "..\vendor\exiftool")
)

$ErrorActionPreference = "Stop"

Write-Host "Checking latest ExifTool download link from exiftool.org..."
$html = (Invoke-WebRequest -Uri "https://exiftool.org/" -UseBasicParsing).Content
$match = [regex]::Match($html, 'https://[^"''>\s]+exiftool-[0-9.]+_64\.zip(?:/download)?')
if ($match.Success) {
    $url = $match.Value
    $verMatch = [regex]::Match($url, 'exiftool-([0-9.]+)_64\.zip')
    $version = if ($verMatch.Success) { $verMatch.Groups[1].Value } else { "latest" }
} else {
    $version = ([string](Invoke-RestMethod -Uri "https://exiftool.org/ver.txt")).Trim()
    $url = "https://sourceforge.net/projects/exiftool/files/exiftool-${version}_64.zip/download"
}

$zipName = "exiftool-${version}_64.zip"
$tempZip = Join-Path $env:TEMP $zipName
$tempExtract = Join-Path $env:TEMP "exiftool_extract_$version"

Write-Host "Downloading $url ..."
Invoke-WebRequest -Uri $url -UserAgent "curl/8.5.0" -OutFile $tempZip -MaximumRedirection 10

$sig = [System.IO.File]::ReadAllBytes($tempZip)[0..1]
if ($sig[0] -ne 0x50 -or $sig[1] -ne 0x4B) {
    throw "Downloaded file is not a valid ZIP archive (expected PK header)."
}

if (Test-Path $tempExtract) {
    Remove-Item -Recurse -Force $tempExtract
}
Expand-Archive -Path $tempZip -DestinationPath $tempExtract -Force

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$innerRoot = Get-ChildItem -Path $tempExtract -Directory | Select-Object -First 1
if (-not $innerRoot) {
    $innerRoot = Get-Item $tempExtract
}

$exeSrc = Get-ChildItem -Path $innerRoot.FullName -Filter "exiftool*.exe" | Select-Object -First 1
if (-not $exeSrc) {
    throw "exiftool.exe not found inside extracted archive."
}

Copy-Item -Path $exeSrc.FullName -Destination (Join-Path $TargetDir "exiftool.exe") -Force
$filesDir = Join-Path $innerRoot.FullName "exiftool_files"
if (Test-Path $filesDir) {
    Copy-Item -Path $filesDir -Destination (Join-Path $TargetDir "exiftool_files") -Recurse -Force
}

Remove-Item -Force $tempZip -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $tempExtract -ErrorAction SilentlyContinue

Write-Host "ExifTool v$version installed into $TargetDir"
