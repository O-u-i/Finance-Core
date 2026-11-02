param([Parameter(Mandatory = $true)][string]$Target)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
[Environment]::SetEnvironmentVariable('FINANCE_CORE_ADMIN_TOKEN', $null, 'Process')
[Environment]::SetEnvironmentVariable('FINANCE_CORE_DATA_ROOT', $null, 'Process')
[Environment]::SetEnvironmentVariable('FC_UI_API_TARGET', $null, 'Process')
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
& (Join-Path $projectRoot 'backend/.venv/Scripts/python.exe') -B (Join-Path $PSScriptRoot 'create-synthetic-visual-fixture.py') $Target
if ($LASTEXITCODE -ne 0) { throw 'Synthetic visual fixture creation failed.' }
