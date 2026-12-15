# Experiment Protocol

## Environment
Pin and report: host CPU/RAM, Docker version, image digests, JVM version, `MOCK_LLM_*` parameters. Run on an otherwise idle machine; disable CPU frequency scaling if possible.

## Per-run procedure
1. `make up && make seed`
2. Warm-up: 60 s of light load (discarded).
3. Run the benchmark script for the configuration.
4. Export k6 summary JSON + query Prometheus/Tempo for the run window.
5. `make down-volumes` between *architectural* configurations (cold state); keep state within repetition batches (warm state) — report which.

## Repetitions & ordering
≥ 10 repetitions per configuration, order randomized across configurations to spread thermal / background drift. Record wall-clock start/end of every run for telemetry alignment.

## Configurations matrix
| Factor | Levels |
|---|---|
| Request class | A, A′, B |
| AI architecture | sync, async (B6) |
| Failure mode | fail_open, fail_closed (B5) |
| Load | 100, 500, 1000 VUs (B4) |
| LLM latency profile | fast (p50=300ms), realistic (800ms), slow (2000ms) via MOCK_LLM_P50_MS |

The LLM latency profile factor answers the reviewer question "do your findings depend on how slow the LLM is?" — sensitivity analysis across profiles.

## Threats to validity to address in the paper
- **Construct:** mock LLM ≠ real provider — mitigated by calibration + real-API appendix runs.
- **Internal:** co-located containers share resources — mitigated by per-container CPU/memory limits (add `deploy.resources` before final runs) and randomized run order.
- **External:** single ERP domain, single tech stack (Spring/FastAPI) — state explicitly.
