# Campaign runbook

How to get from a cold machine to a scored campaign. Written while doing it, so
the timings below are measured rather than estimated.

If you only read one thing: **the campaign is the easy part.** Getting the
platform deployed with enough memory is where the hours go, and every step below
that looks like boilerplate is one that has actually failed.

---

## 0. What you are aiming at

A scored run under `eval/results/scored/`, and the values file and figure the
harness derives from it. Every quantity the manuscript reports resolves against
that values file, which only the harness writes: a quantity no run produced
renders as a red `[TBD: ...]` marker instead of a number, and there is no way to
fill one by typing it. That is the point of the arrangement.

The authoritative list of what is outstanding is always

```powershell
python eval\runner\plot_fig5.py --run latest
```

which is derived from the run rather than maintained by hand, and names the stage
that owns each missing quantity. The current run leaves none.

This file is the cluster: getting from a cold machine to a platform healthy
enough to measure. The campaign itself is section 9 onward.

---

## 1. Budget the time

| Stage | Time | Can it run unattended? |
|---|---|---|
| Free capacity | 5 min | yes |
| Build 13 images (cold cache) | **29 min, measured** | yes |
| Deploy data layer + platform | 15 min | needs watching |
| Monitoring stack (Helm) | 10 min | yes |
| Ollama model pull | 5–10 min | yes |
| Smoke run (2 trials) | ~30 min | yes |
| **Full campaign** | **~16 h** | yes, overnight |
| RQ3 sweep | ~2 h | yes |
| Narration ×2 | ~20 min | no — adapter training between |
| Egress observation | 2 h | yes, can overlap |

Image build times measured on a cold Maven and pip cache, 2026-08-25:

| Group | Time | Notes |
|---|---|---|
| AML (3 Java services) | 8.8 min | 3.2 / 2.8 / 2.8 |
| AIOps (9) | 17.0 min | Java ~1.2–1.9 min each; `ml-engine` 3.3 and `llm-engine` 4.4, both Python with heavy wheels |
| Dashboard (1) | 3.1 min | node build |
| **Total** | **29 min** | all 13 succeeded first attempt |

A warm cache is much faster. The Maven builds work fine after months untouched —
nothing rotted.

---

## 2. Free the cluster

The platform needs ~15.2 GiB. Check first — a campaign started without the
headroom does not fail fast, it leaves pods `Pending` and stalls hours in.

```powershell
.\eval\scripts\preflight-capacity.ps1
```

If it says there is not enough room, other work is holding it:

```powershell
.\eval\scripts\free-capacity.ps1 -WhatIf    # see what would be scaled
.\eval\scripts\free-capacity.ps1
```

> **Claude Code cannot run this for you.** Mass `scale --replicas=0` is refused by
> the auto-mode permission classifier as destructive, which is the right default —
> it takes down whatever else is on the cluster. Run it yourself, or add a Bash
> permission rule. It deletes nothing and `restore-cluster-state.ps1` undoes it.

This **snapshots every replica count to
`eval/scripts/cluster-state-before-campaign.csv` before scaling anything**, then
scales those namespaces to zero. Nothing is deleted — PVCs, Services, ConfigMaps
and Secrets are untouched.

> `kubectl scale --replicas=0` overwrites the number it replaces. Without the
> snapshot there is no way back except guessing, and everything returns at 1.
> Never re-run `free-capacity.ps1 -Resnapshot` on an already-scaled-down cluster:
> it would record every workload as 0 and destroy the way back.

To put it all back, whenever you are done:

```powershell
.\eval\scripts\restore-cluster-state.ps1
```

**Docker VM memory is the real ceiling, and it is not optional.** This machine
had `memory=16GB` in `.wslconfig` against a 15.2 GiB requirement. That is not a
tight fit, it is an unworkable one, and the failure mode is ugly:

