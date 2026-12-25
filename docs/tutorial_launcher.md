# Launcher Example (5 Gages)

Run a complete campaign using the supplied `gages.csv` and
`launcher_config.yaml`. Sandbox Launcher calibrates CFE for each gage,
then tests the calibrated parameters on a later water year. You don't
need to create a project file or run the two-gage example first.

## Before You Start

- Complete [Download Data](download.md). This example needs the CONUS
  hydrofabric, not the LSTM or dHBV files.
- Set your [USGS API key](observations.md#api-key) for the streamflow
  download. For native and HPC container runs, set it in
  `sandbox_settings.sh`. Docker users can enter it in the host terminal below.
- Prepare the inputs on a machine with access to AWS and USGS. On HPC,
  use a writable checkout visible to both the preparation and compute nodes.

Choose **one** route. All commands use the example folder `3_launcher/`,
not the `my_project/` folder from the earlier guides.
If you're still in `my_project/` with Sandbox active, run `cd "$SANDBOX_DIR"`
on the native or HPC host. For Docker, leave the project shell with `exit`
before starting the example.

| How you installed Sandbox | Where to start |
| --- | --- |
| Native on HPC or a local computer | [Option 1: Run the Example with Native Sandbox](#option-1-run-the-example-with-native-sandbox) |
| Apptainer, SingularityCE, or Docker | [Option 2: Run the Example with a Container](#option-2-run-the-example-with-a-container) |

## Option 1: Run the Example with Native Sandbox

From the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd examples/tutorial/3_launcher
CONFIG=launcher_config.yaml
```

Use the **Native or Docker** commands to prepare and check the inputs.
Skip Option 2 and go to [Step 1](#step-1-check-the-example).

## Option 2: Run the Example with a Container

Use the **full** image. Choose the method for your system:

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

Start in the `NextGenSandbox` repository folder **on the host**. The
launcher needs access to Slurm, so don't open a shell inside the image.

```bash
source ./sandbox_activate.sh
cd examples/tutorial/3_launcher
CONFIG=launcher_config.yaml
```

Use the **HPC container** commands below. They include `--container` to run
the models in the image. Skip Docker and go to [Step 1](#step-1-check-the-example).

### Docker on a Local Machine

**On the host**, start Docker and open a terminal in the folder containing
`sandbox_data/` from [Docker downloads](download.md#docker-on-a-local-machine).
If you haven't set your key in this terminal, run the following line,
paste your key, and press Enter. The key won't appear on screen.

```bash
read -s API_USGS_PAT && export API_USGS_PAT
```

Open the container from that same terminal:

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

**Inside Docker**, run this block. It copies the example only on the first
visit, so reopening the container keeps your edits and results.

```bash
if [ ! -d 3_launcher ]; then
  cp -r /opt/sandbox/examples/tutorial/3_launcher .
fi
cd 3_launcher
CONFIG=launcher_config.yaml
```

Stay inside Docker for the remaining steps. Use the **Native or Docker**
commands without `--container` and run locally. Your `3_launcher/` folder
is next to `sandbox_data/` on the host.

## Step 1: Check the Example

In the terminal you just prepared, confirm that both files are present:

```bash
ls "$CONFIG" gages.csv
```

You should see `launcher_config.yaml` and `gages.csv`. If either is missing,
stop and repeat the folder setup for your route. Keep this terminal open.

| Gage | Name | Area (km²) |
|---|---|---|
| 02082950 | Little Fishing Creek near White Oak, NC | 458 |
| 08023080 | Bayou Grand Cane near Stanley, LA | 188 |
| 08050840 | Range Creek near Collinsville, TX | 76 |
| 08070500 | Caney Creek near Splendora, TX | 272 |
| 08166200 | Guadalupe River at Kerrville, TX | 1,321 |

Each run is scored on one full water year (October to September), after three
months of spinup, which are not scored. Validation uses a different year:

| Run | Spinup | Scored |
|---|---|---|
| Calibration | July to September 2015 | October 2015 to September 2016 (water year 2016) |
| Validation | July to September 2016 | October 2016 to September 2017 (water year 2017) |

The example uses five DDS iterations to demonstrate the workflow, not to
produce a final calibration. Leave the gages, dates, and model unchanged.

- **HPC with Slurm:** In `launcher_config.yaml`, uncomment and set
  `launcher.slurm.account` and `partition` only if your site requires them.
  The example allows five active worker jobs, up to four MPI tasks per
  basin, and requests one hour and 8 GB per worker job. Check your
  [site and campaign limits](launcher_reference.md#limits) before submitting.
- **Local computer or Docker:** The default runs up to two experiments at
  once, each using up to four processes. For a smaller machine, set
  `launcher.local.max_workers` and `simulation.partitioning.max_procs` to
  `1`. You don't need a Slurm account. Edit the file on the host if needed.

## Step 2: Prepare the Inputs

Run **one block** for your route, one command at a time. First subset the
basins, then prepare hourly atmospheric forcing, then download observed
streamflow. These commands use `sandbox`, not `sandbox-launcher`.

**Native or Docker**

```bash
sandbox --subset -i "$CONFIG" --jobs 1
sandbox --forc -i "$CONFIG" --jobs 1
sandbox download usgs_streamflow -i "$CONFIG" --jobs 1
```

**HPC container**

```bash
sandbox --container --subset -i "$CONFIG" --jobs 1
sandbox --container --forc -i "$CONFIG" --jobs 1
sandbox --container download usgs_streamflow -i "$CONFIG" --jobs 1
```

- For subsetting and forcing, look for **5 successes and 0 failures**
  before continuing. A message that `sandbox` ignores launcher settings is
  normal during input preparation. `--jobs 1` prepares one gage at a time;
  it doesn't limit how many experiments run together.
- For streamflow, confirm the five IDs, dates, and folder
  `observations/streamflow/` before answering `y`. Check
  `hourly_streamflow_qc.csv` in that folder for gaps in coverage.

If a step fails, [resume that step](#if-a-step-fails) before continuing.

## Step 3: Check the Campaign

**Native or Docker**

```bash
sandbox-launcher check --config "$CONFIG"
```

**HPC container**

```bash
sandbox-launcher --container check --config "$CONFIG"
```

Check that the report lists **5 mapped gages**, **1 formulation**
(`pet_cfe`), and the input files for each gage. It should end with:

```text
Launcher configuration and required resources look valid.
```

This check doesn't launch anything. The launcher will generate the model
configurations for each gage, so don't run `sandbox --conf` separately.

## Step 4: Preview and Start

Choose [HPC with Slurm](#a-hpc-with-slurm) or
[local execution](#b-local-computer). Run the preview first. On a fresh
campaign, expect one planned calibration per gage. Validation follows
calibration automatically.

### A. HPC with Slurm

Use a host where your site permits `sbatch`. If you changed terminals,
repeat your route's activation, `cd`, and `CONFIG` commands first.

**Preview only.** Use the command for your installation.

Native HPC:

```bash
sandbox-launcher dryrun --backend slurm --config "$CONFIG"
```

HPC container:

```bash
sandbox-launcher --container dryrun --backend slurm --config "$CONFIG"
```

Review the five `Would submit` lines, including time and memory. The
preview can show one MPI task per gage before the launcher generates
partitions. The actual jobs can use up to four with the supplied settings.

**Submit once** using the same route.

Native HPC:

```bash
sandbox-launcher submit --config "$CONFIG"
```

HPC container:

```bash
sandbox-launcher --container submit --config "$CONFIG"
```

Slurm first queues the coordinator, `tutorial_launcher`. It submits and
monitors worker jobs. You can log out after submission. Skip local execution
and go to [Step 5](#step-5-verify-all-five-experiments).

### B. Local Computer

In your native terminal or inside Docker, preview the five experiments:

```bash
sandbox-launcher dryrun --backend local --config "$CONFIG"
```

Check for `Would run locally` beside each gage ID. When ready, start:

```bash
sandbox-launcher run --backend local --config "$CONFIG"
```

Keep the terminal open until the command returns. Then check the results
before exiting Docker.

## Step 5: Verify All Five Experiments

Use the same folder and terminal as before. If you reconnected, repeat
your route's setup commands, **not** the submission.

**Native or Docker**

```bash
sandbox-launcher status --detailed --config "$CONFIG"
```

**HPC container**

```bash
sandbox-launcher --container status --detailed --config "$CONFIG"
```

On Slurm, repeat this command to follow progress. On a local machine,
a message about `squeue` or unavailable scheduler status is normal without
Slurm. The launcher can still identify completed runs from their files.

The campaign is finished when **all five rows** show `COMPLETED` and
`DONE` under Validation. The summary should include:

```text
TOTAL              | 5
COMPLETED          | 5
```

## Find Your Results

Once all five experiments finish, export their saved metrics and
streamflow. From `3_launcher/`, run:

**Native or Docker**

```bash
sandbox results output
```

**HPC container**

```bash
sandbox --container results output
```

Expect **10 rows** in `output/summary/metrics.parquet`: the best calibration
and the validation for each gage. Both rows should have the same
`best_iteration` for that gage. The corresponding time series are in
`output/summary/streamflow.parquet`. See
[Export Results](workflow.md#export-results-optional) for the column names.

Open the `3_launcher/` folder on the host. For native and HPC container runs,
it's under `examples/tutorial/` in the repository. Docker users can type
`exit` and open `3_launcher/` next to `sandbox_data/`.

```text
3_launcher/
├── input/<gage_id>/                 basin and atmospheric forcing
├── observations/streamflow/         observed streamflow and coverage report
└── output/
    ├── summary/                     exported results for all five gages
    │   ├── metrics.parquet
    │   └── streamflow.parquet
    ├── launcher/, logs/             coordinator files and job logs (Slurm)
    └── pet_cfe/<gage_id>/
        ├── run_index.yml            links each task to its worker folder
        └── <time>_worker/           one for calibration, one for validation
            ├── metrics.parquet      KGE, NSE, and other scores
            └── output_sim_obs/      simulated and observed streamflow
```

## If a Step Fails

- **Input preparation:** check the failed gage's logs under `logs/` in
  `3_launcher/`. Repeat the failed subset or forcing command with
  `--resume` appended. For streamflow, append `--skip-existing` instead.
- **Campaign check:** correct any missing inputs listed in the report,
  then repeat Step 3. Don't submit until the check passes.
- **Experiment stopped:** read the local terminal error or the Slurm job's
  `.err` file under `output/logs/`. Check [When Work Stops](launcher.md#when-work-stops)
  before restarting. Don't resubmit while the coordinator is still active.

## Use Your Own Gages

Copy **only** `launcher_config.yaml` and `gages.csv` into a new campaign
folder. Replace the IDs in the `STAID` column, preserving leading zeros.
If you rename that column, update `general.gages.file.column`. Adjust the
periods, atmospheric forcing coverage, and iteration count for your study.
See [Scale with Launcher](launcher.md) for the complete configuration workflow.
