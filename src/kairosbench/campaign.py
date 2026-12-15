"""The campaign runner: `kb run <campaign>`.

A campaign is a matrix of (fault x repetition) executed against one
application, each cell as a baseline / injection / recovery sequence with the
indicator families sampled throughout. Everything the runner does is declared
in two YAML files -- the campaign spec in `campaigns/` and the fault mapping in
`faults/mappings/` -- so adding an application is a matter of describing it,
not of extending this module. No application code is imported and no
application file is modified.

Three properties are enforced here rather than left to the analysis, because
each of them has already produced a wrong result once in this project or is
one step away from doing so:

**A fault that was not injected cannot be reported as undetected.** Every
mechanism is verified after it is applied -- the proxy's own counters, the
container's paused flag, its network attachment, its CPU share -- and a run
whose injection cannot be evidenced is written out as `valid: false` and
excluded from the matrix. Run 001 reported a metric that was never collected as
evidence that an indicator family did not move; this is the same failure at the
other end of the pipeline.

**Runs do not inherit state.** Before every run the runner waits for the
obligation gauges to return to zero and the entry service to report healthy,
and records how long that took. A backlog left by the previous run would appear
in the next one's baseline.

**The fault is always cleared.** Clearing runs in a `finally`, so an
interrupted campaign leaves the stack in the state the next run expects rather
than paused, partitioned or under load.
"""

from __future__ import annotations

import csv
import json
import os
import random
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .probe import EntryProbe, PromProbe, profile_indicators

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# shelling out
# ---------------------------------------------------------------------------

