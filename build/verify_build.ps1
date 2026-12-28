[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BundleRoot
)

$ErrorActionPreference = 'Stop'
$bundle = [System.IO.Path]::GetFullPath($BundleRoot)
$gui = Join-Path $bundle 'AutoLoginUESTC.exe'
$cli = Join-Path $bundle 'AutoLoginUESTC-CLI.exe'

$wifi = Join-Path $bundle 'AutoLoginUESTC-WiFi.exe'
$internal = Join-Path $bundle '_internal'
foreach ($required in @($gui, $cli, $wifi, (Join-Path $internal 'config.json'))) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Missing build output: $required"
    }
}
if (-not (Test-Path -LiteralPath $internal -PathType Container)) {
    throw 'PyInstaller onedir _internal directory is missing'
}
if (Get-ChildItem -LiteralPath $bundle -Recurse -Filter '*.py') {
    throw 'Source .py files must not be present in the standalone bundle'
}

$version = & $cli --version
if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '0.8.0') {
    throw "CLI version smoke test failed: $version"
}
$help = & $cli --help
$helpText = $help -join "`n"
if ($LASTEXITCODE -ne 0 -or ($helpText -notmatch 'acceptance-report') -or ($helpText -notmatch 'startup')) {
    throw 'CLI help smoke test failed'
}
$statusJson = & $cli --config (Join-Path $internal 'config.json') startup status
$statusExit = $LASTEXITCODE
try { $status = $statusJson | ConvertFrom-Json }
catch { throw 'CLI startup status did not return JSON' }
if ($statusExit -notin @(0, 3) -or $null -eq $status.exists -or $status.side_effects -ne 'none; read-only') {
    throw 'CLI startup status JSON smoke test failed'
}

$guiVersion = (Get-Item -LiteralPath $gui).VersionInfo.ProductVersion
$cliVersion = (Get-Item -LiteralPath $cli).VersionInfo.ProductVersion
if ($guiVersion -notlike '0.8.0*' -or $cliVersion -notlike '0.8.0*') {
    throw "Windows version resources are invalid: GUI=$guiVersion CLI=$cliVersion"
}

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$guiLaunch = 'skipped_non_elevated'
if ($isAdmin) {
    $guiProcess = Start-Process -FilePath $gui -PassThru
    try {
        Start-Sleep -Seconds 3
        $guiProcess.Refresh()
        if ($guiProcess.HasExited) { throw "GUI exited during launch smoke test: $($guiProcess.ExitCode)" }
        $guiLaunch = 'passed'
    }
    finally {
        if (-not $guiProcess.HasExited) { Stop-Process -Id $guiProcess.Id -Force }
    }
}

[pscustomobject]@{
    Gui = $gui
    Cli = $cli
    Version = $version.Trim()
    PythonSourceFiles = 0
    BundleFiles = (Get-ChildItem -LiteralPath $bundle -Recurse -File).Count
    GuiLaunch = $guiLaunch
} | ConvertTo-Json -Depth 3
