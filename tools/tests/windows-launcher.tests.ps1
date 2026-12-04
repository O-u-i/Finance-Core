$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest
[Environment]::SetEnvironmentVariable('FINANCE_CORE_ADMIN_TOKEN', $null, 'Process')
[Environment]::SetEnvironmentVariable('FINANCE_CORE_DATA_ROOT', $null, 'Process')
[Environment]::SetEnvironmentVariable('FC_UI_API_TARGET', $null, 'Process')
trap {
    Write-Host ('FAIL: ' + $_.Exception.Message)
    exit 1
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$corePath = Join-Path $projectRoot 'tools/windows-launcher-core.cs'
Add-Type -Path $corePath -ReferencedAssemblies @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll')

$testRoot = Join-Path $projectRoot ('.tmp/launcher-tests/' + [guid]::NewGuid().ToString('N'))
[System.IO.Directory]::CreateDirectory($testRoot) | Out-Null

function Assert-Equal($actual, $expected, [string]$message) {
    if ($actual -cne $expected) {
        throw "$message (expected: $expected; actual: $actual)"
    }
}

$missingRoot = Join-Path $testRoot 'missing-root'
$result = [FinanceCoreLauncher.Configuration]::CheckDataRoot($missingRoot, $null, $projectRoot)
Assert-Equal $result.Code 'REGISTRY_MISSING' 'A missing Registry must block launch'
Assert-Equal (Test-Path -LiteralPath $missingRoot) $false 'Checking must not create a data root'
Write-Host 'PASS: A missing Registry blocks launch without creating a data root.'

$syntheticProject = Join-Path $testRoot 'synthetic-project'
$defaultRoot = Join-Path $syntheticProject '.local-data/v3'
$customRoot = Join-Path $syntheticProject 'custom-root'
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckDataRoot($null, $null, $syntheticProject)).Code 'FIRST_RUN' 'A fresh default root must support first use'
Assert-Equal (Test-Path -LiteralPath $defaultRoot) $false 'Checking first use must not create files'
[System.IO.Directory]::CreateDirectory($defaultRoot) | Out-Null
[System.IO.Directory]::CreateDirectory($customRoot) | Out-Null
[System.IO.Directory]::CreateDirectory((Join-Path $defaultRoot 'workspaces')) | Out-Null
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckDataRoot($null, $null, $syntheticProject)).Code 'REGISTRY_MISSING' 'A nonempty default root with a missing Registry must block startup'
[System.IO.File]::WriteAllBytes((Join-Path $defaultRoot 'registry.sqlite3'), [byte[]]@())
[System.IO.File]::WriteAllBytes((Join-Path $customRoot 'registry.sqlite3'), [byte[]]@())
$default = [FinanceCoreLauncher.Configuration]::CheckDataRoot($null, $null, $syntheticProject)
Assert-Equal $default.Code 'READY' 'The existing default Registry must be accepted'
Assert-Equal $default.Source 'Default' 'The default Registry must remain explicitly identified'
Assert-Equal $default.Root ([System.IO.Path]::GetFullPath($defaultRoot)) 'The default must match FC project storage'
$custom = [FinanceCoreLauncher.Configuration]::CheckDataRoot('custom-root', $customRoot, $syntheticProject)
Assert-Equal $custom.Code 'READY' 'Equivalent relative and user data roots must be accepted'
Assert-Equal $custom.Root ([System.IO.Path]::GetFullPath($customRoot)) 'Relative roots must resolve against the project'
$otherRoot = Join-Path $syntheticProject 'other-root'
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckDataRoot($customRoot, $otherRoot, $syntheticProject)).Code 'DATA_ROOT_CONFLICT' 'Different data roots must block startup'
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckDataRoot($null, $customRoot, $syntheticProject)).Code 'DATA_ROOT_CONFLICT' 'An unreflected user data root must not silently select the default'
Assert-Equal (Test-Path -LiteralPath $otherRoot) $false 'Checking conflicting roots must not create another data root'
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckDataRoot("bad$([char]0)root", $null, $syntheticProject)).Code 'DATA_ROOT_INVALID' 'Invalid data roots must block startup'
Write-Host 'PASS: Default, relative, conflicting and invalid data roots do not silently switch or create a Registry.'

