#!/usr/bin/env python3
"""
Headless recorder for a real fault-injection campaign.

``streaming/cluster_detect.py`` already collects genuine present-moment windows
for the nine services and labels each from the live Chaos Mesh CRs, but it does so
inside the web UI's detection engine -- it fits models, serves a page, and holds
the windows only incidentally. A campaign that runs for a day and a half wants the
collection and none of the rest.

Why this path and not ``ml/experiments/live_replay.py``: the replay reconstructs a
past episode from Prometheus, and only Prometheus is time-parameterised. Loki,
Tempo and the Kubernetes event API answer for *now*, so a replayed window carries
C1 from the episode and C2--C4 from replay time. That is why the replay is C1-only
and why it cannot answer RQ1. Collected live, at the instant it is labelled, a
window's four pillars all belong to the same moment -- so C1--C4 are all valid,
which is the whole reason a live campaign can carry the paper.

Each record additionally carries the operational ``regime`` the cluster is in,
read back off the cluster itself rather than taken from the driver (see
``_regime``). That tag is what lets the analysis train on R0 and score on R1--R3
without inventing a drift schedule.

Run it alongside faults/run_campaign.py. In-pod is the intended home for a run
this long -- the aiops Deployment already sets TF_LIVE=1 and points the four
backend URLs at in-cluster services, so nothing depends on a port-forward
surviving thirty hours:

    kubectl -n on-demand-observability exec deploy/aiops -- \\
      python -u -m streaming.record_campaign --out data/campaign_windows.jsonl

From the host it needs the environment spelled out and four live forwards:

    TF_LIVE=1 PROM_URL=http://localhost:9090 LOKI_URL=http://localhost:3100 \\
      TEMPO_URL=http://localhost:3200 VM_URL=http://localhost:8428 \\
      python -u -m streaming.record_campaign --out data/campaign_windows.jsonl
"""
from __future__ import annotations

import argparse
import signal
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from collectors.chaos import (DRIFT_PREFIX, active_faults_checked,
                              chaos_reachable)
from collectors.telemetry import LIVE, collect_window
from durability import append_record, count_lines, json_line
from ml.configs import NAMESPACE, SERVICES

_STOP = False


def _regime() -> str:
    """Which operating point the cluster is actually in, read from the cluster.

    Deliberately *not* read from the campaign driver's state file. The driver
    runs on the host and this recorder runs in-pod, so the file would have to
    cross that boundary; and more to the point the file records what the driver
    last decided, whereas the two levers below record what the mesh is really
    doing. If a scale-up is refused or a drift CR is evicted, the state file
    still says R2 and the telemetry does not -- and the analysis splits train
    from test on this column, so a wrong tag is worse than an unknown one.

    The two levers are exactly those `faults/run_campaign.py` sets, so the
    mapping is the REGIMES table read backwards.
    """
    try:
        from kubernetes import client, config  # type: ignore
        try:
            config.load_incluster_config()
        except Exception:
            config.load_kube_config()
        drift = False
        items = client.CustomObjectsApi().list_namespaced_custom_object(
            "chaos-mesh.org", "v1alpha1", NAMESPACE, "networkchaos"
        ).get("items", [])
        for it in items:
            if ((it.get("metadata") or {}).get("name") or "").startswith(DRIFT_PREFIX):
                drift = True
                break
        n = client.AppsV1Api().read_namespaced_deployment_scale(
            "load-generator", NAMESPACE).spec.replicas or 1
        return {(False, False): "R0", (True, False): "R1",
                (False, True): "R2", (True, True): "R3"}[(drift, n > 1)]
    except Exception:
        return "?"


