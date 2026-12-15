"""
python -m ml.cli <command>

  train      --config FILE | --config-json JSON  --out DIR
  sweep      --grid JSON --seeds 1,2,3 [--base JSON] --out DIR [--k8s-image IMG --manifest FILE]
  evaluate   --model NPZ [--scenario JSON] [--seeds 201,202]
  budget     [--model NPZ | --config-json JSON]
  imu-tflite --out DIR [--epochs N]
  publish    --run DIR      copy a run's model into ai/perception-service/model/
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from ml import paths


def _load_config(args) -> dict:
    if args.config_json:
        return json.loads(args.config_json)
    if args.config:
        return json.loads(Path(args.config).read_text())
    return {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ml.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("train")
    t.add_argument("--config")
    t.add_argument("--config-json")
    t.add_argument("--out", required=True)

    s = sub.add_parser("sweep")
    s.add_argument("--grid", required=True)
    s.add_argument("--seeds", default="1,2,3,4,5,6,7,8,9,10")
    s.add_argument("--base", default="{}")
    s.add_argument("--out", required=True)
    s.add_argument("--k8s-image")
    s.add_argument("--manifest")

    e = sub.add_parser("evaluate")
    e.add_argument("--model", required=True)
    e.add_argument("--scenario", default="{}")
    e.add_argument("--seeds", default="201,202")

    b = sub.add_parser("budget")
    b.add_argument("--model")
    b.add_argument("--config-json")

    i = sub.add_parser("imu-tflite")
    i.add_argument("--out", required=True)
    i.add_argument("--epochs", type=int, default=8)

    p = sub.add_parser("publish")
    p.add_argument("--run", required=True)

    args = ap.parse_args(argv)

    if args.cmd == "train":
        from ml.train import train
        print(json.dumps(train(_load_config(args), args.out), indent=2, default=float))
    elif args.cmd == "sweep":
        from ml import sweep
        runs = sweep.expand(json.loads(args.grid), [int(x) for x in args.seeds.split(",")], json.loads(args.base))
        if args.k8s_image:
            path = sweep.write_manifests(sweep.k8s_jobs(runs, args.k8s_image), args.manifest or Path(args.out) / "jobs.yaml")
            print(json.dumps({"runs": len(runs), "manifest": str(path)}))
        else:
            print(json.dumps(sweep.run_local(runs, args.out), indent=2, default=float))
    elif args.cmd == "evaluate":
        from ml import dataset, evaluate
        from perception.model import ShelfFusionModel
        model = ShelfFusionModel.load(args.model)
        scen = {**dataset.TRAIN_SCENARIO, **json.loads(args.scenario)}
        data = dataset.build_many([{**scen, "seed": int(x)} for x in args.seeds.split(",")],
                                  model.config["history"], model.config["persist_scale_s"])
        print(json.dumps(evaluate.report(model, data), indent=2, default=float))
    elif args.cmd == "budget":
        from ml import budget
        from perception.model import ShelfFusionModel
        cfg = ShelfFusionModel.load(args.model).config if args.model else json.loads(args.config_json)
        print(json.dumps(budget.of_config(cfg), indent=2))
    elif args.cmd == "imu-tflite":
        from ml import imu_tf
        print(json.dumps(imu_tf.build_and_export(Path(args.out), epochs=args.epochs), indent=2))
    elif args.cmd == "publish":
        dest = paths.PERCEPTION / "model"
        dest.mkdir(exist_ok=True)
        for name in ("model.npz", "model_card.json"):
            shutil.copy2(Path(args.run) / name, dest / name)
        print(json.dumps({"published": str(dest)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
