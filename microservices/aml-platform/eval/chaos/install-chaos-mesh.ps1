<#
.SYNOPSIS
    Installs Chaos Mesh into the docker-desktop cluster for the evaluation harness.

.DESCRIPTION
    The paper's Section 4.2 describes a Chaos Mesh fault injection protocol. No
    installation existed in this repository. This script creates one.

    Docker Desktop's Kubernetes runs containerd, so chaos-daemon is pointed at
    the containerd socket. If `kubectl get nodes -o wide` reports a docker://
    container runtime instead, re-run with -Runtime docker.

.EXAMPLE
    .\eval\chaos\install-chaos-mesh.ps1
    .\eval\chaos\install-chaos-mesh.ps1 -Runtime docker -Verify
#>
[CmdletBinding()]
param(
    [ValidateSet('containerd', 'docker')]
    [string]$Runtime = 'containerd',
    [string]$Namespace = 'chaos-mesh',
    [string]$Version = '2.6.3',
    [switch]$Verify
)

$ErrorActionPreference = 'Stop'

$socketPath = if ($Runtime -eq 'containerd') {
    '/run/containerd/containerd.sock'
} else {
    '/var/run/docker.sock'
}

Write-Host "Installing Chaos Mesh $Version into '$Namespace' (runtime: $Runtime)" -ForegroundColor Cyan

$ctx = (kubectl config current-context).Trim()
if ($ctx -ne 'docker-desktop') {
    Write-Warning "Current context is '$ctx', not 'docker-desktop'."
    $reply = Read-Host "Continue anyway? [y/N]"
    if ($reply -ne 'y') { Write-Host 'Aborted.'; exit 1 }
}

helm repo add chaos-mesh https://charts.chaos-mesh.org 2>&1 | Out-Null
helm repo update chaos-mesh 2>&1 | Out-Null

# -ErrorAction is a PowerShell cmdlet parameter, and kubectl is a native exe: it
# was being passed through as an argument, kubectl rejected it, Out-Null ate the
# message, and the catch printed "already exists" about a namespace that had
# never been created. helm then failed with `namespaces "chaos-mesh" not found`
# several lines later, which reads as a chart problem. Ask before creating.
if (-not (kubectl get namespace $Namespace --ignore-not-found -o name)) {
    kubectl create namespace $Namespace | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not create namespace '$Namespace'" }
} else {
    Write-Host "Namespace '$Namespace' already exists."
}

helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh `
    --namespace $Namespace `
    --version $Version `
    --set chaosDaemon.runtime=$Runtime `
    --set chaosDaemon.socketPath=$socketPath `
    --set dashboard.create=true `
    --wait --timeout 5m

if ($LASTEXITCODE -ne 0) { throw "helm install failed with exit code $LASTEXITCODE" }

Write-Host 'Waiting for Chaos Mesh controller to become ready...' -ForegroundColor Cyan
kubectl wait --for=condition=Available deployment/chaos-controller-manager `
    --namespace $Namespace --timeout=300s

Write-Host ''
Write-Host 'Installed CRDs:' -ForegroundColor Green
kubectl get crd -o name | Select-String 'chaos-mesh.org'

if ($Verify) {
    Write-Host ''
    Write-Host 'Running smoke test: 10s NetworkChaos against transaction-monitoring...' -ForegroundColor Cyan
    $smoke = @'
apiVersion: chaos-mesh.org/v1alpha1
kind: NetworkChaos
metadata:
  name: eval-smoke-test
  namespace: aml
spec:
  action: delay
  mode: one
  selector:
    namespaces: [aml]
    labelSelectors:
      # The AML pods are labelled app.kubernetes.io/name, never app. This said
      # `app` and so selected nothing, and the smoke test still printed
      # "complete" -- see below for why that mattered.
      app.kubernetes.io/name: transaction-monitoring
  delay:
    latency: "100ms"
  duration: "10s"
'@
    $smoke | kubectl apply -f -
    Start-Sleep -Seconds 20
    $conds = kubectl get networkchaos eval-smoke-test -n aml -o jsonpath='{.status.conditions}' | ConvertFrom-Json
    $selected = ($conds | Where-Object { $_.type -eq 'Selected' }).status
    $injected = ($conds | Where-Object { $_.type -eq 'AllInjected' }).status
    kubectl delete networkchaos eval-smoke-test -n aml --ignore-not-found | Out-Null
    Write-Host ''
    Write-Host "  Selected    = $selected"
    Write-Host "  AllInjected = $injected"

    # The old version printed the conditions and then said "smoke test complete"
    # whatever they were. On 2026-08-26 it printed Selected=False,
    # AllInjected=False and declared success, and the campaign that followed
    # injected nothing into every trial while recording a T0 from the
    # resource's creationTimestamp. A verification step that passes when the
    # thing it verifies failed is worse than no verification step.
    if ($selected -ne 'True' -or $injected -ne 'True') {
        Write-Host ''
        Write-Host 'SMOKE TEST FAILED. Chaos Mesh created the resource but did not inject.' -ForegroundColor Red
        Write-Host 'Selected=False means the labelSelectors matched no pod. Compare:' -ForegroundColor Red
        Write-Host '  kubectl get pods -n aml --show-labels' -ForegroundColor Yellow
        Write-Host 'Do not start a campaign until both conditions read True.' -ForegroundColor Red
        exit 1
    }
    Write-Host 'Smoke test passed: the fault was selected and injected.' -ForegroundColor Green
}

Write-Host ''
Write-Host 'Next: .\eval\scripts\port-forward.ps1  then  python eval\runner\run_experiment.py' -ForegroundColor Yellow
