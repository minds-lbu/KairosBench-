<#
.SYNOPSIS
    Gate the cluster, then run one stage of the measurement campaign.

.DESCRIPTION
    Every quantity the manuscript reports comes from one of four stages, and the
    ordering between them is not free: the RQ3 sweep rewrites TRACE_SAMPLE_RATE
    on live deployments, so it must not overlap the fault-injection campaign;
    narration has to run either side of adapter training; egress can overlap
    anything. This script encodes that ordering and refuses to start a stage
    whose preconditions are not met.

    -Check is the important part. Every failure this repository has had was a
    precondition that was false and silent: a label selector that matched no pod,
    a port forward that was listening and dead, a stream processor whose threads
    had shut down, a ring buffer holding one minute of history. None of them
    raised an error. All of them would have been caught by the gates below in
    under two minutes, instead of at hour 21.

    Run -Check on its own before committing a night to a campaign, and again
    after anything on the cluster is restarted.

.EXAMPLE
    .\eval\scripts\run-campaign.ps1 -Check
    .\eval\scripts\run-campaign.ps1 -Stage campaign
    .\eval\scripts\run-campaign.ps1 -Stage rq3 -Repeats 5
    .\eval\scripts\run-campaign.ps1 -Stage fill
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [ValidateSet('campaign', 'rq3', 'narration', 'egress', 'fill')]
    [string]$Stage,
    [int]$Repeats,
    [int]$EgressMinutes = 120,
    [int]$NarrationN = 50,
    # Minimum application request rate that counts as "the load generator is
    # actually reaching the cluster". At 50 VUs this platform sits near 50 req/s;
    # single digits means the forwards are up and useless.
    [double]$MinRequestRate = 30.0,
    [switch]$SkipChecks
)

$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

$script:failures = @()

function Gate($name, [scriptblock]$test, $remedy) {
    try { $ok = & $test } catch { $ok = $false }
    if ($ok) {
        Write-Host ("  [ok]   {0}" -f $name) -ForegroundColor Green
    } else {
        Write-Host ("  [FAIL] {0}" -f $name) -ForegroundColor Red
        Write-Host ("         {0}" -f $remedy) -ForegroundColor Yellow
        $script:failures += $name
    }
}

function Get-Prom($query) {
    $u = "http://localhost:9090/api/v1/query?query=$([uri]::EscapeDataString($query))"
    return Invoke-RestMethod -Uri $u -TimeoutSec 20
}

function Test-Http($url) {
    try { return (Invoke-WebRequest -Uri $url -TimeoutSec 8 -UseBasicParsing).StatusCode -lt 500 }
    catch { return $false }
}

# ── gates ────────────────────────────────────────────────────────────────────