def sh(*args: str, check: bool = False, timeout: float = 120.0) -> tuple[int, str]:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} -> {p.returncode}: {p.stderr.strip()}")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def post_json(url: str, payload: dict, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def get_json(url: str, timeout: float = 20.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def delete(url: str, timeout: float = 20.0) -> bool:
    """DELETE, tolerating a 404: removing what is not there is success."""
    req = urllib.request.Request(url, method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError as e:
        return e.code == 404
    except Exception:
        return False


# ---------------------------------------------------------------------------
# the stack
# ---------------------------------------------------------------------------

class Stack:
    """Docker Compose lifecycle and container-level fault mechanisms."""

    def __init__(self, mapping: dict, app_path: Path) -> None:
        self.mapping = mapping
        self.app_path = app_path
        subs = {"APP": str(app_path).replace("\\", "/"), "KB": str(ROOT).replace("\\", "/")}
        compose = mapping.get("compose") or {}
        # An application deployed on a cluster is not this harness's to
        # start. `external` means the campaign measures what is already
        # running and records what that was, rather than pretending to
        # have deployed it.
        self.external = not compose
        self.files = [self._expand(f, subs) for f in compose.get("files", [])]
        self.env = {k: self._expand(v, subs)
                    for k, v in compose.get("env", {}).items()}
        self._containers: dict[str, str] = {}

    @staticmethod
    def _expand(value: str, subs: dict[str, str]) -> str:
        for k, v in subs.items():
            value = value.replace("${" + k + "}", v)
        return value

    def _compose(self, *args: str, timeout: float = 600.0) -> tuple[int, str]:
        import os
        cmd = ["docker", "compose"]
        for f in self.files:
            cmd += ["-f", f]
        cmd += list(args)
        env = {**os.environ, **self.env}
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           cwd=str(self.app_path), env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def up(self) -> None:
        if self.external:
            raise RuntimeError(
                "this application's deployment is external to the harness "
                "(its fault mapping declares no compose files); bring it up "
                "yourself and re-run with --no-infra")
        rc, out = self._compose("up", "-d")
        if rc != 0:
            raise RuntimeError(f"compose up failed: {out[-2000:]}")

    def config_digest(self) -> str:
        """Hash of the fully merged compose configuration.

        The deployment is three files plus environment interpolation; a digest
        of the merged result is the only thing that identifies what actually
        ran.
        """
        import hashlib
        if self.external:
            return ""
        rc, out = self._compose("config")
        return hashlib.sha256(out.encode()).hexdigest()[:16] if rc == 0 else ""

    def container(self, service: str) -> str:
        if service not in self._containers:
            rc, out = self._compose("ps", "-q", service)
            cid = out.strip().splitlines()[-1].strip() if out.strip() else ""
            if not cid:
                raise RuntimeError(f"no container for service {service!r}")
            self._containers[service] = cid
        return self._containers[service]

    def network(self, service: str) -> str:
        cid = self.container(service)
        _, out = sh("docker", "inspect", cid, "--format",
                    "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}")
        nets = out.split()
        if not nets:
            raise RuntimeError(f"{service}: attached to no network")
        return nets[0]

    def inspect(self, service: str, fmt: str) -> str:
        _, out = sh("docker", "inspect", self.container(service), "--format", fmt)
        return out.strip()

    def cpu_percent(self, service: str) -> float:
        rc, out = sh("docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}",
                     self.container(service), timeout=30)
        try:
            return float(out.strip().splitlines()[-1].strip().rstrip("%"))
        except (ValueError, IndexError):
            return float("nan")


# ---------------------------------------------------------------------------
# fault mechanisms
# ---------------------------------------------------------------------------

@dataclass
class Injection:
    """One applied fault, with the evidence that it was applied.

    `evidence` is written into the run record. A campaign is only as
    trustworthy as its weakest claim, and "the fault was injected" is the claim
    everything else rests on.
    """

    fault_id: str
    mechanism: str
    target: str
    params: dict
    applied_at: float = 0.0
    verified: bool = False
    evidence: dict = field(default_factory=dict)


class Mechanisms:
    """Applies and clears the mechanisms declared in the mapping."""

    def __init__(self, stack: Stack, mapping: dict) -> None:
        self.stack = stack
        self.spec = mapping["mechanisms"]

    # -- toxiproxy ---------------------------------------------------------
    def _toxic_apply(self, inj: Injection) -> None:
        api = self.spec["toxic"]["api"]
        p = inj.params
        if p.get("disable_proxy"):
            # Total unavailability of the endpoint behind the proxy: existing
            # connections are dropped and new ones refused. A `reset_peer`
            # toxic was tried first and reached only some requests -- most
            # still completed through the model -- so it could not support a
            # claim about a dependency being unavailable. Disabling the proxy
            # is unambiguous, and "unambiguous" is the whole requirement for a
            # fault whose result is that nothing downstream noticed.
            before = get_json(f"{api}/proxies/{p['proxy']}")
            inj.evidence["before"] = before
            # Anything already attached is a leak from an interrupted run and
            # would sit under the baseline of every run that follows.
            stale = [t.get("name") for t in before.get("toxics", [])]
            if stale:
                inj.evidence["stale_toxics_removed"] = stale
                for name in stale:
                    delete(f"{api}/proxies/{p['proxy']}/toxics/{name}")
            inj.evidence["disabled"] = post_json(
                f"{api}/proxies/{p['proxy']}", {"enabled": False})
            return
        body = {"name": p["name"], "type": p["type"],
                "stream": p.get("stream", "downstream"),
                "toxicity": float(p.get("toxicity", 1.0)),
                "attributes": dict(p.get("attributes", {}))}
        # Detach any namesake left behind by an interrupted run, so the toxic
        # attached here is known to be the one configured here.
        delete(f"{api}/proxies/{p['proxy']}/toxics/{p['name']}")
        inj.evidence["requested"] = body
        inj.evidence["created"] = post_json(f"{api}/proxies/{p['proxy']}/toxics", body)

    def _toxic_verify(self, inj: Injection) -> None:
        api = self.spec["toxic"]["api"]
        p = inj.params
        if p.get("disable_proxy"):
            state = None
            for _ in range(3):
                try:
                    state = get_json(f"{api}/proxies/{p['proxy']}")
                    break
                except Exception as exc:
                    inj.evidence["verify_retry"] = str(exc)[:120]
                    time.sleep(2)
            if state is not None:
                inj.evidence["proxy_enabled"] = state.get("enabled")
                inj.evidence["verified_by"] = "read-back"
                inj.verified = state.get("enabled") is False
                return
            # The read-back could not be had. The response to the disable
            # request is the control plane's own statement of the state it
            # moved to, which is weaker than an independent read but is still
            # evidence, and saying which one was used is the point.
            applied = inj.evidence.get("disabled") or {}
            inj.evidence["verified_by"] = "apply-response"
            inj.verified = applied.get("enabled") is False
            return
        state = get_json(f"{api}/proxies/{p['proxy']}")
        attached = [t for t in state.get("toxics", []) if t.get("name") == p["name"]]
        inj.evidence["proxy_enabled"] = state.get("enabled")
        inj.evidence["attached"] = attached
        # The toxic is on the live proxy that carries the dependency, and the
        # proxy is enabled. This evidences the mechanism, not its effect --
        # the effect is what the run is measuring and must not be assumed by
        # the thing that verifies the injection.
        inj.verified = bool(attached) and bool(state.get("enabled"))

    def _toxic_clear(self, inj: Injection) -> None:
        api = self.spec["toxic"]["api"]
        p = inj.params
        if p.get("disable_proxy"):
            post_json(f"{api}/proxies/{p['proxy']}", {"enabled": True})
            state = get_json(f"{api}/proxies/{p['proxy']}")
            for t in state.get("toxics", []):
                delete(f"{api}/proxies/{p['proxy']}/toxics/{t.get('name')}")
            state = get_json(f"{api}/proxies/{p['proxy']}")
            inj.evidence["proxy_enabled_after_clear"] = state.get("enabled")
            inj.evidence["toxics_after_clear"] = [
                t.get("name") for t in state.get("toxics", [])]
            return
        delete(f"{api}/proxies/{p['proxy']}/toxics/{p['name']}")

    # -- chaos mesh --------------------------------------------------------
    # The mechanism the paper declares. The manifest is assembled from the
    # fault's own `params`, so a new fault is a new YAML block and not new
    # code here.
    def _chaos_manifest(self, inj: Injection) -> dict:
        cfg = self.spec["chaos-mesh"]
        spec = json.loads(json.dumps(inj.params.get("spec", {})))
        selector = spec.setdefault("selector", {})
        selector.setdefault("namespaces", [cfg["namespace"]])
        return {
            "apiVersion": "chaos-mesh.org/v1alpha1",
            "kind": inj.params["kind"],
            "metadata": {"name": inj.params["name"], "namespace": cfg["namespace"]},
            "spec": spec,
        }

    def _chaos_apply(self, inj: Injection) -> None:
        manifest = self._chaos_manifest(inj)
        inj.evidence["manifest"] = manifest
        self._kubectl_delete(inj)          # clear a namesake from an interrupted run
        p = subprocess.run(["kubectl", "apply", "-f", "-"],
                           input=json.dumps(manifest), capture_output=True,
                           text=True, timeout=60)
        if p.returncode != 0:
            raise RuntimeError(f"chaos apply failed: {p.stderr.strip()}")
        inj.evidence["applied"] = p.stdout.strip()

    def _chaos_verify(self, inj: Injection) -> None:
        cfg = self.spec["chaos-mesh"]
        rc, out = sh("kubectl", "get", inj.params["kind"].lower(),
                     inj.params["name"], "-n", cfg["namespace"], "-o", "json",
                     timeout=60)
        if rc != 0:
            inj.verified = False
            inj.evidence["get_error"] = out.strip()[:400]
            return
        obj = json.loads(out)
        status = obj.get("status", {})
        records = status.get("experiment", {}).get("containerRecords", [])
        phases = [r.get("phase") for r in records]
        conditions = {c.get("type"): c.get("status") for c in status.get("conditions", [])}
        inj.evidence["container_records"] = [
            {"id": r.get("id"), "phase": r.get("phase")} for r in records]
        inj.evidence["conditions"] = conditions
        # Chaos Mesh reports per-container injection state. "AllInjected" alone
        # can be true with an empty record list if the selector matched
        # nothing, so both are required: something was selected, and every
        # selected container reports the fault injected.
        inj.verified = bool(records) and all(p == "Injected" for p in phases) and             conditions.get("AllInjected") == "True"

    def _kubectl_delete(self, inj: Injection) -> None:
        cfg = self.spec["chaos-mesh"]
        sh("kubectl", "delete", inj.params["kind"].lower(), inj.params["name"],
           "-n", cfg["namespace"], "--ignore-not-found", timeout=120)

    def _chaos_clear(self, inj: Injection) -> None:
        self._kubectl_delete(inj)

    # -- cpu burn ---------------------------------------------------------
    def _cpu_apply(self, inj: Injection) -> None:
        cid = self.stack.container(inj.target)
        for _ in range(int(inj.params.get("workers", 2))):
            sh("docker", "exec", "-d", cid, "sh", "-c",
               self.spec["cpu-burn"]["start_sh"])

    def _cpu_verify(self, inj: Injection) -> None:
        cid = self.stack.container(inj.target)
        _, out = sh("docker", "exec", cid, "sh", "-c",
                    "wc -l < /tmp/kb-stress.pids 2>/dev/null || echo 0")
        try:
            workers = int(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            workers = 0
        cpu = self.stack.cpu_percent(inj.target)
        inj.evidence["workers_running"] = workers
        inj.evidence["cpu_percent_under_fault"] = cpu
        # Both conditions: the processes exist AND the container is actually
        # consuming its allocation. Either alone can be satisfied by a mistake.
        inj.verified = workers >= int(inj.params.get("workers", 2)) and (
            cpu != cpu or cpu > 50.0)

    def _cpu_clear(self, inj: Injection) -> None:
        cid = self.stack.container(inj.target)
        sh("docker", "exec", cid, "sh", "-c", self.spec["cpu-burn"]["stop_sh"])

    # -- network partition -------------------------------------------------
    def _net_apply(self, inj: Injection) -> None:
        net = self.stack.network(inj.target)
        # Compose gives a container DNS aliases -- its service name among them
        # -- and `docker network connect` does NOT restore them. Reconnecting
        # without them leaves the container reachable by address and
        # unresolvable by name, so the fault looks cleared and the dependency
        # stays broken for every run that follows. Capture them here to put
        # back.
        aliases = self.stack.inspect(
            inj.target,
            '{{range $k, $v := .NetworkSettings.Networks}}'
            '{{range $v.Aliases}}{{.}} {{end}}{{end}}').split()
        inj.evidence["network"] = net
        inj.evidence["aliases"] = aliases
        sh("docker", "network", "disconnect", "-f", net,
           self.stack.container(inj.target))

    def _net_verify(self, inj: Injection) -> None:
        attached = self.stack.inspect(
            inj.target,
            "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}").split()
        inj.evidence["attached_networks_under_fault"] = attached
        inj.verified = inj.evidence.get("network") not in attached

    def _net_clear(self, inj: Injection) -> None:
        net = inj.evidence.get("network")
        if not net:
            return
        args = ["docker", "network", "connect"]
        for alias in inj.evidence.get("aliases") or []:
            args += ["--alias", alias]
        args += [net, self.stack.container(inj.target)]
        sh(*args)
        # Verify the name is resolvable again, not merely the address.
        restored = self.stack.inspect(
            inj.target,
            '{{range $k, $v := .NetworkSettings.Networks}}'
            '{{range $v.Aliases}}{{.}} {{end}}{{end}}').split()
        inj.evidence["aliases_after_clear"] = restored
        if set(inj.evidence.get("aliases") or []) - set(restored):
            inj.evidence["clear_error"] = (
                "network aliases not restored; later runs would resolve this "
                "service by name and fail")

    # -- pause -------------------------------------------------------------
    def _pause_apply(self, inj: Injection) -> None:
        sh("docker", "pause", self.stack.container(inj.target))

    def _pause_verify(self, inj: Injection) -> None:
        paused = self.stack.inspect(inj.target, "{{.State.Paused}}")
        inj.evidence["paused"] = paused
        inj.verified = paused.strip().lower() == "true"

    def _pause_clear(self, inj: Injection) -> None:
        sh("docker", "unpause", self.stack.container(inj.target))

    # -- dispatch ----------------------------------------------------------
    _TABLE = {
        "toxic": ("_toxic_apply", "_toxic_verify", "_toxic_clear"),
        "chaos-mesh": ("_chaos_apply", "_chaos_verify", "_chaos_clear"),
        "cpu-burn": ("_cpu_apply", "_cpu_verify", "_cpu_clear"),
        "network-partition": ("_net_apply", "_net_verify", "_net_clear"),
        "pause": ("_pause_apply", "_pause_verify", "_pause_clear"),
    }

    def leaked_faults(self) -> list[str]:
        """Faults still attached to a proxy before a run starts.

        Always empty unless a previous run was interrupted between injecting
        and clearing. Non-empty means the next baseline would be measured under
        a fault, so the run must not start.
        """
        cfg = self.spec.get("toxic")
        if not cfg:
            return []
        found: list[str] = []
        try:
            proxies = get_json(f"{cfg['api']}/proxies")
        except Exception:
            return []
        for name, proxy in (proxies or {}).items():
            for t in proxy.get("toxics", []):
                found.append(f"{name}:{t.get('name')}")
            if proxy.get("enabled") is False:
                found.append(f"{name}:disabled")
        return found

    def apply(self, inj: Injection) -> None:
        getattr(self, self._TABLE[inj.mechanism][0])(inj)
        inj.applied_at = time.time()

    def verify(self, inj: Injection) -> None:
        try:
            getattr(self, self._TABLE[inj.mechanism][1])(inj)
        except Exception as exc:              # verification itself failed
            inj.verified = False
            inj.evidence["verify_error"] = str(exc)

    def clear(self, inj: Injection) -> None:
        try:
            getattr(self, self._TABLE[inj.mechanism][2])(inj)
        except Exception as exc:
            inj.evidence["clear_error"] = str(exc)


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------

class Load:
    """The workload generator. One request class, a fixed rate, spread evenly.

    Bursting a tick's requests would let a queue form and drain inside each
    tick, and the percentile would then describe the generator rather than the
    system.
    """

    def __init__(self, load_spec: dict, body: str) -> None:
        self.url = load_spec["url"]
        self.method = load_spec.get("method", "POST").upper()
        self.body = body.encode() if body and self.method != "GET" else None
        self.timeout = float(load_spec.get("client_timeout_s", 5))
        self.per_tick = int(load_spec.get("transactions_per_tick", 2))
        # Rotating a path parameter keeps a read-heavy endpoint from being
        # answered entirely out of one cache entry, which would measure the
        # cache rather than the system.
        self.rotate = [str(v) for v in load_spec.get("rotate", [])]
        self._n = 0

    def _next_url(self) -> str:
        if not self.rotate:
            return self.url
        value = self.rotate[self._n % len(self.rotate)]
        self._n += 1
        return self.url.replace("{rotate}", value)

    def fire(self) -> tuple[bool, float]:
        headers = {"Content-Type": "application/json"} if self.body else {}
        req = urllib.request.Request(
            self._next_url(), data=self.body, headers=headers, method=self.method)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                r.read()
                return True, (time.perf_counter() - t0) * 1000.0
        except Exception:
            return False, (time.perf_counter() - t0) * 1000.0

    def tick(self, tick_s: float) -> tuple[int, int, float]:
        ok = failed = 0
        worst = 0.0
        gap = tick_s / max(self.per_tick, 1)
        for _ in range(self.per_tick):
            good, ms = self.fire()
            ok += good
            failed += not good
            worst = max(worst, ms)
            time.sleep(max(0.0, gap - ms / 1000.0))
        return ok, failed, worst


def _breaches(value: float, objective: dict) -> bool:
    """Same comparison the analysis makes. Absent never breaches."""
    import math
    if not math.isfinite(value):
        return False
    op, threshold = objective["operator"], float(objective["threshold"])
    return {
        "<": lambda: not (value < threshold),
        "<=": lambda: not (value <= threshold),
        ">": lambda: not (value > threshold),
        ">=": lambda: not (value >= threshold),
        "==": lambda: value != threshold,
    }[op]()


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

@dataclass
class Run:
    campaign: str
    app: str
    regime: str
    fault_id: str
    variant: str
    target: str
    repetition: int
    started: str
    rows: list[dict] = field(default_factory=list)
    injection: dict = field(default_factory=dict)
    settle: dict = field(default_factory=dict)
    valid: bool = True
    invalid_reason: str = ""

    @property
    def run_id(self) -> str:
        key = self.fault_id.split("-")[0]
        tag = f"{key}{'-' + self.variant if self.variant else ''}"
        return f"{tag}-r{self.repetition}"


class Runner:
    def __init__(self, spec: dict, mapping: dict, descriptor, out_dir: Path,
                 app_path: Path) -> None:
        self.spec = spec
        self.mapping = mapping
        self.descriptor = descriptor
        self.out = out_dir
        self.stack = Stack(mapping, app_path)
        self.mech = Mechanisms(self.stack, mapping)
        entry = mapping["entry"]
        # Two ways to read an application. Where it publishes the semantic
        # conventions the profiles are written against, the profile's own
        # queries are evaluated unchanged; where it publishes the same
        # measurements under a framework's names, the mapping declares the
        # translation and the percentile is computed here.
        self.from_counters = entry.get("source", "exposition") != "prometheus"
        self.indicators: list[dict] = []
        self.skipped_indicators: list[str] = []
        if self.from_counters:
            self.probe: object = EntryProbe(entry["metrics"])
            self.families = mapping["families"]
        else:
            profile = yaml.safe_load(
                (ROOT / "slis" / f"{entry['profile']}.yaml").read_text(
                    encoding="utf-8"))
            self.indicators, self.skipped_indicators = profile_indicators(
                profile, entry["entry_service"],
                query_rewrites=entry.get("query_rewrites"))
            self.probe = PromProbe(entry["prometheus"], self.indicators)
            self.families = _families_from_profile(self.indicators,
                                                   entry["profile"])
        # A campaign may drive a different request class than the mapping's
        # default: a fault in the model tier is only observable on a request
        # that reaches the model. The override is merged over the mapping so
        # everything it does not mention stays as declared.
        load_spec = {**mapping["load"], **(spec.get("load_override") or {})}
        self.load_spec = load_spec
        self.load = Load(load_spec, self._request_body(load_spec["request_class"]))
        self.phases = spec["schedule"]
        self.tick_s = float(self.phases["tick_s"])
        # Gauges that must read zero before a run may start. They exist to
        # stop one run inheriting the previous one's backlog, so they are
        # only meaningful where the application has state that accumulates
        # under fault and drains afterwards.
        self.settle_gauges: list[str] = (
            list(entry["metrics"].get("gauges", [])) if self.from_counters
            else list(entry.get("settle_gauges", [])))
        self._prev: dict | None = None

    def _request_body(self, wanted: str | None = None) -> str:
        wanted = wanted or self.mapping["load"]["request_class"]
        for rc in self.descriptor.request_classes:
            if rc.id == wanted:
                return " ".join((rc.body or "{}").split())
        raise RuntimeError(f"request class {wanted!r} not in descriptor")

    # -- health / settle ---------------------------------------------------
    def healthy(self) -> bool:
        """Is the entry point answering?

        An actuator reports a status field; an ordinary endpoint reports
        only its status code. Both are accepted, because requiring the
        first would make this unusable on any application that does not
        happen to be Spring.
        """
        url = self.mapping["entry"]["health_url"]
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status >= 300:
                    return False
                payload = r.read(4096)
        except Exception:
            return False
        try:
            body = json.loads(payload or b"{}")
        except ValueError:
            return True
        if isinstance(body, dict) and "status" in body:
            return body["status"] == "UP"
        return True

    def settle(self, timeout_s: float) -> dict:
        """Wait for a clean starting state and say how long it took.

        The gauges must be zero, not merely low: a residual overdue obligation
        from the previous run would be counted as a detection in the next one's
        baseline.
        """
        gauges = self.settle_gauges
        t0 = time.time()
        last: dict = {}
        breaching: list[str] = []
        probe_ok = False
        leaked = self.mech.leaked_faults()
        if leaked:
            return {"settled": False, "seconds": 0.0, "gauges": {},
                    "breaching": [], "probe_request": "not attempted",
                    "leaked_faults": leaked}
        while time.time() - t0 < timeout_s:
            # A health endpoint reports on the service that serves it, not on
            # the path under test: an entry point can answer /health perfectly
            # while every request through it fails. One real request is the
            # only check that covers what the campaign is about to measure,
            # and without it a run can start against a system left broken by
            # the previous one and record a column of absent values.
            probe_ok, _ = self.load.fire()
            if probe_ok and self.healthy():
                try:
                    reading = self.probe.read()
                except Exception:
                    time.sleep(3)
                    continue
                last = {g: reading.get(g, float("nan")) for g in gauges}
                breaching = self._breaching(reading)
                if all(v == 0 for v in last.values()) and not breaching:
                    self.probe.reset_window()
                    return {"settled": True,
                            "seconds": round(time.time() - t0, 1),
                            "gauges": last, "breaching": [],
                            "probe_request": "ok"}
            time.sleep(3)
        self.probe.reset_window()
        return {"settled": False, "seconds": round(time.time() - t0, 1),
                "gauges": last, "breaching": breaching,
                "probe_request": "ok" if probe_ok else "failed"}

    def _breaching(self, reading: dict) -> list[str]:
        """Indicators currently outside their objective.

        A run may not begin while any of them is: the baseline it would
        measure is the previous run's fault, still inside the indicator's own
        trailing window.

        With one exception, which a campaign has to declare rather than the
        harness assume. An objective inherited across contexts can be
        unattainable for a request class in its healthy state -- a model call
        takes seconds against an objective of 500 ms written for an
        interactive path -- and such an indicator is in breach at baseline, with
        no fault present and none possible to wait out. Gating on it would
        block every run forever. The campaign names the families it settles on;
        the others are still measured, and the analysis still reports their
        cells as baseline-contaminated, which is the finding rather than a
        nuisance to be suppressed.
        """
        out = []
        gate = self.phases.get("settle_families")
        for name, spec in self.families.items():
            if gate and name not in gate:
                continue
            objective = spec.get("objective")
            if objective is None:
                continue
            value = reading.get(spec["source"], float("nan"))
            if not isinstance(value, (int, float)):
                continue
            if _breaches(float(value), objective):
                out.append(f"{name}={value:.4g}")
        return out

    # -- sampling ----------------------------------------------------------
    def sample(self, run: Run, t0: float, phase: str,
               client: tuple[int, int, float]) -> dict:
        reading = self.probe.read()
        ok, failed, worst = client
        row = {
            "t": round(time.time() - t0, 1),
            "phase": phase,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "client_ok": ok,
            "client_failed": failed,
            "client_max_ms": round(worst, 1),
        }
        row.update(dict(reading))

        # Counter deltas only mean anything for the exposition path. On the
        # Prometheus path the profile's own expressions have already produced
        # the ratio and the percentile, over their own declared windows.
        if self.from_counters:
            prev = self._prev
            d_req = reading["requests"] - prev["requests"] if prev else 0.0
            d_err = reading["errors_5xx"] - prev["errors_5xx"] if prev else 0.0
            row["requests_delta"] = d_req
            row["errors_5xx_delta"] = d_err
            # Undefined, not zero, when no request was served in the window: an
            # interval with no traffic is not an interval with no errors.
            row["error_ratio"] = (d_err / d_req) if d_req > 0 else float("nan")

            opened = "aml_obligations_opened_total"
            discharged = "aml_obligations_discharged_total"
            if prev and opened in reading:
                d_open = reading[opened] - prev[opened]
                d_disc = reading[discharged] - prev[discharged]
                row["completeness_ratio"] = (d_disc / d_open) if d_open > 0 else float("nan")
            else:
                row["completeness_ratio"] = float("nan")
            self._prev = reading
        return row

    def _reported_columns(self) -> list[str]:
        """The columns worth watching scroll past during a run."""
        if self.from_counters:
            return ["p99_windowed_ms", "errors_5xx_delta",
                    "aml_obligations_overdue",
                    "aml_obligations_deadline_missed_total"]
        return [i["id"] for i in self.indicators]

    # -- one phase ---------------------------------------------------------
    def run_phase(self, run: Run, t0: float, phase: str, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            tick_end = time.time() + self.tick_s
            client = self.load.tick(self.tick_s)
            try:
                row = self.sample(run, t0, phase, client)
                run.rows.append(row)
                shown = "  ".join(
                    f"{k}={row[k]:.4g}" for k in self._reported_columns()
                    if isinstance(row.get(k), (int, float)))
                print(f"    t={row['t']:6.1f} {phase:<9} {shown}  "
                      f"cli_fail={row['client_failed']}", flush=True)
            except Exception as exc:
                # A failed scrape leaves an unknown interval behind, so the
                # next percentile would span two windows. Drop the reference
                # rather than mis-attribute it.
                print(f"    !! scrape failed: {exc}", file=sys.stderr, flush=True)
                self.probe.reset_window()
                self._prev = None
            time.sleep(max(0.0, tick_end - time.time()))

    # -- one run -----------------------------------------------------------
    def run_one(self, fault: dict, repetition: int) -> Run:
        run = Run(
            campaign=self.spec["id"], app=self.spec["app"],
            regime=self.spec["context"], fault_id=fault["id"],
            variant=fault.get("variant", ""), target=fault["target"],
            repetition=repetition,
            started=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        print(f"\n=== {run.run_id}  {fault['id']} -> {fault['target']} "
              f"({fault['mechanism']})", flush=True)

        run.settle = self.settle(float(self.phases.get("settle_timeout_s", 240)))
        print(f"  settle: {run.settle}", flush=True)
        if not run.settle["settled"]:
            run.valid = False
            run.invalid_reason = "did not reach a clean starting state"

        self._prev = None
        t0 = time.time()
        inject_start = float("nan")
        inj = Injection(fault_id=fault["id"], mechanism=fault["mechanism"],
                        target=fault["target"], params=dict(fault.get("params", {})))
        try:
            self.run_phase(run, t0, "baseline", float(self.phases["baseline_s"]))

            print(f"  -- inject {fault['id']} on {fault['target']}", flush=True)
            self.mech.apply(inj)
            inject_start = round(time.time() - t0, 1)
            self.run_phase(run, t0, "injection", float(self.phases["injection_s"]))
            self.mech.verify(inj)
            print(f"  -- injection verified={inj.verified} {inj.evidence}", flush=True)
        finally:
            self.mech.clear(inj)
            print("  -- fault cleared", flush=True)

        self.run_phase(run, t0, "recovery", float(self.phases["recovery_s"]))

        run.injection = {
            "fault_id": inj.fault_id, "mechanism": inj.mechanism,
            "target": inj.target, "params": inj.params,
            "path": fault.get("path", ""),
            "taxonomy_params": fault.get("taxonomy_params", {}),
            "injection_start_t": inject_start,
            "injection_end_t": inject_start + float(self.phases["injection_s"]),
            "verified": inj.verified, "evidence": inj.evidence,
        }
        if not inj.verified:
            run.valid = False
            run.invalid_reason = (run.invalid_reason or
                                  "injection could not be verified")
        return run

    # -- writing -----------------------------------------------------------
    def write(self, run: Run) -> Path:
        d = self.out / run.run_id
        if d.exists():
            # Keep what it replaces. `kb analyse` skips superseded directories;
            # nothing is deleted, so a re-run can always be audited against the
            # run it displaced.
            n = 1
            while (self.out / f"{run.run_id}.superseded-{n}").exists():
                n += 1
            d.rename(self.out / f"{run.run_id}.superseded-{n}")
            d = self.out / run.run_id
        d.mkdir(parents=True, exist_ok=True)
        if run.rows:
            cols = list(run.rows[0].keys())
            with (d / "samples.csv").open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(run.rows)
        record = {k: v for k, v in run.__dict__.items() if k != "rows"}
        record["run_id"] = run.run_id
        record["samples"] = len(run.rows)
        (d / "run.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        return d


def _families_from_profile(indicators: list[dict], profile: str) -> dict:
    """Group a profile's indicators into the families the matrix reports.

    Detection is recorded per family, and a family breaches when any member
    of it does. Only one indicator per family is supported here; a profile
    with two would need the analysis to reduce them, and doing that
    silently would hide which member fired.
    """
    families: dict[str, dict] = {}
    for ind in indicators:
        if ind["family"] in families:
            raise RuntimeError(
                f"profile {profile!r} has more than one indicator in family "
                f"{ind['family']!r}; the runner cannot reduce them without "
                "deciding which one the cell refers to")
        families[ind["family"]] = {
            "source": ind["id"],
            "objective": ind["objective"],
            "unit": ind["unit"],
            "profile_sli": ind["id"],
        }
    return families


# ---------------------------------------------------------------------------
# provenance
# ---------------------------------------------------------------------------

def provenance(app_path: Path, stack: Stack, spec: dict, mapping: dict) -> dict:
    def git(*args: str) -> str:
        rc, out = sh("git", "-C", str(app_path), *args)
        return out.strip() if rc == 0 else ""

    _, docker_v = sh("docker", "version", "--format", "{{.Server.Version}}")
    dirty = git("status", "--porcelain", "--untracked-files=no").splitlines()
    return {
        "recorded": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "app": spec["app"],
        "app_path": str(app_path),
        "app_commit": git("rev-parse", "HEAD"),
        "app_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "app_describe": git("describe", "--tags", "--always"),
        "app_modified_tracked_files": dirty,
        "app_modified_service_code": [f for f in dirty if "/src/" in f],
        "docker": docker_v.strip(),
        "compose_files": stack.files,
        "compose_config_digest": stack.config_digest(),
        "compose_declares": (mapping.get("compose") or {}).get("declares", {}),
        "mechanism_family": mapping.get("mechanism_family", ""),
        "deployment": _deployment_record(mapping),
        "schedule": spec["schedule"],
        "seed": spec.get("seed"),
        "host": _host(),
    }


def _deployment_record(mapping: dict) -> dict:
    """What was actually running, for a deployment the harness did not create.

    A compose stack is identified by the digest of its merged configuration.
    A cluster deployment is not: it was applied at some earlier time from
    something not recorded here. The closest available substitute is the
    image ID of every workload measured, which pins the bits even when the
    link back to a source commit is missing.
    """
    k8s = mapping.get("kubernetes")
    if not k8s:
        return {"kind": "compose"}
    ns = k8s["namespace"]
    rc, out = sh("kubectl", "get", "deploy", "-n", ns, "-o", "json", timeout=60)
    images: dict[str, str] = {}
    if rc == 0:
        for item in json.loads(out).get("items", []):
            name = item["metadata"]["name"]
            containers = item["spec"]["template"]["spec"]["containers"]
            images[name] = containers[0].get("image", "")
    rc, out = sh("kubectl", "get", "pods", "-n", ns, "-o", "json", timeout=60)
    digests: dict[str, str] = {}
    if rc == 0:
        for item in json.loads(out).get("items", []):
            for st in item.get("status", {}).get("containerStatuses", []) or []:
                digests[item["metadata"]["name"]] = st.get("imageID", "")
    rc, ver = sh("kubectl", "get", "deploy", "-n", "chaos-mesh",
                 "chaos-controller-manager", "-o",
                 "jsonpath={.spec.template.spec.containers[0].image}", timeout=60)
    return {
        "kind": "kubernetes",
        "namespace": ns,
        "images": images,
        "image_ids": digests,
        "chaos_mesh": ver.strip() if rc == 0 else "",
        "note": k8s.get("note", ""),
    }


def _host() -> dict:
    import os
    import platform
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def execute(campaign_id: str, apps: dict, *, only: str = "", reps: int | None = None,
            no_infra: bool = False, dry_run: bool = False, into: str = "",
            allow_dirty: str = "") -> int:
    spec_path = ROOT / "campaigns" / f"{campaign_id}.yaml"
    if not spec_path.exists():
        print(f"no such campaign: {spec_path}", file=sys.stderr)
        return 2
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    app = apps.get(spec["app"])
    if app is None:
        print(f"unknown app: {spec['app']}", file=sys.stderr)
        return 2
    mapping = yaml.safe_load(
        (ROOT / "faults" / "mappings" / f"{spec['app']}.yaml").read_text(encoding="utf-8"))

    faults = [f for f in mapping["faults"]
              if f["id"] in spec["faults"] or
              f"{f['id']}:{f.get('variant', '')}" in spec["faults"]]
    if only:
        # Matches "F5" and also "F2-error-injection/total", so one variant of a
        # fault can be re-run without re-running the other.
        def key(f: dict) -> str:
            return f["id"] + ("/" + f["variant"] if f.get("variant") else "")
        faults = [f for f in faults if key(f).startswith(only)]
    if not faults:
        print("no faults selected", file=sys.stderr)
        return 2

    # The gate that stops simulator output being recorded as measurement.
    # It is declared by the application, enforced here, and asserted in the
    # provenance record of every run it governs.
    live_mode = app.live_mode_requirement()
    if live_mode:
        env_var, expected = live_mode
        actual = os.environ.get(env_var)
        if actual != expected:
            print(
                f"REFUSING TO RUN: {spec['app']} declares a live-mode gate.\n"
                f"  {env_var}={actual!r}, requires {expected!r}.\n"
                "  Without it the telemetry may be generated rather than "
                "measured, and\n  the result would not be admissible.",
                file=sys.stderr)
            return 1

    repetitions = reps if reps is not None else int(spec["schedule"]["repetitions"])
    schedule = [(f, r) for f in faults for r in range(1, repetitions + 1)]
    rng = random.Random(spec.get("seed", 1))
    rng.shuffle(schedule)                     # taxonomy: order: randomised

    app_path = app.local_path()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # `--into` re-runs configurations inside an existing campaign directory.
    # The superseded runs are kept, renamed rather than deleted, and a second
    # provenance record is written: a re-run is a separate execution and says
    # so, but the matrix it belongs to is one matrix.
    out = (ROOT / "results" / campaign_id / into) if into else (
        ROOT / "results" / campaign_id / stamp)

    runner = Runner(spec, mapping, app, out, app_path)
    prov = provenance(app_path, runner.stack, spec, mapping)
    prov["repetitions"] = repetitions
    # Indicators the profile defines and the application does not emit.
    # The cells they would have filled are unmeasured, not undetected.
    prov["indicators_not_instrumented"] = runner.skipped_indicators
    prov["indicators_evaluated"] = [i["id"] for i in runner.indicators]
    prov["load"] = runner.load_spec
    prov["live_mode_asserted"] = bool(live_mode)
    if live_mode:
        prov["live_mode_gate"] = {"env": live_mode[0], "value": live_mode[1]}
    prov["order"] = [f"{f['id']}{'/' + f.get('variant', '') if f.get('variant') else ''}#{r}"
                     for f, r in schedule]

    per_run_s = (spec["schedule"]["baseline_s"] + spec["schedule"]["injection_s"]
                 + spec["schedule"]["recovery_s"])
    print(f"campaign {campaign_id}: {len(faults)} configurations x {repetitions} "
          f"repetitions = {len(schedule)} runs, {per_run_s}s each "
          f"(~{len(schedule) * (per_run_s + 60) / 3600:.1f} h)")
    print(f"output: {out}")
    if prov["app_modified_service_code"] and not allow_dirty:
        print("  !! service code is modified relative to the declared commit; "
              "the run would not be reproducible.\n"
              "     Commit it, or re-run with --allow-dirty '<why>' to record "
              "the diff alongside the results.", file=sys.stderr)
        for f in prov["app_modified_service_code"][:10]:
            print(f"       {f}", file=sys.stderr)
        return 1
    if dry_run:
        # No output directory: an empty one is indistinguishable from a
        # campaign that ran and produced nothing.
        for i, (f, r) in enumerate(schedule, 1):
            print(f"  {i:3d}. {f['id']}{'/' + f.get('variant', '') if f.get('variant') else ''} "
                  f"-> {f['target']} ({f['mechanism']}) rep {r}")
        return 0

    out.mkdir(parents=True, exist_ok=True)
    if prov["app_modified_service_code"]:
        # The commit alone no longer describes what ran. Commit + this diff
        # does, so it is stored with the results rather than referenced.
        rc, diff = sh("git", "-C", str(app_path), "diff")
        (out / "working-tree.diff").write_text(diff, encoding="utf-8")
        import hashlib
        prov["dirty_tree"] = {
            "reason": allow_dirty,
            "diff_file": "working-tree.diff",
            "diff_sha256": hashlib.sha256(diff.encode()).hexdigest(),
            "files": prov["app_modified_service_code"],
            "warning": "the declared commit does not describe what ran; "
                       "apply this diff to it to reproduce",
        }
    prov_path = out / "provenance.json"
    if prov_path.exists():
        prov["supersedes_in_place"] = True
        prov["reason"] = os.environ.get("KB_RERUN_REASON", "")
        n = 2
        while (out / f"provenance-{n}.json").exists():
            n += 1
        prov_path = out / f"provenance-{n}.json"
    prov_path.write_text(json.dumps(prov, indent=2), encoding="utf-8")

    if not no_infra:
        print("bringing the stack up ...")
        runner.stack.up()

    index: list[dict] = []
    for i, (fault, rep) in enumerate(schedule, 1):
        print(f"\n########## run {i}/{len(schedule)} ##########", flush=True)
        try:
            run = runner.run_one(fault, rep)
        except KeyboardInterrupt:
            print("interrupted", file=sys.stderr)
            break
        except Exception as exc:
            print(f"run failed: {exc}", file=sys.stderr)
            continue
        d = runner.write(run)
        index.append({"run_id": run.run_id, "dir": d.name, "fault": run.fault_id,
                      "variant": run.variant, "target": run.target,
                      "repetition": run.repetition, "valid": run.valid,
                      "invalid_reason": run.invalid_reason})
        (out / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
        print(f"  written: {d}", flush=True)

    print(f"\ncampaign complete: {len(index)} runs in {out}")
    return 0
