"""
Calibrated latency model (domain logic, no framework).

Latency = a lognormal base (median = P50) + a per-token generation delay +
any injected chaos latency. The lognormal parameters are the methodology knobs
(sensitivity analysis via env vars); this function is pure and takes an injectable
RNG so the model can be pinned deterministically by tests.
"""
import math
import random


def sample_latency_s(output_tokens: int, p50_ms: float, sigma: float,
                     tokens_per_sec: float, extra_latency_ms: float = 0.0, rng=None) -> float:
    r = rng if rng is not None else random
    mu = math.log(p50_ms / 1000.0)              # lognormal median = e^mu
    base = r.lognormvariate(mu, sigma)
    generation = output_tokens / tokens_per_sec
    return base + generation + extra_latency_ms / 1000.0