> Everything deploys. Every pod reports `Running`. Then, once the 50-VU load
> generator is added on top, Kafka stops answering `kubectl exec`, the
> stream-processor's consumers loop on `NOT_COORDINATOR`, the API server starts
> failing TLS handshakes, and finally the Docker engine itself returns
> `500 Internal Server Error`. Observed on 2026-08-25.
>
> Nothing goes `Pending` first, because the scheduler only counts *requests* and
> the shortfall is in what the pods actually use. The preflight's "5 GiB
> unmanifested" line is exactly this, and it is not padding.

Raise it **before deploying**, in `%USERPROFILE%\.wslconfig`:

```ini
[wsl2]
memory=24GB
swap=8GB
pageReporting=true
```

then `wsl --shutdown` and restart Docker Desktop.

Two things to know before running that:

- **`wsl --shutdown` stops every WSL distribution**, not just `docker-desktop`.
  On this machine that includes `Ubuntu-24.04`, which was running. Save your work
  there first. There is no way to re-read `.wslconfig` without it — memory is a
  property of the shared WSL2 utility VM, so `wsl --terminate docker-desktop`
  alone will not do it.
- The value is a **cap, not a reservation** — WSL2 commits only what is used, and
  `pageReporting=true` returns freed memory to Windows. On a 31.7 GiB host, 24 GB
  leaves Windows about 7.7 GiB.

Registry images survive this: `aml-registry` keeps them on a named Docker volume,
not in the container layer. Cluster state survives too — it is on the VM's disk.

### If the VM is already wedged

```powershell
docker desktop stop     # NOT just closing the window -- see below
wsl --shutdown          # after saving work in other distros
docker desktop start
```

**Killing the Docker Desktop window is not enough.** `com.docker.backend.exe` is
a separate process and survives it. After a `wsl --shutdown` the old backend
keeps the Kubernetes API port bound while proxying to a VM session that no longer
exists, so `kubectl` gets a TCP connection that immediately EOFs — while
`kube-apiserver` inside the node answers `/readyz` perfectly. Diagnose with:

```powershell
Get-NetTCPConnection -LocalPort <api-port> -State Listen |
  ForEach-Object { Get-Process -Id $_.OwningProcess | Select-Object Id,ProcessName,StartTime }
```

If its `StartTime` predates the WSL shutdown, that is the problem. `docker
desktop stop` / `start` replaces it cleanly.

**Check the nodes came back.** On 2026-08-25 `desktop-worker` exited cleanly
during the restart and Docker Desktop did not bring it back; it showed `NotReady`
with no InternalIP, and every `kubectl exec` failed with
`lookup desktop-worker: no such host`. `docker start desktop-worker` fixed it.
Always `kubectl get nodes -o wide` after a restart and confirm all three have IPs.

### Pods stuck Terminating

Force-clear them once the nodes are healthy; they block the scale-down:

```powershell
kubectl get pods -n aml --no-headers |
  Where-Object { $_ -match 'Terminating' } |
  ForEach-Object { kubectl delete pod ($_ -split '\s+')[0] -n aml --force --grace-period=0 }
```

---

## 3. Start the registry

The manifests pull from `localhost:5001`. There is no bootstrap script any more;
the registry is one container:

```powershell
docker run -d --restart=always -p 5001:5000 --name aml-registry registry:2
curl http://localhost:5001/v2/_catalog     # {"repositories":[]}
```

If it already exists but is stopped: `docker start aml-registry`.

---

## 4. Build the images

```powershell
.\eval\scripts\build-images.ps1
```

Thirteen images. **It keeps going after a failure and prints a summary**, unlike
`make image-aml`, which stops at the first error — finding out at minute 50 that
image three failed wastes the run. Per-image logs land in
`eval/results/build-logs/`.

`-Only aml|aiops|dashboard` builds one group. `-SkipPush` builds without pushing.

Two things that have bitten before, both already handled in the Dockerfiles but
worth knowing when a build breaks:

- Spring Boot 3.x images must `rm -f target/*-plain.jar` after `mvn package`, or
  the non-executable plain JAR gets picked up and the container exits immediately.
