"""Reading indicators off a running application.

The harness's contract with an application is "emit OpenTelemetry"; in practice
a Spring/Micrometer service publishes the OTel semantic conventions under
Micrometer's own names, so the exposition-format names and label keys are
declared per application in `faults/mappings/<app>.yaml` rather than assumed
here. Nothing in this module knows what an application does.

Two lessons from earlier runs are enforced in code rather than left to the
reader (see `docs/campaign-log.md`, runs 001 and 002):

1. **Absent is not flat.** A series that was never collected must never be
   reported as an indicator that did not move. `no_data` is a distinct state
   from `breached=False`, and it propagates all the way to the matrix.

2. **A percentile over cumulative buckets cannot rise inside a window.**
   Histogram buckets are cumulative from process start, so a percentile
   computed over them is damped by history. Every percentile used for a verdict
   is computed over the DELTA in bucket counts between consecutive scrapes,
   which is the histogram of the requests served in that interval alone. The
   lifetime figure is retained alongside it for contrast only.
"""

from __future__ import annotations

import pathlib
import re
import urllib.request

Sample = tuple[str, dict[str, str], float]

_LINE = re.compile(r"^(?P<name>[a-zA-Z_:][\w:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>.+)$")
_LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def parse_exposition(text: str) -> list[Sample]:
    """(name, labels, value) per sample. Comments dropped; NaN dropped.

    Micrometer publishes NaN for quantiles it has no data for, and a NaN that
    silently becomes 0.0 is how a missing measurement turns into a result.
    """
    out: list[Sample] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line)
        if not m:
            continue
        try:
            value = float(m.group("value").split()[0])
        except ValueError:
            continue
        if value != value:
            continue
        labels = dict(_LABEL.findall(m.group("labels") or ""))
        out.append((m.group("name"), labels, value))
    return out


def scrape(url: str, timeout: float = 5.0) -> list[Sample]:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return parse_exposition(r.read().decode("utf-8", errors="replace"))


def total(samples: list[Sample], name: str) -> float:
    """Sum one metric across every label combination present."""
    return sum(v for n, _, v in samples if n == name)


# -- latency ----------------------------------------------------------------

def histogram(samples: list[Sample], bucket_metric: str, count_metric: str,
              uri_contains: str) -> tuple[dict[float, float], float]:
    """Cumulative buckets and request count for one endpoint.

    One endpoint is several time series, not one: Micrometer splits the
    histogram by status, outcome and exception type, so the moment a request
    fails the endpoint acquires a second and third series. Buckets are
    therefore SUMMED across label sets, exactly as the count is. Assigning
    instead of summing leaves the count describing every series and the buckets
    describing one of them, and a percentile computed from that pair runs off
    the end of the buckets and reports infinity -- which reads as a latency
    breach caused by the errors rather than by any change in latency.
    """
    buckets: dict[float, float] = {}
    count = 0.0
    for n, labels, v in samples:
        if uri_contains and uri_contains not in labels.get("uri", ""):
            continue
        if n == bucket_metric:
            le = labels.get("le", "")
            if le == "+Inf":
                key = float("inf")
            else:
                try:
                    key = float(le)
                except ValueError:
                    continue
            buckets[key] = buckets.get(key, 0.0) + v
        elif n == count_metric:
            count += v
    return buckets, count


def quantile(buckets: dict[float, float], count: float, q: float = 0.99) -> float:
    """Linear interpolation within the containing bucket, in milliseconds.

    The computation Prometheus' histogram_quantile performs, so a figure
    reported here and one read off a dashboard agree.
    """
    if not buckets or count <= 0:
        return float("nan")
    rank = q * count
    prev_le, prev_count = 0.0, 0.0
    for le, cum in sorted(buckets.items()):
        if cum >= rank:
            if le == float("inf"):
                return prev_le * 1000.0
            span = cum - prev_count
            frac = (rank - prev_count) / span if span > 0 else 0.0
            return (prev_le + (le - prev_le) * frac) * 1000.0
        prev_le, prev_count = le, cum
    # Fell off the end: the count and the buckets disagree, so no percentile
    # can be computed from them. Absent, not infinite -- an infinity here would
    # be read as an enormous latency and would breach every objective.
    return float("nan")


