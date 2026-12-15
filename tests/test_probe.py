"""Percentile estimation from Prometheus exposition.

These are guardrails against the three ways this estimator has produced, or
came within one run of producing, a wrong number in a results table. Each test
corresponds to an entry in `docs/campaign-log.md`.
"""

from __future__ import annotations

import math

from kairosbench.probe import histogram, parse_exposition, quantile, windowed_quantile

BUCKETS = ("0.05", "0.1", "0.5", "1.0", "+Inf")


def exposition(*series: tuple[dict[str, str], list[float], float]) -> str:
    """Render label sets as Micrometer would: one histogram per label set."""
    lines = []
    for labels, cumulative, count in series:
        tags = ",".join(f'{k}="{v}"' for k, v in labels.items())
        for le, value in zip(BUCKETS, cumulative):
            lines.append(
                f'http_server_requests_seconds_bucket{{{tags},le="{le}"}} {value}')
        lines.append(f"http_server_requests_seconds_count{{{tags}}} {count}")
    return "\n".join(lines)


def read(text: str) -> tuple[dict[float, float], float]:
    return histogram(parse_exposition(text),
                     "http_server_requests_seconds_bucket",
                     "http_server_requests_seconds_count", "evaluate")


def test_buckets_are_summed_across_label_sets() -> None:
    """Run 004: one endpoint is several series once a request fails.

    Micrometer splits the histogram by status, outcome and exception. Taking
    the count from every series and the buckets from one of them makes the
    percentile run off the end of its buckets, and the estimator then reported
    infinity -- which reads as a latency breach caused by the errors rather
    than by any change in latency.
    """
    text = exposition(
        ({"uri": "/api/v1/transactions/evaluate", "status": "201"},
         [0, 90, 100, 100, 100], 100),
        ({"uri": "/api/v1/transactions/evaluate", "status": "500",
          "exception": "CannotCreateTransactionException"},
         [0, 0, 0, 10, 10], 10),
    )
    buckets, count = read(text)
    assert count == 110
    assert buckets[float("inf")] == 110, "buckets must cover the same population as the count"
    assert math.isfinite(quantile(buckets, count))


def test_inconsistent_inputs_are_absent_not_infinite() -> None:
    """A percentile that cannot be computed must not be a very large number.

    An infinity breaches every objective it is compared against, so an
    estimator that cannot answer has to say so.
    """
    buckets = {0.05: 1.0, float("inf"): 1.0}
    assert math.isnan(quantile(buckets, count=50.0))


def test_windowed_percentile_is_undamped_by_history() -> None:
    """Run 002: cumulative buckets cannot rise inside an injection window.

    The lifetime figure is diluted by every request since process start. The
    windowed one is computed over the delta between two scrapes and moves with
    the interval it describes.
    """
    before = read(exposition(
        ({"uri": "/evaluate", "status": "200"}, [0, 1000, 1000, 1000, 1000], 1000)))
    after = read(exposition(
        ({"uri": "/evaluate", "status": "200"}, [0, 1000, 1000, 1010, 1010], 1010)))

    lifetime = quantile(*after)
    windowed = windowed_quantile(before, after)
    assert lifetime < 200, "lifetime percentile stays low: it is mostly history"
    assert windowed > 500, "windowed percentile follows the ten slow requests"


def test_no_traffic_in_the_window_is_absent_not_zero() -> None:
    """An interval that served nothing is not an interval that was fast."""
    same = read(exposition(
        ({"uri": "/evaluate", "status": "200"}, [0, 10, 10, 10, 10], 10)))
    assert math.isnan(windowed_quantile(same, same))


def test_nan_samples_are_dropped_not_read_as_zero() -> None:
    """Run 001: Micrometer publishes NaN for quantiles it has no data for."""
    samples = parse_exposition(
        'http_server_requests_seconds{quantile="0.99",uri="/evaluate"} NaN\n'
        'http_server_requests_seconds_count{uri="/evaluate"} 3'
    )
    assert [name for name, _, _ in samples] == ["http_server_requests_seconds_count"]
