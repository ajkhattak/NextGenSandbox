# Scale with Launcher

After [running one project](workflow.md), use Sandbox Launcher to repeat
the experiment for several gages. You'll copy your working configuration,
add a second gage, and preview the campaign before starting it.

**Two gages and one formulation give you two experiments.** Each experiment
calibrates CFE and then validates it. You prepare the inputs with `sandbox`;
`sandbox-launcher` generates the model files, runs both stages, and tracks
progress. You don't run `--conf` or `--run` yourself for each gage.

## Before You Start

- This guide starts with `my_project/configs/my_project.yaml` from
  [Configure Your Project](configuration.md). Prefer a ready-made file?
  Start with the [five-gage example](tutorial_launcher.md) instead.
- Reuse your downloaded hydrofabric and [USGS key](observations.md#api-key).
  Prepare inputs where you can reach AWS and USGS. On HPC, use storage
  accessible from both the preparation node and the compute nodes.
- Choose **one** route. Keep the same terminal open through the preview.

| How you installed Sandbox | Where to start |
| --- | --- |
| Native on HPC or a local computer | [Option 1: Launch a Campaign with Native Sandbox](#option-1-launch-a-campaign-with-native-sandbox) |
| Apptainer, SingularityCE, or Docker | [Option 2: Launch a Campaign with a Container](#option-2-launch-a-campaign-with-a-container) |

## Option 1: Launch a Campaign with Native Sandbox

If you're still in `my_project/` with Sandbox active, go to [Step 1](#step-1-create-the-campaign-file).
Otherwise, start in the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd ../my_project
```

Use the **Native or Docker** commands for preparing and checking inputs.
For execution, choose Slurm on HPC or local on your computer. Skip Option 2
and go to [Step 1](#step-1-create-the-campaign-file).

## Option 2: Launch a Campaign with a Container

Use the **full** image from your container installation.

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

The launcher runs **on the host** so it can submit Slurm jobs. The models
run in the image. If you're still in `my_project/` with the environment
loaded, skip the following block. Otherwise, from the repository folder:

```bash
source ./sandbox_activate.sh
cd ../my_project
```

Stay on the host. Use the **HPC container** commands, with `--container`
after both `sandbox` and `sandbox-launcher`. Skip Docker and go to
[Step 1](#step-1-create-the-campaign-file).

### Docker on a Local Machine

If the project's Docker shell is still open in `/work`, continue to
[Step 1](#step-1-create-the-campaign-file). Otherwise, start Docker and
open a host terminal in the folder containing `my_project/` and `sandbox_data/`.
[Set your USGS key](tutorial_online.md#docker-on-a-local-machine) if needed,
then run:

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD/my_project:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

Stay **inside Docker** in `/work`. Use the **Native or Docker** commands
and the **local** backend. Do not add `--container` inside the image.
You can edit the files on your computer in `my_project/`.

## Step 1: Create the Campaign File

From `my_project/` (native or HPC host) or `/work` (Docker), run:

```bash
CONFIG=configs/my_campaign.yaml
cp -i configs/my_project.yaml "$CONFIG"
```

If the file already exists, don't overwrite it unless you intend to replace
your edits. In a new terminal, return to the same folder and repeat only
`CONFIG=configs/my_campaign.yaml`.

Open **`configs/my_campaign.yaml`** in your editor. Remove the first
`# yaml-language-server:` line if present: it points to the single-project
schema. Replace the three sections below, then add one `launcher` section.
Keep the other sections, including the calibration and validation periods.

### Choose the gages and folders

Use two quoted IDs. The new folders keep the original experiment intact.
The paths below are relative to the YAML file in `configs/`.

```yaml
general:
  input_dir: "../campaign_input"
  output_dir: "../campaign_output"
  resource_layout: gage
  domain: conus
  gages:
    option: ids
    ids: ["01308000", "02082950"]
```

### Prepare for local observations

These settings tell the campaign to read streamflow from files you'll
download in Step 2. Leave `<gage_id>` in the path. This works even if
the compute nodes cannot reach USGS.

```yaml
observations:
  streamflow:
    layout: point
    path: "../campaign_observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

### Assign the model

`selection: all` assigns CFE to both gages. Keep the starter's DDS
optimizer and `simulation.tasks: [calibration, validation]`. For this
example, use [serial partitioning](configuration.md#4-check-the-model-and-cpu-settings)
so each model run uses one process.

```yaml
formulations:
  pet_cfe:
    models: "PET, CFE, T-ROUTE"
    verbosity: 0
    selection: all
```

### Choose how to run

Add **one** of these blocks at the top level, aligned with `general:`.
Choose by where you will run, not by whether you installed a container.

**A. HPC with Slurm** (native or HPC container)

```yaml
launcher:
  campaign_name: my_campaign
  slurm:
    # account: your_account
    # partition: your_partition
    max_active_jobs: 2
    max_total_mpi_tasks: 2
    max_total_allocated_cpus: 16
    calibration:
      time: "01:00:00"
      memory: "8G"
    validation:
      time: "01:00:00"
      memory: "8G"
```

Uncomment and fill in `account` or `partition` only if your site requires
them. The example allows two active worker jobs and two MPI tasks in total.
The CPU limit also counts your other active Slurm jobs. Adjust the example
limits, time, and memory for your site and basins. See [Launcher limits](launcher_reference.md#limits).

**B. Local computer** (native or Docker)

```yaml
launcher:
  campaign_name: my_campaign
  local:
    max_workers: 2
```

This runs up to two experiments at a time. Set `max_workers: 1` if your
computer has limited memory.

## Step 2: Prepare the Inputs

Save the campaign file. Run the three commands for **your route only**, one
at a time. First subset the basins, then prepare atmospheric forcing, then download observed
streamflow. Check the gages, dates, and destination before answering `y`.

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

If `sandbox` says **launcher settings are ignored**, that's expected.
It uses the gages and input settings now. The launcher reads the scheduling
settings and model assignments in the next steps.

`--jobs 1` prepares one gage at a time. It doesn't limit the number of
experiments that can run together. If interrupted, repeat the affected
command with `--resume` for subsetting or forcing, or `--skip-existing` for
streamflow. See [parallel input preparation](workflow.md#parallel-hydrofabric-or-forcing-preparation).

## Step 3: Check the Campaign

**Native or Docker**

```bash
sandbox-launcher check --config "$CONFIG"
```

**HPC container**

```bash
sandbox-launcher --container check --config "$CONFIG"
```

Check the input and output paths, both gage IDs, and the calibration plan.
For this example, look for `Mapped gages    : 2`,
`Formulations    : 1`, and:

```text
Launcher configuration and required resources look valid.
```

If any files are missing, fix the paths or repeat the relevant command in
Step 2. **No jobs have been submitted.**

## Step 4: Preview and Start

Use **one** route below. Run the preview first. Check that it lists both
gages and the expected model. The preview shows the next stage for each
gage, so validation may not appear until calibration finishes.

### A. HPC with Slurm

Use a host where your site allows `sbatch`. If you changed terminals,
reload your environment, return to the same folder, and set `CONFIG`
again as in Step 1 or the [five-gage example](tutorial_launcher.md).

**Native HPC** preview:

```bash
sandbox-launcher dryrun --backend slurm --config "$CONFIG"
```

**HPC container** preview:

```bash
sandbox-launcher --container dryrun --backend slurm --config "$CONFIG"
```

Review the `Would submit` lines. Check the time and memory requests.
For a new parallel experiment, task counts can be provisional until
partitioning is complete. When ready, submit **once**, using your route:

**Native HPC**

```bash
sandbox-launcher submit --config "$CONFIG"
```

**HPC container**

```bash
sandbox-launcher --container submit --config "$CONFIG"
```

Slurm first queues a coordinator job. It submits the worker jobs, monitors
them, and schedules validation after calibration. You can log out after
submission. Continue to [Step 5](#step-5-check-progress-and-results).

### B. Local Computer

For native Sandbox or inside Docker, preview the local commands:

```bash
sandbox-launcher dryrun --backend local --config "$CONFIG"
```

Look for `Would run locally` for each gage. When ready, start the campaign:

```bash
sandbox-launcher run --backend local --config "$CONFIG"
```

Keep this terminal open. The command runs in the foreground. When it
returns, check the results below before exiting Docker.

## Step 5: Check Progress and Results

After logging back in, repeat the activation and folder commands for your
route. Set `CONFIG=configs/my_campaign.yaml` in `my_project/` or
`CONFIG=launcher_config.yaml` in `3_launcher/` for the five-gage example.
Don't recopy the file or resubmit the campaign just to check progress.

**Native or Docker**

```bash
sandbox-launcher status --detailed --config "$CONFIG"
```

**HPC container**

```bash
sandbox-launcher --container status --detailed --config "$CONFIG"
```

For this example, expect **2 experiments**, each with state `COMPLETED`
and `DONE` under Validation. On Slurm, you can repeat the command while
jobs run. Use `--summary` instead of `--detailed` for totals only.

For a local campaign, `Slurm is not configured for this campaign` is
expected. The launcher can confirm completed runs from their files, but
unfinished local runs may show `UNKNOWN` because there is no scheduler.

### Export Campaign Results (Optional)

Once both experiments finish, stay in `my_project/` (or `/work` inside
Docker). Read the **campaign** output, not the single-project `output/`.

**Native or Docker**

```bash
sandbox results campaign_output
```

**HPC container**

```bash
sandbox --container results campaign_output
```

Look in **`campaign_output/summary/`**. The starter produces four rows in
`metrics.parquet`: best calibration and validation for each of the two gages.
`streamflow.parquet` contains the corresponding observed and simulated
flows. See [Export Results](workflow.md#export-results-optional) for how
to match the two tables.

With the starter's `simulation.label: pet_cfe`, look in `my_project/` for:

```text
campaign_output/
├── summary/                            optional export for all gages
│   ├── metrics.parquet
│   └── streamflow.parquet
├── pet_cfe/
│   ├── configs/                         generated files for each gage
│   ├── 01308000_pet_cfe/run_index.yml    calibration and validation workers
│   └── 02082950_pet_cfe/run_index.yml
├── launcher/                           Slurm tracking files
└── logs/                               Slurm job output and errors
```

Open each `run_index.yml` to [check individual runs](workflow.md#what-you-should-see).
Without a simulation label, the gage folders use just the ID. Docker users
can now type `exit`; results stay on the host.

## When Work Stops

**Local:** read the error in the terminal. After fixing it, repeat the local
`run` command with the same configuration and output folder. Don't start
another copy while the first is running.

**Slurm:** check `status --detailed`, then read the affected job's `.err`
file in `campaign_output/logs/`.

| What you see | What to do |
| --- | --- |
| `TIMEOUT` | The coordinator can resubmit from a usable checkpoint. Repeated timeouts with no progress may need a longer time limit. |
| `FAILED` or `OUT_OF_MEMORY` | Check the logs and resources. Automatic retries use the same settings and count toward `max_failed_attempts`, including node failures. |
| `BLOCKED` | Follow [Blocked Experiments](launcher_reference.md#blocked-experiments). Don't delete the checkpoint or `best_params.txt`. |
| Coordinator missing with unfinished work | Check the coordinator log and `campaign_output/launcher/my_campaign_coordinator_state.yaml` before submitting again. |

### Run It Again

Use the same start command from [Step 4](#step-4-preview-and-start) and
the same output folder. Completed experiments are skipped. Interrupted
calibrations can continue from usable checkpoints.

For Slurm, stop the coordinator before changing time or memory settings.
If the retry limit was reached, fix the cause and wait until **no campaign
jobs are active** before adding `--reset` to the submit command.
[Reset archives launcher history](launcher_reference.md#what-reset-does);
it does not delete results or start calibration from iteration zero.

### Stop a Campaign

On Slurm, cancel the coordinator first with `scancel <coordinator_job_id>`,
then cancel the remaining campaign jobs by ID. Otherwise the coordinator
can submit new work.

## Next: Launcher Example

Try the [five-gage example](tutorial_launcher.md), or see the
[Launcher Reference](launcher_reference.md) for multiple formulations,
resource limits, and restart behavior.
