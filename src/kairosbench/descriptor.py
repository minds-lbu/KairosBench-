"""Load and validate application descriptors from `apps/*.yaml`.

The descriptor is the entire interface between the harness and an application.
If something cannot be expressed here or read from telemetry, the harness does
not get to know it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REGIMES = {"interactive", "transactional", "regulatory", "streaming", "mixed"}
AI_CLASSES = {"A0", "A1", "A2", "A3", "A4"}


class DescriptorError(ValueError):
    """A descriptor is malformed or internally inconsistent."""


@dataclass
class RequestClass:
    id: str
    ai_class: str
    method: str
    path: str
    port: int
    body: str | None = None
    comparable_to: str | None = None
    report_as: str | None = None
    # TraceQL that selects this class's traces. Declared per class because the
    # root span's name is a property of the application's instrumentation, not
    # something the harness can infer from a URL.
    trace_query: str | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if self.ai_class not in AI_CLASSES:
            raise DescriptorError(
                f"request class {self.id}: unknown ai_class {self.ai_class!r}"
            )
        # An A2 class has no non-AI equivalent by definition, so comparing it
        # against a baseline is a category error. Catch it here rather than
        # discovering it in the results.
        if self.ai_class == "A2" and self.comparable_to:
            raise DescriptorError(
                f"request class {self.id}: A2 (augmentation) is net-new capability "
                "and has no baseline -- it must be reported as marginal cost, not "
                "compared against a non-AI class. Use A3 for replacement."
            )


@dataclass
class AppDescriptor:
    id: str
    name: str
    repo: str
    regime: str
    ai_class: list[str]
    backends: dict[str, str]
    request_classes: list[RequestClass]
    raw: dict[str, Any]

    @property
    def is_control(self) -> bool:
        """True for the third-party control application."""
        return self.raw.get("role") == "control"

    def local_path(self, root: Path | None = None) -> Path:
        """Where this application is checked out.

        The applications are separate repositories referenced by URL, not
        vendored here, so the harness needs to be told where they are. Default
        is a sibling directory; KB_APPS_DIR overrides the parent for a
        different layout.
        """
        declared = self.raw.get("local_path", f"../{self.id}")
        base = Path(root) if root else Path(__file__).resolve().parents[2]
        if override := os.environ.get("KB_APPS_DIR"):
            return (Path(override) / Path(declared).name).resolve()
        return (base / declared).resolve()

    def expected_commit(self) -> str:
        """Commit the descriptor says results were produced from.

        Empty if undeclared. A submodule recorded this implicitly; with a plain
        repository link it is declared, and unverified until `kb verify` runs.
        """
        return str(self.raw.get("commit", "") or "")

    @property
    def ref(self) -> str:
        """Branch or tag the commit is expected to sit on."""
        return str(self.raw.get("ref", "") or "")

    @property
    def sli_profile(self) -> str:
        return self.raw.get("slis", {}).get("profile", self.regime)

    def live_mode_requirement(self) -> tuple[str, str] | None:
        """Env var and value this app must be run with, if it declares one.

        TraceFlix declares TF_LIVE=1 so that simulator output can never be
        recorded as a measured result.
        """
        check = self.raw.get("verify", {}).get("live_mode_check")
        if not check:
            return None
        return check["env"], str(check["must_equal"])


def load(path: str | Path) -> AppDescriptor:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))

    regime = data.get("regime")
    if regime not in REGIMES:
        raise DescriptorError(f"{path}: unknown regime {regime!r}")

    unknown = set(data.get("ai_class", [])) - AI_CLASSES
    if unknown:
        raise DescriptorError(f"{path}: unknown ai_class values {sorted(unknown)}")

    return AppDescriptor(
        id=data["id"],
        name=data["name"],
        repo=data["repo"],
        regime=regime,
        ai_class=data.get("ai_class", []),
        backends=data.get("backends", {}),
        request_classes=[
            RequestClass(
                id=rc["id"],
                ai_class=rc["ai_class"],
                method=rc["method"],
                path=rc["path"],
                port=rc["port"],
                body=rc.get("body"),
                comparable_to=rc.get("comparable_to"),
                report_as=rc.get("report_as"),
                trace_query=rc.get("trace_query"),
                note=rc.get("note"),
            )
            for rc in data.get("request_classes", [])
            if isinstance(rc, dict) and "id" in rc
        ],
        raw=data,
    )


def load_all(apps_dir: str | Path = "apps") -> dict[str, AppDescriptor]:
    """Load every descriptor in `apps/`, keyed by app id."""
    out: dict[str, AppDescriptor] = {}
    for p in sorted(Path(apps_dir).glob("*.yaml")):
        d = load(p)
        out[d.id] = d
    return out
