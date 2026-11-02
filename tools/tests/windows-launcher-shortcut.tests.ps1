$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
trap {
    Write-Host ('FAIL: ' + $_.Exception.Message)
    exit 1
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$desktop = Join-Path $projectRoot ('.tmp/launcher-shortcut-tests/' + [guid]::NewGuid().ToString('N'))
[System.IO.Directory]::CreateDirectory($desktop) | Out-Null
$installer = Join-Path $projectRoot 'tools/install-launcher-shortcut.ps1'
& $installer -DesktopDirectory $desktop
$path = Join-Path $desktop 'Finance Core Launcher.lnk'
if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'The shortcut was not created.' }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
if ($shortcut.Arguments -notmatch 'finance-core-launcher\.ps1' -or
    $shortcut.Arguments -match 'FINANCE_CORE_ADMIN_TOKEN' -or
    $shortcut.IconLocation -notmatch 'launcher-icon\.ico') {
    throw 'The shortcut must reference the launcher without credentials.'
}
$before = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
$rejected = $false
try { & $installer -DesktopDirectory $desktop }
catch { $rejected = $true }
if (-not $rejected -or (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $before) {
    throw 'An existing shortcut must not be overwritten.'
}
Write-Host 'PASS: The shortcut contains no credential and existing files are preserved.'
