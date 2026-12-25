"""Export saved calibration and validation results to summary/metrics.parquet and summary/streamflow.parquet."""

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml


IDENTIFIERS = [
    ("gage_id", pa.string()), ("formulation", pa.string()), ("scenario", pa.string()),
    ("experiment", pa.string()), ("period", pa.string()), ("period_name", pa.string()),
    ("best_iteration", pa.int64()),
]


def _indexes(root):
    # Don't descend into every particle, iteration and model output on shared storage.
    for folder, dirs, files in os.walk(root):
        if "run_index.yml" in files:
            dirs.clear()
            yield Path(folder) / "run_index.yml"
        else:
            dirs[:] = sorted(
                d for d in dirs
                if d not in {"configs", "logs", "launcher"} and not d.endswith("_worker")
            )


def _completed(index):
    latest = {}
    for run in yaml.safe_load(index.read_text())["runs"]:
        if run["status"] != "completed":
            continue
        task = run["task_type"]
        if task in ("calibration", "restart"):
            # Validations preceding the new calibration used different parameters.
            latest = {("calibration", "calibration"): run}
        elif task == "validation":
            name = run["name"]
            latest[("validation", name)] = run
    return latest.values()


def _worker_and_iteration(folder, run):
    # Rebase recorded paths on the index so copied results and Docker paths work.
    if run["task_type"] == "validation":
        (worker,) = run["worker_dirs"]
        return folder / Path(worker).name, "validation"
    if run.get("state_file"):
        saved = Path(run["state_file"]).parent
        if saved.name == "pso_global_best" and saved.parent.name.endswith("_worker"):
            folder = folder / saved.parent.name
        worker = folder / saved.name
    else:
        (saved,) = run["worker_dirs"]
        worker = folder / Path(saved).name
    best = worker / "best_params.txt"
    lines = best.read_text().splitlines()
    if len(lines) < 2:
        raise ValueError(f"Missing best iteration in {best}")
    iteration = lines[1].strip()
    if iteration == "global_best":
        progress = json.loads((worker.parent / "pso_progress.json").read_text())
        iteration = str(progress["global_best"]["generation"])
    return worker, str(int(iteration))


def _record(root, folder, run, best_iteration):
    worker, iteration = _worker_and_iteration(folder, run)
    metrics = pd.read_parquet(worker / "metrics.parquet")
    metrics.columns = metrics.columns.map(str)
    if iteration not in metrics:
        raise ValueError(f"Missing column {iteration} in {worker / 'metrics.parquet'}")
    experiment = folder.relative_to(root)
    window = run["evaluation_time"]
    row = {
        "gage_id": str(run["gage_id"]),
        "formulation": experiment.parts[0] if len(experiment.parts) >= 2 else None,
        "scenario": experiment.parts[1] if len(experiment.parts) == 3 else None,
        "experiment": str(experiment),
        "period": "validation" if iteration == "validation" else "calibration",
        "period_name": run["name"] if iteration == "validation" else "calibration",
        "best_iteration": best_iteration if iteration == "validation" else int(iteration),
        "evaluation_start": pd.Timestamp(window["start_time"]),
        "evaluation_end": pd.Timestamp(window["end_time"]),
    }
    data = worker / "output_sim_obs"
    source = data / f"sim_obs_{iteration}.parquet"
    if iteration != "validation" and not source.is_file():
        source = data / "sim_obs_best.parquet"
    return row, metrics[iteration].to_dict(), source


def _streamflow(source, row):
    flows = pd.read_parquet(source, columns=["obs_flow", "sim_flow"])
    if isinstance(flows.index, pd.MultiIndex):
        flows = flows.xs("streamflow", level="variable")
    flows = flows.sort_index().loc[row["evaluation_start"]:row["evaluation_end"]]
    if flows.empty:
        raise ValueError(f"No streamflow in the evaluation period: {source}")
    return flows.rename_axis("value_time").reset_index()


def _export(records, destination):
    # Collect metric names across versions, but load only one time series at a time.
    names = dict.fromkeys(name for _, metrics, _ in records for name in metrics)
    metrics_schema = pa.schema([
        *IDENTIFIERS,
        ("evaluation_start", pa.timestamp("ns")), ("evaluation_end", pa.timestamp("ns")),
        *((name, pa.float64()) for name in names),
    ])
    flow_schema = pa.schema([
        *IDENTIFIERS,
        ("value_time", pa.timestamp("ns")), ("obs_flow", pa.float64()), ("sim_flow", pa.float64()),
    ])
    # Finish both files before replacing a previous export.
    destination.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=destination) as tmp:
        metrics_path = Path(tmp) / "metrics.parquet"
        flow_path = Path(tmp) / "streamflow.parquet"
        scores = [row | metrics for row, metrics, _ in records]
        pq.write_table(pa.Table.from_pylist(scores, schema=metrics_schema), metrics_path, compression="zstd")
        with pq.ParquetWriter(flow_path, flow_schema, compression="zstd") as writer:
            for row, _, source in records:
                flows = _streamflow(source, row)
                for name, _ in IDENTIFIERS:
                    flows[name] = row[name]
                writer.write_table(pa.Table.from_pandas(flows, schema=flow_schema, preserve_index=False))
        for path in (metrics_path, flow_path):
            path.replace(destination / path.name)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sandbox results", description=__doc__)
    parser.add_argument("output", type=Path, help="Project or campaign output folder")
    args = parser.parse_args(argv)
    root = args.output.expanduser()
    if not root.is_dir():
        parser.error(f"Output folder not found: {root}")

    records = []
    destination = root / "summary"
    try:
        for index in _indexes(root):
            best_iteration = None
            for run in _completed(index):
                record = _record(root, index.parent, run, best_iteration)
                best_iteration = record[0]["best_iteration"]
                records.append(record)
        if not records:
            parser.error(f"No completed calibration or validation runs in {root}")
        _export(records, destination)
    except (OSError, yaml.YAMLError, ValueError, KeyError, IndexError, TypeError) as error:
        print(f"Cannot export results: {error}", file=sys.stderr)
        return 1
    print(f"Exported {len(records)} periods to {destination}/metrics.parquet and {destination}/streamflow.parquet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
