<#
.SYNOPSIS
    Opens port forwards to Prometheus, Loki, Tempo and the alerting service.

.DESCRIPTION
    The evaluation harness reads telemetry over HTTP from these four endpoints.
    Run this in a dedicated terminal and leave it open for the duration of an
    experiment run; closing it mid-run leaves gaps that the scorer will report
    as unavailable signals rather than silently interpolate.

.EXAMPLE
    .\eval\scripts\port-forward.ps1
    .\eval\scripts\port-forward.ps1 -Stop
#>
[CmdletBinding()]
param(
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'

# Service names are the Helm release name plus the chart's own prefix, so they
# depend on what the release was called -- `kube-prom-stack` here, giving
# `kube-prom-stack-kube-prome-prometheus`. Verified against `kubectl get svc -n
# monitoring` on 2026-08-25; the previous value named a release that does not
# exist on this cluster. alerting-service listens on 9005, not 8080.
$forwards = @(
    @{ Name = 'prometheus'; Namespace = 'monitoring'; Target = 'svc/kube-prom-stack-kube-prome-prometheus'; Local = 9090; Remote = 9090 }
    @{ Name = 'loki';       Namespace = 'monitoring'; Target = 'svc/loki';                                  Local = 3100; Remote = 3100 }
    @{ Name = 'tempo';      Namespace = 'monitoring'; Target = 'svc/tempo';                                 Local = 3200; Remote = 3200 }
    @{ Name = 'alerting';   Namespace = 'aiops';      Target = 'svc/alerting-service';                      Local = 8085; Remote = 9005 }
)

if ($Stop) {
    Get-Process kubectl -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*port-forward*' } |
        Stop-Process -Force
    Write-Host 'Port forwards stopped.' -ForegroundColor Green
    exit 0
}

$checks = @{
    prometheus = 'http://localhost:9090/-/healthy'
    loki       = 'http://localhost:3100/ready'
    tempo      = 'http://localhost:3200/ready'
    alerting   = 'http://localhost:8085/api/v1/incidents?limit=1'
}

function Start-Forward($f) {
    Start-Process -FilePath 'kubectl' -PassThru -WindowStyle Hidden `
        -ArgumentList @('port-forward', '-n', $f.Namespace, $f.Target,
                        "$($f.Local):$($f.Remote)")
}

function Test-Endpoint($name) {
    try {
        $r = Invoke-WebRequest -Uri $checks[$name] -TimeoutSec 8 -UseBasicParsing
        return $r.StatusCode -lt 500
    } catch { return $false }
}

Write-Host 'Starting port forwards. Leave this window open.' -ForegroundColor Cyan
Write-Host ''

$procs = @{}; $fails = @{}
foreach ($f in $forwards) {
    Write-Host ("  {0,-12} localhost:{1} -> {2}/{3}:{4}" -f `
        $f.Name, $f.Local, $f.Namespace, $f.Target, $f.Remote)
    $procs[$f.Name] = Start-Forward $f
    $fails[$f.Name] = 0
}

Start-Sleep -Seconds 6

Write-Host ''
Write-Host 'Health check:' -ForegroundColor Cyan
$allOk = $true
foreach ($f in $forwards) {
    if (Test-Endpoint $f.Name) {
        Write-Host ("  {0,-12} OK" -f $f.Name) -ForegroundColor Green
    } else {
        Write-Host ("  {0,-12} UNREACHABLE" -f $f.Name) -ForegroundColor Red
        $allOk = $false
    }
}

Write-Host ''
if ($allOk) {
    Write-Host 'All endpoints reachable. In another terminal:' -ForegroundColor Green
    Write-Host '  python eval\runner\run_experiment.py --dry-run' -ForegroundColor Yellow
} else {
    Write-Host 'Some endpoints are unreachable. Check service names with:' -ForegroundColor Yellow
    Write-Host '  kubectl get svc -n monitoring; kubectl get svc -n aiops'
    Write-Host 'and correct the Target entries at the top of this script.'
}

Write-Host ''
Write-Host 'Supervising (HTTP probe). Ctrl+C to stop, or run with -Stop.' -ForegroundColor Cyan

# The script used to Wait-Job here and never look again. A forward is bound to
# one pod: when Prometheus, Loki, Tempo or the alerting service is replaced --
# a rollout, an eviction, a restart -- the forward dies with it and does not
# come back. Over a 21-hour campaign the harness then records that pillar as
# unavailable for every remaining trial, which reads as a telemetry gap in the
# platform rather than a dead tunnel on the host. Worse, a forward whose pod was
# replaced can keep its listener open and time out instead of refusing, so the
# check has to be an HTTP probe and not a port test.
try {
    while ($true) {
        Start-Sleep -Seconds 15
        foreach ($f in $forwards) {
            $p = $procs[$f.Name]
            $gone = (-not $p) -or $p.HasExited
            if ((-not $gone) -and (Test-Endpoint $f.Name)) { $fails[$f.Name] = 0; continue }

            $fails[$f.Name]++
            if ($fails[$f.Name] -lt 2 -and -not $gone) { continue }

            Write-Host ("{0}  {1}: not answering, rebuilding forward" -f `
                (Get-Date).ToString('u'), $f.Name) -ForegroundColor Yellow
            if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
            $procs[$f.Name] = Start-Forward $f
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