$choice = [FinanceCoreLauncher.Configuration]::CheckCredentials('synthetic-process', 'synthetic-user')
Assert-Equal $choice.Code 'NEEDS_SELECTION' 'Different credential sources must require a choice'
Assert-Equal $choice.DefaultSource 'User' 'The user environment must be the default choice'
Write-Host 'PASS: Conflicting credential sources require a choice with the user environment selected.'

$parentEnvironment = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
$parentEnvironment['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-old-value'
$parentEnvironment['FINANCE_CORE_DATA_ROOT'] = 'synthetic-root'
$parentEnvironment['FINANCE_CORE_LAUNCHER_KEY'] = 'synthetic-proof'
$parentEnvironment['FINANCE_CORE_LAUNCHER_ORIGIN'] = 'synthetic-origin'
$parentEnvironment['PATH'] = 'synthetic-path'
$frontendEnvironment = [FinanceCoreLauncher.Configuration]::ChildEnvironment($parentEnvironment, $false, $null, $null)
Assert-Equal $frontendEnvironment.ContainsKey('FINANCE_CORE_ADMIN_TOKEN') $false 'The frontend must not inherit the admin token'
Assert-Equal $frontendEnvironment.ContainsKey('FINANCE_CORE_DATA_ROOT') $false 'The frontend must not inherit the data root'
Assert-Equal $frontendEnvironment.ContainsKey('FINANCE_CORE_LAUNCHER_KEY') $false 'The frontend must not inherit the launcher proof'
Assert-Equal $frontendEnvironment.ContainsKey('FINANCE_CORE_LAUNCHER_ORIGIN') $false 'The launcher configuration belongs to the backend only'
$backendChildEnvironment = [FinanceCoreLauncher.Configuration]::ChildEnvironment($parentEnvironment, $true, 'synthetic-new-value', 'synthetic-selected-root')
Assert-Equal $backendChildEnvironment['FINANCE_CORE_ADMIN_TOKEN'] 'synthetic-new-value' 'The backend must receive the selected credential'
Assert-Equal $backendChildEnvironment['FINANCE_CORE_DATA_ROOT'] 'synthetic-selected-root' 'The backend must receive the selected data root'
Write-Host 'PASS: Child environments isolate the selected backend credential and data root.'

Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckProxy($null, 'https://example.invalid')) $false 'An external user proxy must block startup'
Assert-Equal ([FinanceCoreLauncher.Configuration]::CheckProxy('http://127.0.0.1:8788/', $null)) $true 'The expected local proxy must be accepted'
Write-Host 'PASS: A nonlocal proxy target blocks startup.'

$environment = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
$environment['SystemRoot'] = [Environment]::GetEnvironmentVariable('SystemRoot')
$node = (Get-Command node.exe).Source
$child = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', 'setInterval(() => {}, 1000)'), $projectRoot, $environment)
try {
    $observed = [System.Diagnostics.Process]::GetProcessById($child.Id)
    Assert-Equal $child.HasExited $false 'The synthetic child must start'
    $child.Dispose()
    Assert-Equal $observed.WaitForExit(5000) $true 'Closing the job must stop its child'
    Write-Host 'PASS: Closing the launcher job stops its own synthetic child.'
}
finally {
    $child.Dispose()
    if ($observed) { $observed.Dispose() }
}

