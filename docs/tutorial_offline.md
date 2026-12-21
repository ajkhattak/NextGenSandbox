# First Run (Offline)

Run NextGen for a small basin, for one year, with data that ships in the
repository: no downloads and no internet. It proves the installation works and
shows what a Sandbox run makes, in under a minute.

The basin is USGS gage 01308000, Champlin Creek on Long Island, New York: three
catchments (divides) of the hydrofabric, 58.5 km² in all. The run uses water
year 2017 (October 2016 to September 2017) and one formulation: PET for
evapotranspiration, CFE for runoff, and t-route for routing to the gage.

## Before You Start

Finish the [installation](install.md), then load the environment in this
terminal:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

The check's **Build Status** should report ngen, the models, and t-route as up
to date. Run the commands on this page from the repository folder.

## Run It

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

`sandbox --conf` writes the model configuration files and `--run` runs ngen and
t-route. The second command plots the simulated streamflow against the
observations and scores it.

## What You Should See

The run takes 10 to 30 seconds and ends with:

```text
NextGenSandbox run step completed successfully.
```

The plot script prints the score and where it saved the plot:

```text
Gage 01308000, from 2017-01-01 00:00:00 to 2017-09-30 23:00:00 (spinup left out). KGE and NSE: 1 is a perfect match.
  CFE                                  KGE -16.08   NSE  -304.87   (6552 hours)
  Plot: .../examples/tutorial/1_offline/output/pet_cfe/01308000/hydrograph_01308000.png
```

### Check Your Installation

Compare the scores your run printed with these:

| Run | KGE | NSE |
|---|---|---|
| CFE | −16.08 | −304.87 |

The same numbers, to two decimals, mean ngen, the models, and t-route are
built and run as they should: the data ships with the repository, so every
installation gets the same result. Different numbers mean a component differs
from the pinned version; run `./bootstrap.sh --check`, and see
[If It Fails](#if-it-fails).

The scores are not a judgment of the model: this run is not calibrated, and
is only a check. KGE (Kling-Gupta efficiency) and NSE (Nash-Sutcliffe
efficiency) are 1 for a perfect match. The first 3 months are spinup, for the
model's stores to fill from their starting values, and are left out of the
score.

## What the Run Made

The tutorial folder now holds:

```text
examples/tutorial/1_offline/
├── sandbox_config.yaml            the configuration you ran
├── .sandbox_config.sandbox.yaml   the same, with full paths (written by sandbox)
├── data/                          the inputs, shipped with the repository
│   ├── gage_01308000.gpkg         the basin's hydrofabric: divides, flowpaths, attributes
│   ├── forcing_01308000.nc        hourly AORC weather for each divide
│   └── streamflow_01308000.csv    hourly USGS streamflow at the gage, in m³/s
└── output/pet_cfe/01308000/       one folder per formulation and gage
    ├── configs/control/           the files Sandbox wrote for ngen
    │   ├── realization_pet_cfe_t-route.json   which models run, and their files
    │   ├── cfe-s/, pet/           one model configuration per divide
    │   └── troute_config.yaml     the routing configuration
    ├── outputs/
    │   ├── div/                   one CSV file per divide and per nexus
    │   └── troute/                streamflow routed to the gage (NetCDF)
    └── hydrograph_01308000.png    the plot
```

- **`data/`** holds what you would otherwise prepare. The
  [full workflow](tutorial_online.md) makes these with `sandbox --subset` (the
  hydrofabric) and `sandbox --forc` (the forcing), and calibration downloads
  the streamflow.
- **`configs/control/`**: `control` is the task, a single run without
  calibration. `realization_pet_cfe_t-route.json` is ngen's main input: the
  models, their order, and the configuration file of each model for each
  divide (`cfe-s/cfe_cfg_cat-109790.txt`, for example). Sandbox writes these
  from the model defaults and the hydrofabric's divide attributes; you rarely
  edit them by hand.
- **`outputs/div/`**: `cat-<id>.csv` holds the variables listed under
  `simulation.outputs.divide_variables` in the configuration, here rainfall
  (`RAIN_RATE`), actual evapotranspiration (`ACTUAL_ET`), and runoff
  (`Q_OUT`), in meters per hour. `nex-<id>_output.csv` is the flow, in m³/s,
  that reaches each nexus, the point where a divide drains into the stream
  network.
- **`outputs/troute/`**: t-route routes that flow down the stream network. Its
  `streamflow` at the outlet is what the plot compares with the gage.

[Directory Layout](directory_layout.md) describes every folder a run can make,
including the calibration and validation folders.

To run again from scratch, delete `examples/tutorial/1_offline/output`. Git
ignores it, and the `.sandbox.yaml` copy.

## Try a Change

The configuration is short; open
`examples/tutorial/1_offline/sandbox_config.yaml` and read it. Paths in it are
relative to its own folder, so it runs from any clone. To see a setting at work,
change the spinup to `"6 months"`, run both commands again, and compare the
scores and the plot.

## If It Fails

- **`sandbox: command not found`**: the environment is not loaded. Run
  `source ./sandbox_activate.sh`.
- **Your scores differ from the table**: a component is not at its pinned
  version. `./bootstrap.sh --check` names it, and `./bootstrap.sh --all`
  rebuilds it.
- **The run stops with `NextGen run failed`**: the error above it comes from
  ngen. Run `./bootstrap.sh --check`; a model that is not up to date is rebuilt
  by `./bootstrap.sh --all`. See [Diagnostics](diagnostics.md).
- **`No run output in ...`** from the plot script: run the `sandbox` command
  first, from the same repository.

## Next: Download Data

Continue to [Download Data](download.md): the hydrofabric and model files that
the [full workflow](tutorial_online.md) needs, about 2.6 GB, downloaded once.
