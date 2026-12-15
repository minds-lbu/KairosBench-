# research/ — the instrument plane for the multimodal track

Training, evaluation and analysis for Classes C2/C3. **Never deployed**: torch and
TensorFlow live here only; the services run exported weights in numpy. Design:
[docs/design/multimodal-agents.md](../docs/design/multimodal-agents.md).

```
ml/            dataset · torch_model · train · evaluate · budget · sweep · imu_tf · cli
servers/       six MCP servers (stdio) — registered in ../.mcp.json
agents/        four Claude Code subagents — `make research-agents` installs them
tests/         25 tests: torch↔numpy parity, training smoke, TFLite export, server guards
runs/          outputs (gitignored)
```

## Setup

```bash
python -m venv --system-site-packages .venv
.venv/Scripts/pip install -r research/requirements.txt        # Linux/macOS: .venv/bin/pip
make research-test
```

`.mcp.json` points at `.venv/Scripts/python.exe` (Windows). On Linux/macOS change it to
`.venv/bin/python`. Claude Code asks you to approve the project's MCP servers on first use.

## The loop

| Step | Command (or subagent) |
|---|---|
| data | `data-agent` → `erp-devicesim.make_dataset` |
| train | `make research-train`, or `trainer-agent` → `erp-experiments.train` / `render_k8s_jobs` |
| evaluate | `python -m ml.cli evaluate --model runs/<run>/model.npz --seeds 201,202` |
| size | `python -m ml.cli budget --model runs/<run>/model.npz` |
| IMU on-device model | `python -m ml.cli imu-tflite --out runs/imu` (needs TensorFlow) |
| publish | `python -m ml.cli publish --run runs/<run>` — changes what perception-service serves |
| measure | `bench-agent` → `erp-bench.run_b7` (needs `confirm=true`; holds the bench lock) |
| analyse | `analyst-agent` → `erp-stats.*`, `erp-observability.*` |

Seeds: train 1–8, validation 101–102 (model selection), test 201–202 (reporting only).

## Rules that keep the numbers honest

- Labels come from the oracle only (`ai/device-sim/oracle.py`), via `ai/device-sim/scenarios.py`.
- Features come from `ai/perception-service/perception/features.py` — the function serving
  uses. There is no second implementation.
- One seed is a smoke test. Claims need ≥10 training seeds or ≥10 measured repetitions.
- Training never runs while a measured campaign holds the bench lock.
- Every reported metric has a row in `docs/design/metrics-addendum.md` (or `docs/metrics.md`).
