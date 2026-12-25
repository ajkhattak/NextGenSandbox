# Launcher Reference

Look up settings and behavior here. For the steps to run a campaign, see
[Sandbox Launcher](launcher.md).

## Formulations and Selection

A launcher file can have several formulations. Each needs a `selection`, applied
after `general.gages` and `simulation.gages`.

```yaml
formulations:
  nom_cfe_s:
    models: "NOM, CFE, T-ROUTE"
    verbosity: 0
    selection: all
    model_instances:
      CFE:
        - name: cfe-s
          basefile: "config_cfe-s.yaml"
          repo_name: cfe
          calib_params_block: cfes_params

  nom_cfe_x:
    models: "NOM, CFE, T-ROUTE"
    selection:
      groups: [snowy]
      ids: ["08070500"]
    model_instances:
      CFE:
        - name: cfe-x
          basefile: "config_cfe-x.yaml"
          repo_name: cfe
          calib_params_block: cfex_params
```

Use `selection: all` to assign every selected gage. A selection mapping can
use `ids`, CSV `groups`, or both. A gage may belong to multiple groups and may
therefore be assigned to multiple formulations. The launcher reports an error
if a selected gage has no formulation assignment.

When groups are needed, configure them in the shared `general.gages` block:

```yaml
general:
  gages:
    option: file
    file:
      path: "./gages.csv"
      column: gage_id
      group_column: group_name
```

`general.gages.file.column` is the gage ID column for both `sandbox` and
`sandbox-launcher`; launcher configurations use the normal Sandbox schema.
`group_column` is optional and is used only for launcher assignments.

Keep `model_instances` as a wrapper because it has the same form as a normal
Sandbox `formulations.<name>.model_instances` block and supports more than one
configured instance per model family.

## Launcher Settings

```yaml
launcher:
  campaign_name: dds_example

  # Optional override for the currently loaded SANDBOX_PROFILE.
  environment_script: "./sandbox_activate.sh"

  # Optional: override the image for --container (see Container).
  # container:
  #   image: /scratch/me/nextgen-sandbox.sif

  local:
    max_workers: 2
    startup_delay_seconds: 5

  slurm:
    account: project_account
    partition: shared
    max_active_jobs: 10
    max_total_mpi_tasks: 64
    max_total_allocated_cpus: 128
    max_failed_attempts: 2
    startup_delay_seconds: 5
    coordinator:
      mode: persistent
      poll_interval_seconds: 300
      renew_before_seconds: 600
      time: "1-00:00:00"
    environment:
      OMP_NUM_THREADS: "1"
    calibration:
      time: "12:00:00"
      # Memory for one calibration worker. PSO multiplies this by pool.
      memory: "8G"
      # Alternatively, replace memory with mem_per_cpu: "2G".
    validation:
      time: "12:00:00"
      memory: "64G"
      # Alternatively, replace memory with mem_per_cpu: "2G".
```

