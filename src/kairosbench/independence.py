"""Independent-lineage statistic (paper section 3.2).

Turns the external-validity claim into a measurement instead of an assertion.

The claim: because the three suite members were built independently on
different stacks, a finding that replicates across all three is
implementation-independent -- something a suite whose applications share one
repository, one tracer and one RPC framework cannot establish.

Rather than asserting that, compute pairwise Jaccard overlap of declared
dependencies across the applications and report it as an absolute. No benchmark
suite in the literature reports this statistic for its own applications, so
there is no published comparison point; running this collector over a
single-repository suite would supply one.

    J(A, B) = |deps(A) & deps(B)| / |deps(A) | deps(B)|

Reported per artefact kind (Maven, pip, base images) and pooled.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path


def maven_deps(root: Path) -> set[str]:
    """groupId:artifactId pairs from every pom.xml."""
    deps: set[str] = set()
    for pom in root.rglob("pom.xml"):
        text = pom.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(
            r"<dependency>(.*?)</dependency>", text, re.S
        ):
            block = m.group(1)
            g = re.search(r"<groupId>(.*?)</groupId>", block)
            a = re.search(r"<artifactId>(.*?)</artifactId>", block)
            if g and a:
                deps.add(f"{g.group(1).strip()}:{a.group(1).strip()}")
    return deps


def pip_deps(root: Path) -> set[str]:
    """Distribution names from every requirements*.txt, version stripped."""
    deps: set[str] = set()
    for req in root.rglob("requirements*.txt"):
        if ".venv" in req.parts or "node_modules" in req.parts:
            continue
        for line in req.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-")):
                continue
            name = re.split(r"[=<>!~\[; ]", line, maxsplit=1)[0].strip().lower()
            if name:
                deps.add(name)
    return deps


def base_images(root: Path) -> set[str]:
    """Base images from every Dockerfile, tag stripped."""
    imgs: set[str] = set()
    for df in root.rglob("Dockerfile*"):
        if ".venv" in df.parts or "node_modules" in df.parts:
            continue
        for line in df.read_text(encoding="utf-8", errors="ignore").splitlines():
            if m := re.match(r"\s*FROM\s+([^\s]+)", line, re.I):
                imgs.add(m.group(1).split(":")[0].lower())
    return imgs


COLLECTORS = {"maven": maven_deps, "pip": pip_deps, "images": base_images}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def report(root: Path) -> int:
    """Print the pairwise overlap table. Returns a process exit code."""
    # The applications are separate repositories referenced by URL, so their
    # location comes from each descriptor's `local_path` (sibling directories
    # by default, or KB_APPS_DIR).
    from .descriptor import load_all

    resolved: dict[str, Path] = {}
    for app in load_all(root / "apps").values():
        if app.is_control:
            continue  # third-party; not part of the independence claim
        path = app.local_path(root)
        if path.exists() and any(path.iterdir()):
            resolved[app.id] = path

    if len(resolved) < 2:
        print("Need at least two applications checked out beside this repository.\n"
              "Clone them (see `kb apps` for the URLs), or point KB_APPS_DIR at\n"
              "wherever they live:\n")
        for app in load_all(root / "apps").values():
            if not app.is_control and not app.local_path(root).exists():
                print(f"  git clone {app.repo} {app.local_path(root)}")
        return 1

    print(f"Collected from: {', '.join(resolved)}\n")

    profiles: dict[str, dict[str, set[str]]] = {}
    for name, path in resolved.items():
        profiles[name] = {k: fn(path) for k, fn in COLLECTORS.items()}
        sizes = ", ".join(f"{k}={len(v)}" for k, v in profiles[name].items())
        print(f"  {name:<22} {sizes}")

    print(f"\n{'PAIR':<45} {'MAVEN':>8} {'PIP':>8} {'IMAGES':>8} {'POOLED':>8}")
    print("-" * 81)
    for a, b in itertools.combinations(sorted(resolved), 2):
        row = [jaccard(profiles[a][k], profiles[b][k]) for k in COLLECTORS]
        pooled = jaccard(
            set().union(*profiles[a].values()), set().union(*profiles[b].values())
        )
        cells = "".join(f"{v:>8.3f}" for v in row)
        print(f"{a + ' <-> ' + b:<45}{cells}{pooled:>8.3f}")

    print(
        "\nInterpretation: low values support the independent-lineage claim.\n"
        "No published suite reports this statistic for its own applications, so\n"
        "these are absolutes rather than a comparison. Running this collector\n"
        "over a single-repository suite would supply the comparison point."
    )
    return 0
