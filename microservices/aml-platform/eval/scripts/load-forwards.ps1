<#
.SYNOPSIS
    Keeps the three AML service port forwards alive and *working* for the
    duration of a campaign.

.DESCRIPTION
    k6 drives load at localhost:8080-8082, which reach the cluster only through
    `kubectl port-forward`. A forward is bound to one pod, and over a campaign
    that pod goes away: the causal-cascade class scales customer-kyc to zero and
    back on every trial, the resource-anomaly class stresses case-management, and
    any rollout replaces all three.

    Without a supervisor the load generator spends the rest of the run refused at
    the socket. That does not look like a fault -- it looks like the platform
    stopped serving -- and it silently distorts every rate the paper reports as
    "achieved under the 50-virtual-user workload".

    **The check is an HTTP probe, not a listening socket.** A `kubectl
    port-forward` whose pod has been replaced keeps its listener open and accepts
    connections that then time out. Observed on 2026-08-26: all three ports
    listening, all three probes timing out, and the request rate down from 52 to
    1.8 req/s while the campaign's first trial was collecting its baseline. A
    supervisor that only checks `Get-NetTCPConnection` reports everything healthy
    throughout.

    Leave it running in its own window alongside port-forward.ps1, which covers
    the telemetry endpoints. Ctrl+C stops it and its children.

.EXAMPLE
    .\eval\scripts\load-forwards.ps1
    .\eval\scripts\load-forwards.ps1 -CheckSeconds 15
#>
[CmdletBinding()]
param(
    [string]$Namespace = 'aml',
    [int]$CheckSeconds = 15,
    [int]$ProbeTimeoutSeconds = 5,
    # Two consecutive failures before acting, so one slow response during a
    # stress fault does not tear down a working forward.
    [int]$FailuresBeforeRestart = 2,
    # A scaled-to-zero deployment cannot answer however often it is rebuilt.
    # Back off so the supervisor does not thrash through a cascade trial.
    [int]$MinSecondsBetweenRestarts = 60
)

$ErrorActionPreference = 'Stop'

# Local port = remote port, because k6/lib/workflow.js defaults to these and a
# mismatch shows up as a connection refused rather than a wrong target.
$forwards = @(
    @{ Name = 'case-management';        Port = 8080 }
    @{ Name = 'transaction-monitoring'; Port = 8081 }
    @{ Name = 'customer-kyc';           Port = 8082 }
)

function Start-Forward($svc, $port) {
    Start-Process -FilePath 'kubectl' -PassThru -WindowStyle Hidden `
        -ArgumentList @('port-forward', '-n', $Namespace, "svc/$svc", "${port}:${port}")
}

function Test-Forward($port) {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:$port/actuator/health" `
            -TimeoutSec $ProbeTimeoutSeconds -UseBasicParsing
        return $r.StatusCode -lt 500
    } catch {
        return $false
    }
}

function Stop-PortHolder($port) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object {
            $proc = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue
            if ($proc -and $proc.ProcessName -eq 'kubectl') {
                Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
            }
        }
}

# An orphan from an interrupted run holds the port, so the new forward cannot
# bind, never answers, and every k6 iteration fails against a healthy cluster.
foreach ($f in $forwards) {
    Stop-PortHolder $f.Port
}
Start-Sleep -Seconds 2

$procs = @{}; $fails = @{}; $lastRestart = @{}
foreach ($f in $forwards) {
    $procs[$f.Name] = Start-Forward $f.Name $f.Port
    $fails[$f.Name] = 0
    $lastRestart[$f.Name] = Get-Date
    Write-Host ("  {0,-24} localhost:{1}" -f $f.Name, $f.Port)
}
Start-Sleep -Seconds 8

foreach ($f in $forwards) {
    Write-Host ("  {0,-24} probe: {1}" -f $f.Name, (Test-Forward $f.Port))
}

Write-Host ''
Write-Host 'Supervising (HTTP probe). Ctrl+C to stop.' -ForegroundColor Cyan

try {
    while ($true) {
        Start-Sleep -Seconds $CheckSeconds
        foreach ($f in $forwards) {
            $p = $procs[$f.Name]
            $gone = (-not $p) -or $p.HasExited
            $ok = (-not $gone) -and (Test-Forward $f.Port)

            if ($ok) { $fails[$f.Name] = 0; continue }

            $fails[$f.Name]++
            if ($fails[$f.Name] -lt $FailuresBeforeRestart -and -not $gone) { continue }

            $since = ((Get-Date) - $lastRestart[$f.Name]).TotalSeconds
            if ($since -lt $MinSecondsBetweenRestarts) { continue }

            $when = (Get-Date).ToString('u')
            Write-Host "$when  $($f.Name): not answering, rebuilding forward" -ForegroundColor Yellow
            if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
            Stop-PortHolder $f.Port
            Start-Sleep -Seconds 1
            $procs[$f.Name] = Start-Forward $f.Name $f.Port
            $lastRestart[$f.Name] = Get-Date
            $fails[$f.Name] = 0
            Start-Sleep -Seconds 3
        }
    }
} finally {
    Write-Host 'Stopping forwards.' -ForegroundColor Cyan
    foreach ($p in $procs.Values) {
        if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
}
