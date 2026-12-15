"""
local-llm — thin adapter to a self-hosted, OpenAI-compatible LLM backend.

Exposes the SAME contract as mock-llm (`POST /v1/completions` ->
{answer, extracted, usage, latency_ms}), so rag-service stays agnostic to which
one it talks to (flip via the LLM_URL env). Point LOCAL_LLM_BASE_URL at your own
runtime — Ollama, vLLM, llama.cpp server, LM Studio, or TGI all expose
`/v1/chat/completions`.

Methodology note: real-LLM runs measure *ecological validity* and carry
uncontrolled inference variance. The mock-llm path, with its calibrated
lognormal latency, remains the controlled baseline that isolates the
*architectural* effect — keep it for the primary experiment matrix and use this
adapter for the real-LLM appendix.
"""
import os
import time

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import json

from extraction import extract_order_id, first_json
from planning import parse_plan_reply, plan_messages

app = FastAPI(title="local-llm")

BASE_URL = os.getenv("LOCAL_LLM_BASE_URL", "http://host.docker.internal:11434/v1")
MODEL = os.getenv("LOCAL_LLM_MODEL", "llama3.1")
API_KEY = os.getenv("LOCAL_LLM_API_KEY", "")            # most local servers ignore this
TEMPERATURE = float(os.getenv("LOCAL_LLM_TEMPERATURE", "0.2"))
TIMEOUT = httpx.Timeout(float(os.getenv("LOCAL_LLM_TIMEOUT_S", "60")), connect=3.0)


class CompletionRequest(BaseModel):
    prompt: str
    max_tokens: int = 128
    query: str = ""
    mode: str = "answer"          # "answer" | "extract" | "plan"
    # `plan` mode only (C3 escalation agent). default_action is ignored here: a real
    # planner decides for itself (mock-llm uses it to stay deterministic).
    step: int = 0
    tools: list[str] = []
    default_action: str | None = None


def _headers() -> dict:
    h = {"Content-Type": "application/json"}
    if API_KEY:
        h["Authorization"] = f"Bearer {API_KEY}"
    return h


async def _chat(client: httpx.AsyncClient, messages: list, max_tokens: int):
    r = await client.post(
        f"{BASE_URL}/chat/completions",
        headers=_headers(),
        json={"model": MODEL, "messages": messages, "max_tokens": max_tokens,
              "temperature": TEMPERATURE, "stream": False},
    )
    r.raise_for_status()
    data = r.json()
    text = data["choices"][0]["message"]["content"]
    return text, data.get("usage", {})


@app.post("/v1/completions")
async def completions(req: CompletionRequest):
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            if req.mode == "plan":
                text, usage = await _chat(client, plan_messages(req.prompt, req.tools), req.max_tokens)
                parsed = parse_plan_reply(text, req.tools)
                # Unparseable → the raw text goes back; rag-service rejects it as a failed step.
                answer, extracted = (json.dumps(parsed) if parsed else text), {}
            elif req.mode == "extract":
                messages = [
                    {"role": "system", "content": (
                        "You are an ERP assistant. The user asks about a specific order. "
                        "Reply with ONLY compact JSON of the form "
                        '{"answer": "<one sentence>", "orderId": <the integer order id in the '
                        'USER QUESTION, or null>}. The orderId must come from the user question, '
                        "not from any background/context text.")},
                    # Extraction operates on the QUESTION only — RAG context is
                    # irrelevant to entity extraction and only tempts the model
                    # to pick a number out of the context (that was the A' bug).
                    {"role": "user", "content": req.query or req.prompt},
                ]
                text, usage = await _chat(client, messages, req.max_tokens)
                extracted = extract_order_id(text, req.query)
                obj = first_json(text)
                answer = str(obj.get("answer", text)) if obj else text
            else:
                messages = [
                    {"role": "system", "content":
                        "You are an ERP assistant. Answer the user's question using the provided context."},
                    {"role": "user", "content": req.prompt},
                ]
                text, usage = await _chat(client, messages, req.max_tokens)
                answer, extracted = text, {}
    except httpx.HTTPError as e:
        # Surface as 502 so rag-service -> llm-gateway circuit breaker can degrade
        # (fail_open) or propagate (fail_closed) exactly as with the mock path.
        raise HTTPException(status_code=502, detail=f"local-llm backend unavailable: {e}")

    return {
        "answer": answer,
        "extracted": extracted,
        "usage": {"output_tokens": usage.get("completion_tokens", usage.get("output_tokens", 0))},
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
    }


@app.get("/health")
async def health():
    return {"status": "ok", "backend": BASE_URL, "model": MODEL}
