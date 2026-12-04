$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

try {
    $projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $sources = @(
        (Join-Path $PSScriptRoot 'windows-launcher-core.cs'),
        (Join-Path $PSScriptRoot 'windows-launcher-ui.cs')
    )
    Add-Type -Path $sources -ReferencedAssemblies @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll', 'System.Security.dll')
    [FinanceCoreLauncher.LauncherApp]::Run($projectRoot)
}
catch {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show(
        'Finance Core Launcher could not start. Check the launcher files and Windows prerequisites.',
        'Finance Core Launcher',
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
}
