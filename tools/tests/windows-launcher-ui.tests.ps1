param([string]$ScreenshotPath)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
[Environment]::SetEnvironmentVariable('FINANCE_CORE_ADMIN_TOKEN', $null, 'Process')
[Environment]::SetEnvironmentVariable('FINANCE_CORE_DATA_ROOT', $null, 'Process')
[Environment]::SetEnvironmentVariable('FC_UI_API_TARGET', $null, 'Process')
trap {
    Write-Host ('FAIL: ' + $_.Exception.Message)
    exit 1
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$sources = @(
    (Join-Path $projectRoot 'tools/windows-launcher-core.cs'),
    (Join-Path $projectRoot 'tools/windows-launcher-ui.cs'),
    (Join-Path $projectRoot 'tools/tests/windows-launcher-ui-fixture.cs')
)
Add-Type -Path $sources -ReferencedAssemblies @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll', 'System.Security.dll')

[FinanceCoreLauncher.LauncherApp]::EnterDpiContext() | Out-Null
[System.Windows.Forms.Application]::EnableVisualStyles()
[System.Windows.Forms.Application]::SetCompatibleTextRenderingDefault($false)
function Get-ChildControls($parent) {
    foreach ($control in $parent.Controls) {
        $control
        Get-ChildControls $control
    }
}
$dialogType = [FinanceCoreLauncher.LauncherForm].Assembly.GetType('FinanceCoreLauncher.CredentialDialog')
$credentialDialog = [Activator]::CreateInstance($dialogType, $true)
try {
    $credentialDialog.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $buttons = @(Get-ChildControls $credentialDialog | Where-Object { $_ -is [System.Windows.Forms.Button] })
    if (@($buttons | Where-Object Text -eq 'Register').Count -ne 1) {
        throw 'The first-run dialog must offer one-time registration.'
    }
    if ($ScreenshotPath) {
        $image = [System.Drawing.Bitmap]::new($credentialDialog.Width, $credentialDialog.Height)
        try {
            $credentialDialog.DrawToBitmap($image, [System.Drawing.Rectangle]::new(0, 0, $image.Width, $image.Height))
            $credentialScreenshot = [System.IO.Path]::Combine([System.IO.Path]::GetDirectoryName($ScreenshotPath),
                [System.IO.Path]::GetFileNameWithoutExtension($ScreenshotPath) + '-credential.png')
            $image.Save($credentialScreenshot, [System.Drawing.Imaging.ImageFormat]::Png)
        }
        finally { $image.Dispose() }
    }
}
finally { $credentialDialog.Dispose() }
Write-Host 'PASS: The first-run dialog offers one-time registration.'

$instanceKey = 'synthetic-' + [guid]::NewGuid().ToString('N')
$firstInstance = [FinanceCoreLauncher.LauncherInstance]::new($instanceKey)
$secondInstance = [FinanceCoreLauncher.LauncherInstance]::new($instanceKey)
try {
    if (-not $firstInstance.IsOwner -or $secondInstance.IsOwner) {
        throw 'Only one launcher instance may own a given instance key.'
    }
    Write-Host 'PASS: The launcher enforces a single instance.'
}
finally {
    $secondInstance.Dispose()
    $firstInstance.Dispose()
}

$testRoot = Join-Path $projectRoot ('.tmp/launcher-ui-tests/' + [guid]::NewGuid().ToString('N'))
[System.IO.Directory]::CreateDirectory($testRoot) | Out-Null
[System.IO.File]::WriteAllBytes((Join-Path $testRoot 'registry.sqlite3'), [byte[]]@())
$protectedPath = Join-Path $testRoot 'synthetic-profile/launcher.dpapi'
$windowsHost = [FinanceCoreLauncher.WindowsLauncherHost]::new($protectedPath)
if ($null -ne $windowsHost.ReadRegisteredCredential()) { throw 'An empty profile must be unregistered.' }
$windowsHost.RegisterCredential('synthetic-enrolled')
$reopenedHost = [FinanceCoreLauncher.WindowsLauncherHost]::new($protectedPath)
$storedBytes = [System.IO.File]::ReadAllBytes($protectedPath)
$overwrote = $false
try { $reopenedHost.RegisterCredential('synthetic-replacement'); $overwrote = $true } catch { }
if ($reopenedHost.ReadRegisteredCredential() -ne 'synthetic-enrolled' -or $overwrote -or
    [Text.Encoding]::UTF8.GetString($storedBytes).Contains('synthetic-enrolled')) {
    throw 'A fresh host must reuse the Windows-protected registration without overwriting it.'
}
Write-Host 'PASS: Windows DPAPI protects the credential across hosts and registration cannot overwrite it.'

$hostAdapter = [SyntheticLauncherHost]::new()
$hostAdapter.ProcessValues['FINANCE_CORE_DATA_ROOT'] = $testRoot
$hostAdapter.UserValues['FINANCE_CORE_DATA_ROOT'] = $testRoot
$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$hostAdapter.ProcessValues['SystemRoot'] = [Environment]::GetEnvironmentVariable('SystemRoot')
$hostAdapter.ProcessValues['FINANCE_CORE_LAUNCHER_KEY'] = 'synthetic-key'
$browserUrl = 'http://127.0.0.1:5174/#launch=' + ('a' * 64)
$windowsDirectory = [Environment]::GetFolderPath('Windows')
$browserInfo = [FinanceCoreLauncher.WindowsLauncherHost]::BrowserStartInfo($windowsDirectory, $browserUrl, $hostAdapter.ProcessValues)
if ($browserInfo.FileName -ne (Join-Path $windowsDirectory 'System32\cmd.exe') -or
    $browserInfo.Arguments -cne ('/d /e:on /c start "" "' + $browserUrl + '"')) {
    throw 'The launcher must hand the complete URL to the Windows default browser.'
}
if ($browserInfo.EnvironmentVariables.ContainsKey('FINANCE_CORE_ADMIN_TOKEN') -or
    $browserInfo.EnvironmentVariables.ContainsKey('FINANCE_CORE_DATA_ROOT') -or
    $browserInfo.EnvironmentVariables.ContainsKey('FINANCE_CORE_LAUNCHER_KEY') -or
    $browserInfo.Arguments -match 'synthetic-only') {
    throw 'Opening the browser must not pass the credential or data root.'
}
Write-Host 'PASS: Browser startup excludes the credential and data root.'
function New-TestPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try { return ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port }
    finally { $listener.Stop() }
}
$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$node = (Get-Command node.exe).Source
$apiScript = @'
const h = require('http').createServer((req, res) => {
  if (req.url === '/api/v3/_launcher/ticket') {
    if (req.method !== 'POST' || req.headers.authorization !== 'Bearer ' + process.env.FINANCE_CORE_LAUNCHER_KEY) {
      res.statusCode = 403;
      return res.end();
    }
    return res.end(require('crypto').randomBytes(32).toString('hex'));
  }
  res.setHeader('content-type', 'application/json');
  res.end(JSON.stringify({service:'finance-core', status:'ok'}));
});
h.listen(Number(process.argv[1]), '127.0.0.1');
process.on('SIGBREAK', () => h.close(() => process.exit(0)));
'@
$webScript = "const h = require('http').createServer((req,res) => res.end('<script src=`"/demo/src/main.jsx`"></script>')); h.listen(Number(process.argv[1]),'127.0.0.1'); process.on('SIGBREAK', () => h.close(() => process.exit(0)));"
$specification = [FinanceCoreLauncher.LaunchSpecification]::new()
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$specification.BackendExecutable = $node
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$specification.FrontendExecutable = $node
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")

$prompts = [SyntheticLauncherPrompts]::new()
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $windowDpi = [LauncherDpiFixture]::GetDpiForWindow($form.Handle)
    if ($windowDpi -ne [LauncherDpiFixture]::GetDpiForSystem() -or
        [math]::Abs($form.ClientSize.Width - (660 * $windowDpi / 96)) -gt 2) {
        throw "The launcher should lay out its client at the native DPI (DPI=$windowDpi, width=$($form.ClientSize.Width))."
    }
    Write-Host "PASS: The launcher lays out at $windowDpi DPI with native scaling."
    $backend = $form.Controls.Find('backendStatus', $true)[0]
    $frontend = $form.Controls.Find('frontendStatus', $true)[0]
    if ($backend.Text -ne 'Stopped' -or $frontend.Text -ne 'Stopped') {
        throw 'The initial UI must show each stopped service separately.'
    }
    $logos = @($form.Controls.Find('brandLogo', $true))
    if ($logos.Count -ne 1 -or $null -eq $logos[0].Image -or $form.Font.FontFamily.Name -ne 'Segoe UI') {
        throw 'The window must display the FC logo using the FC typeface.'
    }
    if ($logos[0].Right -gt $logos[0].Parent.ClientSize.Width -or $logos[0].Bottom -gt $logos[0].Parent.ClientSize.Height) {
        throw 'The FC logo must fit completely inside its header.'
    }
    $originalSize = $form.Size
    $form.Size = $form.MinimumSize
    [System.Windows.Forms.Application]::DoEvents()
    foreach ($name in @('startButton', 'stopButton', 'refreshButton', 'openButton')) {
        $button = $form.Controls.Find($name, $true)[0]
        if ($button.Right -gt $button.Parent.ClientSize.Width -or $button.Bottom -gt $button.Parent.ClientSize.Height) {
            throw 'Launcher controls must fit at the minimum window size.'
        }
    }
    $form.Size = $originalSize
    [System.Windows.Forms.Application]::DoEvents()
    if ($ScreenshotPath) {
        Write-Host ("Synthetic layout: window={0}; header={1}; logo={2}; logoParent={3}" -f $form.ClientSize, $logos[0].Parent.Bounds, $logos[0].Bounds, $logos[0].Parent.ClientSize)
        $image = [System.Drawing.Bitmap]::new($form.Width, $form.Height)
        try {
            $form.DrawToBitmap($image, [System.Drawing.Rectangle]::new(0, 0, $form.Width, $form.Height))
            $image.Save($ScreenshotPath, [System.Drawing.Imaging.ImageFormat]::Png)
        }
        finally { $image.Dispose() }
    }
    Write-Host 'PASS: The launcher window shows separate service statuses.'
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($hostAdapter.OpenCount -eq 0 -or -not $form.Controls.Find('openButton', $true)[0].Enabled) -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne 1 -or -not $form.Controls.Find('openButton', $true)[0].Enabled -or
        $hostAdapter.LastUrl -notmatch '^http://127\.0\.0\.1:\d+/#launch=[0-9a-f]{64}$' -or
        $hostAdapter.RegistrationCount -ne 1 -or $prompts.CredentialPromptCount -ne 0) {
        throw "Start must open the browser only after both managed services are ready (message: $($form.Controls.Find('messageStatus', $true)[0].Text); backend: $($backend.Text); frontend: $($frontend.Text))."
    }
    Write-Host 'PASS: The launcher opens the browser only after both synthetic services are ready.'
    $originalLaunch = $hostAdapter.LastUrl
    $form.Controls.Find('openButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    while ($hostAdapter.OpenCount -lt 2 -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne 2 -or $hostAdapter.LastUrl -eq $originalLaunch) {
        throw 'Open Finance Core must request a fresh ticket for the managed instance.'
    }
    Write-Host 'PASS: Open Finance Core opens the managed ready instance.'
    $prompts.StopAnswer = $false
    $form.Close()
    [System.Windows.Forms.Application]::DoEvents()
    if ($form.IsDisposed -or $backend.Text -ne 'Ready (managed)' -or $frontend.Text -ne 'Ready (managed)') {
        throw 'Cancelling window closure must leave the window and services running.'
    }
    $prompts.StopAnswer = $true
    Write-Host 'PASS: Cancelling window closure preserves the managed services.'
    $form.Controls.Find('stopButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($backend.Text -ne 'Stopped' -or $frontend.Text -ne 'Stopped') -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    [System.Windows.Forms.Application]::DoEvents()
    if ($prompts.StopConfirmCount -ne 2 -or $backend.Text -ne 'Stopped' -or $frontend.Text -ne 'Stopped') {
        throw 'Stop must request confirmation and wait for both managed services to stop.'
    }
    Write-Host 'PASS: Stop confirms and waits for both managed services.'
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($hostAdapter.OpenCount -lt 3 -or -not $form.Controls.Find('stopButton', $true)[0].Enabled) -and
           [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne 3) { throw ("The synthetic services must restart (opens={0}; message={1}; backend={2}; frontend={3}; start={4})." -f $hostAdapter.OpenCount, $form.Controls.Find('messageStatus', $true)[0].Text, $form.Controls.Find('backendStatus', $true)[0].Text, $form.Controls.Find('frontendStatus', $true)[0].Text, $form.Controls.Find('startButton', $true)[0].Enabled) }
    $form.Close()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (-not $form.IsDisposed -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if (-not $form.IsDisposed -or $prompts.StopConfirmCount -ne 3 -or
        [FinanceCoreLauncher.LauncherController]::PortInUse($apiPort) -or
        [FinanceCoreLauncher.LauncherController]::PortInUse($webPort)) {
        throw "Confirmed closure must stop both services (closed=$($form.IsDisposed); confirmations=$($prompts.StopConfirmCount))."
    }
    Write-Host 'PASS: Confirmed window closure stops both managed services.'
}
finally {
    $form.Close()
    $form.Dispose()
}

foreach ($failure in @('backend', 'frontend', 'port')) {
    $apiPort = New-TestPort
    $webPort = New-TestPort
    while ($webPort -eq $apiPort) { $webPort = New-TestPort }
    $external = $null
    $externalFrontend = $null
    if ($failure -eq 'port') {
        $externalEnvironment = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
        $externalEnvironment['SystemRoot'] = [Environment]::GetEnvironmentVariable('SystemRoot')
        $unrelatedScript = "require('http').createServer((req,res) => {res.statusCode=503; res.end('not-finance-core');}).listen(Number(process.argv[1]),'127.0.0.1');"
        $external = [FinanceCoreLauncher.ManagedProcess]::Start(
            $node, [string[]]@('-e', $unrelatedScript, "$apiPort"), $projectRoot, $externalEnvironment)
        $externalDeadline = [DateTime]::UtcNow.AddSeconds(10)
        while (-not [FinanceCoreLauncher.LauncherController]::PortInUse($apiPort) -and [DateTime]::UtcNow -lt $externalDeadline) {
            Start-Sleep -Milliseconds 50
        }
        if (-not [FinanceCoreLauncher.LauncherController]::PortInUse($apiPort)) { throw 'Synthetic external service did not bind its port.' }
    }
    $specification.BackendPort = $apiPort
    $specification.FrontendPort = $webPort
    $specification.BackendArguments = if ($failure -eq 'backend') {
        [string[]]@('-e', 'process.exit(7)')
    } else { [string[]]@('-e', $apiScript, "$apiPort") }
    $specification.FrontendArguments = if ($failure -eq 'frontend') {
        [string[]]@('-e', 'process.exit(7)')
    } else { [string[]]@('-e', $webScript, "$webPort") }
    $expectedMessage = switch ($failure) {
        'backend' { 'The backend did not start or become ready.' }
        'frontend' { 'The frontend did not start or become ready.' }
        'port' { 'A required port is in use by another service. Stop it before starting Finance Core here.' }
    }
    $prompts = [SyntheticLauncherPrompts]::new()
    $form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
    try {
        $form.Show()
        [System.Windows.Forms.Application]::DoEvents()
        $previousOpenCount = $hostAdapter.OpenCount
        $form.Controls.Find('startButton', $true)[0].PerformClick()
        $deadline = [DateTime]::UtcNow.AddSeconds(15)
        while ($form.Controls.Find('messageStatus', $true)[0].Text -ne $expectedMessage -and
               [DateTime]::UtcNow -lt $deadline) {
            [System.Windows.Forms.Application]::DoEvents()
            Start-Sleep -Milliseconds 50
        }
        $openEnabled = $form.Controls.Find('openButton', $true)[0].Enabled
        if ($form.Controls.Find('messageStatus', $true)[0].Text -ne $expectedMessage -or
            $hostAdapter.OpenCount -ne $previousOpenCount -or
            $form.Controls.Find('stopButton', $true)[0].Enabled -or
            $openEnabled) {
            throw ("The {0} failure must be visible without opening a browser or leaving managed services (message={1}; backend={2}; frontend={3}; stop={4}; open={5}; opens={6})." -f $failure, $form.Controls.Find('messageStatus', $true)[0].Text, $form.Controls.Find('backendStatus', $true)[0].Text, $form.Controls.Find('frontendStatus', $true)[0].Text, $form.Controls.Find('stopButton', $true)[0].Enabled, $openEnabled, $hostAdapter.OpenCount)
        }
        if ($external -and -not [FinanceCoreLauncher.LauncherController]::PortInUse($apiPort)) {
            throw 'A conflicting external listener must remain running.'
        }
        if ($external) {
            if ($form.Controls.Find('backendStatus', $true)[0].Text -notmatch '\(not managed\)' -or
                $form.Controls.Find('frontendStatus', $true)[0].Text -ne 'Stopped') {
                throw 'The two services must show their independent managed status.'
            }
            $external.Dispose()
            $releaseDeadline = [DateTime]::UtcNow.AddSeconds(5)
            while ([FinanceCoreLauncher.LauncherController]::PortInUse($apiPort) -and [DateTime]::UtcNow -lt $releaseDeadline) {
                Start-Sleep -Milliseconds 50
            }
            if ([FinanceCoreLauncher.LauncherController]::PortInUse($apiPort)) {
                throw 'The synthetic external listener did not release its port.'
            }
            $form.Controls.Find('refreshButton', $true)[0].PerformClick()
            [System.Windows.Forms.Application]::DoEvents()
            if ($form.Controls.Find('backendStatus', $true)[0].Text -ne 'Stopped' -or
                $form.Controls.Find('messageStatus', $true)[0].Text -eq $expectedMessage -or
                -not $form.Controls.Find('startButton', $true)[0].Enabled) {
                throw 'Refreshing after the conflict is resolved must not retain a stale port error.'
            }
            $external = $null
            $externalFrontend = $null
        }
        Write-Host "PASS: The $failure failure is reported without opening or adopting another service."
    }
    finally {
        $form.Close()
        $form.Dispose()
        if ($external) { $external.Dispose() }
        if ($externalFrontend) { $externalFrontend.Dispose() }
    }
}

$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")
$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-inherited'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-user'
$hostAdapter.RegisteredCredential = [NullString]::Value
$prompts = [SyntheticLauncherPrompts]::new()
$prompts.HostToMutate = $hostAdapter
$prompts.MutateRootOnChoice = $true
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    while ($hostAdapter.OpenCount -eq $previousOpenCount -and
           $form.Controls.Find('messageStatus', $true)[0].Text -notmatch 'changed' -and
           [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne $previousOpenCount -or
        $form.Controls.Find('messageStatus', $true)[0].Text -notmatch 'changed' -or $hostAdapter.RegisteredCredential) {
        throw 'A data-root change during credential selection must block startup.'
    }
    Write-Host 'PASS: Configuration changes during credential selection block startup.'
}
finally {
    $hostAdapter.ProcessValues['FINANCE_CORE_DATA_ROOT'] = $testRoot
    $form.Close()
    $form.Dispose()
}

$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$crashingApiScript = $apiScript + " setTimeout(() => process.exit(12), 1500);"
$specification.BackendArguments = [string[]]@('-e', $crashingApiScript, "$apiPort")
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")
$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$prompts = [SyntheticLauncherPrompts]::new()
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(12)
    while (($hostAdapter.OpenCount -eq $previousOpenCount -or
            $form.Controls.Find('backendStatus', $true)[0].Text -eq 'Ready (managed)' -or
            $form.Controls.Find('frontendStatus', $true)[0].Text -ne 'Ready (managed)') -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne ($previousOpenCount + 1) -or
        $form.Controls.Find('backendStatus', $true)[0].Text -eq 'Ready (managed)' -or
        $form.Controls.Find('frontendStatus', $true)[0].Text -ne 'Ready (managed)' -or
        $form.Controls.Find('openButton', $true)[0].Enabled) {
        throw 'A failed backend must be reported while the frontend remains managed.'
    }
    Write-Host 'PASS: Runtime failure is shown without stopping the surviving service.'
    $form.Close()
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $form.IsDisposed -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
}
finally {
    $form.Close()
    $form.Dispose()
}

$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$specification.FrontendArguments = [string[]]@('-e', ($webScript + ' setTimeout(() => process.exit(12), 1500);'), "$webPort")
$prompts = [SyntheticLauncherPrompts]::new()
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(12)
    $expectedMessage = 'Frontend unavailable. The backend remains running.'
    while ($form.Controls.Find('messageStatus', $true)[0].Text -ne $expectedMessage -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne ($previousOpenCount + 1) -or
        $form.Controls.Find('messageStatus', $true)[0].Text -ne $expectedMessage -or
        $form.Controls.Find('backendStatus', $true)[0].Text -ne 'Ready (managed)' -or
        $form.Controls.Find('frontendStatus', $true)[0].Text -eq 'Ready (managed)' -or
        $form.Controls.Find('openButton', $true)[0].Enabled) {
        throw 'A failed frontend must be identified while the backend remains managed.'
    }
    Write-Host 'PASS: Frontend runtime failure is identified while the backend remains managed.'
    $form.Close()
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $form.IsDisposed -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if (-not $form.IsDisposed) { throw 'The surviving backend must stop before closing.' }
}
finally {
    $form.Close()
    $form.Dispose()
}

$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")
$hostAdapter.ProcessValues.Remove('FINANCE_CORE_ADMIN_TOKEN') | Out-Null
$hostAdapter.UserValues.Remove('FINANCE_CORE_ADMIN_TOKEN') | Out-Null
$hostAdapter.RegisteredCredential = [NullString]::Value
$hostAdapter.RegistrationCount = 0
$prompts = [SyntheticLauncherPrompts]::new()
$prompts.NextCredential = 'synthetic-enrolled'
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($hostAdapter.OpenCount -eq $previousOpenCount -or
            -not $form.Controls.Find('stopButton', $true)[0].Enabled) -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne ($previousOpenCount + 1) -or $prompts.CredentialPromptCount -ne 1 -or
        $hostAdapter.RegistrationCount -ne 1 -or $hostAdapter.RegisteredCredential -ne 'synthetic-enrolled' -or
        $hostAdapter.UserValues.ContainsKey('FINANCE_CORE_ADMIN_TOKEN')) {
        throw 'First start must save one registration without writing the user environment.'
    }
    Write-Host 'PASS: First start prompts once and saves the Windows-user registration.'
    $form.Close()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (-not $form.IsDisposed -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if (-not $form.IsDisposed) { throw 'The synthetic services must stop before closing.' }
}
finally {
    $form.Close()
    $form.Dispose()
}

$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$checkedApiScript = "if (process.env.FINANCE_CORE_ADMIN_TOKEN !== process.env.EXPECTED_TEST_CREDENTIAL) process.exit(3); " + $apiScript
$specification.BackendArguments = [string[]]@('-e', $checkedApiScript, "$apiPort")
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")
$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-inherited'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-old-user'
$hostAdapter.ProcessValues['EXPECTED_TEST_CREDENTIAL'] = 'synthetic-enrolled'
$prompts = [SyntheticLauncherPrompts]::new()
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($hostAdapter.OpenCount -eq $previousOpenCount -or
            -not $form.Controls.Find('stopButton', $true)[0].Enabled) -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne ($previousOpenCount + 1) -or $prompts.SourcePromptCount -ne 0 -or
        $prompts.CredentialPromptCount -ne 0 -or $hostAdapter.RegistrationCount -ne 1 -or
        $hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] -ne 'synthetic-old-user' -or
        $hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] -ne 'synthetic-inherited' -or
        $form.Controls.Find('credentialStatus', $true)[0].Text -ne 'Registered on this computer') {
        throw 'Restart must prefer the saved credential without entering it again or changing the environment.'
    }
    Write-Host 'PASS: Reopening the launcher reuses the saved credential without prompts.'
    $form.Close()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (-not $form.IsDisposed -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if (-not $form.IsDisposed) { throw 'The synthetic services must stop before closing.' }
}
finally {
    $form.Close()
    $form.Dispose()
}

$hostAdapter.CredentialReadFails = $true
$prompts = [SyntheticLauncherPrompts]::new()
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    if ($form.Controls.Find('messageStatus', $true)[0].Text -notmatch 'could not read the saved sign-in' -or
        $hostAdapter.OpenCount -ne $previousOpenCount -or $prompts.CredentialPromptCount -ne 0) {
        throw 'An unreadable persisted credential must block startup without a silent fallback.'
    }
    Write-Host 'PASS: An unreadable saved credential fails closed.'
}
finally {
    $hostAdapter.CredentialReadFails = $false
    $form.Close()
    $form.Dispose()
}

$hostAdapter.ProcessValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$hostAdapter.UserValues['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only'
$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$specification.BackendPort = $apiPort
$specification.FrontendPort = $webPort
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$stubbornWebScript = "const h = require('http').createServer((req,res) => res.end('<script src=`"/demo/src/main.jsx`"></script>')); h.listen(Number(process.argv[1]),'127.0.0.1'); process.on('SIGBREAK', () => {});"
$specification.FrontendArguments = [string[]]@('-e', $stubbornWebScript, "$webPort")
$prompts = [SyntheticLauncherPrompts]::new()
$prompts.TimeoutChoices.Enqueue([FinanceCoreLauncher.StopChoice]::Wait)
$prompts.TimeoutChoices.Enqueue([FinanceCoreLauncher.StopChoice]::Force)
$form = [FinanceCoreLauncher.LauncherForm]::new($projectRoot, $hostAdapter, $specification, $prompts, 300)
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $previousOpenCount = $hostAdapter.OpenCount
    $form.Controls.Find('startButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (($hostAdapter.OpenCount -eq $previousOpenCount -or
            -not $form.Controls.Find('stopButton', $true)[0].Enabled) -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($hostAdapter.OpenCount -ne ($previousOpenCount + 1)) { throw 'The synthetic services must start.' }
    $form.Controls.Find('stopButton', $true)[0].PerformClick()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while ($prompts.ForceConfirmCount -eq 0 -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    while (($form.Controls.Find('backendStatus', $true)[0].Text -ne 'Stopped' -or
            $form.Controls.Find('frontendStatus', $true)[0].Text -ne 'Stopped') -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    if ($prompts.TimeoutCount -ne 2 -or $prompts.ForceConfirmCount -ne 1 -or
        [FinanceCoreLauncher.LauncherController]::PortInUse($apiPort) -or
        [FinanceCoreLauncher.LauncherController]::PortInUse($webPort)) {
        throw "Timeout must allow waiting and require confirmation before force stop (timeouts: $($prompts.TimeoutCount), force confirmations: $($prompts.ForceConfirmCount))."
    }
    Write-Host 'PASS: The timeout workflow waits and explicitly confirms force stop.'
}
finally {
    $form.Close()
    $form.Dispose()
}
