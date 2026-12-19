"""Plot a tutorial run's streamflow against the observations, with KGE and NSE.

Run it with the Sandbox environment active, after `sandbox --conf --run`:

    python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml

It reads the run's t-route output at the gage, leaves out the spinup, scores
the evaluation period as calibration does (hydrotools KGE and NSE), and saves
hydrograph_<gage_id>.png next to the run's outputs.
"""
from __future__ import annotations

import argparse
import sys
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


def load_config(path: Path) -> dict:
    with path.open() as file:
        config = yaml.safe_load(file)
    return resolve_config_paths(config, path.resolve().parent)


def gage_ids(config: dict) -> list[str]:
    folder = Path(config["general"]["gages"]["gpkg"]["dir"]).parent
    return sorted(p.stem.removeprefix("gage_") for p in folder.glob("gage_*.gpkg"))


def run_folder(config: dict, gage_id: str) -> Path:
    label = (config.get("simulation") or {}).get("label") or next(iter(config["formulations"]))
    folder = Path(config["general"]["output_dir"]) / label / gage_id
    if not folder.is_dir():
        sys.exit(f"No run output in {folder}. Run 'sandbox --conf --run -i <config>' first.")
    return folder


def simulated_flow(folder: Path) -> pd.Series:
    files = sorted((folder / "outputs" / "troute").glob("troute_output_*.nc"))
    if not files:
        sys.exit(f"No t-route output in {folder / 'outputs' / 'troute'}.")
    with xr.open_dataset(files[-1]) as ds:
        # The t-route output holds the gage's outlet: one feature_id.
        flow = ds["streamflow"].isel(feature_id=0).to_series()
    flow.index = pd.to_datetime(flow.index)
    return flow.rename("simulated")


def observed_flow(config: dict, gage_id: str) -> pd.Series:
    settings = config["observations"]["streamflow"]
    path = Path(str(settings["path"]).replace("<gage_id>", gage_id))
    table = pd.read_csv(path, parse_dates=[settings["time_column"]])
    flow = table.set_index(settings["time_column"])[settings["value_column"]]
    return flow.rename("observed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("config", type=Path, help="the tutorial's sandbox_config.yaml")
    args = parser.parse_args()

    config = load_config(args.config)
    period = resolve_time_period(config["simulation"]["time"]["control"], "simulation.time.control")
    start = pd.Timestamp(period["evaluation_time"]["start_time"])
    end = pd.Timestamp(period["evaluation_time"]["end_time"])

    for gage_id in gage_ids(config):
        folder = run_folder(config, gage_id)
        both = pd.concat([simulated_flow(folder), observed_flow(config, gage_id)], axis=1)
        both = both.loc[start:end].dropna()
        kge = kling_gupta_efficiency(both["observed"], both["simulated"])
        nse = nash_sutcliffe_efficiency(both["observed"], both["simulated"])

        figure, axis = plt.subplots(figsize=(10, 4))
        axis.plot(both.index, both["observed"], color="black", linewidth=0.8, label="USGS observed")
        axis.plot(both.index, both["simulated"], color="tab:blue", linewidth=0.8, label="Simulated (t-route)")
        axis.set_ylabel("Streamflow (m³/s)")
        axis.set_title(f"Gage {gage_id}, {start:%Y-%m-%d} to {end:%Y-%m-%d}: KGE {kge:.2f}, NSE {nse:.2f}")
        axis.legend()
        figure.tight_layout()
        image = folder / f"hydrograph_{gage_id}.png"
        figure.savefig(image, dpi=120)
        plt.close(figure)

        print(f"Gage {gage_id}: {len(both)} hours scored, from {start} to {end} (spinup left out)")
        print(f"  KGE {kge:.2f}   NSE {nse:.2f}   (1 is a perfect match)")
        print(f"  Plot: {image}")

    print("\nNext: configure your own project; see docs/configuration.md")
    print("(https://ajkhattak.github.io/NextGenSandbox/configuration/).")


if __name__ == "__main__":
    main()
