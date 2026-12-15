"""Fault injection with observed ground truth.

The contract: T0 and T1 are read back from the Kubernetes API after the fact,
never taken from a local clock reading before the call. If the cluster cannot
tell us when injection actually took effect, the trial is marked
`ground_truth_source: "unverified"` and the scorer excludes it rather than
silently treating a request timestamp as an injection timestamp.

Four fault classes, two mechanisms:
  - latency-anomaly, resource-anomaly  -> Chaos Mesh custom resources
  - functional-anomaly, causal-cascade -> Kubernetes API operations

Chaos Mesh has no primitive for corrupting a ConfigMap or scaling a Deployment
to zero. Any write-up must not describe those two as Chaos Mesh faults.
"""
from __future__ import annotations

import json
import string
import subprocess
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "chaos" / "templates"

# Chaos Mesh sets this condition once the fault is live on every selected pod.
INJECTED_CONDITION = "AllInjected"

# Ground-truth sources that prove the fault was live on the pods, as opposed to
# proving only that the API server accepted the object.
#
# `chaos-mesh/creationTimestamp` is the second kind and used to count as the
# first. On 2026-08-26 the templates were found to select on a label the AML
# pods do not carry: Chaos Mesh created the resource, reported Selected=False,
# injected nothing -- and every trial was still stamped with a T0 taken from the
# creationTimestamp, marked verified, and scored. An entire smoke campaign
# measured a system under no fault at all and reported detection F1 and RCA
# accuracy for it. A weak source has to be recorded (it says what happened) and
# must not be scored (it does not say a fault happened).
VERIFIED_GROUND_TRUTH = frozenset({
    "chaos-mesh/AllInjected-condition",
    # Same proof, read from the per-pod Apply/Succeeded records because this
    # Chaos Mesh version leaves lastTransitionTime off the condition. Still
    # gated on AllInjected=True, so it never stands in for an empty selector:
    # a selector that matches nothing produces no containerRecords either.
    "chaos-mesh/AllInjected-containerRecords",
    # Scale-to-zero: the first observation, after the Deployment controller has
    # processed the scale, of zero ready replicas.
    #
    # `k8s/deployment-Available-condition` used to stand here and is withdrawn.
    # A Deployment scaled to zero stays Available=True (zero desired replicas are
    # all available), so the condition never transitions and its
    # lastTransitionTime is whatever moved it last -- a scale-up hours earlier, or
    # the previous trial's revert. Every causal-cascade T0 in the 2026-09-09 and
    # 2026-11-05 campaigns predates its own trial window (by 242 s to 5.7 h), so
    # all baseline cycles were labelled fault. Trials stamped with it must not be
    # scored.
    "k8s/deployment-zero-ready-observed",
    "k8s/deployment-Progressing-condition",
})


def is_verified(ground_truth_source: str | None, t0: str | None) -> bool:
    """Whether a recorded T0 is strong enough to score a trial against."""
    return bool(t0) and ground_truth_source in VERIFIED_GROUND_TRUTH


@dataclass
class Injection:
    """The observed record of one fault injection."""

    trial: int
    fault_class: str
    target: str
    namespace: str
    mechanism: str
    resource_name: str | None = None
    # Times are ISO-8601 UTC as reported by the cluster.
    t0: str | None = None
    t1: str | None = None
    ground_truth_source: str = "unverified"
    params: dict[str, Any] = field(default_factory=dict)
    rendered_manifest: str | None = None
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def verified(self) -> bool:
        return is_verified(self.ground_truth_source, self.t0)


