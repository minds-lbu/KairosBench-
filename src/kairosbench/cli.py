"""KairosBench command line.

    kb apps                  list the suite and its design-space coordinates
    kb verify <app>          check backends, provenance and live-mode gates
    kb describe <app>        derive the runtime topology from traces
    kb run <campaign>        execute a campaign matrix
    kb analyse <campaign>    collapse its runs into detection-matrix cells
    kb classes <app>         characterise request classes (topology, tax, cost)
    kb independence          dependency-overlap statistic (paper section 3.2)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from .backends import Loki, Prometheus, Tempo
from .descriptor import AppDescriptor, load_all

ROOT = Path(__file__).resolve().parents[2]


def _git(path: Path, *args: str) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return ""


def _git_sha(path: Path, short: bool = True) -> str:
    return _git(path, "rev-parse", *(["--short"] if short else []), "HEAD")


def _git_describe(path: Path) -> str:
    """Tag if HEAD is exactly on one, else the short SHA."""
    return _git(path, "describe", "--tags", "--always")


def _git_dirty(path: Path) -> bool:
    """Tracked files modified — the declared commit no longer describes what runs."""
    return bool(_git(path, "status", "--porcelain", "--untracked-files=no"))


def _git_untracked(path: Path) -> list[str]:
    """Untracked files. Usually build noise, occasionally a real config change."""
    out = _git(path, "ls-files", "--others", "--exclude-standard")
    return [line for line in out.splitlines() if line.strip()]


def cmd_apps(_: argparse.Namespace) -> int:
    apps = load_all(ROOT / "apps")
    print(f"{'ID':<22} {'REGIME':<15} {'AI':<12} {'ROLE':<8} SERVICES")
    print("-" * 78)
    for app in apps.values():
        svc = app.raw.get("services", {})
        n = sum(len(v) for v in svc.values() if isinstance(v, list)) or "?"
        role = "control" if app.is_control else "suite"
        print(
            f"{app.id:<22} {app.regime:<15} {','.join(app.ai_class):<12} {role:<8} {n}"
        )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    apps = load_all(ROOT / "apps")
    app = apps.get(args.app)
    if app is None:
        print(f"unknown app: {args.app}", file=sys.stderr)
        return 2

    ok = True

    # 1. Backends reachable. A run that cannot read its telemetry is a FAILED
    #    run, not a run with gaps.
    clients = {
        "tempo": Tempo(app.backends.get("tempo", "")),
        "prometheus": Prometheus(app.backends.get("prometheus", "")),
        "loki": Loki(app.backends.get("loki", "")),
    }
    for name, client in clients.items():
        if not app.backends.get(name):
            print(f"  [skip] {name}: not declared")
            continue
        healthy = client.health()
        print(f"  [{'ok' if healthy else 'FAIL'}] {name}: {client.base_url}")
        ok &= healthy

    # 2. Live-mode gate. This is what stops simulator output being recorded as
    #    a measured result -- the single most damaging thing that could happen
    #    to this paper.
    req = app.live_mode_requirement()
    if req:
        env, expected = req
        actual = os.environ.get(env)
        passed = actual == expected
        print(
            f"  [{'ok' if passed else 'FAIL'}] live-mode gate: {env}={actual!r} "
            f"(requires {expected!r})"
        )
        if not passed:
            print(
                f"\n  REFUSING TO RECORD: {app.id} must run with {env}={expected}.\n"
                "  Without it the telemetry is generated, not measured, and the\n"
                "  results are not admissible as benchmark output.",
                file=sys.stderr,
            )
        ok &= passed

    # 3. Provenance. The applications live in their own repositories and are
    #    referenced by URL, not vendored, so nothing records automatically what
    #    state a result came from. The descriptor declares an expected commit
    #    and this checks the local checkout against it. Without the check a
    #    result is attributable to "whatever main happened to be that day",
    #    which is not a reproducible claim.
    path = app.local_path()
    if not path.exists():
        print(f"  [WARN] not checked out: {path}")
        print(f"         clone it:  git clone {app.repo} {path}")
        ok = False
    else:
        actual = _git_sha(path, short=False)
        expected = app.expected_commit()
        head_desc = _git_describe(path) or actual[:8]

        if not expected:
            print(f"  [WARN] provenance: at {head_desc}, but the descriptor "
                  "declares no commit")
            print("         set `commit:` in the descriptor before recording a run")
            ok = False
        elif expected.startswith("TBD"):
            print(f"  [WARN] provenance: at {head_desc}, descriptor commit is "
                  "still a placeholder")
            ok = False
        elif actual.startswith(expected) or expected.startswith(actual):
            print(f"  [ok] provenance: {head_desc}")
        else:
            print(f"  [FAIL] provenance: checked out {actual[:8]}, "
                  f"descriptor declares {expected[:8]}")
            ok = False

        if _git_dirty(path):
            # Modified tracked files mean the declared commit does not
            # describe what would actually run.
            print("  [FAIL] tracked files modified -- the declared commit does "
                  "not describe what would run")
            ok = False

        if untracked := _git_untracked(path):
            # Usually build noise, so this warns rather than fails. But an
            # untracked config or script can change behaviour, so it is shown
            # rather than silently ignored.
            head = ", ".join(untracked[:3])
            more = f" (+{len(untracked) - 3} more)" if len(untracked) > 3 else ""
            print(f"  [warn] untracked files present: {head}{more}")

    print(f"\n{app.id}: {'READY' if ok else 'NOT READY'}")
    return 0 if ok else 1


def cmd_describe(args: argparse.Namespace) -> int:
    """Derive the runtime topology from traces rather than trusting the YAML.

    Useful for the control app, whose service list changes between releases,
    and generally: the runtime call graph routinely differs from the declared
    one, and that divergence is itself reportable.
    """
    apps = load_all(ROOT / "apps")
    app = apps.get(args.app)
    if app is None:
        print(f"unknown app: {args.app}", file=sys.stderr)
        return 2

    tempo = Tempo(app.backends.get("tempo", ""))
    traces = tempo.query("{ }", limit=args.limit)
    services: set[str] = set()
    for t in traces:
        for ss in t.get("spanSets", []):
            for span in ss.get("spans", []):
                for attr in span.get("attributes", []):
                    if attr.get("key") == "service.name":
                        services.add(attr["value"].get("stringValue", ""))

    declared = {
        s
        for group in app.raw.get("services", {}).values()
        if isinstance(group, list)
        for s in group
    }
    print(f"{app.id}: {len(services)} services observed in {len(traces)} traces")
    for s in sorted(services):
        print(f"  {s}")
    if declared:
        if missing := declared - services:
            print(f"\n  declared but never seen: {sorted(missing)}")
        if extra := services - declared:
            print(f"  seen but not declared:   {sorted(extra)}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .campaign import execute

    return execute(
        args.campaign, load_all(ROOT / "apps"),
        only=args.only, reps=args.reps,
        no_infra=args.no_infra, dry_run=args.dry_run, into=args.into,
        allow_dirty=args.allow_dirty,
    )


def cmd_analyse(args: argparse.Namespace) -> int:
    from .analyse import report
    from pathlib import Path as _Path

    return report(args.campaign, _Path(args.results) if args.results else None)


def cmd_classes(args: argparse.Namespace) -> int:
    from datetime import datetime as _dt

    from .classes import characterise

    apps = load_all(ROOT / "apps")
    app = apps.get(args.app)
    if app is None:
        print(f"unknown app: {args.app}", file=sys.stderr)
        return 2

    req = app.live_mode_requirement()
    if req and os.environ.get(req[0]) != req[1]:
        print(f"REFUSING TO RUN: {app.id} requires {req[0]}={req[1]!r}",
              file=sys.stderr)
        return 1

    out = None if args.no_write else (
        ROOT / "results" / "classes" / args.app /
        _dt.now().strftime("%Y%m%d-%H%M%S"))
    try:
        characterise(app, args.only, args.requests, args.warmup, args.traces,
                     args.timeout, out, settle_s=args.trace_delay,
                     label=args.label)
    except Exception as exc:
        print(f"characterisation failed: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_independence(_: argparse.Namespace) -> int:
    from .independence import report

    return report(ROOT)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kb", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("apps", help="list the suite").set_defaults(fn=cmd_apps)

    v = sub.add_parser("verify", help="pre-flight checks for one app")
    v.add_argument("app")
    v.set_defaults(fn=cmd_verify)

    d = sub.add_parser("describe", help="derive topology from traces")
    d.add_argument("app")
    d.add_argument("--limit", type=int, default=200)
    d.set_defaults(fn=cmd_describe)

    r = sub.add_parser("run", help="execute a campaign matrix")
    r.add_argument("campaign", help="name of a file in campaigns/, without .yaml")
    r.add_argument("--only", default="", help="restrict to faults with this id prefix")
    r.add_argument("--reps", type=int, default=None,
                   help="override the campaign's repetition count")
    r.add_argument("--no-infra", action="store_true",
                   help="run against a stack that is already up")
    r.add_argument("--dry-run", action="store_true",
                   help="print the randomised execution order and stop")
    r.add_argument("--allow-dirty", default="", metavar="REASON",
                   help="run with modified service code, recording the diff "
                        "and this reason in the run's provenance")
    r.add_argument("--into", default="",
                   help="re-run into an existing results directory, superseding "
                        "the runs it replaces rather than starting a new matrix")
    r.set_defaults(fn=cmd_run)

    a = sub.add_parser("analyse", help="collapse runs into detection-matrix cells")
    a.add_argument("campaign")
    a.add_argument("--results", default="", help="a specific results directory")
    a.set_defaults(fn=cmd_analyse)

    cl = sub.add_parser("classes",
                        help="characterise request classes: topology, latency, cost")
    cl.add_argument("app")
    cl.add_argument("--only", action="append", default=[],
                    metavar="CLASS_ID", help="restrict to these request classes")
    cl.add_argument("--requests", type=int, default=100)
    cl.add_argument("--warmup", type=int, default=10)
    cl.add_argument("--traces", type=int, default=30,
                    help="how many traces to sample per class")
    cl.add_argument("--timeout", type=float, default=60.0)
    cl.add_argument("--trace-delay", type=float, default=20.0,
                    help="seconds to wait before querying traces, so the "
                         "exporter and ingester have flushed them")
    cl.add_argument("--no-write", action="store_true")
    cl.add_argument("--label", default="",
                    help="what configuration this measurement describes, e.g. "
                         "'telemetry-off'; recorded in the artefact")
    cl.set_defaults(fn=cmd_classes)

    sub.add_parser(
        "independence", help="dependency-overlap statistic (paper section 3.2)"
    ).set_defaults(fn=cmd_independence)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
