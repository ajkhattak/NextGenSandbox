# Run Your Project

Use the file you prepared in [Configure Your Project](configuration.md) to
run your first experiment. The starter project calibrates CFE for one USGS
gage, then tests the calibrated parameters on a later period. **One run
command performs both tasks.**

## Before You Start

- Have `my_project/configs/my_project.yaml` ready. Use the same installation
  and data folder you used to check this file.
- Prepare inputs where you can access AWS and USGS. On HPC, use a node where
  your site permits downloads. If your compute node has no internet access,
  [configure local streamflow](configuration.md#3-choose-how-to-get-observed-streamflow)
  and download it in Step 2 before submitting a job.
- If you **just checked the file** and still have that terminal open,
  go straight to [Step 2: Prepare the Inputs](#step-2-prepare-the-inputs).
  Otherwise, choose one route below.

| How you installed Sandbox | Where to start |
| --- | --- |
| Native on HPC or a local computer | [Option 1: Run Your Project with Native Sandbox](#option-1-run-your-project-with-native-sandbox) |
| Apptainer, SingularityCE, or Docker | [Option 2: Run Your Project with a Container](#option-2-run-your-project-with-a-container) |

## Option 1: Run Your Project with Native Sandbox

In a new terminal, start in the `NextGenSandbox` repository folder. These
commands assume `my_project/` is beside the repository:

```bash
source ./sandbox_activate.sh
cd ../my_project
```

Stay in `my_project/`. Skip Option 2 and go to [Step 1](#step-1-check-the-configuration).
Use the **Native or Docker** commands below.

## Option 2: Run Your Project with a Container

Use the **full** image for subsetting. Choose your runtime:

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

Start in the `NextGenSandbox` repository folder **on the host**.

```bash
source ./sandbox_activate.sh
cd ../my_project
```

Stay on the host in `my_project/`. Use the **HPC container** commands below.
The `--container` flag runs each command inside the image and mounts your
project and shared data folder. Skip Docker and go to [Step 1](#step-1-check-the-configuration).

### Docker on a Local Machine

If you already have the project's Docker shell open in `/work`, go to
[Step 1](#step-1-check-the-configuration). Otherwise, start Docker. **On the
host**, open a terminal in the folder containing both `my_project/` and
`sandbox_data/`. Set your [USGS key](tutorial_online.md#docker-on-a-local-machine)
in that terminal if needed, then run:

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD/my_project:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

Stay **inside the container** in `/work`, which is `my_project/` on your
computer. Use the **Native or Docker** commands below, without `--container`.
Do not copy the starter files again.

## Step 1: Check the Configuration

Use **only the command for your route** at each step. Wait for it to finish
before continuing. If a command fails, [check the error](#when-a-step-fails)
before trying the next one.

**Native or Docker**

```bash
sandbox validate -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container validate -i configs/my_project.yaml
```

Look for `no problems found` or `0 errors`. A note about a missing input
folder is normal before subsetting. [Fix any errors](configuration.md#check-your-configuration)
and repeat the check. This checks the YAML, not the model's performance.

## Step 2: Prepare the Inputs

Start in `my_project/` (native or HPC host) or `/work` (Docker shell).
Use **one command per step**: **Native or Docker** for native installations
and Docker shells, **HPC container** for Apptainer or SingularityCE on the host.

For the starter project, prepare the basin first and atmospheric forcing
second. You only need to do this once for the same basin and dates.

### Prepare the hydrofabric

Skip this step only if you configured [existing GeoPackages](configuration_reference.md#gage-list).
Otherwise, extract your basin from the [downloaded hydrofabric](download.md).

**Native or Docker**

```bash
sandbox --subset -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container --subset -i configs/my_project.yaml
```

Look for `NextGenSandbox subset step completed successfully.` For the
example gage, the basin file is `input/01308000/hydrofabric/gage_01308000.gpkg`.
For another gage, substitute your own ID when looking for the results.

### Prepare atmospheric forcing

Skip this step if you configured [existing forcing files](configuration_reference.md#forcing-sources)
with `rechunk: false`. Otherwise, download hourly AORC data from AWS and
average it over each divide. Longer periods take more time.

**Native or Docker**

```bash
sandbox --forc -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container --forc -i configs/my_project.yaml
```

Look for `NextGenSandbox forcing step completed successfully.` The starter
stores the NetCDF files under `input/01308000/forcing/`.

### Prepare streamflow

- **`observations: {}` with internet access during the run:** skip to
  [Step 3](#step-3-generate-model-configuration). Sandbox retrieves USGS
  observations when it runs.
- **`observations.streamflow` with files already in place:** skip to Step 3.
- **`observations.streamflow` with files still needed:** download them now,
  while you have internet access. Use your [USGS key](observations.md#api-key).

**Native or Docker**

```bash
sandbox download usgs_streamflow -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container download usgs_streamflow -i configs/my_project.yaml
```

Check the gage, dates (including spinup), and destination shown before
confirming. For the starter's local observations option, look in
`observations/streamflow/` for `gage_01308000_hourly_streamflow.csv` and
`hourly_streamflow_qc.csv`. Check the coverage report for missing hours.
See [Download Local USGS Streamflow](observations.md#download-local-usgs-streamflow)
for other download options.

**Submitting a Slurm job instead of running interactively?** Once the inputs
are ready, follow the [Slurm example](#submit-a-slurm-job) instead of
running Steps 3 to 5 here.

## Step 3: Generate Model Configuration

Turn your project YAML into the files ngen, t-route, and ngen-cal use.

**Native or Docker**

```bash
sandbox --conf -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container --conf -i configs/my_project.yaml
```

Look for `NextGenSandbox configuration step completed successfully.`
The starter writes files under `output/pet_cfe/01308000_pet_cfe/configs/`.
The suffix `_pet_cfe` comes from `simulation.label`. To change a setting,
edit `configs/my_project.yaml` and repeat this step rather than editing the
generated files.

## Step 4: Inspect the Run Command

Preview the run without executing it. Use `--dryrun` on its own, not
alongside `--conf` or `--run`.

**Native or Docker**

```bash
sandbox --dryrun -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container --dryrun -i configs/my_project.yaml
```

Check the gage and paths in the output. For the starter project, this
message is **expected**:

```text
Dry run: skipping validation because calibration state was not generated.
```

The preview doesn't fit any parameters. The real run below creates the
calibration state and uses it for validation.

## Step 5: Run the Simulation

**Native or Docker**

```bash
sandbox --run -i configs/my_project.yaml
```

**HPC container**

```bash
sandbox --container --run -i configs/my_project.yaml
```

## What You Should See

Wait for the **Step 5** command to finish with:

```text
NextGenSandbox run step completed successfully.
```

The preview can also print that message. To confirm the actual experiment
finished, open **`output/pet_cfe/01308000_pet_cfe/run_index.yml`** in your
project folder. Use your own gage ID if you changed it.

Find the latest entries with `status: completed` for **both calibration and
validation**. An earlier `status: dryrun` is just the preview. Each entry's
`worker_dirs` points to that task's results. For Docker, a path starting
with `/work/` starts at `my_project/` on the host.

| Task | What to look for in its worker folder |
| --- | --- |
| `calibration` | `objective_log.txt` for iteration scores, `best_params.txt` for the best iteration and score, and `metrics.parquet` for diagnostics. |
| `validation` | `metrics.parquet` for the later period and `output_sim_obs/sim_obs_validation.parquet` for simulated and observed streamflow. |

For the starter's KGE objective, the optimizer minimizes **1 − KGE**. A
lower value in the objective log is better. See [Calibration](calibration.md)
for metrics and [Directory Layout](directory_layout.md) for other files.

### Export Results (Optional)

To take the results into your own analysis tools, run one command from
`my_project/` (or `/work` inside Docker). Pass the **output folder** from
`general.output_dir`, not the YAML file.

**Native or Docker**

```bash
sandbox results output
```

**HPC container**

```bash
sandbox --container results output
```

Open **`output/summary/`** on the host. Docker users can now type `exit`.
The folder contains two tables for the whole project:

| File | Contents |
| --- | --- |
| `metrics.parquet` | One row per experiment and evaluation period. The starter has two rows: best calibration and validation. Each includes the evaluation dates and saved metrics under their original names. |
| `streamflow.parquet` | One row per timestamp per period, with `value_time`, observed flow (`obs_flow`) and simulated flow (`sim_flow`) in m³/s. The series exclude spinup and keep the original time resolution. |

Both tables include `gage_id`, `formulation`, `scenario` (if any) and
`best_iteration`. Validation rows carry the same best DDS iteration or PSO
generation as their calibration. If there is no completed calibration in
the run index, the validation's `best_iteration` is empty.

To match streamflow to its scores within an export, use **`experiment`,
`period` and `period_name`** together. The experiment is the gage folder
relative to the output folder. The period is `calibration` or `validation`;
`period_name` distinguishes multiple validation periods.

For each experiment, Sandbox uses `run_index.yml` to select the latest
completed calibration or restart and the latest completed run of each
subsequent validation period. It ignores failed attempts and previews.
Rerun the command to refresh both files without rerunning the model or
recalculating scores.

If both tasks completed, **your experiment is finished**. The remaining
options are for different execution environments, additional gages, or
reruns. To run a campaign, go to [Sandbox Launcher](launcher.md).

## When a Step Fails

- **Configuration not found:** run `pwd` and `ls configs/my_project.yaml`.
  Start in `my_project/` on the host or `/work` inside Docker.
- **Native Sandbox is not installed:** on an HPC container setup, use
  `sandbox --container` on the host, not plain `sandbox`.
- **Subsetting failed:** look under `input/failed_gages/<gage_id>/` for
  `subsetting_error.txt`. See [Check Subset Basins](basin_area_check.md).
- **A download failed:** check [network access](diagnostics.md#this-computer-cannot-reach-the-data)
  and your [USGS key](observations.md#api-key). For interrupted USGS
  downloads, repeat the streamflow command with `--skip-existing`.
- **Configuration is out of date or forcing dates don't match:** check that
  the atmospheric forcing covers both periods including spinup. Prepare any
  missing inputs, then repeat Step 3 and the preview.
- **Only calibration completed:** check the validation error and the
  corresponding entry in `run_index.yml`. Keep the calibration worker
  and its checkpoint. Don't reset the output folder.

For native installation problems, run `./bootstrap.sh --check` from the
**repository**, not the project folder. For a container, repeat the
[HPC](container_hpc.md) or [Docker](container_local.md) verification on
the same machine. See [Diagnostics](diagnostics.md) for further help.

## Submit a Slurm Job

This optional example replaces Steps 3 to 5 for the **serial DDS starter**.
Complete Steps 1 and 2 first. If the compute node has no internet access,
make sure your configuration points to [local streamflow](#prepare-streamflow)
and the files are already downloaded.

Create `run_project.slurm` in `my_project/`. The example uses an HPC
container. Replace the activation path with your own. **For a native job,
remove `--container` from all three commands.** Add the account, partition,
memory, and time your site requires.

```bash
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --time=04:00:00

set -e
source /path/to/NextGenSandbox/sandbox_activate.sh
export TMPDIR="${TMPDIR:-/tmp}"
sandbox --container --conf -i configs/my_project.yaml
sandbox --container --dryrun -i configs/my_project.yaml
sandbox --container --run -i configs/my_project.yaml
```

Submit **from the project folder** on the host:

```bash
sbatch run_project.slurm
```

Slurm returns a job ID. After the job finishes, check the Slurm output
and [verify both tasks](#what-you-should-see). Don't also run them
interactively. For parallel runs, request enough tasks for the model's
partitions, multiplied by the worker pool size for PSO calibration.
For a campaign, use [Sandbox Launcher](launcher.md).

## Container Paths and Environment

The HPC shortcut mounts the current folder, the YAML file's folder, and
`SANDBOX_DATA_DIR` at their host paths. For other folders your site doesn't
mount, set `APPTAINER_BINDPATH` or `SINGULARITY_BINDPATH` to a comma-separated
list of paths. Docker sees the project as `/work` and shared datasets as
`/data`. Use paths relative to the YAML file for portability.

The HPC shortcut forwards these variables when set. For Docker, pass them
explicitly:

| Variable | Needed for | `sandbox --container` | Docker |
| --- | --- | --- | --- |
| `API_USGS_PAT` | USGS requests; see [API key](observations.md#api-key). | Export the key on the host. | Add `-e API_USGS_PAT`. |
| `TMPDIR` | `simulation.outputs.local_routing_output: true` | Use an absolute path to a writable job-local folder. | Add `-e TMPDIR=/tmp`. |

Do not put the literal API key in command arguments or Slurm scripts. Download local
observations before submission if compute nodes have no internet access.

## Rerun an Experiment

For the optional examples below, use the commands as shown for native
runs or inside Docker. On an HPC container host, add `--container` after
`sandbox` as in Steps 1 to 5.

To keep your original results, **choose a new `general.output_dir`** in
the project YAML, then repeat Steps 3 to 5. If the gages or periods change,
prepare the required inputs first.

### Generated files and saved state

Inside each gage's output folder, Sandbox groups generated files by task:

| Task | Generated files |
| --- | --- |
| Calibration | `configs/calibration/ngen-cal_calib_config.yaml` |
| Validation | `configs/validation/ngen-cal_valid_config.yaml`, or one file under each `configs/validation/<validation_name>/` for multiple periods |
| Restart or control | `configs/restart/` or `configs/control/` |

Before previewing or running, Sandbox checks the task, period, formulation,
hydrofabric, and atmospheric forcing file against `configuration_manifest.yml`.
It also checks the time coverage of NetCDF forcing. Optional
`simulation_metadata.yml` records the source configuration and run paths.

Validation uses the latest completed calibration or restart recorded in
`run_index.yml`. When no run index exists, Sandbox accepts a calibration state
only if exactly one state file and matching `best_params.txt` pair is present;
it stops on ambiguous directories rather than selecting an arbitrary state.

### Replace existing files

**These commands remove files. They are alternatives, not a sequence.**
Back up anything you need before using them.

By default, `--conf` can update generated files but keeps existing run
outputs. These options affect **every selected gage**:

| Command | What it removes |
| --- | --- |
| `sandbox --conf --replace-existing -i configs/my_project.yaml` | The selected tasks' generated configuration folders before regenerating them. |
| `sandbox --run --replace-existing -i configs/my_project.yaml` | Prior run outputs, workers, checkpoints, and run indexes. Keeps generated configurations and starts a new run. |
| `sandbox --conf --reset-output -i configs/my_project.yaml` | The entire gage output folder before regenerating configuration. Does not remove the project output root. |

Validation-only and restart tasks require prior calibration state, so
`--run --replace-existing` and `--conf --reset-output` are not allowed for them.

## Run One Gage

Use `--gage` to run one member of the configured project gage set without
editing the YAML file:

```bash
sandbox --conf --gage 01308000 -i configs/my_project.yaml
sandbox --run  --gage 01308000 -i configs/my_project.yaml
```

This is useful for diagnosing one failed gage before rerunning a larger
experiment. The supplied ID must belong to `general.gages`.

## Parallel Hydrofabric or Forcing Preparation

This option is useful for **multiple gages**. The single-gage starter needs
only [Step 2](#step-2-prepare-the-inputs). Use `--jobs N` to prepare up to
N gages at a time. Run subsetting first, then atmospheric forcing.

**On HPC**, use a node where the site permits downloads and parallel work.
For example, request four CPUs with Slurm, adding your account and partition
if required:

```bash
salloc --cpus-per-task=4 --time=02:00:00
```

If your site keeps you on the login node after allocation, follow its
instructions to open a shell on the allocated node. In that shell, start
in the repository folder, activate Sandbox, then switch to the project
**beside** the repository. Replace the first path with your checkout:

```bash
cd /path/to/NextGenSandbox
source ./sandbox_activate.sh
cd ../my_project
ls configs/my_project.yaml
```

**On a local computer**, stay in `my_project/` for native runs or `/work`
inside the project's Docker shell. If the shell is closed, repeat the
[native](#option-1-run-your-project-with-native-sandbox) or
[Docker](#docker-on-a-local-machine) setup above.

Choose one block below. The examples assume four CPUs. Reduce `--jobs`
if fewer are available. On Slurm, Sandbox rejects values above
`SLURM_CPUS_PER_TASK` unless you explicitly use `--allow-oversubscribe`.

**Native or Docker**

```bash
sandbox --subset -i configs/my_project.yaml --jobs 4
sandbox --forc -i configs/my_project.yaml --jobs 4
```

**HPC container**

```bash
sandbox --container --subset -i configs/my_project.yaml --jobs 4
sandbox --container --forc -i configs/my_project.yaml --jobs 4
```

`--jobs` runs one step at a time, `--subset` or `--forc`, for every gage the
step selects from the project gage set. It cannot be combined with `--gage`.

Atmospheric forcing preparation downloads data. Subsetting also needs
internet access if the hydrofabric isn't cached or
`subsetting.hydrofabric.compute_divide_attributes` is `true`.
Sandbox checks that the data sources can be reached before the step starts,
and stops with one message if they cannot (see
[Diagnostics](./diagnostics.md#this-computer-cannot-reach-the-data)).

`--jobs` may be lower than the available CPUs to reduce memory, filesystem
I/O, or remote-data pressure. When more gages are selected than concurrent
jobs, the remaining gages wait and run in later batches.

Each gage writes its own log under `logs/<step>_<time>/` in the current folder
(choose another folder with `--log-dir`), along with these summary files:

- `selected_gages.txt`
- `success_gages.txt`
- `failed_gages.txt`

Successful subset and forcing results are also recorded in
`<general.input_dir>/sandbox_status.json`. To resume an interrupted step,
repeat that step's command from the same project folder with `--resume`
appended.

Resume skips only gages recorded as successful for the selected step. Failed,
pending, and previously unrecorded gages run again. Running without `--resume`
processes every selected gage and refreshes its status. Do not use `--resume`
after changing the subset or forcing settings; run without it to rebuild the
selected resources.

## Next: Scale with Sandbox Launcher

Continue to [Scale with Launcher](launcher.md). You'll copy
`configs/my_project.yaml`, add a second gage, and preview both experiments
before running locally or submitting to Slurm. The campaign uses separate
folders so your single-project results stay intact.