$readyFile = Join-Path $testRoot 'signal-ready'
$signalScript = "const fs = require('fs'); process.on('SIGBREAK', () => process.exit(42)); fs.writeFileSync(process.argv[1], 'ready'); setInterval(() => {}, 1000);"
$child = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $signalScript, $readyFile), $projectRoot, $environment)
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not (Test-Path -LiteralPath $readyFile) -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 50
    }
    Assert-Equal (Test-Path -LiteralPath $readyFile) $true 'The synthetic child must install its signal handler'
    $child.RequestStop()
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $child.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 50
    }
    Assert-Equal $child.HasExited $true 'The synthetic child must exit after a graceful stop request'
    Assert-Equal $child.ExitCode 42 'The synthetic child must execute its SIGBREAK handler'
    Write-Host 'PASS: A graceful stop executes the synthetic child signal handler.'
}
finally {
    $child.Dispose()
}

$descendantFile = Join-Path $testRoot 'descendant-pid'
$descendantScript = "const c = require('child_process').spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], {stdio:'ignore',detached:true}); c.on('spawn', () => {require('fs').writeFileSync(process.argv[1], String(c.pid)); setTimeout(() => process.exit(0), 500);});"
$parent = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $descendantScript, $descendantFile), $projectRoot, $environment)
$descendant = $null
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not (Test-Path -LiteralPath $descendantFile) -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 50
    }
    Assert-Equal (Test-Path -LiteralPath $descendantFile) $true 'The synthetic descendant must start'
    $descendant = [System.Diagnostics.Process]::GetProcessById([int](Get-Content -Raw -LiteralPath $descendantFile))
    while (-not $parent.HasExited -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 50 }
    Assert-Equal $parent.HasExited $true 'The synthetic parent must exit'
    $descendant.Refresh()
    Assert-Equal $descendant.HasExited $false 'The synthetic descendant must remain alive'
    Assert-Equal $parent.HasActiveProcesses $true 'A surviving child must keep the job active'
    $parent.Dispose()
    Assert-Equal $descendant.WaitForExit(5000) $true 'Closing the job must stop the surviving child'
    Write-Host 'PASS: A surviving descendant keeps its launcher job active.'
}
finally {
    $parent.Dispose()
    if ($descendant) { $descendant.Dispose() }
}

function New-TestPort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try { return ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port }
    finally { $listener.Stop() }
}

$portA = New-TestPort
$portB = New-TestPort
$serverScript = "require('http').createServer((req, res) => res.end('ok')).listen(Number(process.argv[1]), '127.0.0.1');"
$childA = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $serverScript, "$portA"), $projectRoot, $environment)
$childB = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $serverScript, "$portB"), $projectRoot, $environment)
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $childA.OwnsPort($portA) -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 50
    }
    Assert-Equal $childA.OwnsPort($portA) $true 'The launcher must identify its own listener'
    Assert-Equal $childA.OwnsPort($portB) $false 'Another job must not be treated as owned'
    Write-Host 'PASS: Listener ownership is bound to the correct launcher job.'
}
finally {
    $childA.Dispose()
    $childB.Dispose()
}

$dataRoot = Join-Path $testRoot 'synthetic-data'
[System.IO.Directory]::CreateDirectory($dataRoot) | Out-Null
[System.IO.File]::WriteAllBytes((Join-Path $dataRoot 'registry.sqlite3'), [byte[]]@())
$marker = Join-Path $testRoot 'registry-closed'
$backendPort = New-TestPort
$backendEnvironment = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
$backendEnvironment['SystemRoot'] = [Environment]::GetEnvironmentVariable('SystemRoot')
$backendEnvironment['FINANCE_CORE_DATA_ROOT'] = $dataRoot
$backendEnvironment['FINANCE_CORE_ADMIN_TOKEN'] = 'synthetic-only-launcher-test'
$backendEnvironment['FC_SYNTHETIC_MARKER'] = $marker
$backendEnvironment['FC_SYNTHETIC_PORT'] = "$backendPort"
$backendScript = @'
import os
import uvicorn
from finance_core.registry import Registry
from finance_core.main import app

close = Registry.close
def tracked_close(self):
    close(self)
    with open(os.environ['FC_SYNTHETIC_MARKER'], 'w', encoding='utf-8') as marker:
        marker.write('closed')
