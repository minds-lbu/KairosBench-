<#
.SYNOPSIS
  Put back the workloads that were scaled to zero to make room for a campaign.

.DESCRIPTION
  Reads cluster-state-before-campaign.csv -- written by free-capacity.ps1 before
  anything was scaled down -- and restores each workload to the replica count it
  actually had. This exists because `kubectl scale --replicas=0` destroys the
  number it replaced: without the snapshot, restoring means guessing, and
  everything silently comes back at 1.

  Safe to run more than once.

.EXAMPLE
  .\eval\scripts\restore-cluster-state.ps1
  .\eval\scripts\restore-cluster-state.ps1 -WhatIf
#>
[CmdletBinding(SupportsShouldProcess)]
param(
  [string]$StateFile = (Join-Path $PSScriptRoot 'cluster-state-before-campaign.csv')
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $StateFile)) {
  Write-Error "No snapshot at $StateFile. Nothing to restore from -- the original replica counts are not recoverable from the cluster."
  exit 1
}

$rows = Import-Csv $StateFile
Write-Host "Restoring $($rows.Count) workload(s) from $StateFile`n"

$restored = 0
$skipped = 0
foreach ($r in $rows) {
  $target = "$($r.kind)/$($r.name) -n $($r.ns)"
  # A workload that no longer exists is not an error: it may have been deleted
  # deliberately since the snapshot. Say so and carry on.
  $exists = & kubectl get $r.kind $r.name -n $r.ns -o name 2>$null
  if (-not $exists) {
    Write-Host "  [gone] $target - not present any more, skipped"
    $skipped++
    continue
  }
  if ($PSCmdlet.ShouldProcess($target, "scale to $($r.replicas)")) {
    & kubectl scale $r.kind $r.name -n $r.ns --replicas=$($r.replicas) | Out-Null
    Write-Host "  [ok]   $target -> $($r.replicas)"
    $restored++
  }
}

Write-Host "`nRestored $restored, skipped $skipped."
Write-Host "Pods take a few minutes to become Ready. Watch with:"
Write-Host "  kubectl get pods -A --watch"
