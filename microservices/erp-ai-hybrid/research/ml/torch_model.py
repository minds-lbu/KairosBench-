"""
ShelfFusion in torch — the training twin of ``perception.model.ShelfFusionModel``.

Parameter names are identical to the numpy model's, so ``export_params`` is a key copy
and parity is a test, not a hope.

Training-only machinery (absent from the numpy model on purpose):
  * VIB sampling of the fused code (Alemi et al. 2017) and its KL term — β trades
    accuracy against the nats the code carries, which is "minimal representation" made
    measurable.
  * ModDrop (Neverova et al.) over tof/imu, and a separate drop of the temperature gate.
    Weight is never dropped: it is the detector's own stream.
  * Per-expert auxiliary heads (the sub-sampled objective of Wu & Goodman's MVAE): each
    modality's posterior must classify on its own. That is what makes the per-modality
    posteriors comparable, and therefore what gives the conflict test meaning.
"""
from __future__ import annotations

import hashlib

import numpy as np
import torch
import torch.nn as nn

from ml import paths  # noqa: F401
from perception.model import CHANNELS, LOGVAR_CLAMP


def poe(mu: torch.Tensor, logvar: torch.Tensor, mask: torch.Tensor):
    prec = torch.exp(-logvar) * mask[..., None]
    total = 1.0 + prec.sum(dim=1)
    return (prec * mu).sum(dim=1) / total, -torch.log(total)


class Encoder(nn.Module):
    def __init__(self, c_in: int, d: int, width: int, kernel: int, dilations: list[int]):
        super().__init__()
        layers, c = [], c_in
        for dil in dilations:
            layers += [nn.Conv1d(c, width, kernel, padding=dil * (kernel - 1) // 2, dilation=dil), nn.ReLU()]
            c = width
        self.convs = nn.Sequential(*layers)
        self.out = nn.Linear(width, 2 * d)
        self.d = d

    def forward(self, x: torch.Tensor):
        o = self.out(self.convs(x).mean(dim=-1))
        return o[:, : self.d], o[:, self.d:].clamp(-LOGVAR_CLAMP, LOGVAR_CLAMP)


class ShelfFusion(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = dict(cfg)
        d, w, k, hh = cfg["d"], cfg["width"], cfg["kernel"], cfg["head_hidden"]
        self.enc = nn.ModuleDict({m: Encoder(CHANNELS[m], d, w, k, cfg["dilations"]) for m in cfg["modalities"]})
        self.film = nn.Conv1d(1, 2, 1)
        self.head = nn.Sequential(nn.Linear(d + len(cfg["context"]), hh), nn.ReLU(),
                                  nn.Linear(hh, len(cfg["actions"])))

    @staticmethod
    def moddrop(present: torch.Tensor, p: float) -> torch.Tensor:
        keep = (torch.rand_like(present) > p).float()
        keep[:, 0] = 1.0
        return present * keep

    def experts(self, b: dict, temp_present: torch.Tensor):
        gb = self.film(b["temp"])
        weight = b["weight"] + temp_present[:, :, None] * (b["weight"] * gb[:, 0:1] + gb[:, 1:2])
        inputs = {"weight": weight, "tof": b["tof"], "imu": b["imu"]}
        mus, lvs = zip(*(self.enc[m](inputs[m]) for m in self.cfg["modalities"]))
        return torch.stack(mus, dim=1), torch.stack(lvs, dim=1)

    def forward(self, b: dict, p_drop: float = 0.0, temp_drop: float = 0.0):
        present, tp = b["present"], b["temp_present"]
        if self.training and p_drop > 0:
            present = self.moddrop(present, p_drop)
        if self.training and temp_drop > 0:
            tp = tp * (torch.rand_like(tp) > temp_drop).float()
        mu, lv = self.experts(b, tp)
        fmu, flv = poe(mu, lv, present)
        z = fmu + torch.exp(0.5 * flv) * torch.randn_like(fmu) if self.training else fmu
        logits = self.head(torch.cat([z, b["context"]], dim=1))
        kl = 0.5 * (fmu ** 2 + flv.exp() - 1.0 - flv).sum(dim=1)
        return logits, kl, mu, lv, present

    def expert_logits(self, mu, lv, present, context) -> list[tuple[torch.Tensor, torch.Tensor]]:
        """(logits, mask) for each modality's posterior alone (with the prior)."""
        out = []
        for i in range(mu.shape[1]):
            only = torch.zeros_like(present)
            only[:, i] = present[:, i]
            fmu, _ = poe(mu, lv, only)
            out.append((self.head(torch.cat([fmu, context], dim=1)), present[:, i]))
        return out


def export_params(net: ShelfFusion, cfg: dict) -> tuple[dict[str, np.ndarray], dict]:
    params = {k: v.detach().cpu().numpy().astype(np.float32) for k, v in net.state_dict().items()}
    digest = hashlib.sha256()
    for k in sorted(params):
        digest.update(k.encode())
        digest.update(params[k].tobytes())
    config = {**cfg, "version": digest.hexdigest()[:12]}
    return params, config


def to_torch(batch: dict[str, np.ndarray]) -> dict[str, torch.Tensor]:
    return {k: torch.from_numpy(np.ascontiguousarray(v)) for k, v in batch.items()}
