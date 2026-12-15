"""The belief codec: a byte budget becomes a quantisation depth — MSG_BUDGET_BYTES made real."""
import numpy as np
import pytest
from perception.codec import bits_for_budget, decode, encode, wire_bytes


def test_the_budget_sets_the_bits_per_value():
    assert bits_for_budget(32, values=32) == 8
    assert bits_for_budget(16, values=32) == 4
    assert bits_for_budget(64, values=32) == 16
    assert bits_for_budget(4, values=32) == 2          # floor: below 2 bits nothing survives
    assert bits_for_budget(None, values=32) == 32      # "raw": float32


def test_round_trip_error_shrinks_with_more_bits():
    rng = np.random.default_rng(0)
    mu, lv = rng.normal(0, 1, 16), rng.normal(-1, 0.5, 16)
    errs = []
    for bits in (2, 4, 8, 16):
        m2, l2 = decode(encode(mu, lv, bits))
        errs.append(np.abs(m2 - mu).max() + np.abs(l2 - lv).max())
    assert errs == sorted(errs, reverse=True)
    m32, l32 = decode(encode(mu, lv, 32))
    np.testing.assert_allclose(m32, mu, atol=1e-6)


def test_wire_size_follows_the_bit_depth():
    assert wire_bytes(16, 8) == 32 + 4          # 32 int8 values + two fp16 scales
    assert wire_bytes(16, 4) == 16 + 4
    assert wire_bytes(16, 32) == 128            # float32, no scales needed


def test_the_payload_is_json_safe_and_self_describing():
    import json
    msg = encode(np.ones(16), np.zeros(16), 4)
    assert msg["bits"] == 4
    json.dumps(msg)
    m, lv = decode(json.loads(json.dumps(msg)))
    assert m.shape == (16,) and lv.shape == (16,)


def test_zero_vectors_survive_quantisation():
    m, lv = decode(encode(np.zeros(16), np.zeros(16), 8))
    assert not m.any() and not lv.any()


@pytest.mark.parametrize("bits", [1, 33])
def test_invalid_depths_are_rejected(bits):
    with pytest.raises(ValueError):
        encode(np.zeros(4), np.zeros(4), bits)