function Invoke-Gates {
    Write-Host "`nPreconditions" -ForegroundColor Cyan

    # 1. The platform must not be remediating itself. Left enabled it restarts
    #    and rescales its own components several times a minute, replacing pods
    #    inside fault windows and killing the port forwards with them.
    Gate 'remediation engine scaled to zero' {
        (kubectl get deploy remediation-engine -n aiops -o jsonpath='{.spec.replicas}') -eq '0'
    } 'kubectl scale deploy/remediation-engine -n aiops --replicas=0'

    # 2. The four endpoints the harness reads. A forward whose pod was replaced
    #    keeps its listener open and times out, so this is an HTTP probe.
    Gate 'prometheus reachable' { Test-Http 'http://localhost:9090/-/healthy' } '.\eval\scripts\port-forward.ps1'
    Gate 'loki reachable'       { Test-Http 'http://localhost:3100/ready' }     '.\eval\scripts\port-forward.ps1'
    Gate 'tempo reachable'      { Test-Http 'http://localhost:3200/ready' }     '.\eval\scripts\port-forward.ps1'
    Gate 'alerting reachable'   { Test-Http 'http://localhost:8085/api/v1/incidents?limit=1' } '.\eval\scripts\port-forward.ps1'

    # 3. Chaos Mesh. The namespace has gone missing while the cluster-scoped CRDs
    #    and webhooks survived, which looks like a healthy install from every
    #    angle except this one.
    Gate 'chaos-mesh controller service exists' {
        [bool](kubectl get svc chaos-mesh-controller-manager -n chaos-mesh --ignore-not-found -o name)
    } '.\eval\chaos\install-chaos-mesh.ps1 -Verify'

    # 4. Telemetry self-metrics. Each is a prerequisite for a quantity the paper
    #    reports, and each was absent on a default install.
    # Skipped rather than failed when Prometheus itself is not answering.
    # Every query gate fails when the forward is down, and each one then
    # prints its own remedy -- so a single dead tunnel produced five different
    # wrong diagnoses, four of them pointing at the Helm values. A gate whose
    # own precondition is unmet has not learned anything.
    $promUp = Test-Http 'http://localhost:9090/-/healthy'
    if (-not $promUp) {
        Write-Host '  [skip] telemetry self-metrics, service graph, features, load rate' -ForegroundColor DarkGray
        Write-Host '         not checkable while Prometheus is unreachable' -ForegroundColor DarkGray
    }

    foreach ($m in @(
        @{ q = 'loki_distributor_lines_received_total';  fills = 'lokiIngestRate' },
        @{ q = 'tempo_distributor_spans_received_total'; fills = 'tempoSpanRate' },
        @{ q = 'scrape_samples_scraped';                 fills = 'promSampleRate' }
    )) {
        if (-not $promUp) { continue }
        Gate "$($m.q) has series (fills \$($m.fills))" {
            @((Get-Prom $m.q).data.result).Count -gt 0
        } 'helm upgrade the monitoring stack with infrastructure/k8s/*-values.yaml'
    }

    # 5. A service graph is not the same as a useful one. `user -> service` edges
    #    are entry points and Tempo's `Apache Kafka: <id>` is a virtual broker
    #    node; neither lets the reachability restriction act on anything.
    if ($promUp) {
    Gate 'service graph has a service-to-service edge (fills \rqTwoCascadeReachability)' {
        $svcs = @('customer-kyc', 'transaction-monitoring', 'case-management')
        $r = (Get-Prom 'sum by (client, server) (rate(traces_service_graph_request_total[5m]))').data.result
        [bool](@($r | Where-Object {
            $svcs -contains $_.metric.client -and $svcs -contains $_.metric.server -and
            $_.metric.client -ne $_.metric.server
        }).Count)
    } 'Kafka observation must be on: setObservationEnabled(true) in each KafkaProducerConfig / KafkaConsumerConfig, then rebuild and roll out'
    }

    # 6. Feature extraction. Kafka Streams shuts its threads down permanently on
    #    a missing source topic and does not retry, while Tomcat stays up and the
    #    pod reports 1/1 Running. The symptom is zero incidents on every trial.
    #    Records are emitted only when a 60 s window closes, so the sample must
    #    span more than one window; a 20 s sample fails on a healthy processor.
    if ($promUp) {
    Gate 'aiops.features is advancing' {
        $off = kubectl exec -n data kafka-0 -- bash -c `
            "/opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic aiops.features"
        $total = ($off | ForEach-Object { [int](($_ -split ':')[-1]) } | Measure-Object -Sum).Sum
        Start-Sleep -Seconds 75
        $off2 = kubectl exec -n data kafka-0 -- bash -c `
            "/opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic aiops.features"
        $total2 = ($off2 | ForEach-Object { [int](($_ -split ':')[-1]) } | Measure-Object -Sum).Sum
        $total2 -gt $total
    } 'kubectl rollout restart deploy/stream-processor -n aiops'
    }

    # 7. The load generator, measured in Prometheus rather than in k6. k6 reports
    #    what it sent; this reports what arrived.
    if ($promUp) {
    Gate "application request rate above $MinRequestRate/s" {
        $r = (Get-Prom 'sum(rate(http_server_requests_seconds_count{namespace="aml"}[1m]))').data.result
        $r.Count -gt 0 -and [double]$r[0].value[1] -ge $MinRequestRate
    } 'start .\eval\scripts\load-forwards.ps1 and k6 run --quiet --stage 30s:50 --stage 23h:50 k6\load-test.js'
    }

    Write-Host ''
    if ($script:failures) {
        Write-Host ("{0} precondition(s) failed. Fix them before starting a stage." -f $script:failures.Count) -ForegroundColor Red
        return $false
    }
    Write-Host 'All preconditions met.' -ForegroundColor Green
    return $true
}