class _RegimeCache:
    """`_regime` behind a TTL, so the cadence cannot make it the dominant cost."""

    def __init__(self, ttl: float = 20.0):
        self.ttl = ttl
        self._at = 0.0
        self._val = "?"

    def get(self) -> str:
        now = time.time()
        if now - self._at > self.ttl:
            self._val = _regime()
            self._at = now
        return self._val


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/campaign_windows.jsonl")
    ap.add_argument("--cadence", type=float, default=15.0,
                    help="seconds between collected instants; 15s over nine "
                         "services is ~36 windows/min and stays well inside the "
                         "collectors' round-trip budget")
    ap.add_argument("--report-every", type=float, default=300.0)
    args = ap.parse_args()

    if not LIVE:
        raise SystemExit("ABORT: TF_LIVE=1 is required. Without it "
                         "collect_window returns generated telemetry, and this "
                         "recorder would write a synthetic campaign under a live "
                         "filename -- exactly the substitution being removed.")

    ok, why = chaos_reachable(NAMESPACE)
    if not ok:
        raise SystemExit(
            f"ABORT: ground truth is unreadable ({why}). Every window would be "
            "labelled normal and the campaign would look clean and be worthless.")

    root = Path(__file__).resolve().parents[1]
    out = root / args.out
    out.parent.mkdir(parents=True, exist_ok=True)

    # Resume: the campaign is long enough that a restart is expected, and the
    # analysis de-duplicates on (service, instant) anyway.
    #
    # Do NOT rename or move this file while the recorder runs. The handle below
    # follows the inode, so a `mv` silently redirects every subsequent window
    # into the new name while `campaign_windows.jsonl` stops existing -- the
    # campaign looks dead and the data is somewhere else. To start a fresh file,
    # restart the pod; it opens the path again.
    seen = count_lines(out)
    if seen:
        print(f"[*] appending to {out} ({seen} windows already recorded)")

    def _handle(_s, _f):
        global _STOP
        _STOP = True
        print("\n[!] stop requested; closing the record cleanly")
    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    regimes = _RegimeCache()
    counts: Counter[str] = Counter()
    t_report = time.time()
    truth_ok_last = True

    with out.open("a", encoding="utf8") as fh:
        while not _STOP:
            t0 = time.time()
            truth_ok, faults = active_faults_checked(NAMESPACE)
            if not truth_ok:
                # Do not record. A window whose label could not be read is not a
                # normal window, and writing it as one is how a campaign quietly
                # acquires thousands of mislabelled negatives.
                if truth_ok_last:
                    print("[!] ground truth unreadable -- pausing collection",
                          flush=True)
                truth_ok_last = False
                time.sleep(args.cadence)
                continue
            if not truth_ok_last:
                print("[*] ground truth readable again -- resuming", flush=True)
                truth_ok_last = True

            regime = regimes.get()
            with ThreadPoolExecutor(max_workers=len(SERVICES)) as pool:
                futs = {pool.submit(collect_window, svc,
                                    faults.get(svc, "normal"), t0, None): svc
                        for svc in SERVICES}
                rows = []
                for fut in as_completed(futs):
                    try:
                        rows.append(fut.result())
                    except Exception:
                        continue        # one service short is not a lost instant

            # One instant is one record. The nine services are a single
            # observation of the mesh, so they are serialised first, written in
            # one call and fsynced once -- an interrupted append can then only
            # truncate the tail, never leave four services on disk under a
            # timestamp that reads as complete. The counters move after the
            # fsync returns, so `seen` is what is durably on disk rather than
            # what was handed to the OS.
            try:
                payload = "".join(
                    json_line({**w.__dict__, "regime": regime}) for w in rows)
            except (TypeError, ValueError) as e:
                # A window that will not serialise is dropped whole and said so.
                # Writing the eight that did would record the instant as complete.
                print(f"[!] instant dropped: unserialisable window ({e})",
                      flush=True)
                time.sleep(max(0.0, args.cadence - (time.time() - t0)))
                continue
            append_record(fh, payload)
            for w in rows:
                counts[w.fault] += 1
                seen += 1

            if time.time() - t_report > args.report_every:
                anom = sum(v for k, v in counts.items() if k != "normal")
                print(f"[{time.strftime('%H:%M:%S')}] regime={regime} "
                      f"{seen} windows, {anom} anomalous this session "
                      f"{dict(counts)}", flush=True)
                t_report = time.time()

            time.sleep(max(0.0, args.cadence - (time.time() - t0)))

    print(f"[*] {seen} windows -> {out}")


if __name__ == "__main__":
    sys.exit(main())
