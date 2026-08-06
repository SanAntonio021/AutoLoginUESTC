[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,
    [Parameter(Mandatory = $true)]
    [string]$InstallRoot
)

$ErrorActionPreference = 'Stop'
$installer = [System.IO.Path]::GetFullPath($InstallerPath)
$install = [System.IO.Path]::GetFullPath($InstallRoot)
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
    throw "Installer not found: $installer"
}
if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Refusing smoke test because an AutoLoginUESTC task already exists'
}

function Invoke-SmokeProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Name,
        [Parameter(Mandatory = $true)]
        [string]$FilePath,
        [string[]]$ArgumentList = @(),
        [int]$TimeoutSeconds = 120
    )
    Write-Host "Smoke stage: $Name"
    $process = Start-Process -FilePath $FilePath -ArgumentList $ArgumentList -PassThru
    try {
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            try { $process.Kill() } catch { }
            throw "$Name timed out after $TimeoutSeconds seconds"
        }
        $exitCode = $process.ExitCode
    }
    finally {
        $process.Dispose()
    }
    if ($exitCode -ne 0) { throw "$Name failed: $exitCode" }
    Write-Host "Smoke stage passed: $Name"
}

$setupArguments = @(
    '/VERYSILENT',
    '/SUPPRESSMSGBOXES',
    '/NORESTART',
    '/SP-',
    "/DIR=$install"
)
Invoke-SmokeProcess -Name 'silent install' -FilePath $installer -ArgumentList $setupArguments

$cli = Join-Path $install 'AutoLoginUESTC-CLI.exe'
$gui = Join-Path $install 'AutoLoginUESTC.exe'
$uninstaller = Join-Path $install 'unins000.exe'
foreach ($path in @($cli, $gui, $uninstaller)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Installed file missing: $path"
    }
}

$originalPath = $env:Path
$originalPythonHome = $env:PYTHONHOME
try {
    $env:Path = "$env:SystemRoot\System32"
    $env:PYTHONHOME = Join-Path ([System.IO.Path]::GetTempPath()) 'AutoLoginUESTC-python-not-installed'
    Write-Host 'Smoke stage: standalone CLI without Python on PATH'
    $version = & $cli --version
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '0.4.0') {
        throw "Installed standalone CLI failed without Python on PATH: $version"
    }
    Write-Host 'Smoke stage passed: standalone CLI without Python on PATH'
}
finally {
    $env:Path = $originalPath
    $env:PYTHONHOME = $originalPythonHome
}

if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Silent installation must not create a scheduled task'
}

$dataRoot = Join-Path $env:ProgramData 'AutoLoginUESTC'
$configPath = Join-Path $dataRoot 'config.json'
Write-Host 'Smoke stage: installed CLI cleanup'
$cleanupOutput = @(& $cli --config $configPath startup uninstall --yes 2>&1)
$cleanupExitCode = $LASTEXITCODE
$cleanupOutput | ForEach-Object { Write-Host "$_" }
if ($cleanupExitCode -ne 0) { throw "Installed CLI cleanup failed: $cleanupExitCode" }
Write-Host 'Smoke stage passed: installed CLI cleanup'
if (Test-Path -LiteralPath $dataRoot) {
    throw 'Installed CLI cleanup left the machine data directory'
}

Invoke-SmokeProcess -Name 'silent uninstall' -FilePath $uninstaller -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
)
if (Test-Path -LiteralPath $cli) { throw 'Installed CLI remained after uninstall' }
if (Test-Path -LiteralPath $dataRoot) { throw 'Silent uninstall left machine data' }
if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Silent uninstall left an AutoLoginUESTC task'
}

[pscustomobject]@{
    Install = 'passed'
    StandaloneWithoutPythonPath = 'passed'
    TaskCreated = $false
    Uninstall = 'passed'
} | ConvertTo-Json