- Build contexts differ per group: AML services build from the repo root, AIOps
  services from `aiops/`, the ML services from their own directories. A wrong
  context surfaces as a confusing "file not found" deep in the build.

---

## 5. Deploy

**Order matters, and getting it wrong fails quietly.**

```powershell
make k8s-data        # 3x Postgres + Kafka, waits for rollout
make k8s-topics      # 11 topics. BEFORE k8s-aiops -- see below
make k8s-monitoring  # BEFORE the app manifests -- see below
make k8s-aml
make k8s-aiops
make k8s-dashboard
```

> **`k8s-topics` before `k8s-aiops`.** `stream-processor` is a Kafka Streams
> application. If `aiops.telemetry.metrics` does not exist when it starts, it
> throws `MissingSourceTopicException`, logs `INCOMPLETE_SOURCE_TOPIC_METADATA`,
> and **shuts its StreamThreads down permanently** — Kafka Streams does not retry
> this. Tomcat stays up, so the pod reports `1/1 Running` and `kubectl get pods`
> shows a completely healthy platform while the feature-extraction stage is dead.
>
> The symptom is `aiops.telemetry.metrics` filling normally while
> `aiops.features` and `aiops.incidents` stay at offset 0 — and therefore an
> evaluation run that records **0 incidents on every trial**, which looks like a
> detection result and is not one. Hit on 2026-08-25.
>
> Recovery, once the topics exist: `kubectl rollout restart deploy -n aiops`.

> **`k8s-monitoring` before `k8s-aml`/`k8s-aiops`.** The application manifests
> contain `ServiceMonitor` objects, which need the Prometheus Operator CRDs that
> `k8s-monitoring` installs. Run in the wrong order, `kubectl apply` still creates
> every Deployment and Service and fails *only* on the ServiceMonitors:
>
> ```
> resource mapping not found for name: "customer-kyc" ... no matches for kind
> "ServiceMonitor" in version "monitoring.coreos.com/v1"
> ```
>
> The platform then comes up looking perfectly healthy while Prometheus scrapes
> none of it. `k8s-full` now orders both correctly.

### The stream processor does not recover on its own

`stream-processor` registers a Kafka Streams exception handler that returns
`SHUTDOWN_CLIENT` on `MissingSourceTopicException`. Any transient inability to
see topic metadata at startup — the broker still coming up, a node briefly
unreachable, a rebalance storm — **permanently** disables feature extraction. It
does not retry, and the pod stays `1/1 Running` because Tomcat is unaffected.

This bit twice on 2026-08-25: once from the topics-after-aiops ordering, once
after a node restart. The fix both times was `kubectl rollout restart
deploy/stream-processor -n aiops` once Kafka was healthy — but it must be done
deliberately, because nothing surfaces it.

Worth fixing properly in the platform: the handler should be `REPLACE_THREAD` for
this exception, or the application should block on topic availability at startup.

### HPA ranges confound the experiment

`aml-platform.yml` shipped `minReplicas` of 3/2/2 against `maxReplicas` of
20/15/10. On this node that reached **51 pods in `aml`**, exhausted the VM, and
put `customer-kyc` into CrashLoopBackOff. Reduced to 1/3 on 2026-08-25.

Beyond capacity there is a methodological reason to keep the range narrow: an
injected fault raises CPU, the HPA adds replicas, and what the campaign then
measures is the platform's scaling response rather than the fault's effect. For a
clean campaign, consider pinning replicas and removing the HPAs entirely, and say
which you did in the write-up.

### Check the features, not just the pods

A healthy-looking cluster can still be feeding the detector almost nothing. Every
silent failure found on 2026-08-25 was of this shape: valid query, healthy
target, zero series, no error anywhere. After a deployment, confirm the feature
matrix is actually full:

```powershell
python eval\runner\run_experiment.py --fault latency-anomaly --trials 1
python eval\runner\score.py --run latest
```

