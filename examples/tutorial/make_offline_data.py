"""Write the offline tutorial's data from the files the online workflow makes.

For maintainers; tutorial users never run it. The offline stage ships a copy of
what the online stage produces for the same gage and period, so the two stay
one dataset:

- the gage's geopackage, from ``sandbox --subset``;
- its forcing, from ``sandbox --forc`` (the ``*_corrected_rechunked.nc`` file),
  cut to the tutorial period and compressed;
- its hourly streamflow, from ``utils/python/download_usgs_streamflow.py``, cut
  to the same period.

Run stage 2's --subset and --forc first (docs/tutorial_online.md), then, with
the Sandbox environment active, from the repository root:

    python examples/tutorial/make_offline_data.py \\
        --gpkg   examples/tutorial/2_online/input/01308000/hydrofabric/gage_01308000.gpkg \\
        --forcing examples/tutorial/2_online/input/01308000/forcing/2016_to_2018/gage_01308000_2016_to_2018_corrected_rechunked.nc \\
        --streamflow <obs_dir>/gage_01308000_hourly_streamflow.csv

Then run the offline stage and check its plot and KGE (docs/tutorial_offline.md).
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

HERE = Path(__file__).resolve().parent
DATA = HERE / "1_offline" / "data"
GAGE = "01308000"
START = "2016-10-01 00:00:00"
END = "2017-09-30 23:00:00"


def write_forcing(source: Path, target: Path) -> None:
    """Keep the hours from START to END and compress every variable."""
    with xr.open_dataset(source, decode_times=False) as ds:
        ds = ds.load()
    # Time holds seconds since 1970 for each catchment; the rows are the same.
    seconds = ds["Time"].isel({"catchment-id": 0}).values
    times = pd.to_datetime(seconds, unit="s")
    keep = np.flatnonzero((times >= pd.Timestamp(START)) & (times <= pd.Timestamp(END)))
    expected = len(pd.date_range(START, END, freq="h"))
    if len(keep) != expected:
        raise SystemExit(f"{source} has {len(keep)} of the {expected} hours from {START} to {END}")
    ds = ds.isel(time=keep).assign_coords(time=np.arange(len(keep)))
    encoding = {
        name: {"zlib": True, "complevel": 4, "shuffle": True}
        for name in ds.data_vars
    }
    encoding["Time"] = {"zlib": True, "complevel": 4, "shuffle": True}
    target.unlink(missing_ok=True)
    ds.to_netcdf(target, encoding=encoding)


def write_streamflow(source: Path, target: Path) -> None:
    flow = pd.read_csv(source, parse_dates=["value_time"])
    keep = (flow["value_time"] >= pd.Timestamp(START)) & (flow["value_time"] <= pd.Timestamp(END))
    flow = flow[keep]
    if flow.empty:
        raise SystemExit(f"{source} has no values from {START} to {END}")
    flow.to_csv(target, index=False, date_format="%Y-%m-%d %H:%M:%S")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--gpkg", type=Path, required=True, help="the gage's geopackage")
    parser.add_argument("--forcing", type=Path, required=True, help="the gage's *_corrected_rechunked.nc")
    parser.add_argument("--streamflow", type=Path, required=True, help="the gage's hourly streamflow CSV")
    args = parser.parse_args()

    DATA.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.gpkg, DATA / f"gage_{GAGE}.gpkg")
    write_forcing(args.forcing, DATA / f"forcing_{GAGE}.nc")
    write_streamflow(args.streamflow, DATA / f"streamflow_{GAGE}.csv")
    for path in sorted(DATA.iterdir()):
        print(f"{path.relative_to(HERE)}  {path.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
