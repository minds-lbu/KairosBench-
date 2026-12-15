"""Product-of-experts fusion, precision share and the conflict test."""
import numpy as np
import pytest
from perception.fusion import conflict, poe, precision_share


def gaussians(mus, variances):
    mu = np.array(mus, dtype=np.float64)[None]            # (1, M, d)
    logvar = np.log(np.array(variances, dtype=np.float64))[None]
    return mu, logvar


def test_two_identical_experts_halve_the_variance_with_the_prior():
    mu, lv = gaussians([[2.0], [2.0]], [[1.0], [1.0]])
    m, v = poe(mu, lv, np.ones((1, 2)))
    # precision = 1 (prior) + 1 + 1 = 3 ; mean = (1*2 + 1*2) / 3
    np.testing.assert_allclose(np.exp(v), [[1 / 3]])
    np.testing.assert_allclose(m, [[4 / 3]])


def test_an_absent_modality_drops_out_of_the_product():
    mu, lv = gaussians([[2.0], [100.0]], [[1.0], [0.01]])
    m, _ = poe(mu, lv, np.array([[1.0, 0.0]]))
    np.testing.assert_allclose(m, [[1.0]])                # prior + first expert only


def test_with_every_modality_absent_the_prior_is_returned():
    mu, lv = gaussians([[5.0], [5.0]], [[1.0], [1.0]])
    m, v = poe(mu, lv, np.zeros((1, 2)))
    np.testing.assert_allclose(m, [[0.0]])
    np.testing.assert_allclose(v, [[0.0]])                # log(1)


def test_fusion_is_order_independent():
    mu, lv = gaussians([[1.0, 2.0], [3.0, -1.0], [0.5, 0.5]], [[1.0, 2.0], [0.5, 0.5], [4.0, 1.0]])
    m1, v1 = poe(mu, lv, np.ones((1, 3)))
    perm = [2, 0, 1]
    m2, v2 = poe(mu[:, perm], lv[:, perm], np.ones((1, 3)))
    np.testing.assert_allclose(m1, m2)
    np.testing.assert_allclose(v1, v2)


def test_precision_share_is_each_modalitys_fraction_of_the_evidence():
    mu, lv = gaussians([[0.0], [0.0]], [[1.0], [1 / 3]])  # precisions 1 and 3
    share = precision_share(lv, np.ones((1, 2)))
    np.testing.assert_allclose(share, [[0.25, 0.75]])
    absent = precision_share(lv, np.array([[1.0, 0.0]]))
    np.testing.assert_allclose(absent, [[1.0, 0.0]])


def test_agreeing_experts_do_not_conflict():
    mu, lv = gaussians([[1.0, 1.0], [1.1, 0.9]], [[1.0, 1.0], [1.0, 1.0]])
    d2, flag = conflict(mu, lv, np.ones((1, 2)), threshold=9.21)
    assert not flag[0] and d2[0] < 1.0


def test_confident_disagreeing_experts_conflict():
    """The PoE failure mode: two confident, contradictory experts multiply into a
    confident compromise neither supports. The test is what catches it."""
    mu, lv = gaussians([[3.0, 3.0], [-3.0, -3.0]], [[0.1, 0.1], [0.1, 0.1]])
    d2, flag = conflict(mu, lv, np.ones((1, 2)), threshold=9.21)
    assert flag[0] and d2[0] > 100


def test_an_absent_modality_cannot_conflict():
    mu, lv = gaussians([[3.0], [-3.0]], [[0.1], [0.1]])
    d2, flag = conflict(mu, lv, np.array([[1.0, 0.0]]), threshold=9.21)
    assert not flag[0] and d2[0] == 0.0


@pytest.mark.parametrize("bad", [np.ones((2, 2)), np.ones((1, 3))])
def test_mask_shape_must_match(bad):
    mu, lv = gaussians([[1.0], [1.0]], [[1.0], [1.0]])
    with pytest.raises(ValueError):
        poe(mu, lv, bad)
