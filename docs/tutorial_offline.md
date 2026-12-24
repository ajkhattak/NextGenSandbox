# First Run (Offline)

Now that you have installed NextGenSandbox, use the bundled example to run
a one-year simulation and plot simulated streamflow against USGS observations.
The configuration and all inputs are included, so you
don't need internet access, additional downloads, or a USGS API key.

Choose **one** option that matches your [installation method](install.md).

| First run | Choose it if you completed |
| --- | --- |
| [Option 1: First Run with Native Sandbox](#option-1-first-run-with-native-sandbox) | Native Installation on an HPC system or local computer. |
| [Option 2: First Run with a Container](#option-2-first-run-with-a-container) | Container Installation (preview) with Apptainer, SingularityCE, or Docker. |

The example covers Champlin Creek on Long Island, New York (USGS gage
01308000, three divides, 58.5 km²), from October 2016 through September 2017.
It uses PET for evapotranspiration, CFE for runoff, and t-route for routing
to the gage. On HPC, use a node where your site allows a short serial run.

## Option 1: First Run with Native Sandbox

Follow these instructions if you completed [Native Installation](install.md#option-1-native-installation).
All three native setup paths use the same commands. From the `NextGenSandbox`
repository folder, run:

```bash
source ./sandbox_activate.sh
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

`--conf` writes the model configuration files, `--run` runs ngen and t-route,
and the Python script saves the plot and prints the scores.
Skip Option 2 and go to [What You Should See](#what-you-should-see).

## Option 2: First Run with a Container

Follow these instructions if you completed [Container Installation](install.md#option-2-container-installation).
Choose the method that matches your system:

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer on HPC

From the repository folder prepared during [HPC setup](container_hpc.md),
run the example with `--container`:

```bash
source ./sandbox_activate.sh
sandbox --container --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
```

Then make the plot using Python **inside the image**. Stay in the same
folder. For SingularityCE, replace `apptainer` with `singularity` below.

```bash
IMAGE="${SANDBOX_CONTAINER_IMAGE:-$PWD/nextgen-sandbox.sif}"
apptainer run --cleanenv --bind "$PWD:/work" --pwd /work "$IMAGE" \
  python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

The results stay in your checkout. Skip Docker and go to
[What You Should See](#what-you-should-see).

### Docker on a Local Machine

After [Docker setup](container_local.md), keep Docker running and open a
terminal in an empty, writable folder. This command copies the example from
the image on the first run, runs it, and makes the plot. No Git clone or
host activation is needed:

```bash
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/work" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash -c \
  'if [ ! -e 1_offline ]; then cp -r /opt/sandbox/examples/tutorial/1_offline .; fi &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml'
```

Docker writes the example and results to `1_offline/` in your current folder.
Later runs reuse that copy, including any changes to the configuration.

## What You Should See

The simulation usually takes 10 to 30 seconds. Starting a container for the
first time can take longer. Look for:

```text
NextGenSandbox run step completed successfully.
```

The plot script prints the scores and the path to the plot:

```text
Gage 01308000, from 2017-01-01 00:00:00 to 2017-09-30 23:00:00 (spinup left out). KGE and NSE: 1 is a perfect match.
  CFE                                  KGE -15.44   NSE  -282.55   (6552 hours)
  Plot: .../1_offline/output/pet_cfe/01308000/hydrograph_01308000.png
```

Open `output/pet_cfe/01308000/hydrograph_01308000.png` in your example
folder. For native and HPC runs, that folder is `examples/tutorial/1_offline/`
in the repository. For Docker, it is `1_offline/` in the folder you started from.

### Check Your Installation

Compare the scores your run printed with these:

| Run | KGE | NSE |
|---|---|---|
| CFE | −15.44 | −282.55 |

Use these reference scores to check the result. If the result differs,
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
1_offline/
├── sandbox_config.yaml            the configuration you ran
├── .sandbox_config.sandbox.yaml   the same, with full paths (written by sandbox)
├── data/                          the inputs, shipped with the repository
│   ├── gage_01308000.gpkg         the basin's hydrofabric: divides, flowpaths, attributes
│   ├── forcing_01308000.nc        hourly AORC atmospheric forcing for each divide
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

To run again from scratch, move the `output/` folder out of your example
folder first. This preserves your earlier results.

## Try a Change

Open `sandbox_config.yaml` in your example folder. Change the spinup to
`"6 months"`, move the previous `output/` aside, then repeat the commands
for your route. Compare the scores and the plot.

## If It Fails

- **`sandbox: command not found`**: for native or HPC container runs, run
  `source ./sandbox_activate.sh` from the repository folder. Use `--container`
  only for the HPC container route. For Docker, run the full Docker command above.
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
