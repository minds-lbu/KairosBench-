"""
Gaussian product-of-experts fusion (pure numpy).

Each modality reports a diagonal Gaussian over a shared latent z. Fusing them with an
N(0, I) prior is a sum of natural parameters:

    precision = 1 + Σ_m mask_m · exp(−logvar_m)
    mean      = Σ_m mask_m · exp(−logvar_m) · mu_m / precision

Sums are associative and order-independent, which is what lets fusion run as a tree
(node → shelf → zone) or across Kafka partitions. Consequence worth stating: a
duplicated message counts its modality twice, so de-duplication is a correctness
requirement for fusion, not a bandwidth optimisation.

PoE has one known failure: two confident experts that disagree multiply into a
confident compromise neither supports. ``conflict`` is the guard — a pairwise test of
whether two posteriors are compatible with one latent, escalated rather than fused.
"""
from __future__ import annotations

import numpy as np


def _check(mu: np.ndarray, logvar: np.ndarray, mask: np.ndarray) -> None:
    if mu.shape != logvar.shape or mu.ndim != 3:
        raise ValueError("mu and logvar must both be (B, M, d)")
    if mask.shape != mu.shape[:2]:
        raise ValueError(f"mask must be (B, M) = {mu.shape[:2]}, got {mask.shape}")


def poe(mu: np.ndarray, logvar: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(B, M, d) experts + (B, M) mask → fused (mean, logvar), each (B, d)."""
    _check(mu, logvar, mask)
    prec = np.exp(-logvar) * mask[..., None]
    total = 1.0 + prec.sum(axis=1)
    return (prec * mu).sum(axis=1) / total, -np.log(total)


def precision_share(logvar: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Each present modality's fraction of the summed evidence (prior excluded), averaged
    over latent dimensions — an exact attribution: "the load cell carried 70 %"."""
    prec = np.exp(-logvar) * mask[..., None]
    total = prec.sum(axis=1, keepdims=True)
    share = np.divide(prec, total, out=np.zeros_like(prec), where=total > 0)
    return share.mean(axis=2)


def conflict(mu: np.ndarray, logvar: np.ndarray, mask: np.ndarray,
             threshold: float) -> tuple[np.ndarray, np.ndarray]:
    """Largest pairwise squared Mahalanobis distance between present experts, and
    whether it exceeds ``threshold``. Under agreement d² ~ χ²(d) only if the encoders'
    variances are calibrated; the model card therefore stores an empirical threshold
    (a high quantile of d² on agreeing validation data) instead of trusting χ²."""
    _check(mu, logvar, mask)
    var = np.exp(logvar)
    B, M, _ = mu.shape
    worst = np.zeros(B)
    for i in range(M):
        for j in range(i + 1, M):
            d2 = ((mu[:, i] - mu[:, j]) ** 2 / (var[:, i] + var[:, j])).sum(axis=1)
            both = mask[:, i] * mask[:, j]
            worst = np.maximum(worst, d2 * both)
    return worst, worst > threshold
