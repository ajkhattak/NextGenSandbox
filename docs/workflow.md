# Run Your Project

Start with **`configs/my_project.yaml`** saved in [Configure Your Project](configuration.md).
You'll check that file, prepare the inputs for your gage and dates, then
run the experiment. **One run command** calibrates CFE and tests the best
parameters on a later period.

## Before You Start

- **On HPC**, prepare inputs on a node where downloads are allowed. If
  the node that will run the model has no internet access, use the
  [local streamflow settings](configuration.md#3-choose-how-to-get-observed-streamflow)
  and download observations in Step 2. Keep the project on shared storage.
- **USGS access:** You can try one gage without a key. For repeated requests
  or a shared network, [set a free USGS API key](observations.md#api-key)
  in your host terminal before starting Docker or requesting observations.

## Open Your Project

Choose your installation. Every step on this page then shows its commands.
Replace `$HOME/my_project` with the full path you chose for your project.

=== "Native"

    **Still in the same terminal from Configure Your Project?** Go straight to
    [Step 1](#step-1-check-the-configuration). In a new terminal, start in the
    `NextGenSandbox` repository folder:

    ```bash
    source ./sandbox_activate.sh
    PROJECT_DIR="$HOME/my_project"
    cd "$PROJECT_DIR"
    ```

    Stay in `my_project/`.

=== "HPC container"

    Use this with Apptainer or SingularityCE, and the **full** image.

    **Still in the same terminal from Configure Your Project?** Go straight to
    [Step 1](#step-1-check-the-configuration). In a new terminal, start in the
    `NextGenSandbox` repository folder **on the host**:

    ```bash
    source ./sandbox_activate.sh
    PROJECT_DIR="$HOME/my_project"
    cd "$PROJECT_DIR"
    ```

    Stay on the host in `my_project/`.

=== "Docker"

    The Docker command on the configuration page copied the starter files
    and exited. Start the experiment **from your project folder on the host**.
    In a new terminal, first run `cd "$HOME/my_project"` using your own path.

    Set `DATA_DIR` to the full path of the **existing** `sandbox_data/` folder
    from [Download Data](download.md#docker-on-a-local-machine), next to
    `1_offline/`. If you skipped that page, choose a new folder. The
    `mkdir` command creates it only if it's missing.

    ```bash
    DATA_DIR="$HOME/sandbox_data"
    mkdir -p "$DATA_DIR"
    docker run --rm -it --platform linux/amd64 \
      --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
      -v "$PWD:/work" -v "$DATA_DIR:/data" \
      ghcr.io/ajkhattak/nextgen-sandbox:full bash
    ```

    Stay **inside the container** in `/work`, which is `my_project/` on your
    computer. Keep this shell open through the run.

## Step 1: Check the Configuration

Stay in the folder that contains `configs/` for all five steps. Check
with `ls configs/my_project.yaml`. If the file isn't there, check your
working directory before continuing.

First check the YAML settings. The model validation happens in Step 5.

=== "Native"

    ```bash
    sandbox validate -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container validate -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox validate -i configs/my_project.yaml
    ```

Continue when you see `no problems found` or **0 errors**. A note that
`general.input_dir` doesn't exist yet is normal for a new project.
If there are errors, correct the indicated lines in `configs/my_project.yaml`,
save it and repeat the check.

## Step 2: Prepare the Inputs

The starter needs **a basin hydrofabric, atmospheric forcing and observed
streamflow**. Wait for each command to finish successfully before moving
on. If one fails, [check the error](#when-a-step-fails).

### Prepare the hydrofabric (basin subsetting)

**Already have a basin GeoPackage (`.gpkg`)?** If you configured
`configs/my_project.yaml` to use your [existing basin GeoPackage](configuration_reference.md#gage-list)
(`general.gages.option: gpkg`), skip subsetting and go to
[Prepare atmospheric forcing](#prepare-atmospheric-forcing).

Otherwise, you'll need the shared CONUS hydrofabric:

- **Downloaded it for the online tutorial?** No need to download it again.
  Go straight to the subsetting command below.
- **Haven't downloaded it yet?** Follow [Download Data](download.md) for
  your installation, then return to your project folder. For the CFE
  starter, use `download hydrofabric` instead of `download all`.

Run this command to extract your gage's basin from the CONUS hydrofabric and
save it in this project's `input/` folder.

=== "Native"

    ```bash
    sandbox --subset -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --subset -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox --subset -i configs/my_project.yaml
    ```

Look for `NextGenSandbox subset step completed successfully.` For the
example gage, the basin file is `input/01308000/hydrofabric/gage_01308000.gpkg`.
For another gage, substitute your own ID when looking for the results.

### Prepare atmospheric forcing

**Already have atmospheric forcing files?** Check that they cover every
divide in your basin and the full simulation period, including both
spinups. The starter needs hourly data from October 2016 through September
2020. The online tutorial covers only part of that period.

- **Already prepared the inputs for this project?** If the basin and
  dates are unchanged, skip to [Prepare streamflow](#prepare-streamflow).
- **Using [existing forcing files](configuration_reference.md#forcing-sources)
  from elsewhere?** Set `forcings.forcing_dir` in `configs/my_project.yaml`
  to the NetCDF file or CSV folder. For NetCDF, set `rechunk: false` to
  use the file as is. For CSV, set `format: ".csv"`. In either case,
  skip to [Prepare streamflow](#prepare-streamflow). If you keep
  `rechunk: true` for an existing NetCDF file, run the command below once
  to prepare a local copy without downloading data.

**Need to download atmospheric forcing?** Use the starter's `forcings` settings
without `forcing_dir`. Check that `forcings.time` covers your simulation, then
run this command while connected to the internet. Sandbox downloads hourly AORC
data from AWS and averages it over each divide in your basin.

=== "Native"

    ```bash
    sandbox --forc -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --forc -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox --forc -i configs/my_project.yaml
    ```

Look for `NextGenSandbox forcing step completed successfully.` The starter
stores the NetCDF files under `input/01308000/forcing/`.

### Prepare streamflow

Follow the option you chose in [Configure Your Project](configuration.md#3-choose-how-to-get-observed-streamflow).

**Option 1: Automatically download observed streamflow during the simulation**

With `observations: {}`, skip to [Choose where to run](#choose-where-to-run).
Sandbox retrieves observed streamflow from USGS during calibration and
validation. The computer or HPC compute node running the simulation must
have internet access.

**Option 2: Use locally stored observed streamflow**

If your local files already cover your gage and dates, skip to [Choose where to
run](#choose-where-to-run). Otherwise, run this command while you have internet
access. Sandbox saves the files in the folder specified by
`observations.streamflow.path` in `configs/my_project.yaml`.

=== "Native"

    ```bash
    sandbox download usgs_streamflow -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container download usgs_streamflow -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox download usgs_streamflow -i configs/my_project.yaml
    ```

Check the gage, dates and output folder in the preview. For the starter,
expect `01308000`, October 1, 2016 through September 30, 2020 (including
spinup), and `observations/streamflow/` under your project. Type **`y`**
to download. Look for `gage_01308000_hourly_streamflow.csv` there and
check `hourly_streamflow_qc.csv` for missing hours in the scored periods.

### Choose where to run

- **HPC batch job:** follow [Submit a Slurm Job](#submit-a-slurm-job)
  **instead of** running Steps 3 to 5 yourself.
- **HPC interactive session or local computer:** continue to Step 3.
  If you switch nodes, activate Sandbox again on the allocated node
  and return to your project folder. You don't need to repeat the downloads.

## Step 3: Generate Model Configuration

Now turn your project YAML and prepared inputs into the configuration
files for ngen, t-route and ngen-cal. This step doesn't run the model.

=== "Native"

    ```bash
    sandbox --conf -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --conf -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox --conf -i configs/my_project.yaml
    ```

Look for `NextGenSandbox configuration step completed successfully.`
The starter writes files under `output/pet_cfe/01308000_pet_cfe/configs/`.
The suffix `_pet_cfe` comes from `simulation.label`. To change a setting,
edit `configs/my_project.yaml` and repeat this step rather than editing the
generated files.

## Step 4: Inspect the Run Command

Preview the run without executing it. Use `--dryrun` on its own, not
alongside `--conf` or `--run`.

=== "Native"

    ```bash
    sandbox --dryrun -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --dryrun -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox --dryrun -i configs/my_project.yaml
    ```

Check the gage and paths in the output. For the starter project, this
message is **expected**:

```text
Dry run: skipping validation because calibration state was not generated.
```

The preview doesn't fit any parameters. The real run below creates the
calibration state and uses it for validation.

## Step 5: Run the Simulation

Run **one** command. With `simulation.tasks: [calibration, validation]`,
Sandbox first runs the starter's 10 DDS iterations, then uses the best
calibration parameters for validation. You don't need to edit the YAML
or start a separate validation job.

=== "Native"

    ```bash
    sandbox --run -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --run -i configs/my_project.yaml
    ```

=== "Docker"

    ```bash
    sandbox --run -i configs/my_project.yaml
    ```

## What You Should See

Wait for the **Step 5** command to finish with:

```text
NextGenSandbox run step completed successfully.
```

The preview can also print that message. To confirm the actual experiment
finished, open **`output/pet_cfe/01308000_pet_cfe/run_index.yml`** in your
project folder. Use your own gage ID if you changed it.

Check that the latest `calibration` and `validation` entries **both** say
`status: completed`. An earlier `status: dryrun` is just the preview. Each entry's
`worker_dirs` points to that task's results. For Docker, a path starting
with `/work/` starts at `my_project/` on the host.

| Task | What to look for in its worker folder |
| --- | --- |
| `calibration` | `objective_log.txt` for iteration scores, `best_params.txt` for the best iteration and score, and `metrics.parquet` for diagnostics. |
| `validation` | `metrics.parquet` for the later period and `output_sim_obs/sim_obs_validation.parquet` for simulated and observed streamflow. |

With the starter dates, check `evaluation_time` in each entry: calibration
scores October 2017 through September 2018 and validation scores October
2019 through September 2020. Neither score includes the year of spinup.

For the starter's KGE objective, the optimizer minimizes **1 − KGE**. A
lower value in the objective log is better. See [Calibration](calibration.md)
for metrics and [Directory Layout](directory_layout.md) for other files.

### Export Results (Optional)

To take the results into your own analysis tools, run one command from
`my_project/` (or `/work` inside Docker). Pass the **output folder** from
`general.output_dir`, not the YAML file.

=== "Native"

    ```bash
    sandbox results output
    ```

=== "HPC container"

    ```bash
    sandbox --container results output
    ```

=== "Docker"

    ```bash
    sandbox results output
    ```

Open **`output/summary/`** on the host. The folder contains two tables
for the whole project:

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

Once both tasks complete, you're ready for [Scale with Launcher](launcher.md).
In Docker, keep the shell open to continue or type `exit` to finish.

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

This example replaces Steps 3 to 5. It requests **one CPU** for the
[serial DDS setup](configuration.md#4-check-the-model-and-cpu-settings)
(`simulation.partitioning.mode: serial`). Complete Steps 1 and 2 first.
If the compute node has no internet access,
make sure your configuration points to [local streamflow](#prepare-streamflow)
and the files are already downloaded.

Create `run_project.slurm` in `my_project/`. Replace the activation path with
your own. Add the account, partition, memory, and time your site requires.

=== "Native"

    ```bash
    #!/bin/bash
    #SBATCH --nodes=1
    #SBATCH --ntasks=1
    #SBATCH --time=04:00:00

    set -e
    source /path/to/NextGenSandbox/sandbox_activate.sh
    export TMPDIR="${TMPDIR:-/tmp}"
    sandbox --conf -i configs/my_project.yaml
    sandbox --dryrun -i configs/my_project.yaml
    sandbox --run -i configs/my_project.yaml
    ```

=== "HPC container"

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

Slurm returns a job ID. Use `squeue -u "$USER"` to see whether the job
is waiting or running. After it finishes, check `slurm-<job_id>.out`
in the project folder (unless your site redirects output) and
[verify both tasks](#what-you-should-see).

For parallel runs, request enough tasks for the model's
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

=== "Native"

    ```bash
    sandbox --conf --gage 01308000 -i configs/my_project.yaml
    sandbox --run  --gage 01308000 -i configs/my_project.yaml
    ```

=== "HPC container"

    ```bash
    sandbox --container --conf --gage 01308000 -i configs/my_project.yaml
    sandbox --container --run  --gage 01308000 -i configs/my_project.yaml
    ```

=== "Docker"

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
instructions to open a shell on the allocated node. In that shell, activate
Sandbox, then switch to your project. Use your checkout and project paths:

```bash
cd /path/to/NextGenSandbox
source ./sandbox_activate.sh
PROJECT_DIR="$HOME/my_project"
cd "$PROJECT_DIR"
ls configs/my_project.yaml
```

**On a local computer**, stay in `my_project/` for native runs or `/work`
inside the project's Docker shell. If the shell is closed, repeat the
[setup](#open-your-project) above.

The examples assume four CPUs. Reduce `--jobs`
if fewer are available. On Slurm, Sandbox rejects values above
`SLURM_CPUS_PER_TASK` unless you explicitly use `--allow-oversubscribe`.

=== "Native"

    ```bash
    sandbox --subset -i configs/my_project.yaml --jobs 4
    sandbox --forc -i configs/my_project.yaml --jobs 4
    ```

=== "HPC container"

    ```bash
    sandbox --container --subset -i configs/my_project.yaml --jobs 4
    sandbox --container --forc -i configs/my_project.yaml --jobs 4
    ```

=== "Docker"

    ```bash
    sandbox --subset -i configs/my_project.yaml --jobs 4
    sandbox --forc -i configs/my_project.yaml --jobs 4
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
