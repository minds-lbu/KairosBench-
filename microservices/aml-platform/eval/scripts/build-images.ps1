<#
.SYNOPSIS
  Build and push every platform image to the local registry.

.DESCRIPTION
  The same set the Makefile's image-* targets build, but as one script that keeps
  going after a failure and prints a summary at the end. On a cold Maven cache
  this takes a long time, and finding out at minute 50 that image three failed --
  which is what `make` does, since it stops at the first error -- wastes the run.

  Requires the local registry to be up:
    docker run -d --restart=always -p 5001:5000 --name aml-registry registry:2

.EXAMPLE
  .\eval\scripts\build-images.ps1
  .\eval\scripts\build-images.ps1 -Only aml
  .\eval\scripts\build-images.ps1 -Name transaction-monitoring,case-management
  .\eval\scripts\build-images.ps1 -SkipPush
#>
[CmdletBinding()]
param(
  [ValidateSet('all','aml','aiops','dashboard')]
  [string]$Only = 'all',
  # One or more image names, for the common case of a one-line source change in
  # a single service. Building a whole group to redeploy one image costs ten
  # minutes for no reason, and it re-pushes images nothing asked to change.
  [string[]]$Name,
  [switch]$SkipPush,
  [string]$Registry = 'localhost:5001',
  [string]$LogDir = (Join-Path $PSScriptRoot '..\results\build-logs')
)

$ErrorActionPreference = 'Continue'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$AML = '0.1.0'; $KYC = '0.3.0'; $AIOPS = '0.1.0'

# name, dockerfile, context, tag  -- contexts differ per group and getting one
# wrong produces a confusing "file not found" deep in the build.
$images = @(
  @{ group='aml';       name='case-management';      file='services/case-management/Dockerfile';      ctx='.';               tag="case-management:$AML" }
  @{ group='aml';       name='transaction-monitoring';file='services/transaction-monitoring/Dockerfile';ctx='.';             tag="transaction-monitoring:$AML" }
  @{ group='aml';       name='customer-kyc';         file='services/customer-kyc/Dockerfile';         ctx='.';               tag="customer-kyc:$KYC" }
  @{ group='aiops';     name='telemetry-collector';  file='aiops/telemetry-collector/Dockerfile';     ctx='aiops/';          tag="telemetry-collector:$AIOPS" }
  @{ group='aiops';     name='stream-processor';     file='aiops/stream-processor/Dockerfile';        ctx='aiops/';          tag="stream-processor:$AIOPS" }
  @{ group='aiops';     name='ml-engine';            file='ml/ml-engine/Dockerfile';                  ctx='ml/ml-engine/';   tag="ml-engine:$AIOPS" }
  @{ group='aiops';     name='llm-engine';           file='ml/llm-engine/Dockerfile';                 ctx='ml/llm-engine/';  tag="llm-engine:$AIOPS" }
  @{ group='aiops';     name='decision-engine';      file='aiops/decision-engine/Dockerfile';         ctx='aiops/';          tag="decision-engine:$AIOPS" }
  @{ group='aiops';     name='remediation-engine';   file='aiops/remediation-engine/Dockerfile';      ctx='aiops/';          tag="remediation-engine:$AIOPS" }
  @{ group='aiops';     name='alerting-service';     file='aiops/alerting-service/Dockerfile';        ctx='aiops/';          tag="alerting-service:$AIOPS" }
  @{ group='aiops';     name='feedback-service';     file='aiops/feedback-service/Dockerfile';        ctx='aiops/';          tag="feedback-service:$AIOPS" }
  @{ group='aiops';     name='agent-service';        file=$null;                                      ctx='aiops/agent-service/'; tag="agent-service:$AIOPS" }
  @{ group='dashboard'; name='aiops-dashboard';      file='dashboard/Dockerfile';                     ctx='dashboard/';      tag="aiops-dashboard:$AIOPS" }
)

# @() matters: a filter returning one element collapses to the hashtable itself,
# and .Count then reports its number of keys rather than 1 -- which prints as
# "[1/5]" for a single image and looks like four builds went missing.
if ($Only -ne 'all') { $images = @($images | Where-Object { $_.group -eq $Only }) }
if ($Name) {
  $images = @($images | Where-Object { $Name -contains $_.name })
  if (-not $images) { throw "No image matches -Name $($Name -join ', ')" }
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$results = @()
$i = 0
$total = $images.Count

foreach ($img in $images) {
  $i++
  $full = "$Registry/$($img.tag)"
  $log = Join-Path $LogDir "$($img.name).log"
  Write-Host "[$i/$total] $($img.name) -> $full"
  $sw = [Diagnostics.Stopwatch]::StartNew()

  $args = @('build')
  if ($img.file) { $args += @('-f', (Join-Path $repo $img.file)) }
  $args += @('-t', $full, (Join-Path $repo $img.ctx))

  & docker @args *> $log
  $buildOk = $LASTEXITCODE -eq 0
  $pushOk = $null

  if ($buildOk -and -not $SkipPush) {
    & docker push $full *>> $log
    $pushOk = $LASTEXITCODE -eq 0
  }
  $sw.Stop()

  $state = if (-not $buildOk) { 'BUILD FAILED' }
           elseif ($pushOk -eq $false) { 'PUSH FAILED' }
           else { 'ok' }
  Write-Host ("      {0}  ({1:n1} min)" -f $state, $sw.Elapsed.TotalMinutes)
  if ($state -ne 'ok') { Write-Host "      log: $log" }

  $results += [pscustomobject]@{
    name = $img.name; image = $full; state = $state
    minutes = [math]::Round($sw.Elapsed.TotalMinutes, 1); log = $log
  }
}

Write-Host "`n==== summary ===="
$results | Format-Table name, state, minutes -AutoSize
$failed = $results | Where-Object { $_.state -ne 'ok' }
Write-Host ("{0} of {1} succeeded, total {2:n1} min" -f `
  ($results.Count - $failed.Count), $results.Count,
  ($results | Measure-Object minutes -Sum).Sum)

if ($failed) {
  Write-Host "`nFailed:"
  $failed | ForEach-Object { Write-Host "  $($_.name)  -> $($_.log)" }
  exit 1
}
exit 0