Then read `n_features` in the scored file's `per_trial[0].detection`. It should
be **15 for `metrics_only`** on three services, and rise as pillars are added
(metrics+logs, then all three). Three means the metric label scope is wrong; "no
data" for a modality means a whole pillar dropped out.

`collect_metrics` records `scopes_used` for exactly this reason — it names the
label scope that matched each feature, so a wrong one is visible in the raw file
rather than inferred from a bad F1.

### Sanity check before trusting any run

```powershell
kubectl exec -n data kafka-0 -- bash -c `
  "/opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic aiops.features"
```

`kafka.tools.GetOffsetShell` moved to `org.apache.kafka.tools` in Kafka 3.x and
the class-name form now fails with `ClassNotFoundException`. Use
`kafka-get-offsets.sh`.

Non-zero and rising. If it is 0 while `aiops.telemetry.metrics` climbs, the
stream processor is dead and every trial will record zero incidents. This is the
normal state after a cold Docker Desktop start: on 2026-08-26 `aiops.features`
and `aiops.incidents` were both at offset 0 against 16,609 on
`aiops.telemetry.metrics`. `kubectl rollout restart deploy/stream-processor -n
aiops` fixed it; expect a few minutes of `Skipping record for expired window`
while it burns through the stale backlog before live features appear.

> **`k8s-monitoring` before `k8s-aml`/`k8s-aiops`.** The application manifests
> contain `ServiceMonitor` objects, which need the Prometheus Operator CRDs that
> `k8s-monitoring` installs. Run in the wrong order, `kubectl apply` still creates
> every Deployment and Service and fails *only* on the ServiceMonitors:
>
> ```
> resource mapping not found for name: "customer-kyc" ... no matches for kind
> "ServiceMonitor" in version "monitoring.coreos.com/v1"
> ```
>
> The platform then comes up looking perfectly healthy while Prometheus scrapes
> none of it — and a campaign against it yields no metrics at all. Hit on
> 2026-08-25; `k8s-full` now orders it correctly. If you see that error, run
> `make k8s-monitoring` and then re-apply the app manifests.

Then the model, which is a separate 5–10 minute download:

```powershell
kubectl rollout status deploy/ollama -n aiops --timeout=300s
make k8s-ollama-pull
```

Check it: `make k8s-status`.

### Known deployment traps

**`make k8s-monitoring` had never worked.** The recipe referenced `$(HELM)` and
nothing defined it, so it expanded to a bare `repo add ...` and died with
`CreateProcess(NULL, repo add ...) failed`. Fixed 2026-08-25 by defining
`HELM := helm`. Override it if helm is not on PATH:
`make k8s-monitoring HELM=C:\path\to\helm.exe`.

**The Helm values files are not optional.** `infrastructure/k8s/`
`monitoring-values.yaml`, `loki-values.yaml` and `tempo-values.yaml` turn on
things the chart defaults leave off, each of which silently empties a quantity
the paper reports:

| Setting | Without it |
|---|---|
| `prometheus.prometheusSpec.enableRemoteWriteReceiver` | Tempo's generated series never reach Prometheus |
| `serviceMonitorSelectorNilUsesHelmValues: false` | Loki's and Tempo's ServiceMonitors are created and then ignored |
| `loki.serviceMonitor.enabled` | no `lokiIngestRate` |
| `tempo.serviceMonitor.enabled` | no `tempoSpanRate` |
| `tempo.metricsGenerator` + `service_graphs` | no call graph, so `rqTwoCascadeReachability` cannot be answered |

The service-graph processor's `wait` is set to 30 s deliberately: the injected
latency fault adds 500 ms, and a short window would drop exactly the edges the
cascade analysis is looking for.

**Postgres service selector drift.** Applying `postgres-dev.yml` over an existing
Helm-managed Service makes kubectl *merge* selectors rather than replace them. The
Service then requires both the Bitnami labels and `app=<name>`, which no pod
satisfies, endpoints go `<none>`, and every AML pod crashes with "Connection
refused". Fix:

```powershell
kubectl patch svc postgres-kyc -n data --type=json `
  -p '[{"op":"replace","path":"/spec/selector","value":{"app":"postgres-kyc"}}]'
```

