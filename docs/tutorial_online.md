# Full Workflow (Online)

Return to Champlin Creek, New York (USGS gage `01308000`), the basin from
your [first offline run](tutorial_offline.md). This time you'll prepare the
basin and atmospheric forcing inputs, calibrate CFE, and run two trained models, LSTM
and dHBV. You'll compare all three with observed streamflow on one plot.
The three configuration files are ready to use. No edits are needed.

## Before You Start

- **Data:** Complete [Download Data](download.md). Keep the same data folder
  for this tutorial. You don't need to copy anything from `1_offline/`.
- **Internet:** You need access to AWS for hourly atmospheric forcing data
  and USGS for streamflow. On HPC, use a node where your site permits both downloads
  and short serial simulations.
- **USGS access:** We recommend a [free USGS API key](observations.md#api-key),
  especially on HPC, where users can share a request limit. For native or
  HPC container runs, follow the linked instructions to set `API_USGS_PAT`
  in `sandbox_settings.sh`. Docker users can enter the key below instead.
  Keep it out of the example YAML files.

Choose **one** option that matches your installation, then follow the
[same five steps](#run-it) for all three models.

| Online workflow | Choose it if you completed |
| --- | --- |
| [Option 1: Full Workflow with Native Sandbox](#option-1-full-workflow-with-native-sandbox) | Native Installation on an HPC system or local computer. |
| [Option 2: Full Workflow with a Container](#option-2-full-workflow-with-a-container) | Container Installation (preview) with Apptainer, SingularityCE, or Docker. |

## Option 1: Full Workflow with Native Sandbox

If you completed [Native Installation](install.md#option-1-native-installation),
start in the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd examples/tutorial/2_online
```

Stay in this terminal. Skip Option 2 and go to [Run It](#run-it).
Use the **Native or Docker** commands for Steps 1 to 4.

## Option 2: Full Workflow with a Container

If you completed [Container Installation](install.md#option-2-container-installation),
use the **full** image, which includes the tools for subsetting. Choose
one method:

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

**On the host**, start in the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd examples/tutorial/2_online
```

Stay on the host for all five steps. Use the **HPC container** commands.
`sandbox --container` makes the example folder, downloaded data and any
exported USGS key available inside the image. Skip Docker and go to
[Run It](#run-it).

### Docker on a Local Machine

**On the host**, keep Docker running and open a terminal in the folder
containing `sandbox_data/` from [Docker downloads](download.md#docker-on-a-local-machine).
Do not enter `sandbox_data/`. No Git clone or host activation is needed.

If you have a USGS key and haven't exported it in this terminal, run this
line, paste the key when the terminal waits for input, and press Enter.
The key won't appear on screen.

```bash
read -s API_USGS_PAT && export API_USGS_PAT
```

Start the container from that same terminal:

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

**Inside the container**, run this block. It copies the example on your
first visit and reuses it on later visits:

```bash
if [ ! -d 2_online ]; then
  cp -r /opt/sandbox/examples/tutorial/2_online .
fi
cd 2_online
```

The example and results stay in `2_online/` next to `sandbox_data/` on your
computer. Stay inside Docker and use the **Native or Docker** commands
for Steps 1 to 4, without `--container`.

## Run It

Stay in `2_online/`. Run **one block per step** for your installation.
Wait for each command to finish. If a command fails, [stop and check the error](#if-it-fails).

### 1. Check the Data

**Native or Docker**

```bash
sandbox download --list
```

**HPC container**

```bash
sandbox --container download --list
```

Look for `downloaded` beside **hydrofabric**, **dhbv**, and **lstm**.
Native and HPC container runs show your host data folder. Docker shows
`/data`. If a dataset is missing, check the folder and repeat
[Download Data](download.md) for your installation before continuing.

### 2. Prepare the Basin and Atmospheric Forcing Inputs

Extract the basin from the national hydrofabric, then download hourly AORC
atmospheric forcing data from AWS. Do this **once**. All three models share
the inputs.

**Native or Docker**

```bash
sandbox --subset -i sandbox_config.yaml
sandbox --forc   -i sandbox_config.yaml
```

**HPC container**

```bash
sandbox --container --subset -i sandbox_config.yaml
sandbox --container --forc   -i sandbox_config.yaml
```

Check for `input/01308000/hydrofabric/gage_01308000.gpkg` and atmospheric
forcing files under `input/01308000/forcing/2016_to_2018/`. The folder name uses 2018 as
the end boundary; the downloads cover 2016 and 2017.

### 3. Calibrate CFE

Generate the model configuration, then run the calibration. Sandbox retrieves
observed streamflow from USGS and runs CFE once with the starting parameters
and twice more with adjusted parameters.

**Native or Docker**

```bash
sandbox --conf   -i sandbox_config.yaml
sandbox --run    -i sandbox_config.yaml
```

**HPC container**

```bash
sandbox --container --conf -i sandbox_config.yaml
sandbox --container --run  -i sandbox_config.yaml
```

### 4. Run LSTM and dHBV

These models are already trained. Each command generates its configuration
and runs the model once, without calibration.

**Native or Docker**

```bash
sandbox --conf --run -i sandbox_config_lstm.yaml
sandbox --conf --run -i sandbox_config_dhbv.yaml
```

**HPC container**

```bash
sandbox --container --conf --run -i sandbox_config_lstm.yaml
sandbox --container --conf --run -i sandbox_config_dhbv.yaml
```

### 5. Compare the Hydrographs

**Native**

```bash
python ../plot_hydrograph.py \
    sandbox_config.yaml sandbox_config_lstm.yaml sandbox_config_dhbv.yaml
```

**HPC container**

```bash
sandbox --container plot \
    sandbox_config.yaml sandbox_config_lstm.yaml sandbox_config_dhbv.yaml
```

**Docker**

```bash
python /opt/sandbox/examples/tutorial/plot_hydrograph.py \
    sandbox_config.yaml sandbox_config_lstm.yaml sandbox_config_dhbv.yaml
```

## What You Should See

The script prints three sets of scores and saves one plot showing observed
streamflow and all three simulations. It doesn't open a plot window.
**Docker only:** type `exit` after plotting to return to the host.

Open `output/pet_cfe/01308000/hydrograph_01308000.png` in your example folder:

- **Native or HPC container:** `examples/tutorial/2_online/` in your repository.
- **Docker:** `2_online/` next to `sandbox_data/` on your computer.

### Check Your Results

Compare the scores with these reference values. For both KGE and NSE, 1 is
a perfect match.

| Run | KGE | NSE |
|---|---|---|
| CFE calibrated (best of 2 iterations) | −0.24 | −2.86 |
| LSTM | −4.55 | −65.41 |
| dHBV | −1.32 | −9.08 |

Scores close to these mean subsetting, forcing, calibration, LSTM,
and dHBV all work on your installation. They can differ slightly, because the
forcing and streamflow are downloaded fresh and USGS revises recent records.
A score far from the table, or a missing run, points to the step to check; see
[If It Fails](#if-it-fails).

The scores are not a judgment of the models: two calibration iterations and a
single basin are only a check. dHBV needs a year of forcing before it returns
any flow, so its configuration starts in January 2016 with a 12-month spinup;
all three are scored on January to September 2017.

## What the Run Made

```text
2_online/
├── sandbox_config.yaml, sandbox_config_lstm.yaml, sandbox_config_dhbv.yaml
├── input/01308000/                 shared by the three
│   ├── hydrofabric/gage_01308000.gpkg  the subset basin
│   └── forcing/2016_to_2018/       the forcing, raw and corrected
└── output/
    ├── pet_cfe/01308000/
    │   ├── configs/calibration/    ngen-cal_calib_config.yaml and the model files
    │   ├── <time>_worker/          the calibration's working folder
    │   │   ├── objective_log.txt   the objective of each iteration (lower is better)
    │   │   ├── best_params.txt     last iteration, best iteration, and best score
    │   │   ├── metrics.parquet     KGE, NSE, and other scores of each iteration
    │   │   ├── output_best/        the best run's nexus and t-route output
    │   │   └── output_sim_obs/     simulated and observed streamflow, side by side
    │   ├── run_index.yml           what ran, when, and where its outputs are
    │   └── hydrograph_01308000.png the plot
    ├── lstm/01308000/              a control run, as in the first run
    └── dhbv/01308000/
```

[Calibration](calibration.md) explains the worker folder and its files, and
[Directory Layout](directory_layout.md) describes the rest of the files.

## Optional: Try a Longer Calibration

In your host's `2_online/` folder, edit only `sandbox_config.yaml`:

- Change `calibration.optimizer.iterations` from `2` to `20`.
- Change `general.output_dir` from `"output"` to `"output_20"` to keep
  the first calibration and plot intact.

If you closed your shell, repeat the setup for your route. Then repeat
[Step 3](#3-calibrate-cfe) and [Step 5](#5-compare-the-hydrographs) only.
The new plot goes in `output_20/pet_cfe/01308000/`. It uses the original
LSTM and dHBV runs so you can compare the change in CFE scores.

## If It Fails

- **`sandbox` or `python` is missing**: repeat the setup for your route.
  On an HPC container installation, use `sandbox --container` on the host
  for every step, including plotting. Only Docker uses a container shell.
- **`sandbox_config.yaml` not found**: run `pwd`. The path should end in
  `/2_online`. Return to the example folder for your route.
- **The data folder appears empty**: compare the folder in Step 1 with
  [Download Data](download.md). For Docker, start from the host folder
  containing your original `sandbox_data/`.
- **`--subset` starts a 2.4 GB download**: the hydrofabric is not
  downloaded yet. Let it finish, or stop it and run
  [Download Data](download.md) first.
- **`--forc` cannot reach AWS, or calibration cannot reach USGS**: the
  computer has no internet access, or a proxy blocks it. See
  [Diagnostics](diagnostics.md).
- **USGS rejects a request or reports a limit**: check your
  [API key and request limits](observations.md#api-key). If you change the
  key, repeat the setup for your route so the new key takes effect.
- **LSTM or dHBV fails at `--run`**: see
  [Running LSTM](model_configuration.md#running-lstm) and
  [Running dHBV](model_configuration.md#running-dhbv).

## Next: Configure Your Project

Continue to [Configure Your Project](configuration.md). You'll start with a
separate project template, choose your own gage, and test the calibrated CFE
parameters on a later period. Leave the tutorial files and results in place.