def windowed_quantile(prev: tuple[dict[float, float], float] | None,
                      cur: tuple[dict[float, float], float],
                      q: float = 0.99) -> float:
    """Percentile over the requests served between two scrapes only."""
    if prev is None:
        return float("nan")
    delta_count = cur[1] - prev[1]
    if delta_count <= 0:
        return float("nan")
    delta = {le: cur[0].get(le, 0.0) - prev[0].get(le, 0.0) for le in cur[0]}
    return quantile(delta, delta_count, q)


# -- one tick ---------------------------------------------------------------

class EntryProbe:
    """Scrapes one service's exposition endpoint and keeps the previous state.

    Stateful by necessity: a windowed percentile and every counter delta are
    defined against the previous scrape, and a probe that forgets it produces
    lifetime figures that cannot move.
    """

    def __init__(self, metrics: dict) -> None:
        self.url: str = metrics["url"]
        self.uri_contains: str = metrics.get("uri_contains", "")
        self.bucket_metric: str = metrics["latency_bucket"]
        self.count_metric: str = metrics["request_count"]
        self.error_prefix: str = metrics.get("error_status_prefix", "5")
        self.counters: list[str] = list(metrics.get("counters", []))
        self.gauges: list[str] = list(metrics.get("gauges", []))
        self._prev: tuple[dict[float, float], float] | None = None

    def reset_window(self) -> None:
        """Forget the previous scrape.

        Called when a gap in sampling makes the next delta span an unknown
        interval -- a percentile over that delta would be attributed to the
        wrong window.
        """
        self._prev = None

    def _http_counts(self, samples: list[Sample]) -> tuple[float, float]:
        req = err = 0.0
        for n, labels, v in samples:
            if n != self.count_metric:
                continue
            if self.uri_contains and self.uri_contains not in labels.get("uri", ""):
                continue
            req += v
            status = labels.get("status", "")
            if status.startswith(self.error_prefix) or labels.get("outcome") == "SERVER_ERROR":
                err += v
        return req, err

    def read(self) -> dict:
        samples = scrape(self.url)
        cur = histogram(samples, self.bucket_metric, self.count_metric,
                        self.uri_contains)
        windowed = windowed_quantile(self._prev, cur)
        self._prev = cur
        req, err = self._http_counts(samples)
        out = {
            "p99_windowed_ms": windowed,
            "p99_lifetime_ms": quantile(*cur),
            "requests": req,
            "errors_5xx": err,
        }
        for c in self.counters:
            out[c] = total(samples, c)
        for g in self.gauges:
            out[g] = total(samples, g)
        return out


# -- reading a profile straight out of Prometheus ---------------------------

class PromProbe:
    """Evaluates the indicator profile's own PromQL against Prometheus.

    Where an application publishes the OpenTelemetry semantic conventions
    under their own names, the queries in `slis/*.yaml` run unmodified and this
    probe is preferable to scraping an exposition endpoint: the numbers in the
    results are produced by the same expressions the paper prints, rather than
    by a reimplementation of them that has to be trusted separately.

    One consequence has to be reported with any time-to-detect derived from it.
    The profile's queries carry their own rate windows -- `rate(...[1m])` --
    so an indicator cannot respond to a fault faster than that window allows,
    whatever the sampling interval. The window is a property of the declared
    indicator, not of this probe, and it bounds detection times from below.
    """

    def __init__(self, base_url: str, indicators: list[dict]) -> None:
        self.base_url = base_url.rstrip("/")
        self.indicators = indicators

    def reset_window(self) -> None:
        """No client-side state: each query is evaluated by Prometheus."""

    def instant(self, query: str, timeout: float = 10.0) -> float:
        import json
        import urllib.parse
        url = (f"{self.base_url}/api/v1/query?"
               + urllib.parse.urlencode({"query": " ".join(query.split())}))
        with urllib.request.urlopen(url, timeout=timeout) as r:
            payload = json.loads(r.read())
        if payload.get("status") != "success":
            raise RuntimeError(f"prometheus: {payload.get('error', 'query failed')}")
        result = payload["data"]["result"]
        if not result:
            # No series matched. Absent, not zero: an indicator with no data is
            # not an indicator reading zero.
            return float("nan")
        try:
            return float(result[0]["value"][1])
        except (KeyError, IndexError, ValueError):
            return float("nan")

    def read(self) -> dict:
        out: dict[str, float] = {}
        for ind in self.indicators:
            try:
                out[ind["id"]] = self.instant(ind["query"])
            except Exception:
                out[ind["id"]] = float("nan")
        return out