Same for `postgres-monitoring` and `postgres-cases`, then
`kubectl rollout restart deploy -n aml`.

**Bitnami service naming.** The Service is `postgres-kyc-postgresql`, not
`postgres-kyc` — Bitnami appends `-postgresql`.

**Kafka scripts are not on PATH** inside the container. Use
`/opt/kafka/bin/kafka-topics.sh`, and the pod is always `kafka-0`.

---

## 6. Telemetry prerequisites — check these before a 16-hour run

Three quantities come back empty at hour 16 if these are not right, and nothing
warns you earlier. Verified absent on this cluster on 2026-08-25.

```powershell
.\eval\scripts\port-forward.ps1     # leave running

# Should each return at least one series:
curl "http://localhost:9090/api/v1/query?query=loki_distributor_lines_received_total"
curl "http://localhost:9090/api/v1/query?query=tempo_distributor_spans_received_total"
curl "http://localhost:9090/api/v1/query?query=traces_service_graph_request_total"
```

- The first two need Prometheus **scraping the Loki and Tempo pods**. The
  `loki-stack` and `tempo` Helm charts do not enable ServiceMonitors by default.
  Without them, `lokiIngestRate` and `tempoSpanRate` stay blank.
- The third needs **Tempo's metrics-generator service-graph processor** enabled.
  Without it, `rqTwoCascadeReachability` stays blank — correctly, since the
  reachability restriction cannot run without a call graph.

**A service graph is not the same as a useful one.** With the processor enabled,
the query returned three edges on 2026-08-26 — and every one of them was
`user -> service`. Nothing in the graph said which service called which, so the
reachability restriction had nothing to act on.

The cause was not Tempo. The AML services communicate only over Kafka, and
**Kafka observation is off by default**. Spring for Apache Kafka writes a
`traceparent` header only when the `KafkaTemplate` and the listener container
have `observationEnabled`; the `spring.kafka.template.observation-enabled` and
`spring.kafka.listener.observation-enabled` properties reach only the
auto-configured beans, and all three services build theirs by hand. Producer and
consumer therefore sat in unrelated traces, and no cross-service span pair ever
existed to pair into an edge.

Enabled in each `KafkaProducerConfig` / `KafkaConsumerConfig`. Check for the
edges themselves, not just for series:

```powershell
$q = 'sum by (client, server) (rate(traces_service_graph_request_total[5m]))'
(Invoke-RestMethod "http://localhost:9090/api/v1/query?query=$([uri]::EscapeDataString($q))").data.result |
  ForEach-Object { "{0} -> {1}" -f $_.metric.client, $_.metric.server }
```

At least one edge must have a real service on both sides. `user -> *` and
`Apache Kafka: <id> -> *` do not count: the first is an entry point and the
second is Tempo's virtual broker node.

`collect_service_graph` now reports `available=False` with a reason when the
metric is missing, rather than an empty graph. That distinction matters: an empty
graph would let the restriction apply no restriction and still report a verdict,
which would be a finding about a method that never ran.

---

## 7. Chaos Mesh

```powershell
.\eval\chaos\install-chaos-mesh.ps1 -Verify
```

Add `-Runtime docker` if `kubectl get nodes -o wide` shows a `docker://` runtime.
Only two of the four fault classes are Chaos Mesh injections; the other two are
Kubernetes API operations that Chaos Mesh does not model. Do not describe all
four as Chaos Mesh in a write-up.

**The whole namespace can be gone while the cluster still looks installed.** On
2026-08-26 there was no `chaos-mesh` namespace at all -- and the CRDs (all 23)
and both webhook configurations were still there, because they are cluster
scoped. `kubectl get crd | grep chaos` looks perfect in that state. Check the
namespace:

```powershell
kubectl get ns chaos-mesh
kubectl get svc,deploy -n chaos-mesh
```