def _kubectl(args: list[str], stdin: str | None = None, check: bool = True) -> str:
    proc = subprocess.run(
        ["kubectl", *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _render(template: str, mapping: dict[str, Any]) -> str:
    """Substitute ${PLACEHOLDERS}. Missing keys raise rather than render empty."""
    text = (TEMPLATE_DIR / template).read_text(encoding="utf-8")
    return string.Template(text).substitute(
        {k: str(v) for k, v in mapping.items()}
    )


def _read_chaos_ground_truth(kind: str, name: str, namespace: str) -> tuple[str | None, str]:
    """Read the actual injection time from the Chaos Mesh resource status.

    Returns (timestamp, source). Prefers the AllInjected condition's transition
    time — that is when the fault became live on the pods. Falls back to the
    resource creationTimestamp, which is when the API accepted the object, an
    upper bound on request time but not proof of injection.
    """
    try:
        raw = _kubectl(["get", kind, name, "-n", namespace, "-o", "json"])
        obj = json.loads(raw)
    except (RuntimeError, json.JSONDecodeError):
        return None, "unverified"

    status = obj.get("status", {})
    conditions = status.get("conditions", [])
    all_injected = any(
        c.get("type") == INJECTED_CONDITION and c.get("status") == "True"
        for c in conditions
    )

    if all_injected:
        for cond in conditions:
            if cond.get("type") == INJECTED_CONDITION:
                ts = cond.get("lastTransitionTime")
                if ts:
                    return ts, "chaos-mesh/AllInjected-condition"

        # Chaos Mesh 2.6.x emits these conditions with no lastTransitionTime at
        # all. Verified against 2.6.3 on 2026-09-09: AllInjected=True carried
        # exactly {"status", "type"} and nothing else, so the branch above found
        # no timestamp, fell through to creationTimestamp, and every trial came
        # back unverified while the fault was in fact live -- the mirror image of
        # the 2026-08-25 failure, rejecting good trials rather than accepting
        # empty ones.
        #
        # The per-pod records carry the time and are the stronger source anyway:
        # each is an Apply the daemon reported Succeeded on a named pod, not an
        # aggregate flag. T0 is the latest of them, which is the moment the fault
        # was live on every selected pod.
        applied = [
            ev.get("timestamp")
            for rec in status.get("experiment", {}).get("containerRecords", [])
            if rec.get("phase") == "Injected"
            for ev in rec.get("events", [])
            if ev.get("operation") == "Apply"
            and ev.get("type") == "Succeeded"
            and ev.get("timestamp")
        ]
        if applied:
            return max(applied), "chaos-mesh/AllInjected-containerRecords"

    created = obj.get("metadata", {}).get("creationTimestamp")
    if created:
        return created, "chaos-mesh/creationTimestamp"
    return None, "unverified"


def _wait_for_injection(kind: str, name: str, namespace: str, timeout_s: int = 60) -> tuple[str | None, str]:
    """Poll until Chaos Mesh reports the fault injected, or timeout."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ts, source = _read_chaos_ground_truth(kind, name, namespace)
        if source in VERIFIED_GROUND_TRUTH:
            return ts, source
        time.sleep(2)
    # Timed out waiting for the strong signal; report whatever the weaker one says.
    return _read_chaos_ground_truth(kind, name, namespace)


# ── Chaos Mesh mechanisms ────────────────────────────────────────────────────

_CHAOS_KIND = {
    "chaos-mesh/NetworkChaos": "networkchaos",
    "chaos-mesh/StressChaos": "stresschaos",
}


def _inject_chaos_mesh(inj: Injection, spec: dict[str, Any], run_id: str,
                       manifest_dir: Path,
                       namespaces: dict[str, str] | None = None) -> Injection:
    kind = _CHAOS_KIND[inj.mechanism]
    inj.resource_name = f"eval-{inj.fault_class}-t{inj.trial:03d}"

    mapping = {
        "NAME": inj.resource_name,
        "NAMESPACE": inj.namespace,
        "TARGET": inj.target,
        "RUN_ID": run_id,
        "TRIAL": inj.trial,
        # Every namespace in config.yaml, as ${AML_NAMESPACE},
        # ${DATA_NAMESPACE} and so on. A fault whose blast radius crosses a
        # namespace boundary -- the latency fault delays traffic toward Kafka,
        # which is in `data` -- has nowhere else to get the name from, and
        # hard-coding ${NAMESPACE} on both ends pointed the target selector at
        # a namespace with no broker in it.
        **{f"{k.upper()}_NAMESPACE": v for k, v in (namespaces or {}).items()},
        **{k.upper(): v for k, v in (spec.get("params") or {}).items()},
    }
    manifest = _render(spec["template"], mapping)
    inj.rendered_manifest = str(manifest_dir / f"{inj.resource_name}.yaml")
    manifest_dir.mkdir(parents=True, exist_ok=True)
    Path(inj.rendered_manifest).write_text(manifest, encoding="utf-8")

    _kubectl(["apply", "-f", "-"], stdin=manifest)
    inj.t0, inj.ground_truth_source = _wait_for_injection(
        kind, inj.resource_name, inj.namespace
    )
    if not inj.verified:
        inj.errors.append(
            f"Chaos Mesh did not report {INJECTED_CONDITION} within the timeout "
            f"(ground truth: {inj.ground_truth_source}); no fault is known to "
            f"have been injected, so this trial has no verified T0. Check that "
            f"the template's labelSelectors match the target pods' labels: a "
            f"selector that matches nothing leaves Selected=False and injects "
            f"nothing, while the resource is created normally."
        )
    return inj


def _revert_chaos_mesh(inj: Injection) -> None:
    if inj.resource_name:
        kind = _CHAOS_KIND[inj.mechanism]
        _kubectl(
            ["delete", kind, inj.resource_name, "-n", inj.namespace, "--ignore-not-found"],
            check=False,
        )


# ── Kubernetes API mechanisms ────────────────────────────────────────────────

def _inject_scale_to_zero(inj: Injection) -> Injection:
    """Causal cascade: scale the target Deployment to zero replicas."""
    inj.params["original_replicas"] = int(
        _kubectl([
            "get", "deployment", inj.target, "-n", inj.namespace,
            "-o", "jsonpath={.spec.replicas}",
        ]).strip() or 0
    )
    _kubectl(["scale", "deployment", inj.target, "-n", inj.namespace, "--replicas=0"])

    # Ground truth is the moment the cluster reports zero ready replicas, read
    # from the Deployment status -- not the moment we issued the scale command,
    # and not a condition timestamp: the Available condition does not transition
    # on a scale to zero (see VERIFIED_GROUND_TRUTH), so its lastTransitionTime is
    # stale. The status is trusted only once observedGeneration has caught up
    # with the scale, so a pre-scale status cannot be mistaken for it. T0 is the
    # observation time, late by at most one poll interval.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        raw = _kubectl([
            "get", "deployment", inj.target, "-n", inj.namespace, "-o", "json",
        ])
        dep = json.loads(raw)
        status = dep.get("status", {})
        caught_up = (status.get("observedGeneration", 0)
                     >= dep.get("metadata", {}).get("generation", 0))
        if caught_up and status.get("readyReplicas", 0) in (0, None):
            inj.t0 = datetime.now(timezone.utc).isoformat()
            inj.ground_truth_source = "k8s/deployment-zero-ready-observed"
            inj.params["t0_poll_interval_s"] = 1
            return inj
        time.sleep(1)

    inj.errors.append("Deployment never reported zero ready replicas; no verified T0.")
    return inj


def _revert_scale_to_zero(inj: Injection) -> None:
    replicas = inj.params.get("original_replicas", 3)
    _kubectl([
        "scale", "deployment", inj.target, "-n", inj.namespace,
        f"--replicas={replicas}",
    ], check=False)
    _kubectl([
        "rollout", "status", "deployment", inj.target, "-n", inj.namespace,
        "--timeout=180s",
    ], check=False)


def _inject_configmap_corruption(inj: Injection, spec: dict[str, Any]) -> Injection:
    """Functional anomaly: replace a rules key with structurally invalid content."""
    cm, key = spec["configmap"], spec["key"]
    raw = _kubectl(["get", "configmap", cm, "-n", inj.namespace, "-o", "json"])
    original = json.loads(raw).get("data", {}).get(key)
    if original is None:
        inj.errors.append(f"ConfigMap {cm} has no key '{key}'; cannot inject.")
        return inj
    inj.params["original_value_sha"] = __import__("hashlib").sha256(
        original.encode()
    ).hexdigest()[:16]
    # Stash the original so revert is exact rather than reconstructed.
    inj.params["_original_value"] = original

    corrupted = '{"rules": [{"id": "CORRUPT", "threshold": "not-a-number"'  # unbalanced
    patch = json.dumps({"data": {key: corrupted}})
    _kubectl(["patch", "configmap", cm, "-n", inj.namespace, "--type=merge", "-p", patch])

    # Force pods to pick up the corrupted config, then take T0 from the rollout.
    _kubectl(["rollout", "restart", "deployment", inj.target, "-n", inj.namespace])
    _kubectl([
        "rollout", "status", "deployment", inj.target, "-n", inj.namespace,
        "--timeout=180s",
    ], check=False)

    raw = _kubectl(["get", "deployment", inj.target, "-n", inj.namespace, "-o", "json"])
    for cond in json.loads(raw).get("status", {}).get("conditions", []):
        if cond.get("type") == "Progressing":
            inj.t0 = cond.get("lastUpdateTime") or cond.get("lastTransitionTime")
            inj.ground_truth_source = "k8s/deployment-Progressing-condition"
            return inj

    inj.errors.append("Could not read rollout condition; no verified T0.")
    return inj


def _revert_configmap_corruption(inj: Injection, spec: dict[str, Any]) -> None:
    original = inj.params.pop("_original_value", None)
    if original is None:
        return
    patch = json.dumps({"data": {spec["key"]: original}})
    _kubectl([
        "patch", "configmap", spec["configmap"], "-n", inj.namespace,
        "--type=merge", "-p", patch,
    ], check=False)
    _kubectl(["rollout", "restart", "deployment", inj.target, "-n", inj.namespace], check=False)
    _kubectl([
        "rollout", "status", "deployment", inj.target, "-n", inj.namespace,
        "--timeout=180s",
    ], check=False)


# ── public API ───────────────────────────────────────────────────────────────

def inject(fault_class: str, spec: dict[str, Any], trial: int, namespace: str,
           run_id: str, manifest_dir: Path,
           namespaces: dict[str, str] | None = None) -> Injection:
    """Inject one fault. Returns the observed record."""
    inj = Injection(
        trial=trial,
        fault_class=fault_class,
        target=spec["target"],
        namespace=namespace,
        mechanism=spec["mechanism"],
        params=dict(spec.get("params") or {}),
    )

    if inj.mechanism in _CHAOS_KIND:
        return _inject_chaos_mesh(inj, spec, run_id, manifest_dir, namespaces)
    if inj.mechanism == "k8s-api/scale-to-zero":
        return _inject_scale_to_zero(inj)
    if inj.mechanism == "k8s-api/configmap-corruption":
        return _inject_configmap_corruption(inj, spec)
    raise ValueError(f"Unknown mechanism: {inj.mechanism}")


def revert(inj: Injection, spec: dict[str, Any]) -> Injection:
    """Remove the fault and record T1 as observed after teardown completes."""
    if inj.mechanism in _CHAOS_KIND:
        _revert_chaos_mesh(inj)
    elif inj.mechanism == "k8s-api/scale-to-zero":
        _revert_scale_to_zero(inj)
    elif inj.mechanism == "k8s-api/configmap-corruption":
        _revert_configmap_corruption(inj, spec)

    inj.t1 = _now()
    inj.params.pop("_original_value", None)
    return inj
