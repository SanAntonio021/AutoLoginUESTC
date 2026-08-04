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

$setupArguments = @(
    '/VERYSILENT',
    '/SUPPRESSMSGBOXES',
    '/NORESTART',
    '/SP-',
    "/DIR=$install"
)
$setup = Start-Process -FilePath $installer -ArgumentList $setupArguments -Wait -PassThru
if ($setup.ExitCode -ne 0) { throw "Silent installation failed: $($setup.ExitCode)" }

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
    $env:PYTHONHOME = Join-Path $env:RUNNER_TEMP 'python-not-installed'
    $version = & $cli --version
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '0.4.0') {
        throw "Installed standalone CLI failed without Python on PATH: $version"
    }
}
finally {
    $env:Path = $originalPath
    $env:PYTHONHOME = $originalPythonHome
}

if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Silent installation must not create a scheduled task'
}

$uninstall = Start-Process -FilePath $uninstaller -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
) -Wait -PassThru
if ($uninstall.ExitCode -ne 0) { throw "Silent uninstall failed: $($uninstall.ExitCode)" }
if (Test-Path -LiteralPath $cli) { throw 'Installed CLI remained after uninstall' }
if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Silent uninstall left an AutoLoginUESTC task'
}

[pscustomobject]@{
    Install = 'passed'
    StandaloneWithoutPythonPath = 'passed'
    TaskCreated = $false
    Uninstall = 'passed'
} | ConvertTo-Json
