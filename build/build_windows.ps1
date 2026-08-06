[CmdletBinding()]
param(
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$distRoot = Join-Path $projectRoot 'dist'
$workRoot = Join-Path $projectRoot 'build\pyinstaller'
$artifactRoot = Join-Path $projectRoot 'artifacts'
$bundleRoot = Join-Path $distRoot 'AutoLoginUESTC'

$pythonPath = (
    Get-Command -Name 'python.exe' -CommandType Application -ErrorAction Stop |
        Select-Object -First 1
).Source
$architecture = & $pythonPath -c "import platform; print(platform.machine())"
if ($LASTEXITCODE -ne 0) { throw 'Python architecture check failed' }
$architecture = "$architecture".Trim()
if ($architecture.Trim().ToLowerInvariant() -notin @('amd64', 'x86_64')) {
    throw "Python x64 is required; detected $architecture"
}
$pyInstallerVersion = & $pythonPath -m PyInstaller --version
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller is not installed for the active Python' }
$pyInstallerVersion = "$pyInstallerVersion".Trim()
if ($pyInstallerVersion -ne '6.21.0') {
    throw "PyInstaller 6.21.0 is required; detected $pyInstallerVersion"
}

if ($Clean) {
    foreach ($target in @($workRoot, $bundleRoot)) {
        $resolvedParent = [System.IO.Path]::GetFullPath((Split-Path -Parent $target))
        $resolvedProject = [System.IO.Path]::GetFullPath($projectRoot)
        if (-not $resolvedParent.StartsWith($resolvedProject, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to clean outside the project: $target"
        }
        if (Test-Path -LiteralPath $target) {
            Remove-Item -LiteralPath $target -Recurse -Force
        }
    }
}

New-Item -ItemType Directory -Path $distRoot -Force | Out-Null
New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
New-Item -ItemType Directory -Path $artifactRoot -Force | Out-Null

Push-Location $projectRoot
try {
    & $pythonPath -m PyInstaller --noconfirm --clean --distpath $distRoot --workpath $workRoot '.\AutoLoginUESTC.spec'
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
    & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File '.\build\verify_build.ps1' -BundleRoot $bundleRoot
    if ($LASTEXITCODE -ne 0) { throw 'Standalone build verification failed' }

    $archive = Join-Path $artifactRoot 'AutoLoginUESTC-v0.4.0-windows-x64.zip'
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
    Compress-Archive -LiteralPath $bundleRoot -DestinationPath $archive -CompressionLevel Optimal
    Get-FileHash -LiteralPath $archive -Algorithm SHA256 |
        ForEach-Object { "$($_.Hash.ToLowerInvariant())  $([System.IO.Path]::GetFileName($archive))" } |
        Set-Content -LiteralPath (Join-Path $artifactRoot 'SHA256SUMS.txt') -Encoding ascii
    Write-Host "Built: $archive"
}
finally {
    Pop-Location
}
