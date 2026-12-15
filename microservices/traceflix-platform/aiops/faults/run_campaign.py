#!/usr/bin/env python3
"""
Unattended fault-injection campaign against the real cluster, under staged
operational drift.

This is the measurement counterpart of ``ml/drift.py``. That module *multiplies*
a generated window's operating-point fields by a regime factor; this one puts the
cluster into the operating point itself and lets the telemetry follow. The regimes
are the same four, because the generator's were modelled on real operations in the
first place:

    R0  baseline            nominal load, one replica per service
    R1  latency regression  a standing network delay on the mesh -- the release
                            that regressed p50/p99, still "normal" for the operator
    R2  scale-out           load-generator and service replicas raised: throughput,
                            log volume and trace counts climb, memory with them
    R3  combined            R1 and R2 together

None of the four is a fault. They move the *healthy* operating point and leave the
labels alone, which is precisely the virtual drift a static detector is supposed to
survive and does not.

Faults ride on top of whichever regime is current. Two things differ from
``run_episodes.py``, and both matter for what can be claimed afterwards:

  * **The target is drawn, not fixed.** ``run_episodes.py`` pins each fault to one
    service (cpu -> actor, memory -> movie, ...), so fault type predicts root cause
    perfectly and only three of the nine services ever fail. A localiser scored on
    that is scored on a giveaway. Here (fault, service) is drawn over the full
    5 x 9 grid.
  * **Drift resources are named apart.** Ground truth is read live from the Chaos
    Mesh CRs (``collectors/chaos.py``), so a standing R1 delay would be read as a
    ``latency_spike`` on every window of the regime and would label the drift as
    the fault. Drift CRs carry the ``tf-drift-`` prefix and the reader skips them.

The campaign writes two things: ground-truth rows to a labels CSV (the schema
``faults/inject.py`` and ``run_episodes.py`` already emit, plus a ``regime``
column), and a resumable state file, so a run interrupted at hour 30 continues
rather than restarts.

Collection runs *separately and concurrently* -- ``streaming/record_campaign.py``
-- because a window is only worth collecting while this process is holding the
cluster in a known state.

Usage:
    python faults/run_campaign.py --plan                    # print, touch nothing
    python faults/run_campaign.py --rounds 3,7,15,25
    python faults/run_campaign.py --resume                  # after an interruption
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from durability import append_record, atomic_json  # noqa: E402
from ml.configs import NAMESPACE, SERVICES  # noqa: E402

FAULTS = ["cpu_saturation", "memory_leak", "latency_spike", "pod_kill",
          "network_partition"]

# Services that carry a JVM and therefore a memory limit worth exhausting. A
# memory_leak on a pod with no limit produces no OOM and no event signal (the
# C4 pillar), so it is drawn only where it can actually land.
LIMITED = SERVICES

# Both drivers, not just one. `load-generator` walks the original
# movie/actor/review subtree directly; `mesh-load-generator` drives
# gateway-service/api/browse, which is what exercises the six generic mesh
# services and therefore most of the nine. Scaling only the first would raise
# traffic on three services and call it a mesh-wide regime.
LOAD_GENERATORS = ["load-generator", "mesh-load-generator"]

_STOP = False


# --------------------------------------------------------------------------- #
# Chaos Mesh resources                                                         #
# --------------------------------------------------------------------------- #
def _fault_cr(fault: str, service: str, seconds: float, name: str) -> dict:
    """One Chaos Mesh CR targeting `service`, as a dict ready for `kubectl apply`.

    Generated rather than read from ``faults/scenarios/*.yaml`` because those pin
    the target service into the manifest; the whole point here is that the target
    varies. The stressor parameters are kept identical to the scenario files so a
    campaign is comparable with the episodes already recorded.
    """
    sel = {"namespaces": [NAMESPACE], "labelSelectors": {"app": service}}
    dur = f"{int(seconds)}s"
    meta = {"name": name, "namespace": NAMESPACE}
    if fault == "cpu_saturation":
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "StressChaos",
                "metadata": meta,
                "spec": {"mode": "all", "selector": sel, "duration": dur,
                         "stressors": {"cpu": {"workers": 2, "load": 90}}}}
    if fault == "memory_leak":
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "StressChaos",
                "metadata": meta,
                "spec": {"mode": "all", "selector": sel, "duration": dur,
                         "stressors": {"memory": {"workers": 1,
                                                  "size": "300MB"}}}}
    if fault == "latency_spike":
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "NetworkChaos",
                "metadata": meta,
                "spec": {"action": "delay", "mode": "all", "selector": sel,
                         "duration": dur,
                         "delay": {"latency": "350ms", "jitter": "100ms",
                                   "correlation": "50"}}}
    if fault == "pod_kill":
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "PodChaos",
                "metadata": meta,
                "spec": {"action": "pod-kill", "mode": "one", "selector": sel,
                         "duration": dur}}
    if fault == "network_partition":
        # `loss`, not `action: partition`. Both isolate the service, but only
        # `loss` is in the taxonomy map of collectors/chaos.py, and that map is
        # what labels a live window. A `partition` CR is read as no fault at all,
        # so every window of the episode would be labelled normal -- silently.
        return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "NetworkChaos",
                "metadata": meta,
                "spec": {"action": "loss", "mode": "all", "selector": sel,
                         "duration": dur,
                         "loss": {"loss": "80", "correlation": "50"}}}
    raise ValueError(f"unknown fault {fault!r}")


def _drift_cr(services: list[str], name: str) -> dict:
    """The standing latency regression of regimes R1 and R3.

    No `duration`: it stands until deleted, which is what makes it an operating
    point rather than an episode. The `tf-drift-` name is load-bearing -- it is
    how the ground-truth reader tells this apart from a latency_spike fault.
    """
    return {"apiVersion": "chaos-mesh.org/v1alpha1", "kind": "NetworkChaos",
            "metadata": {"name": name, "namespace": NAMESPACE},
            "spec": {"action": "delay", "mode": "all",
                     "selector": {
                         "namespaces": [NAMESPACE],
                         "labelSelectors": {"app": services[0]}
                     } if len(services) == 1 else {
                         "namespaces": [NAMESPACE],
                         "expressionSelectors": [
                             {"key": "app", "operator": "In",
                              "values": services}]},
                     "delay": {"latency": "120ms", "jitter": "40ms",
                               "correlation": "50"}}}


def _kubectl_apply(doc: dict, dry: bool) -> None:
    body = json.dumps(doc)
    if dry:
        print(f"   would apply {doc['kind']}/{doc['metadata']['name']}")
        return
    subprocess.run(["kubectl", "apply", "-f", "-"], input=body, text=True,
                   check=False, capture_output=True)


def _kubectl_delete(kind: str, name: str, dry: bool) -> None:
    if dry:
        print(f"   would delete {kind}/{name}")
        return
    subprocess.run(["kubectl", "delete", kind, name, "-n", NAMESPACE,
                    "--ignore-not-found"], check=False, capture_output=True)


def _limits_missing() -> list[str]:
    """Deployments with no CPU *and* memory limit on their app container.

    A StressChaos cpu worker contends for whatever the cgroup allows. On a pod
    with no limit, on a twelve-core node, it contends with nothing: the fault is
    injected, the CR reports AllInjected, the label says cpu_saturation and the
    telemetry is indistinguishable from normal. Same for memory -- no limit, no
    OOMKill, no event signal, so C4's events pillar stays empty.

    ``run_episodes.py`` never had to care: it only ever targeted three services,
    and k8s/resource-limits-patch.yaml covers exactly those three. Drawing the
    target over all nine makes this a campaign-wide precondition, and one that
    fails silently over thirty hours -- hence a hard preflight rather than a note
    in a runbook.
    """
    bad = []
    for svc in SERVICES:
        out = subprocess.run(
            ["kubectl", "get", f"deployment/{svc}", "-n", NAMESPACE, "-o",
             "jsonpath={.spec.template.spec.containers[0].resources.limits}"],
            capture_output=True, text=True, check=False)
        lim = (out.stdout or "").strip()
        if out.returncode != 0:
            bad.append(f"{svc} (not found)")
        elif "cpu" not in lim or "memory" not in lim:
            bad.append(f"{svc} (limits={lim or 'none'})")
    return bad


def patch_limits(dry: bool) -> None:
    """Give every mesh service the limits k8s/resource-limits-patch.yaml gives three.

    Memory is set low enough that the 300MB memory stressor escalates to an
    OOMKill, which is the only way the events pillar carries anything.
    """
    for svc in SERVICES:
        patch = json.dumps({"spec": {"template": {"spec": {"containers": [
            {"name": svc,
             "resources": {"requests": {"cpu": "100m", "memory": "256Mi"},
                           "limits": {"cpu": "500m", "memory": "384Mi"}}}]}}}})
        if dry:
            print(f"   would patch limits on {svc}")
            continue
        subprocess.run(["kubectl", "patch", f"deployment/{svc}", "-n", NAMESPACE,
                        "--type", "strategic", "-p", patch],
                       check=False, capture_output=True)
    if not dry:
        for svc in SERVICES:
            subprocess.run(["kubectl", "rollout", "status", f"deployment/{svc}",
                            "-n", NAMESPACE, "--timeout=180s"],
                           check=False, capture_output=True)


def _scale(deployment: str, replicas: int, dry: bool) -> None:
    if dry:
        print(f"   would scale {deployment} -> {replicas}")
        return
    subprocess.run(["kubectl", "scale", f"deployment/{deployment}",
                    f"--replicas={replicas}", "-n", NAMESPACE],
                   check=False, capture_output=True)


# --------------------------------------------------------------------------- #
# regimes                                                                      #
# --------------------------------------------------------------------------- #
# Each regime is (name, load-generator replicas, mesh-service replicas, standing
# latency regression?). The load generator is a fixed-rate curl loop, so replica
# count *is* the request rate: three replicas is three times the traffic. That is
# the honest lever -- no code change, and it is what traffic growth looks like.
REGIMES = [
    ("R0", 1, 1, False),
    ("R1", 1, 1, True),
    ("R2", 3, 2, False),
    ("R3", 3, 2, True),
]
_DRIFT_NAME = "tf-drift-latency"
# The regression is applied to the mid-tier, not to leaves, so it moves the
# operating point of everything above it rather than one pod's own numbers.
_DRIFT_TARGETS = ["movie-service", "user-service", "search-service"]


def apply_regime(name: str, loadgen: int, svc_replicas: int, drift: bool,
                 dry: bool, settle: float) -> None:
    print(f"[regime] {name}: loadgen x{loadgen}, services x{svc_replicas}, "
          f"latency regression {'on' if drift else 'off'}")
    for lg in LOAD_GENERATORS:
        _scale(lg, loadgen, dry)
    for svc in SERVICES:
        _scale(svc, svc_replicas, dry)
    _kubectl_delete("networkchaos", _DRIFT_NAME, dry)
    if drift:
        _kubectl_apply(_drift_cr(_DRIFT_TARGETS, _DRIFT_NAME), dry)
    if not dry and settle > 0:
        # The [2m] rate windows in every PromQL query mean a regime change is not
        # visible in the features for two minutes after it lands. Collecting
        # through that would put R(n-1) telemetry under an R(n) tag.
        print(f"[regime] settling {settle:.0f}s before episodes resume")
        time.sleep(settle)


def clear_all(dry: bool) -> None:
    """Return the cluster to R0 and remove every resource this driver created."""
    for kind in ("stresschaos", "networkchaos", "podchaos"):
        if dry:
            print(f"   would delete all {kind} with prefix tf-")
            continue
        out = subprocess.run(["kubectl", "get", kind, "-n", NAMESPACE,
                              "-o", "jsonpath={.items[*].metadata.name}"],
                             capture_output=True, text=True, check=False)
        for nm in (out.stdout or "").split():
            if nm.startswith("tf-"):
                _kubectl_delete(kind, nm, dry)
    for lg in LOAD_GENERATORS:
        _scale(lg, 1, dry)
    for svc in SERVICES:
        _scale(svc, 1, dry)


# --------------------------------------------------------------------------- #
# labels + state                                                               #
# --------------------------------------------------------------------------- #
def write_label(path: Path, fault: str, root: str, start: float, end: float,
                regime: str) -> None:
    """Append one episode's ground truth, durably.

    The label file is the campaign's only record of what was injected and when;
    the windows are worthless without it, and it cannot be reconstructed after
    the fact. So the row is rendered first, written in one call with its header
    if the file is new, and fsynced before this returns -- a buffered row lost to
    an evicted node would leave an episode's telemetry on disk labelled normal,
    which reads as a clean run rather than as missing data.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    if not path.exists():
        w.writerow(["fault", "root_cause", "start_ts", "end_ts", "regime"])
    w.writerow([fault, root, f"{start:.3f}", f"{end:.3f}", regime])
    with path.open("a", newline="", encoding="utf8") as f:
        append_record(f, buf.getvalue())


# Episodes per regime per round. Growing, so the full four-regime design exists
# early and later rounds add depth to all of it. Sums to 50 episodes per regime.
ROUNDS = [3, 7, 15, 25]


def _plan(rounds: list[int], seed: int, normal_ratio: float):
    """The full (regime, fault, service) schedule, fixed up front.

    Regimes are visited in *rounds* rather than in four long blocks, and the
    rounds grow. With the default sizes every operating point has been staged and
    sampled inside the first two hours, and each later round deepens all four
    together. Three reasons, in increasing order of how much they matter:

      * **Failure discovery.** Blocked, R3 is first staged at hour 24. A scale-out
        that cannot schedule, or a drift resource the controller rejects, is then
        found at hour 24 with no time to re-run it.
      * **Any prefix is a usable campaign.** Blocked, a run that dies at hour 20
        holds R0, R1 and half of R2 and *no* R3, so the two-axis design is not
        merely thin but incomplete. Interleaved, an interrupted run is the same
        design at lower resolution.
      * **Regime would otherwise be confounded with time.** This is the real
        reason. In four blocks, every R3 window is also every *late* window, so
        any slow movement in the cluster -- a filling disk, warming caches, a
        thermal ceiling, competing load on the host -- is indistinguishable from
        the operating point we claim to be manipulating. Interleaving spreads
        each regime across the whole campaign, so cluster drift becomes noise
        common to all four rather than a signal aligned with one.

    Within a round every regime runs the *same* (fault, service) pairs, so the
    per-regime comparison is paired; across rounds the pairs advance, so coverage
    of the 5x9 grid accumulates. Drawn once from a seeded RNG rather than
    per-episode, so `--resume` continues the same campaign and `--plan` prints
    exactly what will run.
    """
    rng = random.Random(seed)
    sched = []
    k = 0                                   # global (fault, service) cursor
    for size in rounds:
        n_norm = round(size * normal_ratio)
        n_fault = size - n_norm
        # Allocated round-robin, not drawn i.i.d.: uniform draws over five faults
        # leave counts of 2 and 10 in the same regime, and a fault type seen twice
        # supports no per-fault breakdown. Five faults and nine services are
        # coprime, so cycling both on k walks all 45 pairs before repeating and
        # fault type carries no information about root cause.
        pairs = []
        for i in range(n_fault):
            fault = FAULTS[(k + i) % len(FAULTS)]
            pool = LIMITED if fault == "memory_leak" else SERVICES
            pairs.append((fault, pool[(k + i) % len(pool)]))
        k += n_fault
        for regime, _lg, _rep, _drift in REGIMES:
            eps = [(regime, f, s) for f, s in pairs]
            eps += [(regime, "normal", "")] * n_norm
            rng.shuffle(eps)                # order randomised; composition is not
            sched += eps
    return sched


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", default=",".join(str(r) for r in ROUNDS),
                    help="episodes per regime per round, comma-separated. "
                         "Regimes rotate each round, so every operating point "
                         "is staged early and deepened later.")
    ap.add_argument("--episode-seconds", type=float, default=300,
                    help="300s, not 180: the [2m] PromQL rate windows spend most "
                         "of a short episode catching up, so a 180s fault is "
                         "visible for only a window or two")
    ap.add_argument("--gap-seconds", type=float, default=180,
                    help="recovery + labelled normal traffic between episodes")
    ap.add_argument("--settle-seconds", type=float, default=180,
                    help="pause after a regime change before episodes resume")
    ap.add_argument("--normal-ratio", type=float, default=0.35)
    ap.add_argument("--labels", default="data/labels_campaign.csv")
    ap.add_argument("--state", default="data/campaign_state.json")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--patch-limits", action="store_true",
                    help="set cpu+memory limits on every mesh service "
                         "before starting, instead of aborting")
    ap.add_argument("--plan", action="store_true",
                    help="print the schedule and the wall-clock estimate, then exit")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    labels = root / args.labels
    state_p = root / args.state
    rounds = [int(x) for x in str(args.rounds).split(",") if x.strip()]
    sched = _plan(rounds, args.seed, args.normal_ratio)

    per_ep = args.episode_seconds + args.gap_seconds
    # Interleaving costs one settle per regime *visit*: rounds x regimes,
    # not the four a blocked schedule pays. That overhead is the price of
    # every prefix being a usable design.
    visits = len(rounds) * len(REGIMES)
    total_h = (len(sched) * per_ep + visits * args.settle_seconds) / 3600
    print(f"[*] {len(sched)} episodes: {len(rounds)} rounds x {len(REGIMES)} regimes "
          f"(per regime per round: {rounds}) -> {total_h:.1f} h wall clock")
    first = sum(rounds[:1]) * len(REGIMES) * per_ep + len(REGIMES) * args.settle_seconds
    print(f"[*] all four operating points staged within {first / 3600:.1f} h")

    if args.plan:
        by = {}
        for regime, fault, svc in sched:
            by.setdefault(regime, []).append((fault, svc))
        for regime, eps in by.items():
            n_fault = sum(1 for f, _ in eps if f != "normal")
            print(f"    {regime}: {len(eps)} episodes ({n_fault} faults, "
                  f"{len(eps) - n_fault} normal)")
            counts = {}
            for f, s in eps:
                counts[f] = counts.get(f, 0) + 1
            print(f"         {counts}")
        svcs = {}
        for _, f, s in sched:
            if s:
                svcs[s] = svcs.get(s, 0) + 1
        print(f"    root causes: {dict(sorted(svcs.items()))}")
        return

    missing = _limits_missing()
    if missing:
        if args.patch_limits:
            print(f"[*] patching resource limits on {len(SERVICES)} deployments")
            patch_limits(False)
            missing = _limits_missing()
    if missing:
        raise SystemExit(
            "ABORT: these deployments have no cpu+memory limit, so a "
            "cpu_saturation or memory_leak injected into them produces a label "
            "and no signal:\n    " + "\n    ".join(missing) +
            "\n\nRe-run with --patch-limits, or patch them by hand from "
            "k8s/resource-limits-patch.yaml. Starting without this wastes the "
            "whole campaign: the faults land, the CRs report AllInjected, and "
            "the telemetry stays flat.")

    start_at = 0
    if args.resume and state_p.exists():
        start_at = json.loads(state_p.read_text())["next"]
        print(f"[*] resuming at episode {start_at}")

    def _handle(_sig, _frm):
        global _STOP
        _STOP = True
        print("\n[!] stop requested; finishing the episode in flight")
    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    current_regime = None
    try:
        for i in range(start_at, len(sched)):
            if _STOP:
                break
            regime, fault, svc = sched[i]
            if regime != current_regime:
                spec = next(r for r in REGIMES if r[0] == regime)
                apply_regime(spec[0], spec[1], spec[2], spec[3], False,
                             args.settle_seconds if current_regime else 0)
                current_regime = regime

            if fault == "normal":
                t0 = time.time()
                print(f"[{i:03d}/{len(sched)}] {regime} NORMAL "
                      f"{args.gap_seconds:.0f}s", flush=True)
                time.sleep(args.gap_seconds)
                write_label(labels, "normal", "", t0, time.time(), regime)
            else:
                name = f"tf-fault-{i:04d}"
                cr = _fault_cr(fault, svc, args.episode_seconds, name)
                print(f"[{i:03d}/{len(sched)}] {regime} INJECT {fault} -> {svc}",
                      flush=True)
                _kubectl_apply(cr, False)
                t0 = time.time()
                time.sleep(args.episode_seconds)
                t1 = time.time()
                _kubectl_delete(cr["kind"].lower(), name, False)
                write_label(labels, fault, svc, t0, t1, regime)
                # The recovery gap is labelled normal only after the pod has had
                # time to return to baseline; the first third is neither, so it is
                # left unlabelled rather than called normal.
                time.sleep(args.gap_seconds / 3)
                t2 = time.time()
                time.sleep(args.gap_seconds * 2 / 3)
                write_label(labels, "normal", "", t2, time.time(), regime)

            # Atomic, because this is what `--resume` reads after an
            # interruption and a truncated one is not a stale checkpoint but an
            # unparseable one -- which restarts a thirty-hour campaign from
            # episode zero. The replace is indivisible, so the file on disk is
            # always a whole checkpoint, either this episode's or the last one's.
            atomic_json(state_p, {"next": i + 1, "seed": args.seed,
                                  "regime": regime}, indent=None)
    finally:
        print("[*] clearing chaos resources and returning to R0")
        clear_all(False)
        print(f"[*] labels -> {labels}")


if __name__ == "__main__":
    main()
