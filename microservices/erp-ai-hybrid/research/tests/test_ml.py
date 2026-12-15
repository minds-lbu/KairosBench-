"""Research-plane ML: dataset, torch↔numpy parity, training smoke, evaluation, budget, sweep."""
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from ml import budget, dataset, evaluate, sweep, train  # noqa: E402
from ml.torch_model import ShelfFusion, export_params  # noqa: E402
from perception.model import ShelfFusionModel  # noqa: E402

TINY = {"seed": 5, "shelves": 3, "duration_s": 600.0, "modalities": "weight,tof,imu,temp",
        "discrepancy_rate": 0.03, "pick_rate": 0.04, "bump_rate": 0.01, "drift_event_rate": 0.003,
        "max_shrink_units": 4}


@pytest.fixture(scope="module")
def data():
    return dataset.build(TINY, history=8)


# ---------------------------------------------------------------- dataset

def test_dataset_arrays_are_aligned_and_labelled(data):
    n = len(data["y"])
    assert n > 50
    assert data["weight"].shape == (n, 1, 8) and data["imu"].shape == (n, 3, 8)
    assert set(np.unique(data["y"])) <= {0, 1, 2}
    assert len(data["kind"]) == n


def test_dataset_is_deterministic():
    a, b = dataset.build(TINY, history=8), dataset.build(TINY, history=8)
    np.testing.assert_array_equal(a["weight"], b["weight"])
    np.testing.assert_array_equal(a["y"], b["y"])


def test_kind_weights_equalise_episode_kinds(data):
    w = dataset.kind_weights(data["kind"])
    totals = {k: w[data["kind"] == k].sum() for k in np.unique(data["kind"])}
    vals = list(totals.values())
    assert max(vals) == pytest.approx(min(vals))


# ---------------------------------------------------------------- parity: the exported model IS the trained model

def test_numpy_inference_matches_torch(data):
    cfg = {**train.DEFAULT_MODEL, "history": 8}
    net = ShelfFusion(cfg).eval()
    params, config = export_params(net, cfg)
    np_model = ShelfFusionModel(params, config)
    batch = dataset.slice_batch(data, np.arange(32))
    with torch.no_grad():
        logits, *_ = net({k: torch.from_numpy(v) for k, v in batch.items()})
        expected = torch.softmax(logits, dim=1).numpy()
    np.testing.assert_allclose(np_model.forward(batch).probs, expected, atol=1e-5)


def test_moddrop_never_drops_the_weight_channel(data):
    """Weight is the detector's own stream: a decision cannot exist without it."""
    net = ShelfFusion({**train.DEFAULT_MODEL, "history": 8}).train()
    present = torch.ones(512, 3)
    kept = net.moddrop(present, p=0.9)
    assert torch.all(kept[:, 0] == 1)
    assert kept[:, 1:].mean() < 0.5


# ---------------------------------------------------------------- training + evaluation

def test_training_learns_something_and_exports_a_loadable_model(tmp_path):
    run = train.train({"data": {**TINY, "duration_s": 1200.0}, "val_data": {**TINY, "seed": 77},
                       "model": {"history": 8}, "epochs": 8, "batch_size": 32, "beta": 1e-3},
                      out_dir=tmp_path)
    assert (tmp_path / "model.npz").exists() and (tmp_path / "model_card.json").exists()
    card = json.loads((tmp_path / "model_card.json").read_text())
    assert card["metrics"]["val"]["accuracy"] > card["metrics"]["val"]["majority_baseline"]
    assert card["config"]["conflict_threshold"] > 0
    loaded = ShelfFusionModel.load(tmp_path / "model.npz")
    assert loaded.config["version"] == card["config"]["version"] == run["version"]


def test_c0_rule_baseline_matches_iot_ingest_semantics():
    ctx = np.zeros((3, 5), dtype=np.float32)
    ctx[:, 1] = [-0.5, -1.0, -3.2]                       # weight_div
    data = {"context": ctx}
    pred = evaluate.c0_rule(data, tolerance=0.75, count_threshold=3.0)
    assert pred.tolist() == [2, 0, 1]   # IGNORE, ADJUST, FLAG_FOR_COUNT


def test_evaluation_reports_dead_sensor_and_escalation_curves(data):
    params, cfg = export_params(ShelfFusion({**train.DEFAULT_MODEL, "history": 8}).eval(),
                                {**train.DEFAULT_MODEL, "history": 8})
    report = evaluate.report(ShelfFusionModel(params, cfg), data, taus=(0.0, 0.5, 1.01))
    assert {"accuracy", "macro_f1", "per_kind", "c0_accuracy"} <= report.keys()
    assert set(report["dead_sensors"]) == {"none", "tof", "imu", "tof+imu"}
    curve = report["escalation_curve"]
    assert [p["tau"] for p in curve] == [0.0, 0.5, 1.01]
    assert curve[-1]["escalation_rate"] == pytest.approx(1.0)
    assert curve[0]["escalation_rate"] <= curve[1]["escalation_rate"]
    budget = report["message_budget_curve"]
    assert [b["bits"] for b in budget] == [2, 3, 4, 6, 8, 16, 32]
    assert budget[0]["wire_bytes"] < budget[-1]["wire_bytes"]


# ---------------------------------------------------------------- budget

def test_budget_counts_params_and_checks_the_esp32s3_envelope():
    _, cfg = export_params(ShelfFusion({**train.DEFAULT_MODEL, "history": 16}).eval(),
                           {**train.DEFAULT_MODEL, "history": 16})
    b = budget.of_config(cfg)
    assert 20_000 < b["params"] < 60_000
    assert b["int8_bytes"] == b["params"]
    assert b["macs"] > b["params"]
    assert b["fits"]["esp32s3"] is True
    huge = budget.of_config({**cfg, "width": 512})
    assert huge["fits"]["esp32c3"] is False


# ---------------------------------------------------------------- sweep

def test_sweep_expands_a_grid_into_seeded_runs():
    runs = sweep.expand({"beta": [0.0, 1e-3], "model.d": [8, 16]}, seeds=[1, 2, 3],
                        base={"epochs": 2})
    assert len(runs) == 12
    assert {r["seed"] for r in runs} == {1, 2, 3}
    assert all(r["epochs"] == 2 for r in runs)
    assert {r["model"]["d"] for r in runs} == {8, 16}
    assert len({r["run_id"] for r in runs}) == 12


def test_sweep_renders_one_kubernetes_job_per_run():
    runs = sweep.expand({"beta": [0.0, 1e-3]}, seeds=[1], base={})
    docs = sweep.k8s_jobs(runs, image="erp-research-trainer:dev", namespace="research")
    assert len(docs) == 2
    assert all(d["kind"] == "Job" and d["metadata"]["namespace"] == "research" for d in docs)
    cmd = docs[0]["spec"]["template"]["spec"]["containers"][0]["command"]
    assert cmd[:4] == ["python", "-m", "ml.cli", "train"]
