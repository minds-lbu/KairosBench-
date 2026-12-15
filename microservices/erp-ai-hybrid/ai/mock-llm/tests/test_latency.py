import random

from latency import sample_latency_s


class FixedRng:
    """RNG stub with a constant lognormal base, to isolate the deterministic parts."""
    def lognormvariate(self, mu, sigma):
        return 1.0


def test_generation_delay_adds_tokens_over_rate():
    # base 1.0 + 40 tokens / 40 tps = 2.0s
    assert sample_latency_s(40, p50_ms=800, sigma=0.6, tokens_per_sec=40, rng=FixedRng()) == 2.0


def test_more_tokens_means_more_latency():
    few = sample_latency_s(10, 800, 0.6, 40, rng=FixedRng())
    many = sample_latency_s(80, 800, 0.6, 40, rng=FixedRng())
    assert many > few


def test_chaos_extra_latency_is_added():
    base = sample_latency_s(40, 800, 0.6, 40, extra_latency_ms=0, rng=FixedRng())
    with_chaos = sample_latency_s(40, 800, 0.6, 40, extra_latency_ms=500, rng=FixedRng())
    assert round(with_chaos - base, 6) == 0.5


def test_model_is_reproducible_with_a_seeded_rng():
    a = sample_latency_s(32, 800, 0.6, 40, rng=random.Random(42))
    b = sample_latency_s(32, 800, 0.6, 40, rng=random.Random(42))
    assert a == b
