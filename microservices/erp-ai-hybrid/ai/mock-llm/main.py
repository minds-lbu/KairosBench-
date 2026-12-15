"""
Mock LLM with a calibrated latency model.

Rationale (methodology): real LLM APIs introduce uncontrolled variance
(provider load, token count, queueing). To isolate the *architectural*
effect, latency is sampled from a lognormal distribution calibrated
against real provider measurements, plus a per-token generation delay.
Real-API runs are reported separately for ecological validity.
"""
import asyncio
import json
import os
import random
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from extraction import extract_order_id
from latency import sample_latency_s
from plan import parse_plan, scripted_step

app = FastAPI(title="mock-llm")

P50_MS = float(os.getenv("MOCK_LLM_P50_MS", "800"))
SIGMA = float(os.getenv("MOCK_LLM_SIGMA", "0.6"))
TOKENS_PER_SEC = float(os.getenv("MOCK_LLM_TOKENS_PER_SEC", "40"))
# C3 escalation agent: the scripted tool sequence for `plan` mode (plan.py).
PLAN = parse_plan(os.getenv("MOCK_PLAN", "explain,search_policy"))
PLAN_TOKENS = int(os.getenv("MOCK_PLAN_TOKENS", "32"))

# runtime-adjustable chaos knobs (Benchmark 5)
chaos = {"error_rate": float(os.getenv("MOCK_LLM_ERROR_RATE", "0.0")), "extra_latency_ms": 0.0}


class CompletionRequest(BaseModel):
    prompt: str
    max_tokens: int = 128
    query: str = ""              # the raw user question (extraction source)
    mode: str = "answer"         # "answer" | "extract" | "plan"
    # `plan` mode only (C3 escalation agent): which planning step this is, the tools the
    # caller offers, and the small model's proposal the final answer defaults to.
    step: int = 0
    tools: list[str] = []
    default_action: str | None = None


@app.post("/v1/completions")
async def completions(req: CompletionRequest):
    if random.random() < chaos["error_rate"]:
        raise HTTPException(status_code=500, detail="injected failure")

    output_tokens = min(req.max_tokens, PLAN_TOKENS if req.mode == "plan" else 64)
    start = time.perf_counter()
    await asyncio.sleep(sample_latency_s(
        output_tokens, P50_MS, SIGMA, TOKENS_PER_SEC, chaos["extra_latency_ms"]))

    if req.mode == "plan":
        step = scripted_step(PLAN, req.step, req.tools, req.default_action)
        return {"answer": json.dumps(step), "extracted": {}, "usage": {"output_tokens": output_tokens},
                "latency_ms": round((time.perf_counter() - start) * 1000, 1)}

    # Deterministic extraction from the user QUERY (see extraction.py).
    extracted = extract_order_id(req.query or req.prompt)

    return {
        "answer": f"[mock completion, {output_tokens} tokens] {req.prompt[:120]}",
        "extracted": extracted,
        "usage": {"output_tokens": output_tokens},
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
    }


@app.post("/admin/chaos")
async def set_chaos(body: dict):
    chaos["error_rate"] = float(body.get("error_rate", chaos["error_rate"]))
    chaos["extra_latency_ms"] = float(body.get("extra_latency_ms", chaos["extra_latency_ms"]))
    return chaos


@app.get("/health")
async def health():
    return {"status": "ok"}