| Setting | Meaning |
| --- | --- |
| `campaign_name` | Names the campaign's jobs and files. |
| `environment_script` | Only to use another environment than the one loaded. Jobs otherwise load the same settings file as your terminal. |
| `container` | Optional image and extra folders for `--container`; see [Container](#container). |
| `calibration_scenarios` | Calibrates on selected years; see [Calibration Scenarios](calibration_scenarios.md). |
| `local.max_workers` | Gages run at a time with `--backend local`. With PSO, up to `max_workers * pool` models run at once. |
| `slurm.environment` | Literal values for the jobs, such as `OMP_NUM_THREADS`. |
| `slurm.coordinator` | The time limit of the coordinator job, and how often it checks the campaign. It renews itself before its time ends. Optional `memory`. |

Load modules in `sandbox_settings.sh`, not with `slurm.modules`.

### Limits

| Setting | Limits |
| --- | --- |
| `max_active_jobs` | Launcher workers running or pending in Slurm. |
| `max_total_mpi_tasks` | Sum of requested MPI ranks (`--ntasks`). A PSO calibration requests `pool` times the ranks needed by one model simulation. |
| `max_total_allocated_cpus` | Sum of Slurm CPUs requested by all your active jobs, including jobs outside this campaign. |
| `max_failed_attempts` | Hard failures, including node failures, allowed after the last successful worker before automatic retries stop. Defaults to `2`; timeouts and preemptions do not count. |

`max_total_allocated_cpus` does not affect jobs that are already running, or that
you submit outside the launcher.

### Time and Memory

`time` and `memory` are for one model run. With PSO, which runs `pool` models at
once, the launcher multiplies the memory and MPI tasks by `pool`, not the time:

| Calibration | Settings | The job requests |
| --- | --- | --- |
| DDS, 2 MPI tasks | `memory: "8G"` | 8G, 2 tasks |
| PSO, `pool: 4`, 2 MPI tasks | `memory: "8G"` | 32G, 8 tasks |
| PSO, `pool: 6`, 8 MPI tasks | `mem_per_cpu: "2G"` | 96G, 48 tasks |

`mem_per_cpu` replaces `memory`, and scales with the MPI tasks of each basin.
Validation always runs one model.

A DDS calibration that continues may request less time than
`calibration.time`, estimated from its finished iterations.

### PSO Settings File

Each gage uses a copy of your PSO settings file, saved when it is prepared. If
you edit the file, unfinished gages use the change the next time you start the
launcher.

## Container

Run `sandbox-launcher --container submit --config launcher_config.yaml`.
The launcher runs on the host and sends model commands to the image. The
[HPC installation](container_hpc.md) includes the launcher. The image defaults
to `nextgen-sandbox.sif` in the repository, or `SANDBOX_CONTAINER_IMAGE` if set.
Use the following optional block to override that image for a campaign:

```yaml
launcher:
  container:
    image: /scratch/me/nextgen-sandbox.sif
    bind: [/project/me/basefiles]     # rarely needed
```

**Existing campaigns:** The block alone no longer selects the container.
Without `--container`, the launcher uses native execution and ignores this block.

**Folders.** The launcher mounts the campaign's input and output folders, the
launcher file's folder, `SANDBOX_DATA_DIR`, and the folders of the files your
configuration names. Use `bind` only for a folder it cannot know about: that of a
model `basefile` or `calib_params_file` given by its full path, or the target of
symbolic links.

**Variables.** The runs get `SANDBOX_DATA_DIR`, `TMPDIR`, `API_USGS_PAT`, and
those in `slurm.environment`. Keep your API key in `sandbox_settings.sh`, not in
`slurm.environment`, which is written to the job script.

**Image check.** `check`, and each campaign start, runs the image once to see that
it works and accepts your configuration. If it fails, the campaign stops before
any gage starts, `status` shows the coordinator as `FAILED`, and the reason is
in its `.err` log. Use an image of the same version as the launcher.

### Separate Settings for the Container

To use both your own build of ngen and the container, keep
`sandbox_settings.sh`, with the modules ngen was built with, as it is. Put the
container's settings ([step 2](container_hpc.md#2-edit-the-settings)) in a second file in the repository folder,
`sandbox_settings_container.sh`, with the same `SANDBOX_BUILD_DIR` as in
`sandbox_settings.sh`, so that both use the same Sandbox environment. Select it
in a new terminal, then submit container campaigns from there:

```bash
export SANDBOX_SETTINGS=sandbox_settings_container.sh
source ./sandbox_activate.sh
```

The campaign's jobs load the same settings file. Other terminals keep using
`sandbox_settings.sh`.

### Reproduce a Container Campaign

The launcher records the image used at each campaign start in
`<output_dir>/launcher/<campaign_name>_container_image.jsonl`. For a published
image, check out the recorded `launcher_commit` and obtain the corresponding
`sha-<image_commit>` or `sha-<image_commit>-full` image, when that tag exists.
Keep a copy of a custom-built image rather than assuming a published SHA tag
contains your local changes. See [image versions](container.md#choose-a-version).
Do not replace the image file while a campaign is running: jobs that start
later could use a different image.

To compare the two, run the campaign once with `--container` and once
without, each with its own `general.output_dir` and `campaign_name`. Small
differences in the scores are normal: the compilers and libraries differ.

## Commands

Every launcher command requires `--config <file>`. If the file is missing,
the launcher stops. It never selects a configuration automatically.

| Command | What it does |
| --- | --- |
| `check` | Checks the configuration and inputs. Writes nothing. |
| `dryrun --backend local` or `slurm` | Shows what would run. Writes nothing. |
| `run --backend local` | Runs the campaign in this terminal. |
| `submit` | Runs the campaign with Slurm. Add `--reset` to clear the failure counts. |
| `status` | Shows the progress. `--summary` is short; `--detailed` has one line per gage. `--running`, `--out-of-memory`, and `--blocked` show only those gages. |

`status --detailed` estimates the remaining time once some iterations are done.
If it shows `-`, run it again after another iteration.

## What --reset Does

`--reset` clears the campaign's history: past submissions, failure and
cancellation counts, and the coordinator heartbeat. **It does not reset model
outputs**: logs, generated configurations, checkpoints, and model outputs are
kept, completed experiments stay complete, and calibrations continue from
their checkpoints instead of starting over. It only makes failed or cancelled
experiments eligible for automatic retries again.

```bash
sandbox-launcher submit --reset --config launcher_dds.yaml
```

Reset refuses to run while a worker or coordinator for the campaign is active.
It archives the history below `<output_dir>/launcher/archive/`. To start an
experiment over from iteration 0, move its worker directory aside instead.

## Blocked Experiments

An experiment is `BLOCKED` when the launcher cannot use its saved state: its
calibration checkpoint (`*_parameter_df_state.parquet`) is unreadable or
missing, a progress file (`best_params.txt`, or `pso_progress.json` for PSO)
cannot be read and cannot be rebuilt (see below), or validation was requested
before its calibration finished. The launcher skips that experiment, prints
why and how to fix it, and keeps running the rest of the campaign. It never
restarts a blocked experiment from iteration 0 on its own.

**An unreadable `best_params.txt` is rebuilt automatically** when the files
ngen-cal writes beside it agree:

- DDS: from `objective_log.txt`, which holds every iteration's score, checked
  against the checkpoint's iteration columns. The rebuilt file names the last
  logged iteration and the best one by the calibration's target. A last log
  line cut off while it was written is ignored.
- PSO during the run: no rebuild is needed; the restart resumes from the saved
  swarm in `pso_progress.json`, and the launcher takes the progress from there.
- PSO after the run: from `pso_progress.json`, as ngen-cal writes the file at
  the end.

The launcher rebuilds the file the next time it runs or polls, keeps the
damaged one beside it as `best_params.txt.damaged-<time>`, prints what it
rebuilt, and continues the experiment. Until then, status lists it as
`BLOCKED` with that note. This is the only file in a calibration worker
directory that the launcher writes. When the files do not agree, for example
because `objective_log.txt` is missing, the experiment stays `BLOCKED`.

List blocked experiments with the fix for each:

```bash
sandbox-launcher status --blocked --config launcher_dds.yaml
```

To continue a blocked calibration, restore the file that status names: a valid
`*_parameter_df_state.parquet` checkpoint in the worker directory, or a valid
copy of the unreadable progress file, or the files it is rebuilt from. Do not delete an unreadable
`best_params.txt`: without it, the launcher would treat the experiment as not
started. To start that experiment over from iteration 0, move its worker
directory aside. A running coordinator picks up the fixed experiment at its
next poll. When only blocked or retry-limited experiments remain, the
coordinator stops with state `BLOCKED`; submit the campaign again after fixing
them.

## Output Folders

```text
<output_dir>/
  launcher/
    <campaign>_worker.slurm
    <campaign>_submitted_jobs.jsonl
    <campaign>_container_image.jsonl    only with --container
  logs/
    <campaign>_launcher_<job_id>.out
    <worker_job_name>_<job_id>.out
  <formulation>/
    configs/
    metadata/
    <gage_id>/
```

- With `simulation.label: dds`, a gage's folder is `<gage_id>_dds`.
- With [calibration scenarios](calibration_scenarios.md), each formulation has
  one more level, the scenario.
- The launcher turns on `simulation.outputs.metadata` by itself.
