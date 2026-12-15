"""
Build the LoRA SFT dataset from the synthetic generator.

Each training example is a chat triple:
    system    -> the same fault rule sheet the detector uses at inference
    user      -> "Window: <raw signal=value, ...>"
    assistant -> strict JSON {"anomaly", "fault", "confidence"}

so the tuned model learns to emit exactly the JSON the detector parses. Output is
JSONL (one example per line), stratified into train/val.

    python -m llm.build_dataset --episodes 400 --out llm/data          # baselined
    python -m llm.build_dataset --absolute --out llm/data_absolute     # raw values

BASELINED BY DEFAULT, and the reason is transfer. The generator's operating point
is not the deployed mesh's -- normal `metrics.cpu` is 0.25 here against a measured
0.0156 on the cluster, `p99_latency` 0.15 against 0.0096. An adapter trained on
absolute generator values learns that 0.25 is normal and then reads a real cluster
as sitting 16x below normal on every window, forever. That is the same transfer
failure documented in streaming/cluster_detect.py, which is why the ML detectors
are refitted on live windows rather than carried across; fine-tuning does not
exempt an LLM from it, and arguably makes it worse by sharpening the wrong prior.

Ratios do transfer. "3.3x base" means the same thing on the generator and on the
mesh, so a model taught to reason in multiples of a service's own normal carries
over unchanged. The per-service reference is built by the same RollingBaseline the
live path uses, fed in timestamp order, so training and inference see prompts of
identical shape.

``--absolute`` restores the old behaviour, for a controlled {base, LoRA} x
{absolute, baselined} comparison rather than as a default anyone should reach for.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from ml.dataset import generate_run
from ml.models.llm_detector import (_DETECT_RULES, _DETECT_RULES_BASELINED,
                                    describe_baselined)
from streaming.baseline import RollingBaseline
from streaming.schemas import signal_digest
from durability import atomic_path, json_line


def _example(digest: dict, fault: str, ref: dict | None) -> dict:
    """One chat triple, rendered exactly as the detector will render it.

    The signals come from ``signal_digest`` -- the same function the streaming and
    live paths call -- rather than from a field list maintained here. The two had
    drifted: this module was showing three fields inference never sends
    (logs.log_volume, traces.mean_span_ms, traces.trace_count are absent from the
    old list) and always emitting `events.*=0`, which signal_digest omits when
    zero. An adapter trained on a vocabulary the detector does not use is being
    tested on a distribution it never saw.
    """
    if ref:
        sig, rules = describe_baselined(digest, ref), _DETECT_RULES_BASELINED
    else:
        sig = ", ".join(f"{k}={float(v):.4g}" for k, v in digest.items())
        rules = _DETECT_RULES
    answer = json.dumps({"anomaly": fault != "normal", "confidence": 0.9})
    return {"messages": [
        {"role": "system", "content": rules},
        {"role": "user", "content": f"Window: {sig}"},
        {"role": "assistant", "content": answer},
    ]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=400)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--val-frac", type=float, default=0.15)
    ap.add_argument("--out", default="llm/data")
    ap.add_argument("--absolute", action="store_true",
                    help="render raw values instead of multiples of a per-service "
                         "baseline. For the controlled comparison only: absolute "
                         "values do not transfer to the deployed mesh (see the "
                         "module docstring). NB not byte-identical to the pre-2026 "
                         "dataset -- the field set now follows signal_digest, so "
                         "it matches what the detector is actually sent")
    args = ap.parse_args()

    windows, _ = generate_run(n_episodes=args.episodes, seed=args.seed)
    # Timestamp order, so the rolling reference is built the way it is at
    # inference: instant by instant, each service against its own history.
    windows = sorted(windows, key=lambda w: (w.ts, w.service))

    baseline = None if args.absolute else RollingBaseline()
    examples, cold = [], 0
    for w in windows:
        digest = signal_digest(w)
        ref = None
        if baseline is not None:
            # Label-blind: every window updates the reference, whatever its fault.
            # Selecting "normal" windows by label would let the answer choose the
            # evidence, and the adapter would inherit that shortcut.
            baseline.observe(w.service, digest)
            ref = baseline.reference(w.service)
            if ref is None:
                # Still warming. Emitting these as absolute would teach the model
                # two value formats for one question.
                cold += 1
                continue
        examples.append(_example(digest, w.fault, ref))

    if not examples:
        raise SystemExit("[build_dataset] no examples: not enough windows per "
                         "service to warm a baseline -- raise --episodes")

    rng = random.Random(args.seed)
    rng.shuffle(examples)
    n_val = int(len(examples) * args.val_frac)
    val, train = examples[:n_val], examples[n_val:]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # Each split is replaced atomically and in full. A trainer pointed at a
    # half-written train.jsonl does not fail -- it fits on the prefix and
    # reports a clean run on a fraction of the data.
    for name, rows in (("train.jsonl", train), ("val.jsonl", val)):
        with atomic_path(out / name) as tmp:
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(json_line(r) for r in rows)
    mode = "absolute" if args.absolute else "baselined"
    n_anom = sum(1 for e in examples
                 if '"anomaly": true' in e["messages"][-1]["content"])
    print(f"[build_dataset] {len(train)} train / {len(val)} val ({mode}) -> {out}/")
    print(f"[build_dataset] {n_anom} anomalous "
          f"({n_anom / len(examples):.1%} prevalence)"
          + (f", {cold} dropped while the baseline warmed" if cold else ""))


if __name__ == "__main__":
    main()
