"""Research-plane MCP servers: their logic, their guards, and their tool surfaces."""
import asyncio
import csv
import json

import httpx
import pytest

pytest.importorskip("mcp")

from mcp.client import Client  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_RUNS_DIR", str(tmp_path))
    return tmp_path


def tools_of(server) -> set[str]:
    async def go():
        async with Client(server) as c:
            return {t.name for t in (await c.list_tools()).tools}
    return asyncio.run(go())


# ---------------------------------------------------------------- devicesim

def test_devicesim_samples_and_datasets(isolated_runs):
    from servers import devicesim_server as d
    s = d.sample_decisions("train", seed=1, n=3)
    assert len(s["samples"]) == 3 and len(s["samples"][0]["frames"]) <= 3
    out = d.generate_dataset("tiny", "train", seeds=[1], overrides={"duration_s": 300.0, "shelves": 2})
    assert out["samples"] > 0 and out["path"].endswith("tiny.npz")
    with pytest.raises(ValueError):
        d.resolve("nope", None)
    with pytest.raises(ValueError):
        d.generate_dataset("../escape", "train", seeds=[1])
    assert tools_of(d.build()) == {"list_scenarios", "sample", "make_dataset"}


# ---------------------------------------------------------------- experiments

def test_training_refuses_while_a_campaign_holds_the_bench_lock(isolated_runs):
    from servers import bench_server, experiments_server
    assert bench_server.acquire({"holder": "b7-test"})
    r = experiments_server.start_training("blocked", {"epochs": 1})
    assert r["started"] is False and r["lock"]["holder"] == "b7-test"
    bench_server.release()


def test_sweeps_render_to_kubernetes_jobs(isolated_runs):
    from servers import experiments_server as e
    r = e.render_jobs({"beta": [0.0, 1e-3]}, [1, 2], {"epochs": 2}, image="trainer:dev")
    assert r["runs"] == 4 and (isolated_runs / "sweeps").exists()
    assert e.run_status("never-ran")["state"] == "missing"
    assert tools_of(e.build()) == {"expand_sweep", "render_k8s_jobs", "train", "status", "runs"}


# ---------------------------------------------------------------- models

def test_models_read_the_served_card_and_publish_is_a_dry_run_by_default():
    from servers import models_server as m
    c = m.card("served")
    assert c["config"]["version"] and "val" in c["metrics"]
    dry = m.publish("served", confirm=False)
    assert dry["published"] is False and dry["would"]["new_version"] == c["config"]["version"]
    assert tools_of(m.build()) == {"model_card", "budget", "evaluate_model", "publish_model", "export_imu_tflite"}


# ---------------------------------------------------------------- bench

def test_bench_needs_confirmation_and_a_clean_or_explained_tree(isolated_runs, monkeypatch):
    from servers import bench_server as b
    assert b.start_b7("C9")["started"] is False
    assert "confirm" in b.start_b7("C2")["reason"]
    monkeypatch.setattr(b, "git_provenance", lambda: {"commit": "abc", "dirty": True, "diff_sha256": "d"})
    assert "dirty" in b.start_b7("C2", confirm=True, launch=False)["reason"]
    ok = b.start_b7("C2", confirm=True, allow_dirty_reason="multimodal track, in progress", launch=False)
    assert ok["started"] and ok["manifest"]["git"]["diff_sha256"] == "d"
    again = b.start_b7("C3", confirm=True, allow_dirty_reason="x", launch=False)
    assert again["started"] is False and again["reason"] == "bench lock held"
    b.status(ok["run"])                       # finishing releases the lock
    assert b.bench_locked() is None
    assert tools_of(b.build()) == {"bench_preflight", "run_b7", "bench_status"}


# ---------------------------------------------------------------- stats

def test_stats_follow_the_protocol(tmp_path):
    from servers import stats_server as s
    a, b = [100 + i for i in range(12)], [140 + i for i in range(12)]
    r = s.compare(a, b)
    assert r["p"] < 0.01 and r["magnitude"] == "large" and "warning" not in r
    assert "warning" in s.compare(a[:5], b[:5])
    for name, vals in (("a.csv", a), ("b.csv", b)):
        with open(tmp_path / name, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["latency_ms"])
            w.writerows([[v] for v in vals])
    assert s.compare_csv(str(tmp_path / "a.csv"), str(tmp_path / "b.csv"))["cliffs_delta"] == pytest.approx(-1.0)
    reps = []
    for i, acc in enumerate([0.6, 0.62, 0.7, 0.9, 0.92, 0.95]):
        p = tmp_path / f"r{i}.json"
        p.write_text(json.dumps({"accuracy": acc, "correct": int(acc * 100), "decisions": 100}))
        reps.append(str(p))
    cmp = s.compare_b7(reps[:3], reps[3:])
    assert cmp["pooled"]["treatment"]["accuracy"] > cmp["pooled"]["baseline"]["accuracy"]
    lo, hi = s.wilson(92, 100)
    assert lo < 0.92 < hi
    assert tools_of(s.build()) == {"compare_samples", "compare_csv_column", "compare_b7_reports", "wilson_interval"}


# ---------------------------------------------------------------- observability

def test_observability_reads_prometheus_and_tempo():
    from servers import observability_server as o

    def handler(request):
        if request.url.path == "/api/v1/query":
            return httpx.Response(200, json={"data": {"resultType": "vector", "result": [{"value": [0, "3"]}]}})
        return httpx.Response(200, json={"traces": [{"traceID": "t1", "rootServiceName": "api-gateway",
                                                      "rootTraceName": "POST /api/iot", "durationMs": 812}]})
    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert o.promql("up", http=http)["type"] == "vector"
    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert o.traceql('{ span.request_class = "C3" }', http=http)["traces"][0]["traceID"] == "t1"
    assert tools_of(o.build()) == {"prom_query", "prom_range", "trace_search"}


def test_the_observability_server_is_not_reachable_from_the_runtime_plane():
    """Two planes never merge: no runtime service may import or mount it."""
    from servers.common import REPO
    offenders = [p for p in (REPO / "ai").rglob("*.py")
                 if "observability_server" in p.read_text(encoding="utf-8", errors="ignore")]
    assert offenders == []


def test_runtime_images_carry_no_training_framework():
    """torch and TensorFlow live in the research plane only; services run exported weights."""
    from servers.common import REPO
    reqs = list((REPO / "ai").glob("*/requirements.txt")) + list((REPO / "devices").rglob("requirements.txt"))
    assert reqs
    for r in reqs:
        text = r.read_text(encoding="utf-8").lower()
        assert "torch" not in text and "tensorflow" not in text, r