# ── stages ───────────────────────────────────────────────────────────────────

function Invoke-Stage($name) {
    Push-Location $repo
    try {
        switch ($name) {
            'campaign' {
                # ~21.3 h at 4 classes x 20 trials. Aborts a class whose first
                # trial produces no verified T0 rather than spending five more
                # hours measuring an unfaulted system.
                Write-Host "`nCampaign: fault injection, ~21 h. Fills 40 macros." -ForegroundColor Cyan
                & $python -u eval\runner\run_experiment.py
                if ($LASTEXITCODE -ne 0) { throw "run_experiment.py exited $LASTEXITCODE" }
                & $python eval\runner\score.py --run latest
            }
            'rq3' {
                # Must not overlap the campaign: it rewrites TRACE_SAMPLE_RATE on
                # live deployments, which would remove the trace pillar from
                # RQ1's all-signals configuration.
                Write-Host "`nRQ3 sweep, ~2-4 h. Fills 21 macros." -ForegroundColor Cyan
                $rq3Args = @('eval\runner\run_rq3.py')
                if ($Repeats) { $rq3Args += @('--repeats', $Repeats) }
                & $python -u @rq3Args
                if ($LASTEXITCODE -ne 0) { throw "run_rq3.py exited $LASTEXITCODE" }
                Write-Host 'Sweep written. Merge it with:' -ForegroundColor Yellow
                Write-Host '  python eval\runner\merge_rq3.py --rq3 <rq3-run-id> --into latest'
            }
            'narration' {
                # Two runs, either side of adapter training. Samples are split by
                # the adapter state the service reports per call, so the two
                # cannot be mislabelled -- but the service must be the rebuilt
                # image, or conformance is read from the API response after the
                # defaults have filled every absent field.
                Write-Host "`nNarration. Fills 3 macros. Needs llm-engine on :8001." -ForegroundColor Cyan
                if (-not (Test-Http 'http://localhost:8001/v1/eval/conformance')) {
                    throw "llm-engine /v1/eval/conformance did not answer. Forward it (kubectl port-forward -n aiops svc/llm-engine 8001:8001) and make sure the image is rebuilt (build-images.ps1 -Name llm-engine)."
                }
                & $python eval\runner\narration.py --n $NarrationN --into latest
            }
            'egress' {
                Write-Host "`nEgress observation, $EgressMinutes min. Fills 3 macros." -ForegroundColor Cyan
                & $python eval\runner\egress.py --minutes $EgressMinutes --into latest
            }
            'fill' {
                # Score, draw, write the values file, rebuild the manuscript and
                # report what is still missing. plot_fig5 names the stage that
                # owns every quantity it could not produce.
                Write-Host "`nFilling the manuscript." -ForegroundColor Cyan
                & $python eval\runner\score.py --run latest
                & $python eval\runner\plot_fig5.py --run latest
                Push-Location (Join-Path $repo 'paper_journal')
                try {
                    & $python compile.py
                    & $python check_placeholders.py
                } finally { Pop-Location }
            }
        }
    } finally { Pop-Location }
}

# ── main ─────────────────────────────────────────────────────────────────────

if (-not $Stage -and -not $Check) {
    Write-Host 'Nothing to do. Pass -Check, or -Stage campaign|rq3|narration|egress|fill.' -ForegroundColor Yellow
    Write-Host ''
    Write-Host 'Order for a full fill:' -ForegroundColor Cyan
    Write-Host '  1. -Check                     gates, ~1 min'
    Write-Host '  2. -Stage campaign            ~21 h    40 macros'
    Write-Host '  3. -Stage egress              2 h      3 macros   (can overlap 2)'
    Write-Host '  4. -Stage rq3                 2-4 h    21 macros  (must NOT overlap 2)'
    Write-Host '     then merge_rq3.py --rq3 <id> --into latest'
    Write-Host '  5. -Stage narration           x2, adapter training between   3 macros'
    Write-Host '  6. -Stage fill                ~5 min'
    exit 0
}

# `fill` reads stored data and touches no cluster state, so the cluster gates do
# not apply to it.
if (-not $SkipChecks -and $Stage -ne 'fill') {
    if (-not (Invoke-Gates)) { exit 1 }
}

if ($Stage) { Invoke-Stage $Stage }
exit 0
