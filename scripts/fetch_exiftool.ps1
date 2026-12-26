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
$relMatch = [regex]::Match($html, 'exiftool-([0-9.]+)_64\.zip')
$version = if ($relMatch.Success) { $relMatch.Groups[1].Value } else { ([string](Invoke-RestMethod -Uri "https://exiftool.org/ver.txt")).Trim() }

$urls = [System.Collections.Generic.List[string]]::new()
$urls.Add("https://exiftool.org/exiftool-${version}_64.zip")
if ($match.Success -and ($match.Value -notin $urls)) {
    $urls.Add($match.Value)
}
$sfUrl = "https://sourceforge.net/projects/exiftool/files/exiftool-${version}_64.zip/download"
if ($sfUrl -notin $urls) {
    $urls.Add($sfUrl)
}

$zipName = "exiftool-${version}_64.zip"
$tempZip = Join-Path $env:TEMP $zipName
$tempExtract = Join-Path $env:TEMP "exiftool_extract_$version"

$downloaded = $false
for ($attempt = 1; $attempt -le 4 -and -not $downloaded; $attempt++) {
    foreach ($candidate in $urls) {
        Write-Host "Downloading $candidate (attempt $attempt)..."
        try {
            Invoke-WebRequest -Uri $candidate -UserAgent "curl/8.5.0" -OutFile $tempZip -MaximumRedirection 10
            $sig = [System.IO.File]::ReadAllBytes($tempZip)[0..1]
            if ($sig[0] -eq 0x50 -and $sig[1] -eq 0x4B) {
                $downloaded = $true
                break
            }
            Write-Warning "Downloaded response from $candidate was not a valid ZIP archive."
        } catch {
            Write-Warning "Failed to download from ${candidate}: $_"
        }
    }
    if (-not $downloaded -and $attempt -lt 4) {
        Start-Sleep -Seconds (3 * $attempt)
    }
}
if (-not $downloaded) {
    throw "Failed to download valid ExifTool v$version ZIP archive from all mirrors."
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
