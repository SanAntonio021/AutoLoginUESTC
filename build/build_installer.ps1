[CmdletBinding()]
param(
    [string]$IsccPath = '',
    [string]$BundleRoot = '',
    [string]$OutputRoot = ''
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $BundleRoot) { $BundleRoot = Join-Path $projectRoot 'dist\AutoLoginUESTC' }
if (-not $OutputRoot) { $OutputRoot = Join-Path $projectRoot 'installer\output' }
if (-not $IsccPath) {
    $candidates = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
        (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
    )
    $IsccPath = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $IsccPath -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
    throw 'Inno Setup 6.7.3 ISCC.exe was not found'
}
if (-not (Test-Path -LiteralPath (Join-Path $BundleRoot 'AutoLoginUESTC.exe'))) {
    throw 'Build the PyInstaller bundle before the installer'
}
New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null

$scriptPath = Join-Path $projectRoot 'installer\AutoLoginUESTC.iss'
$compilerOutput = @(
    & $IsccPath "/DSourceDir=$BundleRoot" "/DOutputDir=$OutputRoot" $scriptPath 2>&1
)
$compilerExitCode = $LASTEXITCODE
$compilerOutput | ForEach-Object { Write-Host "$_" }
$compilerText = ($compilerOutput | ForEach-Object { "$_" }) -join "`n"
$versionPattern = '(?m)^Compiler engine version: Inno Setup 6\.7\.3(?:\.\d+)?\s*$'
if ($compilerText -notmatch $versionPattern) {
    throw 'Inno Setup 6.7.3 compiler engine was not detected'
}
if ($compilerExitCode -ne 0) { throw 'Inno Setup build failed' }

$installer = Get-ChildItem -LiteralPath $OutputRoot -Filter 'AutoLoginUESTC-v0.4.0-windows-x64-setup.exe' |
    Select-Object -First 1
if (-not $installer) { throw 'Installer output was not found' }
$artifactRoot = Join-Path $projectRoot 'artifacts'
New-Item -ItemType Directory -Path $artifactRoot -Force | Out-Null
Copy-Item -LiteralPath $installer.FullName -Destination $artifactRoot -Force

$expectedArtifacts = @(
    (Join-Path $artifactRoot 'AutoLoginUESTC-v0.4.0-windows-x64.zip'),
    (Join-Path $artifactRoot 'AutoLoginUESTC-v0.4.0-windows-x64-setup.exe')
)
$artifacts = foreach ($path in $expectedArtifacts) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Release artifact missing: $path"
    }
    Get-Item -LiteralPath $path
}
$lines = foreach ($artifact in $artifacts) {
    $hash = Get-FileHash -LiteralPath $artifact.FullName -Algorithm SHA256
    "$($hash.Hash.ToLowerInvariant())  $($artifact.Name)"
}
$lines | Set-Content -LiteralPath (Join-Path $artifactRoot 'SHA256SUMS.txt') -Encoding ascii
Write-Host "Built: $($installer.FullName)"
