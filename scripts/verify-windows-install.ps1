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
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) "$packageId.lnk"
if ((Test-Path -LiteralPath $registration) -or (Test-Path -LiteralPath $shortcut)) {
    throw 'The acceptance test requires a Windows account without an existing Serpens Notes installation.'
}
$reportDir = (New-Item -ItemType Directory -Force -Path $Output).FullName
$destination = Join-Path $reportDir ("安装 $Mode " + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$localData = (New-Item -ItemType Directory -Path (
    Join-Path $reportDir ("用户数据 $Mode " + [Guid]::NewGuid().ToString('N').Substring(0, 8))
)).FullName
$profile = Join-Path $localData "$packageId\desktop"
$shortcutReader = New-Object -ComObject WScript.Shell

function Invoke-Installer([string]$Archive, [switch]$UseRegisteredLocation) {
    $archivePath = (Resolve-Path -LiteralPath $Archive).Path
    $installerArguments = if ($UseRegisteredLocation) { '/S' } else { "/S /D=$destination" }
    $process = Start-Process -FilePath $archivePath -ArgumentList $installerArguments `
        -WindowStyle Hidden -Wait -PassThru
    return $process.ExitCode
}

function Install-Bundle([string]$Archive, [switch]$UseRegisteredLocation) {
    $exitCode = Invoke-Installer $Archive -UseRegisteredLocation:$UseRegisteredLocation
    if ($exitCode -ne 0) { throw "Installer exited with status $exitCode" }
    $launcher = (Get-ItemProperty -LiteralPath $registration).BundleDirectory
    if ([IO.Path]::GetFullPath((Split-Path -Parent $launcher)) -ne [IO.Path]::GetFullPath($destination) `
            -or -not (Test-Path -LiteralPath $shortcut) `
            -or $shortcutReader.CreateShortcut($shortcut).TargetPath -ne (Join-Path $launcher 'runtime\pythonw.exe')) {
        throw 'The installer selected an unexpected bundle directory or shortcut.'
    }
    return $launcher
}

function Test-Bundle([string]$Bundle, [string]$Label, [string]$Archive) {
    $python = Join-Path $Bundle 'runtime\python.exe'
    $launch = Join-Path $Bundle 'launch.py'
    $report = Join-Path $reportDir "$Mode-$Label.json"
    $previousPath = $env:Path
    $previousLoader = $env:SERPENS_WEBVIEW2_LOADER
    $previousPythonPath = $env:PYTHONPATH
    $previousLocalData = $env:LOCALAPPDATA
    Push-Location -LiteralPath $localData
    try {
        $env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
        $env:SERPENS_WEBVIEW2_LOADER = $null
        $env:PYTHONPATH = Join-Path $destination 'absent-developer-path'
        $env:LOCALAPPDATA = $localData
        & $python -I -B $launch --verify --report $report | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Installed application acceptance failed.' }
    } finally {
        $env:Path = $previousPath
        $env:SERPENS_WEBVIEW2_LOADER = $previousLoader
        $env:PYTHONPATH = $previousPythonPath
        $env:LOCALAPPDATA = $previousLocalData
        Pop-Location
    }
    $result = Get-Content -LiteralPath $report -Raw -Encoding utf8 | ConvertFrom-Json
    $hash = (Get-FileHash -LiteralPath (Join-Path $Bundle 'manifest.json') -Algorithm SHA256).Hash
    $expectedPolicy = if ($Mode -eq 'isolation') { 'ISOLATION_DENIED' } else { 'NOT_FOUND' }
    if ($result.status -ne 'passed' -or $result.mode -ne $Mode -or $result.desktop -ne 'windows' `
            -or $result.python -ne $python -or $result.manifest_sha256 -ne $hash `
            -or $result.checks.denied -ne 3 -or $result.checks.policy_result -ne $expectedPolicy `
            -or -not $result.checks.numpy `
            -or $result.checks.worker -ne 'reaped' -or -not (Test-Path -LiteralPath $profile -PathType Container)) {
        throw 'The installed acceptance report did not identify the correct private runtime and results.'
    }
    $result | Add-Member -NotePropertyName installer_sha256 -NotePropertyValue (
        Get-FileHash -LiteralPath $Archive -Algorithm SHA256
    ).Hash
    $result | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $report -Encoding utf8
    return $result
}

try {
    $bundle = Install-Bundle $Installer
    $baseline = Test-Bundle $bundle 'installed' $Installer
    $baseline
    $loader = Join-Path $bundle 'tools\WebView2Loader.dll'
    $savedLoader = "$loader.saved"
    Move-Item -LiteralPath $loader -Destination $savedLoader
    try {
        $failed = Invoke-Installer $Installer -UseRegisteredLocation
        if ($failed -ne 2 -or -not (Test-Path -LiteralPath $savedLoader) `
                -or (Get-ItemProperty -LiteralPath $registration).BundleDirectory -ne $bundle) {
            throw 'A failed reinstall changed the active installation.'
        }
    } finally {
        if (Test-Path -LiteralPath $savedLoader) {
            Move-Item -LiteralPath $savedLoader -Destination $loader
        }
    }
    $marker = Join-Path $profile 'user-data.txt'
    Set-Content -LiteralPath $marker -Encoding utf8 'profile retained'
    if ($UpgradeInstaller) {
        $newBundle = Install-Bundle $UpgradeInstaller -UseRegisteredLocation
        $upgraded = Test-Bundle $newBundle 'upgraded' $UpgradeInstaller
        if ($upgraded.manifest_sha256 -eq $baseline.manifest_sha256 `
                -or (Test-Path -LiteralPath $bundle) `
                -or (Get-Content -LiteralPath $marker -Encoding utf8) -ne 'profile retained') {
            throw 'Upgrade failed to select a new bundle or preserve the profile.'
        }
        $upgraded
    }
} finally {
    $uninstall = Join-Path $destination 'Uninstall.exe'
    if (Test-Path -LiteralPath $uninstall) {
        $driver = Join-Path $reportDir ("uninstall-$Mode-" + [Guid]::NewGuid().ToString('N') + '.exe')
        Copy-Item -LiteralPath $uninstall -Destination $driver
        try {
            $process = Start-Process -FilePath $driver -ArgumentList "/S _?=$destination" -WindowStyle Hidden -Wait -PassThru
            if ($process.ExitCode -ne 0 -or (Test-Path -LiteralPath $destination) `
                    -or (Test-Path -LiteralPath $registration) -or (Test-Path -LiteralPath $shortcut)) {
                throw 'The uninstaller left application files, registration, or a shortcut.'
            }
            if ($marker -and (Get-Content -LiteralPath $marker -Encoding utf8) -ne 'profile retained') {
                throw 'The uninstaller did not preserve user data.'
            }
        } finally {
            Remove-Item -LiteralPath $driver
        }
    }
}
