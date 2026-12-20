"""Plot tutorial runs' streamflow against the observations, with KGE and NSE.

Run it with the Sandbox environment active, after the runs:

    python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml

or with several configurations, to compare their runs on one plot:

    python examples/tutorial/plot_hydrograph.py \\
        examples/tutorial/2_online/sandbox_config.yaml \\
        examples/tutorial/2_online/sandbox_config_lstm.yaml \\
        examples/tutorial/2_online/sandbox_config_dhbv.yaml

For each configuration it reads the t-route output at the gage: the control
run's, or the best run of a calibration. It leaves out the spinup, scores the
evaluation period as calibration does (hydrotools KGE and NSE), and saves
hydrograph_<gage_id>.png in the first configuration's output folder.

The observations come from a configuration's observations.streamflow file or,
when it has none, from the streamflow a calibration downloaded and saved.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # write a file; no display needed

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402
import yaml  # noqa: E402
from hydrotools.metrics.metrics import (  # noqa: E402
    kling_gupta_efficiency,
    nash_sutcliffe_efficiency,
)

from sandbox_workflow.config_paths import resolve_config_paths  # noqa: E402
from sandbox_workflow.time_windows import resolve_time_period  # noqa: E402

LABELS = {"pet_cfe": "CFE", "lstm": "LSTM", "dhbv": "dHBV"}
COLORS = ["tab:blue", "tab:orange", "tab:green", "tab:red", "tab:purple"]


@dataclass
class Run:
    label: str
    folder: Path              # the formulation's gage folder
    troute: Path              # the t-route output file
    start: pd.Timestamp       # evaluation period
    end: pd.Timestamp
    sim_obs: Path | None      # a calibration's saved simulated and observed flow


def load_config(path: Path) -> dict:
    with path.open() as file:
        config = yaml.safe_load(file)
    return resolve_config_paths(config, path.resolve().parent)


def gage_ids(config: dict) -> list[str]:
    gages = config["general"]["gages"]
    if gages.get("option") == "ids":
        return [str(gage) for gage in gages["ids"]]
    folder = Path(gages["gpkg"]["dir"]).parent
    return sorted(p.stem.removeprefix("gage_") for p in folder.glob("gage_*.gpkg"))


def find_run(config: dict, gage_id: str) -> Run:
    simulation = config["simulation"]
    name = simulation.get("label") or next(iter(config["formulations"]))
    folder = Path(config["general"]["output_dir"]) / name / gage_id
    if not folder.is_dir():
        sys.exit(f"No run output in {folder}. Run the tutorial's sandbox commands first.")
    label = LABELS.get(name, name)

    if "calibration" in simulation["tasks"]:
        period = resolve_time_period(simulation["time"]["calibration"], "simulation.time.calibration", True)
        index = folder / "run_index.yml"
        runs = yaml.safe_load(index.read_text())["runs"] if index.is_file() else []
        runs = [run for run in runs if run["task_type"] == "calibration" and run["status"] == "completed"]
        if not runs:
            sys.exit(f"No completed calibration in {folder}. Run 'sandbox --run -i <config>' first.")
        worker = Path(runs[-1]["worker_dirs"][-1])
        troute_folder = worker / "output_best"
        iterations = (config.get("calibration") or {}).get("optimizer", {}).get("iterations")
        label += f" calibrated (best of {iterations} iterations)" if iterations else " calibrated"
        sim_obs = worker / "output_sim_obs" / "sim_obs_best.parquet"
    else:
        period = resolve_time_period(simulation["time"]["control"], "simulation.time.control")
        troute_folder = folder / "outputs" / "troute"
        sim_obs = None

    files = sorted(troute_folder.glob("troute_output_*.nc"))
    if not files:
        sys.exit(f"No t-route output in {troute_folder}.")
    return Run(
        label=label,
        folder=folder,
        troute=files[-1],
        start=pd.Timestamp(period["evaluation_time"]["start_time"]),
        end=pd.Timestamp(period["evaluation_time"]["end_time"]),
        sim_obs=sim_obs if sim_obs and sim_obs.is_file() else None,
    )


def simulated_flow(path: Path) -> pd.Series:
    with xr.open_dataset(path) as ds:
        # The t-route output holds the gage's outlet: one feature_id.
        flow = ds["streamflow"].isel(feature_id=0).to_series()
    flow.index = pd.to_datetime(flow.index)
    return flow


def observed_flow(configs: list[dict], runs: list[Run], gage_id: str) -> pd.Series:
    for config in configs:
        settings = (config.get("observations") or {}).get("streamflow")
        if settings and settings.get("path"):
            path = Path(str(settings["path"]).replace("<gage_id>", gage_id))
            table = pd.read_csv(path, parse_dates=[settings["time_column"]])
            return table.set_index(settings["time_column"])[settings["value_column"]]
    for run in runs:
        if run.sim_obs is not None:
            table = pd.read_parquet(run.sim_obs)
            return table["obs_flow"].droplevel("variable")
    sys.exit(
        "No observations: none of the configurations has observations.streamflow.path, "
        "and no calibration saved the streamflow it downloaded."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("configs", type=Path, nargs="+", help="tutorial configuration files")
    args = parser.parse_args()

    configs = [load_config(path) for path in args.configs]
    for gage_id in gage_ids(configs[0]):
        runs = [find_run(config, gage_id) for config in configs]
        observed = observed_flow(configs, runs, gage_id)
        start, end = runs[0].start, runs[0].end

        figure, axis = plt.subplots(figsize=(10, 4))
        observed_window = observed.loc[start:end]
        axis.plot(observed_window.index, observed_window, color="black", linewidth=0.8, label="USGS observed")
        print(f"Gage {gage_id}, from {start} to {end} (spinup left out). KGE and NSE: 1 is a perfect match.")
        for run, color in zip(runs, COLORS):
            both = pd.concat(
                [simulated_flow(run.troute).rename("simulated"), observed.rename("observed")], axis=1
            ).loc[run.start:run.end].dropna()
            kge = kling_gupta_efficiency(both["observed"], both["simulated"])
            nse = nash_sutcliffe_efficiency(both["observed"], both["simulated"])
            axis.plot(both.index, both["simulated"], color=color, linewidth=0.8,
                      label=f"{run.label}: KGE {kge:.2f}, NSE {nse:.2f}")
            print(f"  {run.label:<36} KGE {kge:6.2f}   NSE {nse:8.2f}   ({len(both)} hours)")
        axis.set_ylabel("Streamflow (m³/s)")
        axis.set_title(f"Gage {gage_id}, {start:%Y-%m-%d} to {end:%Y-%m-%d}")
        axis.legend(fontsize="small")
        figure.tight_layout()
        image = runs[0].folder / f"hydrograph_{gage_id}.png"
        figure.savefig(image, dpi=120)
        plt.close(figure)
        print(f"  Plot: {image}")

    if any("tutorial/1_offline" in str(path.resolve()) for path in args.configs):
        print("\nNext: download the data for the full workflow; see docs/download.md")
        print("(https://ajkhattak.github.io/NextGenSandbox/download/).")
    else:
        print("\nNext: configure your own project; see docs/configuration.md")
        print("(https://ajkhattak.github.io/NextGenSandbox/configuration/).")


if __name__ == "__main__":
    main()
