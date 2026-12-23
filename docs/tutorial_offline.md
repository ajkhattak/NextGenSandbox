# First Run (Offline)

Run NextGen for a small basin, for one year, with data that ships in the
repository: no downloads and no internet. It proves the installation works and
shows what a Sandbox run makes, in under a minute.

The basin is USGS gage 01308000, Champlin Creek on Long Island, New York: three
catchments (divides) of the hydrofabric, 58.5 km² in all. The run uses water
year 2017 (October 2016 to September 2017) and one formulation: PET for
evapotranspiration, CFE for runoff, and t-route for routing to the gage.

## Before You Start

Finish your chosen [installation](install.md), then use **one** of the three
run methods below. No additional input downloads or project configuration
are required. A first container start may take longer than the simulation.

## Run It

### Native Installation

From the repository folder, load and check the native installation:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

The check's **Build Status** should report ngen, the models, and t-route as up
to date. Then run:

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

### Apptainer on HPC

From the repository folder prepared during [HPC setup](container_hpc.md),
load its settings and use the image you already pulled:

```bash
source ./sandbox_activate.sh
IMAGE="$PWD/nextgen-sandbox.sif"
apptainer run --cleanenv --bind "$PWD:/work" --pwd /work "$IMAGE" bash -c \
  'sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml &&
   python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml'
```

Use a node where your site allows a short serial simulation. The repository
is mounted at `/work`, so outputs stay in your checkout. No native model build
or host Python environment is needed for this run.

### Docker on a Local Machine

After [Docker setup](container_local.md), open a terminal in an empty folder.
The image contains the example, so no Git clone or host activation is needed:

```bash
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/work" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash -c \
  'cp -r /opt/sandbox/examples/tutorial/1_offline . &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml'
```

Docker writes the example and its results under `1_offline/` in that folder.
In the paths below, replace `examples/tutorial/1_offline/` with `1_offline/`
for this method. To run again, omit the `cp -r` line; do not copy the example
into itself. The files belong to your user.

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

Use these reference scores to check the result. The input data and pinned
model code are the same for all three methods. If the result differs,
use [If It Fails](#if-it-fails); check the native build or the image version
appropriate to your installation.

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
  `source ./sandbox_activate.sh` for a native build. For a container, use the
  full Apptainer or Docker command above, not a bare host `sandbox` command.
- **Your scores differ from the table**: a component is not at its pinned
  version, or the build differs. With a native installation,
  `./bootstrap.sh --check` names out-of-date components. For containers, check
  the [image version](container.md#choose-a-version); rebuilding host models
  does not change the image.
- **The run stops with `NextGen run failed`**: the error above it comes from
  ngen. With a native installation, run `./bootstrap.sh --check`; a model that
  is not up to date is rebuilt by `./bootstrap.sh --all`. With a container,
  keep the full error and image version. See [Diagnostics](diagnostics.md).
- **`No run output in ...`** from the plot script: run the `sandbox` command
  first, from the same repository.

## Next: Download Data

Continue to [Download Data](download.md): the hydrofabric and model files that
the [full workflow](tutorial_online.md) needs, about 2.6 GB, downloaded once.
