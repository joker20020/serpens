[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][ValidateSet('brownfield', 'isolation')][string]$Mode,
    [string]$UpgradeInstaller,
    [string]$Output = '.artifacts/windows-installed'
)

$ErrorActionPreference = 'Stop'
$packageId = 'serpens-notes'
$registration = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$packageId"
if (Test-Path -LiteralPath $registration) {
    throw 'The acceptance test requires a Windows account without an existing Serpens Notes installation.'
}
$reportDir = (New-Item -ItemType Directory -Force -Path $Output).FullName
$destination = Join-Path $reportDir ("安装 $Mode " + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$profile = Join-Path $reportDir ("用户数据 $Mode " + [Guid]::NewGuid().ToString('N').Substring(0, 8))

function Install-Bundle([string]$Archive) {
    $archivePath = (Resolve-Path -LiteralPath $Archive).Path
    $process = Start-Process -FilePath $archivePath -ArgumentList "/S /D=$destination" `
        -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Installer exited with status $($process.ExitCode)"
    }
    $launcher = (Get-ItemProperty -LiteralPath $registration).BundleDirectory
    if ([IO.Path]::GetFullPath((Split-Path -Parent $launcher)) -ne [IO.Path]::GetFullPath($destination)) {
        throw 'The installer selected an unexpected bundle directory.'
    }
    return $launcher
}

function Test-Bundle([string]$Bundle, [string]$Label) {
    $python = Join-Path $Bundle 'runtime\python.exe'
    $launch = Join-Path $Bundle 'launch.py'
    $report = Join-Path $reportDir "$Mode-$Label.json"
    $previousPath = $env:Path
    $previousLoader = $env:SERPENS_WEBVIEW2_LOADER
    $previousPythonPath = $env:PYTHONPATH
    try {
        $env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
        $env:SERPENS_WEBVIEW2_LOADER = $null
        $env:PYTHONPATH = Join-Path $destination 'absent-developer-path'
        & $python -I -B $launch --verify --report $report --profile $profile | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Installed application acceptance failed.' }
    } finally {
        $env:Path = $previousPath
        $env:SERPENS_WEBVIEW2_LOADER = $previousLoader
        $env:PYTHONPATH = $previousPythonPath
    }
    $result = Get-Content -LiteralPath $report -Raw -Encoding utf8 | ConvertFrom-Json
    $hash = (Get-FileHash -LiteralPath (Join-Path $Bundle 'manifest.json') -Algorithm SHA256).Hash
    if ($result.status -ne 'passed' -or $result.mode -ne $Mode -or $result.desktop -ne 'windows' `
            -or $result.python -ne $python -or $result.manifest_sha256 -ne $hash `
            -or -not $result.checks.numpy -or $result.checks.worker -ne 'reaped') {
        throw 'The installed acceptance report did not identify the correct private runtime and results.'
    }
    return $result
}

try {
    $bundle = Install-Bundle $Installer
    $baseline = Test-Bundle $bundle 'installed'
    $baseline
    if ($UpgradeInstaller) {
        $marker = Join-Path $profile 'user-data.txt'
        Set-Content -LiteralPath $marker -Encoding utf8 'profile retained'
        $newBundle = Install-Bundle $UpgradeInstaller
        $upgraded = Test-Bundle $newBundle 'upgraded'
        if ($upgraded.manifest_sha256 -eq $baseline.manifest_sha256 `
                -or (Get-Content -LiteralPath $marker -Encoding utf8) -ne 'profile retained') {
            throw 'Upgrade failed to select a new bundle or preserve the profile.'
        }
        $upgraded
    }
} finally {
    $uninstall = Join-Path $destination 'Uninstall.exe'
    if (Test-Path -LiteralPath $uninstall) {
        Start-Process -FilePath $uninstall -ArgumentList "/S _?=$destination" -WindowStyle Hidden -Wait
    }
}
