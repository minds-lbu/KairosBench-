"""RQ3: tracing overhead across sampling rates.

Sweeps TRACE_SAMPLE_RATE over the configured rates, running k6 `repeats_per_rate`
times at each and reading p95 latency out of k6's own summary export. Rates are
visited in randomised order across repeats so that cluster warm-up or thermal
drift cannot masquerade as a sampling-rate effect — running 0% first every time
would bias the whole curve downward at the left.

The retired ml/ml-engine/gen_fig5.py produced this panel from
`sim_p95(r) = 62 + r*7.5 + noise`, a straight line. There is no substitute for
running the load generator.

Usage:
    python eval/runner/run_rq3.py
    python eval/runner/run_rq3.py --repeats 3
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import requests
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collect as collect_mod  # noqa: E402
import provenance  # noqa: E402
from score import bootstrap_ci  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = EVAL_ROOT.parent
RESULTS_DIR = EVAL_ROOT / "results"


def set_sample_rate(namespace: str, services: list[str], var: str,
                    rate: float) -> None:
    """Set TRACE_SAMPLE_RATE on every AML deployment and wait for the rollout."""
    for svc in services:
        subprocess.run(
            ["kubectl", "set", "env", f"deployment/{svc}", "-n", namespace,
             f"{var}={rate}"],
            check=True, capture_output=True, text=True, timeout=120,
        )
    for svc in services:
        subprocess.run(
            ["kubectl", "rollout", "status", f"deployment/{svc}", "-n", namespace,
             "--timeout=180s"],
            check=False, capture_output=True, text=True, timeout=200,
        )


# k6 runs on the host and reaches the services through port-forwards. Changing
# the sampling rate rolls the deployments, which replaces the pods those forwards
# point at and silently breaks every one of them -- so the sweep destroys its own
# load path on the first rate change. Observed on 2026-08-25: run 1 of 25 failed
# with "dial tcp 127.0.0.1:8082: connection refused" and every later run would
# have failed the same way, recording FAILED for a platform that was healthy.
#
# The sweep therefore owns the forwards: it tears them down and rebuilds them
# after each rollout, and refuses to start a k6 run until each one answers.
AML_PORTS = {"customer-kyc": 8082, "transaction-monitoring": 8081,
             "case-management": 8080}


def _kill_forwards(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        try:
            p.terminate()
        except OSError:
            pass
    for p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


def _port_is_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _reap_orphan_forwards() -> int:
    """Kill port-forwards left behind by a previous run that crashed.

    An abandoned `kubectl port-forward` keeps its local port bound. The next
    sweep's forwards then fail to bind, never answer, and every k6 run fails
    against a perfectly healthy cluster -- which is what happened on 2026-08-25
    after two interrupted sweeps left 8080 and 8081 held.
    """
    killed = 0
    try:
        import psutil
    except ImportError:
        return -1  # cannot reap; caller warns instead
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            if (proc.info["name"] or "").lower().startswith("kubectl") and \
                    "port-forward" in " ".join(proc.info["cmdline"] or ""):
                cmd = " ".join(proc.info["cmdline"])
                if any(f"{p}:{p}" in cmd for p in AML_PORTS.values()):
                    proc.kill()
                    killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if killed:
        time.sleep(3)
    return killed


def establish_forwards(namespace: str, existing: list[subprocess.Popen] | None = None
                       ) -> list[subprocess.Popen]:
    """(Re)start port-forwards for the load-generator targets and verify them."""
    if existing:
        _kill_forwards(existing)
        time.sleep(2)

    reaped = _reap_orphan_forwards()
    if reaped > 0:
        print(f"    reaped {reaped} orphaned port-forward(s) from an earlier run")
    busy = [f"{svc}:{port}" for svc, port in AML_PORTS.items()
            if not _port_is_free(port)]
    if busy and reaped <= 0:
        print(f"    WARNING: {', '.join(busy)} already bound by another process. "
              f"New forwards cannot bind and every k6 run will fail. Close the "
              f"process holding them, or install psutil so the sweep can reap it.")

    procs = []
    for svc, port in AML_PORTS.items():
        procs.append(subprocess.Popen(
            ["kubectl", "port-forward", "-n", namespace, f"svc/{svc}",
             f"{port}:{port}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ))

    deadline = time.time() + 90
    pending = dict(AML_PORTS)
    while pending and time.time() < deadline:
        time.sleep(3)
        for svc, port in list(pending.items()):
            try:
                r = requests.get(f"http://localhost:{port}/actuator/health",
                                 timeout=5)
                if r.status_code < 400:
                    del pending[svc]
            except requests.RequestException:
                pass

    if pending:
        print(f"    WARNING: port-forward not answering for "
              f"{', '.join(pending)}; the next k6 run will fail")
    return procs


K6_IMAGE = "grafana/k6:0.49.0"
SUMMARY_MARKER = "---K6-SUMMARY-JSON---"


def sync_k6_scripts(namespace: str, script: Path) -> None:
    """Publish the k6 script and its lib/ into ConfigMaps the load pod mounts.

    Two maps rather than one because the script imports `./lib/*.js` and a
    ConfigMap has no directory structure; mounting a second map at `lib/` under
    the first restores the layout the import expects.
    """
    lib_dir = script.parent / "lib"
    for name, args in (
        ("k6-script", ["--from-file", str(script)]),
        ("k6-lib", [a for f in sorted(lib_dir.glob("*.js"))
                    for a in ("--from-file", str(f))]),
    ):
        rendered = subprocess.run(
            ["kubectl", "create", "configmap", name, "-n", namespace,
             *args, "--dry-run=client", "-o", "yaml"],
            capture_output=True, text=True, check=True, timeout=60,
        ).stdout
        subprocess.run(["kubectl", "apply", "-n", namespace, "-f", "-"],
                       input=rendered, capture_output=True, text=True,
                       check=True, timeout=60)


def run_k6_in_cluster(namespace: str, script: Path, services: list[str],
                      attempts: int = 2) -> tuple[dict[str, Any] | None, int]:
    """Run k6 as a pod inside the cluster and read its summary back from logs.

    k6 ran on the host and reached the services through port-forwards. That
    cannot work here: the sweep changes TRACE_SAMPLE_RATE, which rolls the
    deployments, which replaces the pods the forwards point at. Rebuilding the
    forwards after each rollout was not enough either -- with three replicas per
    service the rollout leaves stragglers, and a forward dies *during* a run
    after its pre-run health check has passed. On 2026-08-25 that failed three
    consecutive attempts on one observation and was still failing on the next.

    Inside the cluster there is no forward to break: k6 resolves the Services by
    cluster DNS, and a rollout is exactly the thing Services exist to hide.
    """
    ports = {"customer-kyc": 8082, "transaction-monitoring": 8081,
             "case-management": 8080}
    env = {
        "KYC_URL": f"http://customer-kyc.{namespace}:{ports['customer-kyc']}",
        "TXN_URL": f"http://transaction-monitoring.{namespace}:{ports['transaction-monitoring']}",
        "CASE_URL": f"http://case-management.{namespace}:{ports['case-management']}",
    }
    overrides = {
        "spec": {
            "restartPolicy": "Never",
            "containers": [{
                "name": "k6",
                "image": K6_IMAGE,
                "command": ["sh", "-c",
                            f"k6 run --summary-export=/tmp/s.json "
                            f"/scripts/{script.name} >/dev/null 2>&1; "
                            f"echo '{SUMMARY_MARKER}'; cat /tmp/s.json"],
                "env": [{"name": k, "value": v} for k, v in env.items()],
                "volumeMounts": [
                    {"name": "script", "mountPath": "/scripts"},
                    {"name": "lib", "mountPath": "/scripts/lib"},
                ],
            }],
            "volumes": [
                {"name": "script", "configMap": {"name": "k6-script"}},
                {"name": "lib", "configMap": {"name": "k6-lib"}},
            ],
        }
    }

    retries = 0
    for attempt in range(attempts):
        pod = f"k6-rq3-{uuid.uuid4().hex[:8]}"
        proc = subprocess.run(
            ["kubectl", "run", pod, "-n", namespace, "--rm", "-i",
             "--restart=Never", "--image", K6_IMAGE,
             "--overrides", json.dumps(overrides)],
            capture_output=True, text=True, timeout=1800,
        )
        out = proc.stdout or ""
        if SUMMARY_MARKER in out:
            blob = out.split(SUMMARY_MARKER, 1)[1].strip()
            # `kubectl run --rm` prints `pod "..." deleted` on stdout when the
            # pod is removed, and it lands concatenated onto the JSON with no
            # separator. Cut at the last closing brace rather than trusting the
            # tail: json.loads on the raw text fails, and the failure looks like
            # "the load generator produced nothing" rather than "the parse ate
            # kubectl's own chatter".
            end = blob.rfind("}")
            if end != -1:
                try:
                    return json.loads(blob[:end + 1]), retries
                except json.JSONDecodeError:
                    pass
        retries += 1
        print(f"    attempt {attempt + 1}/{attempts} produced no summary "
              f"(exit {proc.returncode})")
        subprocess.run(["kubectl", "delete", "pod", pod, "-n", namespace,
                        "--ignore-not-found", "--force", "--grace-period=0"],
                       capture_output=True, timeout=60)
    return None, retries


def run_k6(script: Path, out_json: Path, namespace: str | None = None,
           forwards: list[subprocess.Popen] | None = None,
           attempts: int = 3) -> tuple[dict[str, Any] | None, int, list]:
    """Run k6, retrying if the load path drops out mid-test.

    A port-forward pins to one pod. With several replicas rolling, a straggler
    from the previous rollout can take the forward down *during* a run, after the
    pre-run health check has already passed -- so verifying the forward before
    starting is necessary but not sufficient. On 2026-08-25 this failed roughly
    every other run with `EOF` followed by `connection refused`.

    A retried run is a re-measurement, not a repaired one: the failed attempt is
    discarded whole and the count is returned so the campaign can report how
    often the harness, rather than the platform, was the thing that broke.
    """
    retries = 0
    for attempt in range(attempts):
        if out_json.exists():
            out_json.unlink()
        proc = subprocess.run(
            ["k6", "run", "--summary-export", str(out_json), str(script)],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=1800,
        )
        if proc.returncode == 0 and out_json.exists():
            try:
                return json.loads(out_json.read_text(encoding="utf-8")), retries, forwards
            except json.JSONDecodeError:
                pass

        retries += 1
        first = proc.stderr.strip().splitlines()[:1]
        print(f"    attempt {attempt + 1}/{attempts} failed "
              f"(exit {proc.returncode}): {(first[0] if first else '')[:140]}")
        if attempt + 1 < attempts and namespace:
            print("    rebuilding port-forwards before retry")
            forwards = establish_forwards(namespace, forwards)
            time.sleep(10)

    return None, retries, forwards


def extract_p95_ms(summary: dict[str, Any]) -> float | None:
    """Pull p95 request duration out of the k6 summary export."""
    metrics = summary.get("metrics", {})
    dur = metrics.get("http_req_duration", {})
    for key in ("p(95)", "p95"):
        if key in dur:
            return float(dur[key])
    return None


def extract_throughput_rps(summary: dict[str, Any]) -> float | None:
    """Achieved request rate for the run, from k6's own request counter.

    The paper's RQ3 table has a throughput column; the sweep only ever recorded
    p95, so the column had no source. Tail latency alone cannot answer the
    question being asked -- a sampling rate that holds p95 flat by serving fewer
    requests has not held anything flat.
    """
    reqs = summary.get("metrics", {}).get("http_reqs", {})
    for key in ("rate", "count_rate"):
        if key in reqs:
            return float(reqs[key])
    return None


# Processor use for the services under load, in cores. Averaged over the k6 run
# rather than sampled once, because a single instant during a load test is not a
# measurement of the load test.
CPU_QUERY = (
    'sum(rate(container_cpu_usage_seconds_total{{namespace="{ns}",'
    'container!="",container!="POD"}}[1m]))'
)


def measure_cpu_cores(prometheus: str, namespace: str, start: float,
                      end: float) -> float | None:
    """Mean cores in use across the application namespace over [start, end]."""
    series = collect_mod.query_range(
        prometheus, CPU_QUERY.format(ns=namespace), start, end, 15)
    if not series:
        return None
    values = [v for _, v in series]
    return sum(values) / len(values)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=EVAL_ROOT / "config.yaml")
    ap.add_argument("--repeats", type=int)
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    rq3 = cfg["rq3"]
    if args.repeats:
        rq3["repeats_per_rate"] = args.repeats

    script = REPO_ROOT / rq3["k6_script"]
    if not script.exists():
        print(f"k6 script not found: {script}")
        return 1
    if subprocess.run(["k6", "version"], capture_output=True).returncode != 0:
        print("k6 is not on PATH. Install it before running the RQ3 sweep.")
        return 1

    health = collect_mod.preflight(cfg)
    if not health.get("prometheus"):
        print("Prometheus unreachable; run .\\eval\\scripts\\port-forward.ps1")
        return 1

    prov = provenance.stamp(cfg, cfg["cluster"].get("context"))
    run_id = f"rq3-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    out_dir = RESULTS_DIR / "raw" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    rates = rq3["sampling_rates"]
    repeats = rq3["repeats_per_rate"]
    ns = cfg["namespaces"]["aml"]
    rng = np.random.default_rng(cfg["analysis"]["random_seed"])

    # Randomise visit order within each repeat block.
    schedule: list[tuple[int, float]] = []
    for r in range(repeats):
        order = list(rates)
        rng.shuffle(order)
        schedule.extend((r, rate) for rate in order)

    print(f"RQ3 sweep {run_id}: {len(rates)} rates x {repeats} repeats "
          f"= {len(schedule)} k6 runs\n")

    # The load generator runs inside the cluster, so its script has to be there
    # too. Published fresh each sweep: a stale ConfigMap would silently run a
    # different workload than the one in the repository.
    sync_k6_scripts(ns, script)
    print(f"k6 script published to ConfigMaps in {ns}\n")

    observations: list[dict[str, Any]] = []
    # try/finally, not a trailing statement: the sweep sets the sampling
    # rate on live deployments, so being interrupted part-way leaves the
    # platform configured for whichever rate was under test. Killed during
    # the 0 per cent observation on 2026-08-25, it left tracing switched
    # off entirely -- which silently removes the trace pillar from any run
    # that follows, including RQ1's all-signals configuration.
    try:
      with tempfile.TemporaryDirectory() as tmp:
          for i, (repeat, rate) in enumerate(schedule, start=1):
              print(f"[{i}/{len(schedule)}] rate={rate:.2f} repeat={repeat + 1}")
              set_sample_rate(ns, cfg["services"], rq3["deployment_env_var"], rate)
              time.sleep(30)  # let the new sampling rate reach steady state

              load_start = time.time()
              summary, retries = run_k6_in_cluster(ns, script, cfg["services"])
              load_end = time.time()
              p95 = extract_p95_ms(summary) if summary else None
              throughput = extract_throughput_rps(summary) if summary else None
              # Bounded to the interval k6 was actually running, so idle time
              # between runs cannot deflate the figure.
              cpu = measure_cpu_cores(cfg["endpoints"]["prometheus"], ns,
                                      load_start, load_end)

              obs = {
                  "rate": rate,
                  "rate_pct": rate * 100,
                  "repeat": repeat,
                  "p95_ms": p95,
                  "throughput_rps": throughput,
                  "cpu_cores": cpu,
                  "load_window": {"start": load_start, "end": load_end},
                  # How many k6 attempts the harness threw away before this one
                  # succeeded. Non-zero means the load path dropped out, not that
                  # the platform misbehaved; reported so the two are separable.
                  "k6_retries": retries,
                  "k6_summary": summary,
                  "at": datetime.now(timezone.utc).isoformat(),
              }
              observations.append(obs)
              print(f"    p95 = {p95 if p95 is not None else 'FAILED'} ms, "
                    f"throughput = {throughput if throughput is not None else 'n/a'} req/s, "
                    f"cpu = {f'{cpu:.2f}' if cpu is not None else 'n/a'} cores")

    finally:
        # Always restore, including on KeyboardInterrupt or a kill signal.
        print("restoring TRACE_SAMPLE_RATE to 1.0")
        set_sample_rate(ns, cfg["services"], rq3["deployment_env_var"], 1.0)

    resamples = cfg["analysis"]["bootstrap_resamples"]
    level = cfg["analysis"]["confidence_level"]
    points = []
    for rate in rates:
        at_rate = [o for o in observations if o["rate"] == rate]
        failed = sum(1 for o in at_rate if o["p95_ms"] is None)
        point = {
            "rate": rate,
            "rate_pct": rate * 100,
            "failed_runs": failed,
        }
        # Each measure is bootstrapped over whatever repeats produced it. A
        # measure no repeat produced stays an empty interval rather than being
        # backfilled from another rate, so the paper shows a placeholder.
        for key in ("p95_ms", "throughput_rps", "cpu_cores"):
            vals = [o[key] for o in at_rate if o.get(key) is not None]
            point[key] = bootstrap_ci(vals, resamples, level, rng)
        points.append(point)

    payload = {
        "run_id": run_id,
        "slo_ms": rq3["slo_ms"],
        "points": points,
        "observations": observations,
        "schedule_randomised": True,
        # What the sweep set out to do. Without it, a completed sweep and one
        # that lost observations look identical downstream -- `observations` only
        # ever holds what finished -- and the table caption cannot say which it
        # is describing. rq3_from_log.py records the same pair under
        # `reconstructed`; this is the completed-run counterpart.
        "planned_observations": len(rates) * repeats,
        "repeats_per_rate_requested": repeats,
    }
    provenance.write_stamped(out_dir / "rq3.json", payload, prov)

    print(f"\nWritten: {out_dir / 'rq3.json'}")
    for p in points:
        ci = p["p95_ms"]
        if ci["mean"] is None:
            print(f"  {p['rate_pct']:5.0f}%  no data ({p['failed_runs']} failed)")
        elif ci["lo"] is None:
            print(f"  {p['rate_pct']:5.0f}%  {ci['mean']:7.1f} ms (n={ci['n']})")
        else:
            print(f"  {p['rate_pct']:5.0f}%  {ci['mean']:7.1f} ms "
                  f"[{ci['lo']:.1f}, {ci['hi']:.1f}] (n={ci['n']})")

    print("\nMerge into a scored run with:")
    print(f"  python eval/runner/merge_rq3.py --rq3 {run_id} --into latest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
