param([string]$DesktopDirectory = [Environment]::GetFolderPath('Desktop'))

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$desktop = (Resolve-Path -LiteralPath $DesktopDirectory).Path
if (-not (Test-Path -LiteralPath $desktop -PathType Container)) { throw 'The desktop directory is unavailable.' }
$destination = Join-Path $desktop 'Finance Core Launcher.lnk'
if (Test-Path -LiteralPath $destination) { throw 'A Finance Core Launcher shortcut already exists and was not changed.' }

$staging = Join-Path $projectRoot '.tmp/launcher-shortcut-staging'
[System.IO.Directory]::CreateDirectory($staging) | Out-Null
$stagedShortcut = Join-Path $staging ([guid]::NewGuid().ToString('N') + '.lnk')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($stagedShortcut)
$shortcut.TargetPath = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell/v1.0/powershell.exe'
$shortcut.Arguments = '-NoProfile -STA -WindowStyle Hidden -File "' + (Join-Path $PSScriptRoot 'finance-core-launcher.ps1') + '"'
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = 'Finance Core Launcher'
$shortcut.IconLocation = (Join-Path $projectRoot 'public/branding/launcher-icon.ico') + ',0'
$shortcut.Save()

$source = [System.IO.File]::OpenRead($stagedShortcut)
try {
    $target = [System.IO.File]::Open($destination, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try { $source.CopyTo($target) }
    finally { $target.Dispose() }
}
finally { $source.Dispose() }
Write-Host 'Finance Core Launcher shortcut created.'