Reinstalling is safe: Helm adopts the existing cluster-scoped objects, since
they carry the same release name and namespace annotations.

**`kubectl create namespace $ns -ErrorAction Stop` never worked.** `-ErrorAction`
is a PowerShell cmdlet parameter and kubectl is a native exe, so it was passed
through as an argument, kubectl rejected it, `Out-Null` ate the message, and the
`catch` printed "Namespace already exists" about a namespace that had never been
created. helm then failed several lines later with
`namespaces "chaos-mesh" not found`, which reads as a chart problem. Fixed.

**Confirm the controller Service exists, not just the pods.** On 2026-08-26 a
fill run reached its first injection and died with:

```
failed calling webhook "mnetworkchaos.kb.io": ... Post
"https://chaos-mesh-controller-manager.chaos-mesh.svc:443/mutate-..." :
service "chaos-mesh-controller-manager" not found
```

The mutating webhook survives an install that the Service did not, so every
`NetworkChaos` and `StressChaos` apply fails at admission — five minutes of
baseline collection per trial, then nothing. The two Kubernetes-API fault classes
are unaffected, which makes the failure look selective rather than structural.

```powershell
kubectl get svc,deploy -n chaos-mesh
kubectl get mutatingwebhookconfigurations | Select-String chaos
```

If the Service is missing, reinstall with `install-chaos-mesh.ps1 -Verify` rather
than recreating the Service by hand: a webhook pointing at a Service whose
endpoints are empty fails exactly the same way, and looks fixed.

### The selector has to match the labels the pods actually carry

This is the single most expensive mistake in this repository so far. The chaos
templates selected `app: <service>`; the AML deployments label their pods
`app.kubernetes.io/name: <service>` and never carried an `app` label. The
selector matched nothing, Chaos Mesh reported `Selected: False`, and **no fault
was ever injected** -- while the harness recorded a T0 from the resource's
creationTimestamp and scored every trial. A full set of results was published
into the manuscript describing a system under no fault.

The templates are fixed and `-Verify` now fails loudly instead of printing
"smoke test complete" over a failed injection. Before any campaign:

```powershell
kubectl get pods -n aml --show-labels     # what the pods actually carry
.\eval\chaos\install-chaos-mesh.ps1 -Verify
```

Both `Selected` and `AllInjected` must read `True`. Note also that Kafka lives in
the `data` namespace and really is labelled `app: kafka` -- two different
conventions in one manifest, which is how the second half of the same selector
was also wrong.

---

## 7a. Scale the remediation engine to zero

```powershell
kubectl scale deploy/remediation-engine -n aiops --replicas=0
```

**Not optional, and not a tidy-up.** Until 2026-11-05 the detector's forest was
fitted on 500 synthetic draws and never refitted, so it scored about 97% of real
windows as anomalous and raised roughly 100 incidents a minute across every
service it monitors, its own components included. It now calibrates on the live
baseline and publishes only flagged windows (wait ~10 min after an `ml-engine`
restart for `IsolationForest fitted` in its log before starting trials), but the
campaign protocol still excludes remediation, for the reason below. The remediation engine acts on all of them and has no cooldown, rate
limit or enable flag. Left running it restarts and rescales the platform several
times a minute: on 2026-08-26 `stream-processor` was at deployment revision
**2405**, and the request rate collapsed from 52 req/s to 1.8 inside the first
trial's baseline because the port forwards died with the pods they were bound to.

The cost is that `detectionToActionLatency` cannot be measured, and the campaign
reports a platform that detects and localises but does not act. Say so in the
write-up; §4.3 of the manuscript already does.

Claude Code cannot run this — `--replicas=0` is refused by the auto-mode
permission classifier, same as `free-capacity.ps1`. Restore afterwards with
`--replicas=1`.

## 7b. Start the load generator — the harness does not

**`run_experiment.py` drives no load.** It injects faults and collects telemetry,
but nothing in it starts a workload. Run a campaign without one and the services
sit idle: metrics are flat, there is nothing for the detector to detect, and the
paper's "achieved request rate under the 50-virtual-user workload" has no
referent. This is not obvious from the harness and cost nothing to miss.