Registry.close = tracked_close
uvicorn.run(app, host='127.0.0.1', port=int(os.environ['FC_SYNTHETIC_PORT']), log_level='error', access_log=False)
'@
$python = Join-Path $projectRoot 'backend/.venv/Scripts/python.exe'
$backend = [FinanceCoreLauncher.ManagedProcess]::Start(
    $python, [string[]]@('-B', '-c', $backendScript), $projectRoot, $backendEnvironment)
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    while (-not $backend.OwnsPort($backendPort) -and -not $backend.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 100
    }
    Assert-Equal $backend.OwnsPort($backendPort) $true 'The synthetic FC backend must own its listener'
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$backendPort/api/v3/health" -TimeoutSec 3
    Assert-Equal $health.service 'finance-core' 'The synthetic FC backend must be healthy'
    $backend.RequestStop()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while (-not $backend.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 100
    }
    Assert-Equal $backend.HasExited $true 'The synthetic FC backend must stop'
    Assert-Equal (Test-Path -LiteralPath $marker) $true 'FC Registry cleanup must run before exit'
    Write-Host 'PASS: The synthetic FC backend completes Registry cleanup on normal shutdown.'
}
finally {
    $backend.Dispose()
}

$realBackendPort = New-TestPort
$realFrontendPort = New-TestPort
while ($realFrontendPort -eq $realBackendPort) { $realFrontendPort = New-TestPort }
$realFrontendEnvironment = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::OrdinalIgnoreCase)
$realFrontendEnvironment['SystemRoot'] = [Environment]::GetEnvironmentVariable('SystemRoot')
$realFrontendEnvironment['PATH'] = [Environment]::GetEnvironmentVariable('PATH')
$realFrontendEnvironment['FC_UI_API_TARGET'] = "http://127.0.0.1:$realBackendPort"
$realSpecification = [FinanceCoreLauncher.LaunchSpecification]::new()
$realSpecification.ProjectRoot = $projectRoot
$realSpecification.DataRoot = $dataRoot
$realSpecification.BackendExecutable = $python
$realSpecification.BackendArguments = [string[]]@('-B', '-m', 'uvicorn', 'finance_core.main:app', '--host', '127.0.0.1', '--port', "$realBackendPort")
$realSpecification.BackendEnvironment = $backendEnvironment
$realSpecification.BackendPort = $realBackendPort
$realSpecification.FrontendExecutable = $node
$realSpecification.FrontendArguments = [string[]]@((Join-Path $projectRoot 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', "$realFrontendPort", '--strictPort')
$realSpecification.FrontendEnvironment = $realFrontendEnvironment
$realSpecification.FrontendPort = $realFrontendPort
$controller = [FinanceCoreLauncher.LauncherController]::new()
try {
    Assert-Equal $controller.Start($realSpecification, 20000) 'READY' 'The actual FC backend and Vite frontend must become ready'
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$realFrontendPort/api/v3/health" -TimeoutSec 5
    Assert-Equal $health.service 'finance-core' 'The frontend must proxy to the managed synthetic backend'
    Assert-Equal $health.status 'ok' 'The proxied synthetic backend must be healthy'
    $launchUrl = $controller.BrowserUrl()
    $launchOrigin = "http://127.0.0.1:$realFrontendPort"
    if ($launchUrl -notmatch "^$([regex]::Escape($launchOrigin))/#launch=([0-9a-f]{64})$") {
        throw 'The managed backend must issue a one-time launch ticket.'
    }
    $body = @{ticket=$Matches[1]} | ConvertTo-Json -Compress
    $headers = @{Origin=$launchOrigin}
    $session = Invoke-WebRequest -Uri "$launchOrigin/api/v3/_launcher/session" -Method Post -ContentType 'application/json' -Headers $headers -Body $body -UseBasicParsing -SessionVariable browserSession
    Assert-Equal $session.StatusCode 204 'A local browser must be able to redeem the ticket through the frontend'
    $me = Invoke-RestMethod -Uri "$launchOrigin/api/v3/me" -WebSession $browserSession
    Assert-Equal $me.data.id 'local-owner' 'The launcher ticket must establish the ordinary browser session'
    Write-Host 'PASS: A managed launch ticket creates a browser session through the actual frontend and backend.'
    Assert-Equal $controller.Stop(10000) 'STOPPED' 'The actual FC backend and Vite frontend must stop normally'
    Assert-Equal ([FinanceCoreLauncher.LauncherController]::PortInUse($realBackendPort)) $false 'The actual backend port must be released'
    Assert-Equal ([FinanceCoreLauncher.LauncherController]::PortInUse($realFrontendPort)) $false 'The actual frontend port must be released'
    Write-Host 'PASS: The actual FC backend and Vite frontend start, proxy, and stop with synthetic data.'
}
finally {
    $controller.Dispose()
}

$apiPort = New-TestPort
$webPort = New-TestPort
while ($webPort -eq $apiPort) { $webPort = New-TestPort }
$apiScript = "const h = require('http').createServer((req,res) => {res.setHeader('content-type','application/json');res.end(JSON.stringify({service:'finance-core',status:'ok'}));}); h.listen(Number(process.argv[1]),'127.0.0.1'); process.on('SIGBREAK', () => h.close(() => process.exit(0)));"
$webScript = "const h = require('http').createServer((req,res) => res.end('<script src=`"/demo/src/main.jsx`"></script>')); h.listen(Number(process.argv[1]),'127.0.0.1'); process.on('SIGBREAK', () => h.close(() => process.exit(0)));"
$specification = [FinanceCoreLauncher.LaunchSpecification]::new()
$specification.ProjectRoot = $projectRoot
$specification.DataRoot = $dataRoot
$specification.BackendExecutable = $node
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$apiPort")
$specification.BackendEnvironment = $environment
$specification.BackendPort = $apiPort
$specification.FrontendExecutable = $node
$specification.FrontendArguments = [string[]]@('-e', $webScript, "$webPort")
$specification.FrontendEnvironment = $environment
$specification.FrontendPort = $webPort
$controller = [FinanceCoreLauncher.LauncherController]::new()
try {
    Assert-Equal $controller.Start($specification, 10000) 'READY' 'Both owned services must become ready'
    $status = $controller.Status()
    Assert-Equal $status.CanOpen $true 'A healthy managed pair can be opened'
    Assert-Equal $controller.Stop(10000) 'STOPPED' 'Both owned services must stop normally'
    Assert-Equal $controller.Status().CanOpen $false 'Stopped services cannot be opened'
    Write-Host 'PASS: A managed service pair starts, becomes ready, and stops.'
}
finally {
    $controller.Dispose()
}

$specification.BackendPort = New-TestPort
$specification.FrontendPort = New-TestPort
while ($specification.FrontendPort -eq $specification.BackendPort) { $specification.FrontendPort = New-TestPort }
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$($specification.BackendPort)")
$specification.FrontendArguments = [string[]]@('-e', 'process.exit(7)')
$controller = [FinanceCoreLauncher.LauncherController]::new()
try {
    Assert-Equal $controller.Start($specification, 10000) 'FRONTEND_NOT_READY' 'A failed frontend must be reported'
    Assert-Equal $controller.Status().CanStop $false 'Startup failure must clean the already-started backend'
    Assert-Equal ([FinanceCoreLauncher.LauncherController]::PortInUse($specification.BackendPort)) $false 'The synthetic backend listener must be closed'
    Write-Host 'PASS: Frontend startup failure cleans up the owned backend.'
}
finally {
    $controller.Dispose()
}

$external = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$external.Start()
$externalPort = ([System.Net.IPEndPoint]$external.LocalEndpoint).Port
$specification.BackendPort = $externalPort
$specification.FrontendPort = New-TestPort
while ($specification.FrontendPort -eq $externalPort) { $specification.FrontendPort = New-TestPort }
$controller = [FinanceCoreLauncher.LauncherController]::new()
try {
    Assert-Equal $controller.Start($specification, 1000) 'PORT_IN_USE' 'An external listener must block startup'
    Assert-Equal $controller.Status().CanOpen $false 'An external listener must not be opened as managed FC'
    Assert-Equal ([FinanceCoreLauncher.LauncherController]::PortInUse($externalPort)) $true 'The external listener must remain running'
    Write-Host 'PASS: An external listener is not adopted, opened, or stopped.'
}
finally {
    $controller.Dispose()
    $external.Stop()
}

$externalApiPort = New-TestPort
$externalWebPort = New-TestPort
while ($externalWebPort -eq $externalApiPort) { $externalWebPort = New-TestPort }
$externalApi = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $apiScript, "$externalApiPort"), $projectRoot, $environment)
$externalWeb = [FinanceCoreLauncher.ManagedProcess]::Start(
    $node, [string[]]@('-e', $webScript, "$externalWebPort"), $projectRoot, $environment)
$controller = [FinanceCoreLauncher.LauncherController]::new($externalApiPort, $externalWebPort)
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while ((-not [FinanceCoreLauncher.LauncherController]::PortInUse($externalApiPort) -or
            -not [FinanceCoreLauncher.LauncherController]::PortInUse($externalWebPort)) -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 50
    }
    $status = $controller.Status()
    Assert-Equal $status.Backend 'Reachable (not managed)' 'A healthy external backend must be visible as reachable but unmanaged'
    Assert-Equal $status.Frontend 'Reachable (not managed)' 'A healthy external frontend must be visible as reachable but unmanaged'
    Assert-Equal $status.CanOpen $true 'A healthy external pair can be opened without being adopted'
    Assert-Equal $status.CanStop $false 'An external pair must not become stoppable by the launcher'
    Assert-Equal $controller.BrowserUrl() "http://127.0.0.1:$externalWebPort/" 'External services must never receive a launcher ticket'
    $specification.BackendPort = $externalApiPort
    $specification.FrontendPort = $externalWebPort
    Assert-Equal $controller.Start($specification, 1000) 'PORT_IN_USE' 'A healthy external pair must still block launcher startup'
    Assert-Equal $controller.Status().CanOpen $true 'A blocked start must preserve the external open action'
    Write-Host 'PASS: A healthy external FC pair is openable but never adopted or stopped.'
}
finally {
    $controller.Dispose()
    foreach ($process in @($externalApi, $externalWeb)) { if ($process) { $process.Dispose() } }
}

$stubbornWebScript = "const h = require('http').createServer((req,res) => res.end('<script src=`"/demo/src/main.jsx`"></script>')); h.listen(Number(process.argv[1]),'127.0.0.1'); process.on('SIGBREAK', () => {});"
$specification.BackendPort = New-TestPort
$specification.FrontendPort = New-TestPort
while ($specification.FrontendPort -eq $specification.BackendPort) { $specification.FrontendPort = New-TestPort }
$specification.BackendArguments = [string[]]@('-e', $apiScript, "$($specification.BackendPort)")
$specification.FrontendArguments = [string[]]@('-e', $stubbornWebScript, "$($specification.FrontendPort)")
$controller = [FinanceCoreLauncher.LauncherController]::new()
try {
    Assert-Equal $controller.Start($specification, 10000) 'READY' 'The synthetic service pair must start'
    Assert-Equal $controller.Stop(300) 'STOP_TIMEOUT' 'A service ignoring normal shutdown must not be silently killed'
    Assert-Equal $controller.Status().CanStop $true 'The surviving service must remain managed'
    Assert-Equal $controller.WaitForStop(100) 'STOP_TIMEOUT' 'Waiting again must not force the surviving service'
    Assert-Equal $controller.ForceStop(5000) 'STOPPED' 'An explicit force stop must clean the managed job'
    Write-Host 'PASS: Shutdown timeout preserves the managed process until an explicit force stop.'
}
finally {
    $controller.Dispose()
}
