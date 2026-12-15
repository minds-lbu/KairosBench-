"""Observability backend clients.

THE ARCHITECTURAL INVARIANT OF THIS PACKAGE
-------------------------------------------
Nothing under `kairosbench/` may import, build, parse or otherwise depend on
application source code. The only contract with an application is:

    "emit OpenTelemetry using the declared semantic conventions"

Everything the harness knows about an application arrives through one of two
channels: its YAML descriptor in `apps/`, or its telemetry read back out of
these backends over HTTP.

This is not fastidiousness. It is what lets the harness run unmodified on the
third-party control application (apps/otel-demo.yaml), and it is what keeps the
three suite members' independent lineage intact -- vendoring a shared harness
library into them would reintroduce exactly the confound that independence
buys. See NEW_PAPER_IDEAS.md section 3.1 and 3.3.
"""

from __future__ import annotations

import abc
from typing import Any


class Backend(abc.ABC):
    """A read-only query interface over one telemetry backend."""

    def __init__(self, base_url: str, timeout_s: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    @abc.abstractmethod
    def health(self) -> bool:
        """True if the backend is reachable and ready to serve queries."""

    @abc.abstractmethod
    def query(self, expr: str, **kwargs: Any) -> Any:
        """Execute a query in this backend's native language."""

    def __repr__(self) -> str:  # pragma: no cover
        return f"{type(self).__name__}({self.base_url})"


class BackendError(RuntimeError):
    """A backend was unreachable or returned an unusable response.

    Never swallowed. A measurement run that could not read its telemetry is a
    failed run, not a run with missing data -- silently degrading here is how
    simulated or partial results end up in a paper.
    """
