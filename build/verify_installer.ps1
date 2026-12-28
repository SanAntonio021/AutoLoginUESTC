[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath
)

$ErrorActionPreference = 'Stop'
$installer = [System.IO.Path]::GetFullPath($InstallerPath)
$install = [System.IO.Path]::GetFullPath(
    (Join-Path $env:ProgramFiles 'AutoLoginUESTC')
)
$overrideInstall = [System.IO.Path]::GetFullPath(
    (Join-Path ([System.IO.Path]::GetTempPath()) "AutoLoginUESTC-smoke-$PID")
)
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
    throw "Installer not found: $installer"
}
if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Refusing smoke test because an AutoLoginUESTC task already exists'
}
if (Test-Path -LiteralPath $install) {
    throw "Refusing smoke test because the fixed install directory already exists: $install"
}

function Invoke-SmokeProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Name,
        [Parameter(Mandatory = $true)]
        [string]$FilePath,
        [string[]]$ArgumentList = @(),
        [int]$TimeoutSeconds = 120,
        [switch]$ExpectFailure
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
    if ($ExpectFailure) {
        if ($exitCode -eq 0) { throw "$Name unexpectedly succeeded" }
        Write-Host "Smoke stage passed: $Name was rejected with exit code $exitCode"
        return
    }
    if ($exitCode -ne 0) { throw "$Name failed: $exitCode" }
    Write-Host "Smoke stage passed: $Name"
}

$commonSetupArguments = @(
    '/VERYSILENT',
    '/SUPPRESSMSGBOXES',
    '/NORESTART',
    '/SP-'
)
Invoke-SmokeProcess `
    -Name 'custom directory override' `
    -FilePath $installer `
    -ArgumentList ($commonSetupArguments + @("/DIR=$overrideInstall")) `
    -ExpectFailure
if (Test-Path -LiteralPath (Join-Path $overrideInstall 'AutoLoginUESTC-CLI.exe')) {
    throw 'Rejected directory override installed application files'
}
Invoke-SmokeProcess `
    -Name 'fixed-directory silent install' `
    -FilePath $installer `
    -ArgumentList $commonSetupArguments

$cli = Join-Path $install 'AutoLoginUESTC-CLI.exe'
$wifi = Join-Path $install 'AutoLoginUESTC-WiFi.exe'
$gui = Join-Path $install 'AutoLoginUESTC.exe'
$uninstaller = Join-Path $install 'unins000.exe'
foreach ($path in @($cli, $gui, $wifi, $uninstaller)) {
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
    if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '0.8.0') {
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
$installCleanupDeadline = [DateTime]::UtcNow.AddSeconds(10)
do {
    $remainingInstallEntries = @(Get-ChildItem -LiteralPath $install -Force -ErrorAction SilentlyContinue)
    if ($remainingInstallEntries.Count -eq 0) { break }
    Start-Sleep -Milliseconds 250
} while ([DateTime]::UtcNow -lt $installCleanupDeadline)
if ($remainingInstallEntries.Count -gt 0) {
    $remainingInstallPaths = $remainingInstallEntries | ForEach-Object { $_.FullName }
    throw "Silent uninstall left entries in fixed install directory: $($remainingInstallPaths -join '; ')"
}
if (Test-Path -LiteralPath $dataRoot) { throw 'Silent uninstall left machine data' }
if (Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -ErrorAction SilentlyContinue) {
    throw 'Silent uninstall left an AutoLoginUESTC task'
}

[pscustomobject]@{
    Install = 'passed'
    CustomDirectoryRejected = 'passed'
    StandaloneWithoutPythonPath = 'passed'
    TaskCreated = $false
    Uninstall = 'passed'
} | ConvertTo-Json
