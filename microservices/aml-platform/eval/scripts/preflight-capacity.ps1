<#
.SYNOPSIS
    Check whether this machine can actually host an evaluation campaign.

.DESCRIPTION
    run_experiment.py --dry-run only probes telemetry endpoints, which tells you
    nothing until the platform is already deployed. This runs earlier: it
    compares what the platform's manifests ask for against what the cluster and
    the host can currently give, so a capacity problem surfaces before a
    16-hour campaign is started rather than three hours into it.

    Exits 0 if there is room, 1 if there is not, 2 if the cluster is unreachable.

.EXAMPLE
    .\eval\scripts\preflight-capacity.ps1
#>
[CmdletBinding()]
param(
    # Scheduler memory requests summed from infrastructure/k8s, infrastructure/helm
    # and aiops manifests. Recompute if the manifests change.
    [double] $PlatformRequestGiB = 10.2,

    # Ollama with qwen2.5:3b, kube-prometheus-stack, Loki and Tempo are installed
    # by Helm or pull their own images, so they carry no request in our manifests.
    [double] $UnmanifestedGiB = 5.0
)

$ErrorActionPreference = 'Stop'
$needed = $PlatformRequestGiB + $UnmanifestedGiB
$ok = $true

function Write-Check($label, $value, $good) {
    $mark = if ($good) { 'OK  ' } else { 'FAIL' }
    "  [$mark] {0,-34} {1}" -f $label, $value
}

Write-Output "Evaluation capacity preflight"
Write-Output "Platform needs about $needed GiB ($PlatformRequestGiB GiB of requests + $UnmanifestedGiB GiB unmanifested)"
Write-Output ""

# -- Host ------------------------------------------------------------------
Write-Output "Host"
$availGiB = [math]::Round((Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue / 1024, 1)
$os = Get-CimInstance Win32_OperatingSystem
$commitUsed = [math]::Round(($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB, 1)
$commitMax = [math]::Round($os.TotalVirtualMemorySize / 1MB, 1)
$commitPct = [math]::Round(100 * $commitUsed / $commitMax)

$hostOk = $availGiB -ge 4
Write-Check 'available memory' "$availGiB GiB" $hostOk
if (-not $hostOk) { $ok = $false }

$commitOk = $commitPct -lt 90
Write-Check 'commit charge' "$commitUsed / $commitMax GiB ($commitPct%)" $commitOk
if (-not $commitOk) { $ok = $false }

# -- Docker ----------------------------------------------------------------
Write-Output ""
Write-Output "Docker"
try {
    $dockerBytes = [double](docker info --format '{{.MemTotal}}' 2>$null)
    $dockerGiB = [math]::Round($dockerBytes / 1GB, 1)
    $usedGiB = 0.0
    foreach ($line in (docker stats --no-stream --format '{{.MemUsage}}' 2>$null)) {
        if ($line -match '^\s*([\d.]+)\s*([KMG])iB') {
            $n = [double]$Matches[1]
            $usedGiB += switch ($Matches[2]) { 'G' { $n } 'M' { $n / 1024 } 'K' { $n / 1MB } }
        }
    }
    $usedGiB = [math]::Round($usedGiB, 1)
    $freeGiB = [math]::Round($dockerGiB - $usedGiB, 1)
    $dockerOk = $freeGiB -ge $needed
    Write-Check 'VM memory' "$dockerGiB GiB" $true
    Write-Check 'in use by containers' "$usedGiB GiB" $true
    Write-Check 'free for the platform' "$freeGiB GiB (need $needed)" $dockerOk
    if (-not $dockerOk) { $ok = $false }
} catch {
    Write-Check 'docker' 'not reachable' $false
    $ok = $false
}

# -- Cluster ---------------------------------------------------------------
Write-Output ""
Write-Output "Cluster"
try { $null = kubectl cluster-info 2>$null } catch { }
if ($LASTEXITCODE -ne 0) {
    Write-Check 'kubectl' 'no reachable cluster' $false
    Write-Output ""
    Write-Output "Cannot assess cluster capacity. Start the cluster, then re-run."
    exit 2
}

$nsCounts = @{}
foreach ($line in (kubectl get pods -A --no-headers 2>$null)) {
    $ns = ($line -split '\s+')[0]
    # No ?? operator in Windows PowerShell 5.1.
    if ($ns) {
        if ($nsCounts.ContainsKey($ns)) { $nsCounts[$ns]++ } else { $nsCounts[$ns] = 1 }
    }
}
$platformNs = @('aml', 'aiops', 'monitoring')
$deployed = ($platformNs | Where-Object { $nsCounts.ContainsKey($_) })
Write-Check 'platform namespaces present' ($(if ($deployed) { $deployed -join ', ' } else { 'none - not deployed' })) $true

$foreign = $nsCounts.Keys | Where-Object {
    $_ -notin $platformNs -and
    $_ -notin @('kube-system', 'kube-public', 'kube-node-lease', 'default',
                'local-path-storage', 'chaos-mesh')
} | Sort-Object

if ($foreign) {
    Write-Output ""
    Write-Output "  Other workloads holding cluster memory:"
    foreach ($ns in $foreign) { "    {0,-28} {1} pods" -f $ns, $nsCounts[$ns] | Write-Output }
}

$chaos = $nsCounts.ContainsKey('chaos-mesh')
Write-Output ""
Write-Check 'chaos-mesh installed' $(if ($chaos) { 'yes' } else { 'no - run eval\chaos\install-chaos-mesh.ps1' }) $chaos
if (-not $chaos) { $ok = $false }

# -- Verdict ---------------------------------------------------------------
Write-Output ""
if ($ok) {
    Write-Output "There is room. Deploy the platform, then run:"
    Write-Output "  python eval\runner\run_experiment.py --dry-run"
    exit 0
}

Write-Output "Not enough capacity for a campaign."
Write-Output ""
if ($foreign) {
    Write-Output "To free the cluster reversibly, scale the other workloads to zero:"
    foreach ($ns in $foreign) {
        Write-Output "  kubectl scale deploy --all --replicas=0 -n $ns"
    }
    Write-Output ""
    Write-Output "That is reversible with --replicas=1 and does not delete anything."
    Write-Output "StatefulSets need the same treatment: kubectl scale sts --all --replicas=0 -n <ns>"
}
Write-Output ""
Write-Output "A campaign started without this headroom does not fail fast --"
Write-Output "pods sit Pending on insufficient memory and the run stalls."
exit 1