The workload is `k6/load-test.js` — the paper's 50 VUs, the full onboard →
verify → transact → case workflow. Its own `stages` only run six minutes, so
override them for the length of the campaign:

```powershell
# Forwards for the three services, supervised. A plain `kubectl port-forward` is
# bound to one pod: the causal-cascade class scales customer-kyc to zero and back
# twenty times, and the forward does not come back on its own. The rest of the
# campaign then runs with the load generator refused at the socket, which does
# not look like a fault -- it looks like the platform stopped serving.
.\eval\scripts\load-forwards.ps1        # leave running

# Then, in its own window, for longer than the campaign will take:
k6 run --quiet --no-color --stage 30s:50 --stage 22h:50 k6/load-test.js
```

**`--quiet` is not cosmetic.** Without it k6 writes its progress bar to stderr on
every refresh for the whole run. The 2026-08-25 campaign left a **13 GB**
`k6-sustained.err`. Redirect stderr to a file and it will fill the disk before
the campaign finishes. With `--quiet`, expect roughly 25 KB/min of genuine
request-failure warnings, which is about 30 MB over a full campaign.

**Confirm the load is arriving, in Prometheus, not in k6.** A `kubectl
port-forward` whose pod has been replaced **keeps its listener open** and accepts
connections that then time out. Every check that looks at the socket -- `Test-
NetConnection`, `Get-NetTCPConnection -State Listen` -- reports it healthy.

Observed on 2026-08-26, ten minutes into a campaign's first trial: all three
ports listening, all three HTTP probes timing out, and the request rate down from
52 to 1.8 req/s. The trial was collecting a baseline from an idle system.
`load-forwards.ps1` now probes `/actuator/health` through each forward rather
than checking the socket, but check for yourself before starting trials:

```powershell
$q = 'sum(rate(http_server_requests_seconds_count{namespace="aml"}[1m]))'
(Invoke-RestMethod "http://localhost:9090/api/v1/query?query=$([uri]::EscapeDataString($q))").data.result[0].value[1]
```

At 50 VUs on this cluster that reads about 50 req/s. Single digits means the
forwards are up and useless.

CLI `--stage` overrides the script's `options.stages`; `--vus`/`--duration` do
not, they conflict with `stages` and the script wins.

Confirm it is actually flowing before starting trials — 50/50 VUs and a rising
iteration count, no interrupted iterations.

## 8. Rehearse, then run

**Always smoke first.** Thirty minutes to exercise every stage:

```powershell
python eval\runner\run_experiment.py --dry-run
python eval\runner\run_experiment.py --fault latency-anomaly --trials 2
python eval\runner\score.py --run latest
python eval\runner\plot_fig5.py --run latest
```

That last command prints **every quantity the manuscript asks for that this run
did not produce, and which stage would fill it.** Read that list before starting
the long run — it is the cheapest possible check that the campaign will produce
what the paper needs.

Then the real thing:

```powershell
python eval\runner\run_experiment.py          # ~16 h
python eval\runner\run_rq3.py                 # ~2 h, needs k6 on PATH
python eval\runner\egress.py --minutes 120
```

### If you interrupt the RQ3 sweep

The sweep sets `TRACE_SAMPLE_RATE` on live deployments and only restores it at
the end. Interrupted part-way, it leaves the platform on whichever rate was under
test — and if that was the 0 per cent observation, **tracing is left switched
off**, which silently removes the trace pillar from every run that follows,
including RQ1's all-signals configuration. This happened on 2026-08-25.

`run_rq3.py` now restores in a `finally`, so a Ctrl-C or a kill is covered. A
hard kill of the interpreter is not. After any interrupted sweep, check:

```powershell
foreach ($d in @('customer-kyc','transaction-monitoring','case-management')) {
  $j = kubectl get deploy $d -n aml -o json | ConvertFrom-Json
  $e = $j.spec.template.spec.containers[0].env | Where-Object { $_.name -eq 'TRACE_SAMPLE_RATE' }
  "$d = $($e.value)"
}
```

All three should read `1.0`. If not: `kubectl set env deploy/<name> -n aml TRACE_SAMPLE_RATE=1.0`.

An interrupted sweep also leaves an empty `results/raw/rq3-*` directory with no
`rq3.json`. Those are harmless and carry no data; they are not discarded runs in
the sense the results README protects, because nothing was measured.

### RQ3 fights its own load path

The sweep changes `TRACE_SAMPLE_RATE`, which rolls the deployments, which
replaces the pods that k6's port-forwards point at. The forward then dies --
sometimes before the run, sometimes *during* it, after the pre-run health check
has already passed. `run_rq3.py` now owns the forwards: it rebuilds them after
every rollout, retries a failed k6 run up to three times rebuilding in between,
and records `k6_retries` per observation so a harness failure is never mistaken
for a platform one.

It also reaps orphaned forwards at startup (needs `psutil`). An interrupted sweep
leaves `kubectl port-forward` processes holding 8080--8082; the next sweep's
forwards then cannot bind, never answer, and every k6 run fails against a
perfectly healthy cluster. If you see that, check:

```powershell
foreach ($port in @(8080,8081,8082)) {
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Get-Process -Id $_.OwningProcess }
}
```

Expect roughly one retry per observation on this cluster, so budget about double
the nominal sweep time.

### Narration needs two runs

```powershell
python eval\runner\narration.py --n 50        # adapter OFF
# ... train the LoRA adapter via POST /v1/train/start, wait for adapterReady ...
python eval\runner\narration.py --n 50        # adapter ON
```

Samples are split by the adapter state the service reports **per call**, not by
which invocation produced them, so the two runs cannot be mislabelled.

**The llm-engine image must be rebuilt for this to work at all.** Conformance is
now measured inside `_ollama_chat`, where the model's own output is still visible,
and exposed at `/v1/eval/conformance`. Against an older image `narration.py` fails
on a 404 and says so. The reason for the move: the service fills every absent
field with a default before returning, so conformance judged from the API response
is 100 % whatever the model emitted — a property of the defaults, not the model.

---

## 9. Score and fill the paper

```powershell
python eval\runner\score.py --run latest
python eval\runner\merge_rq3.py --rq3 <rq3-run-id> --into latest
python eval\runner\plot_fig5.py --run latest

cd paper_journal
python compile.py
python check_placeholders.py
```

`plot_fig5.py` writes `fig5_values.tex` **twice** — once beside the figure in
`eval/results/figures/` as the run's artefact, once into `paper_journal/` as the
build input, because MiKTeX refuses an `\input` that climbs above the document's
directory. Both come from one string, and `check_placeholders.py` fails if they
ever differ. Do not edit either.

The placeholder count should drop. Whatever remains is a quantity the run did not
produce; `plot_fig5.py` told you which stage owns it.

---

## 10. Put the cluster back

```powershell
.\eval\scripts\restore-cluster-state.ps1
```

Do this when the campaign is done. The snapshot is the only record of what the
replica counts were.

---

## Rules that are not negotiable

- **Never hand-edit `fig5_values.tex` or a file under `eval/results/raw/`.** Every
  artefact carries a provenance stamp; editing a value leaves the stamp intact and
  lying, which is worse than an obviously missing file.
- **A discarded run is itself a finding.** If a run comes out wrong, run it again
  and keep both. Deleting the trials that disagreed is how a result stops being a
  measurement.
- **Report `trials_scored` and `trials_excluded`, not just the means.**
- **Report the failure cases.** `score.py` computes them as a first-class output
  because they are the first thing to vanish from a write-up otherwise.
- **The testbed is a single-node Docker Desktop cluster.** It cannot support a
  claim about multi-node or geographically distributed behaviour. No collector in
  here changes that; only a different cluster would.