def _rewrite(query: str, rewrites: list | None) -> str:
    """Apply declared textual substitutions to a profile query."""
    for pair in rewrites or []:
        query = query.replace(pair["from"], pair["to"])
    return query


def profile_indicators(profile: dict, entry_service: str,
                       profiles_dir=None,
                       query_rewrites: list | None = None) -> list[dict]:
    """Turn an SLI profile into evaluable indicators.

    Three things happen here, and each of them is a statement about what a
    matrix cell means:

    * **Inheritance is resolved.** Every context profile carries the latency
      and error families unchanged from the interactive one, which is what
      makes the comparison between row groups like-for-like. They are read from
      the parent rather than restated, so they cannot drift apart.
    * **Indicators the application does not emit are skipped**, not evaluated
      to NaN. `status: to-be-instrumented` means the query is written and
      nothing answers it; a cell covering such a family is unmeasured, and
      saying so is different from saying the family did not detect anything.
      They are returned separately so a run can record which they were.
    * **An indicator with no objective yields to one that has an objective in
      the same family.** A quantity carried for context cannot detect, so it
      must not displace the member of its family that can.

    `$entry_service` is the only substitution the profiles use. Anything else an
    application needs is declared as an explicit `query_rewrites` pair in its
    fault mapping and recorded in the run, because a query that has been
    changed and a query that has not are different instruments and the
    difference has to be visible.
    """
    import yaml

    if profiles_dir is None:
        profiles_dir = pathlib.Path(__file__).resolve().parents[2] / "slis"

    slis: list[dict] = []
    parent = profile.get("inherits")
    if parent:
        text = (pathlib.Path(profiles_dir) / f"{parent}.yaml").read_text(
            encoding="utf-8")
        slis.extend(yaml.safe_load(text).get("slis", []))
    slis.extend(profile.get("slis", []))

    live: list[dict] = []
    skipped: list[dict] = []
    for sli in slis:
        if sli.get("source", "prometheus") != "prometheus":
            continue
        record = {
            "id": sli["id"],
            "family": sli["family"],
            "query": _rewrite(sli["query"].replace("$entry_service", entry_service),
                              query_rewrites),
            "objective": sli.get("objective"),
            "unit": sli.get("unit", ""),
            "status": sli.get("status", "instrumented"),
        }
        if record["status"] == "to-be-instrumented":
            skipped.append(record)
            continue
        live.append(record)

    chosen: dict[str, dict] = {}
    for ind in live:
        current = chosen.get(ind["family"])
        if current is None:
            chosen[ind["family"]] = ind
        elif current["objective"] is None and ind["objective"] is not None:
            chosen[ind["family"]] = ind
        elif ind["objective"] is not None and current["objective"] is not None:
            raise RuntimeError(
                f"family {ind['family']!r} has two indicators with objectives "
                f"({current['id']} and {ind['id']}); the runner cannot decide "
                "which one a cell refers to")

    out = list(chosen.values())
    for ind in out:
        ind["skipped_siblings"] = [s["id"] for s in skipped
                                   if s["family"] == ind["family"]]
    # Families that exist in the profile but have no evaluable member at all.
    for s in skipped:
        if s["family"] not in chosen:
            out.append({**s, "query": "", "evaluable": False})
    return [i for i in out if i.get("evaluable", True)], [s["id"] for s in skipped]
