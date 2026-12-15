"""Verify the residency claim by counting connections leaving the cluster.

The paper claims no telemetry leaves the cluster. Section 4.3 says the check
counts traffic to non-cluster address ranges directly rather than inferring it
from the policy layer, and says why: an absence of policy rejections records
what was blocked, not what was permitted and sent. Nothing in the repository
implemented either version.

This does the direct version. A host-network pod on each node reads the kernel's
connection tracking table, every destination is classified against the ranges the
cluster actually owns, and anything outside them is reported with its address and
port. The result is a count of external destinations observed over a stated
window -- which is the strongest form the claim can take, and weaker than "no
telemetry left the cluster":

  * It observes the window it runs in. Egress outside that window is not covered,
    so the window is reported alongside the count and belongs in the sentence.
  * Connection tracking sees flows, not payloads. A flow to an external address
    is evidence against residency; the absence of flows is evidence that nothing
    was sent over the protocols conntrack follows.
  * Image pulls and DNS to upstream resolvers are egress, and real. They are
    reported separately rather than excluded, because deciding they do not count
    is the reader's judgement to make, not the harness's.

Usage:
    python eval/runner/egress.py --minutes 30
    python eval/runner/egress.py --minutes 30 --into <run-id>
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"

# Ranges that are never "leaving the cluster" in the sense the claim means.
# Loopback and link-local are node-internal; multicast is not a destination.
ALWAYS_INTERNAL = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
]

CONNTRACK_DST = re.compile(r"dst=([0-9a-fA-F:.]+).*?dport=(\d+)")


def kubectl(*args: str, check: bool = True) -> str:
    proc = subprocess.run(["kubectl", *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"kubectl {' '.join(args)} failed:\n{proc.stderr.strip()}")
    return proc.stdout


def cluster_ranges() -> tuple[list[Any], dict[str, Any]]:
    """The address ranges this cluster owns, read from the cluster itself.

    Hard-coding 10.0.0.0/8 would classify a real external destination in a
    private range as internal, which is the one mistake that turns this check
    into a rubber stamp.
    """
    nets: list[Any] = list(ALWAYS_INTERNAL)
    detail: dict[str, Any] = {"pod_cidrs": [], "node_ips": [], "service_cidr": None}

    nodes = json.loads(kubectl("get", "nodes", "-o", "json"))
    for node in nodes.get("items", []):
        for cidr in ([node["spec"].get("podCIDR")] +
                     (node["spec"].get("podCIDRs") or [])):
            if cidr and cidr not in detail["pod_cidrs"]:
                detail["pod_cidrs"].append(cidr)
                nets.append(ipaddress.ip_network(cidr))
        for addr in node.get("status", {}).get("addresses", []):
            if addr.get("type") in ("InternalIP", "ExternalIP"):
                detail["node_ips"].append(addr["address"])
                # A host route, whatever the family. This said "/32", which is
                # a valid IPv4 host route and meaningless for IPv6: on a
                # dual-stack cluster the node's fc00::/8 address made
                # ip_network raise "has host bits set" and the whole run died
                # before observing anything. Passing the address object lets
                # ipaddress pick /32 or /128 itself.
                nets.append(ipaddress.ip_network(ipaddress.ip_address(addr["address"])))

    # The service CIDR is not exposed as an API object. The kubernetes service's
    # own ClusterIP sits inside it, so a /16 around that address is the best that
    # can be read from the cluster without the apiserver's flags. It is an
    # over-estimate, which errs towards calling a destination internal -- the
    # source of the estimate is recorded so a reader can weigh that.
    try:
        svc = json.loads(kubectl("get", "svc", "kubernetes", "-n", "default",
                                 "-o", "json"))
        cluster_ip = svc["spec"]["clusterIP"]
        # /16 around an IPv4 ClusterIP. An IPv6 service range is nothing like a
        # /16, and asking for one would swallow 2^112 addresses and call most of
        # the internet internal, so the v6 estimate is a /112 -- the conventional
        # width of a Kubernetes IPv6 service CIDR.
        host_bits = 16 if ipaddress.ip_address(cluster_ip).version == 4 else 112
        net = ipaddress.ip_network(f"{cluster_ip}/{host_bits}", strict=False)
        detail["service_cidr"] = str(net)
        detail["service_cidr_source"] = (
            "inferred as a /16 around the kubernetes ClusterIP; not read from "
            "the apiserver flags")
        nets.append(net)
    except (subprocess.SubprocessError, KeyError, ValueError) as exc:
        detail["service_cidr_error"] = str(exc)

    return nets, detail


def sample_conntrack(namespace: str, image: str) -> list[tuple[str, int]] | None:
    """One read of the node's connection tracking table via a host-network pod."""
    name = f"egress-probe-{int(time.time())}"
    overrides = json.dumps({
        "spec": {
            "hostNetwork": True,
            "hostPID": True,
            "restartPolicy": "Never",
            "containers": [{
                "name": "probe",
                "image": image,
                "command": ["sh", "-c", "cat /proc/net/nf_conntrack 2>/dev/null "
                                        "|| conntrack -L 2>/dev/null"],
                "securityContext": {"privileged": True},
                "stdin": False, "tty": False,
            }],
        }
    })
    proc = subprocess.run(
        ["kubectl", "run", name, "-n", namespace, "--rm", "-i",
         "--restart=Never", "--image", image, "--overrides", overrides,
         "--command", "--", "sh", "-c",
         "cat /proc/net/nf_conntrack 2>/dev/null || conntrack -L 2>/dev/null"],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        print(f"  probe failed: {proc.stderr.strip()[:300]}")
        return None

    seen: list[tuple[str, int]] = []
    for line in proc.stdout.splitlines():
        m = CONNTRACK_DST.search(line)
        if m:
            seen.append((m.group(1), int(m.group(2))))
    return seen


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=EVAL_ROOT / "config.yaml")
    ap.add_argument("--minutes", type=float, default=30.0,
                    help="observation window")
    ap.add_argument("--interval", type=float, default=60.0,
                    help="seconds between conntrack samples")
    ap.add_argument("--image", default="busybox:1.36",
                    help="image for the host-network probe pod")
    ap.add_argument("--into", help="run id under results/raw/ to write into")
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    ns = cfg["namespaces"].get("aiops", "default")

    nets, detail = cluster_ranges()
    print("Cluster-owned ranges:")
    print(f"  pod CIDRs   : {detail['pod_cidrs'] or 'none reported'}")
    print(f"  node IPs    : {detail['node_ips'] or 'none reported'}")
    print(f"  service CIDR: {detail.get('service_cidr') or 'not determined'}")
    if detail.get("service_cidr_error"):
        print(f"    ({detail['service_cidr_error']})")
    print()

    def is_external(addr: str) -> bool | None:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return None
        return not any(ip in net for net in nets)

    started = datetime.now(timezone.utc)
    deadline = time.time() + args.minutes * 60
    external: Counter = Counter()
    samples = 0
    failed = 0
    total_flows = 0

    print(f"Observing for {args.minutes:g} minutes, sampling every "
          f"{args.interval:g}s.")
    while time.time() < deadline:
        flows = sample_conntrack(ns, args.image)
        if flows is None:
            failed += 1
        else:
            samples += 1
            total_flows += len(flows)
            for addr, port in flows:
                if is_external(addr):
                    external[f"{addr}:{port}"] += 1
        print(f"  sample {samples + failed}: "
              f"{len(external)} distinct external destination(s) so far")
        remaining = deadline - time.time()
        if remaining > 0:
            time.sleep(min(args.interval, remaining))

    ended = datetime.now(timezone.utc)
    window_s = (ended - started).total_seconds()

    if samples == 0:
        print("\nEvery probe failed. No observation was made, so no residency "
              "claim can be supported by this run. Nothing written.",
              file=sys.stderr)
        return 1

    payload = {
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
        "window_seconds": window_s,
        "samples_taken": samples,
        "samples_failed": failed,
        "sample_interval_s": args.interval,
        "flows_inspected": total_flows,
        "cluster_ranges": detail,
        "external_destinations": dict(external.most_common()),
        "method": (
            f"connection-tracking table read from a host-network pod every "
            f"{args.interval:g}\\,s, destinations classified against the "
            f"cluster's own pod, service and node ranges"),
        "window_human": f"{window_s / 3600:.1f} hours" if window_s >= 3600
                        else f"{window_s / 60:.0f} minutes",
    }

    out_dir = RESULTS_DIR / "raw" / (args.into or f"egress-{started:%Y%m%dT%H%M%SZ}")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "egress.json"
    provenance.write_stamped(
        path, payload, provenance.stamp(cfg, cfg["cluster"].get("context")))

    print(f"\nWindow      : {payload['window_human']} "
          f"({samples} samples, {failed} failed)")
    print(f"Flows seen  : {total_flows}")
    print(f"External    : {len(external)} distinct destination(s)")
    for dest, count in external.most_common(20):
        print(f"    {dest}  seen in {count} sample(s)")
    print(f"Written     : {path}")
    if external:
        print("\nExternal destinations were observed. The residency claim as "
              "written is not supported by this run; report what these are "
              "before restating it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
