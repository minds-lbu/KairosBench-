<#
.SYNOPSIS
  Scale other workloads to zero so the AML platform has room for a campaign.

.DESCRIPTION
  preflight-capacity.ps1 reports how much memory the platform needs and what is
  currently holding it. This does the freeing, but takes a snapshot first:
  `kubectl scale --replicas=0` overwrites the replica count it replaces, so
  without a snapshot the only way back is to guess, and everything returns at 1.

  Nothing is deleted. PersistentVolumeClaims, Services, ConfigMaps and Secrets
  are untouched; only the replica count changes. restore-cluster-state.ps1 puts
  it all back.

  The default namespace list is the one preflight-capacity.ps1 names. Pass
  -Namespaces to override it.

.EXAMPLE
  .\eval\scripts\free-capacity.ps1 -WhatIf     # show what would be scaled
  .\eval\scripts\free-capacity.ps1
#>
[CmdletBinding(SupportsShouldProcess)]
param(
  [string[]]$Namespaces = @('ai-services','devops-agent','microservice',
                            'observability','on-demand-observability'),
  [string]$StateFile = (Join-Path $PSScriptRoot 'cluster-state-before-campaign.csv'),
  # Overwrite an existing snapshot. Refused by default: re-snapshotting after a
  # scale-down would record every workload as 0 and destroy the way back.
  [switch]$Resnapshot
)

$ErrorActionPreference = 'Stop'

# ── snapshot ────────────────────────────────────────────────────────────────
if ((Test-Path $StateFile) -and -not $Resnapshot) {
  Write-Host "Snapshot already exists at $StateFile - keeping it."
  Write-Host "  (If it were rewritten now, after a scale-down, every workload"
  Write-Host "   would be recorded as 0 replicas and the way back would be gone."
  Write-Host "   Pass -Resnapshot only from a fully restored cluster.)`n"
} else {
  $rows = @()
  foreach ($n in $Namespaces) {
    foreach ($kind in @('deployments','statefulsets')) {
      $json = & kubectl get $kind -n $n -o json 2>$null | Out-String
      if (-not $json.Trim()) { continue }
      foreach ($item in ($json | ConvertFrom-Json).items) {
        $rows += [pscustomobject]@{
          ns = $n; kind = $kind
          name = $item.metadata.name; replicas = $item.spec.replicas
        }
      }
    }
  }
  if (-not $rows) {
    Write-Error "Found no workloads in: $($Namespaces -join ', '). Refusing to continue without a snapshot."
    exit 1
  }
  $rows | Export-Csv -Path $StateFile -NoTypeInformation -Encoding utf8
  Write-Host "Snapshot written: $StateFile ($($rows.Count) workloads)`n"
}

# ── scale down ──────────────────────────────────────────────────────────────
foreach ($n in $Namespaces) {
  $ok = & kubectl get ns $n -o name 2>$null
  if (-not $ok) { Write-Host "  [skip] namespace $n does not exist"; continue }
  foreach ($kind in @('deploy','sts')) {
    # `kubectl scale --all` fails with "no objects passed to scale" when the
    # namespace holds none of that kind, and most namespaces have no
    # StatefulSets. Check first: otherwise the error aborts the run partway
    # through, leaving some namespaces scaled down and others not.
    $present = @(& kubectl get $kind -n $n -o name 2>$null)
    if (-not $present) {
      Write-Host "  [--]   $n : no $kind"
      continue
    }
    if ($PSCmdlet.ShouldProcess("$kind --all -n $n", 'scale to 0')) {
      $out = & kubectl scale $kind --all -n $n --replicas=0 2>&1
      $n_scaled = @($out | Where-Object { $_ -match 'scaled' }).Count
      Write-Host "  [ok]   $n : $n_scaled of $($present.Count) $kind scaled to 0"
    }
  }
}

# -WhatIf scales nothing, so the pods are all still there and this loop counts
# them for its full five minutes before giving up -- a dry run that looks like a
# hang. Nothing was changed, so there is nothing to wait for.
if ($WhatIfPreference) {
  Write-Host "`nDry run: nothing was scaled, so nothing to wait for."
  Write-Host "Re-run without -WhatIf to actually free the cluster."
  return
}

Write-Host "`nWaiting for pods to terminate..."
# An empty namespace makes kubectl write "No resources found" to stderr, which
# PowerShell promotes to a terminating error under ErrorActionPreference=Stop --
# so the success case is what would crash this loop. Relax it here only.
$ErrorActionPreference = 'Continue'
$deadline = (Get-Date).AddMinutes(5)
while ((Get-Date) -lt $deadline) {
  $left = 0
  foreach ($n in $Namespaces) {
    $left += @(& kubectl get pods -n $n --no-headers 2>$null |
                Where-Object { $_ -notmatch 'No resources found' }).Count
  }
  if ($left -eq 0) { break }
  Write-Host "  $left pod(s) still terminating"
  Start-Sleep -Seconds 10
}

Write-Host "`nDone. Re-run preflight-capacity.ps1 to confirm there is now room."
Write-Host "To undo: .\eval\scripts\restore-cluster-state.ps1"
