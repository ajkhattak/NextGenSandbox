# Sandbox Launcher

Sandbox Launcher expands one project configuration into independent Sandbox
runs across many gages, formulations, and optional calibration scenarios. Use
it after a normal single-gage `sandbox --conf` and `sandbox --run` succeeds.
It prepares per-gage configuration files, resumes incomplete calibrations,
submits Slurm jobs when requested, and reports campaign progress. It does not
subset hydrofabric or download forcing or streamflow data.

For a complete campaign to run first, with every step from a CSV file of gages
to the results, see [Launcher Example](tutorial_launcher.md).

## Start With a Sandbox Configuration

A launcher configuration uses the same normal Sandbox blocks and adds only a
`launcher` block. Its shared blocks use exactly the same schema and meanings
described in [Configure a Project](configuration.md#details):

```text
general, subsetting, forcings, observations, calibration, simulation
```

Copy an existing Sandbox configuration or start from the shipped launcher
example:

```bash
cp "$SANDBOX_DIR/configs/launcher/launcher_config.yaml" launcher_dds.yaml
```

The example calibrates and validates every assigned gage and formulation. To
calibrate on selected years as well, such as high-runoff or dry years, add a
`calibration_scenarios` block (see
[Calibration Scenarios](#calibration-scenarios)).

Keep `general.input_dir`, `general.output_dir`, forcing settings, observations,
calibration settings, and simulation time windows in this one file. There is
no second Sandbox configuration to maintain. Relative paths are resolved from
the launcher YAML's directory. With one formulation, the same file also runs
with `sandbox`, for example to prepare resources or to debug one basin, which
reads it the same way (see
[Formulations and Launcher configuration](configuration.md#formulations-and-launcher-configuration)).

The launcher changes only these concepts:

| Normal Sandbox configuration | Launcher configuration |
| --- | --- |
| One named formulation defines one model setup. | Multiple named formulations define model setups and assign gages to each. |
| `simulation.tasks` selects work for one configuration. | The same `simulation.tasks` selection is distributed across the campaign. |
| One command runs one selected set of gages. | `launcher` controls local or Slurm campaign scheduling. |

The full ready-to-edit structure is in
[configs/launcher/launcher_config.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/launcher/launcher_config.yaml).

## Formulations

Each entry under `formulations` is a regular formulation definition plus a
required `selection`. Selection happens after `general.gages` establishes the
project gage set and `simulation.gages` optionally narrows it.

A launcher configuration with one named formulation can be used directly with
`sandbox`; the launcher-only `selection` field is ignored. Multiple named
formulations require `sandbox-launcher`. Both commands use the same output
namespace: `<output_dir>/<formulation>/<gage_id>`.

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

## Tasks and Restart

Set launcher work explicitly with `simulation.tasks`:

```yaml
simulation:
  tasks: [calibration, validation]
```

Allowed choices are `[calibration]`, `[validation]`, and
`[calibration, validation]`. Restart is automatic: an incomplete DDS
calibration resumes from its checkpoint. PSO also resumes from its last
completed generation, restoring the saved swarm state when available. Older
PSO runs without swarm state continue the remaining generations from their
saved global-best parameters; their earlier optimizer trajectory cannot be
recovered. Validation-only work requires a completed calibration state.

For a DDS restart, the launcher estimates walltime from completed iterations,
adds a 50% margin and a 10-minute startup buffer, and requests at least 15
minutes without exceeding `slurm.calibration.time`. If timing history is not
available, it uses the configured calibration walltime. Validation remains a
separate job and uses `slurm.validation.time` and memory.

The launcher automatically enables `simulation.outputs.metadata`; add that
block only when a non-default metadata location is needed.

Other `simulation.outputs` settings are shared with normal Sandbox projects.
For example, set
`simulation.outputs.per_formulation_nexus_files: true` to replace per-nexus
CSV output with one NetCDF file per formulation. Sandbox also configures
t-route to read that file. The selected ngen build must support NetCDF.

## Launcher Settings

The `launcher` block contains campaign-specific settings only.

```yaml
launcher:
  campaign_name: dds_example

  # Optional override for the currently loaded SANDBOX_PROFILE.
  environment_script: "./sandbox_activate.sh"

  # Optional: run sandbox in the Apptainer image (Run in a Container).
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

`local.max_workers` limits simultaneous local experiments. The Slurm limits
protect different resources:

| Setting | Limits |
| --- | --- |
| `max_active_jobs` | Launcher workers running or pending in Slurm. |
| `max_total_mpi_tasks` | Sum of requested MPI ranks (`--ntasks`). A PSO calibration requests `pool` times the ranks needed by one model simulation. |
| `max_total_allocated_cpus` | Sum of Slurm CPUs requested by all your active jobs, including jobs outside this campaign. |
| `max_failed_attempts` | Hard failures, including node failures, allowed after the last successful worker before automatic retries stop. Defaults to `2`; timeouts and preemptions do not count. |

The launcher submits each worker held, checks Slurm's reported CPU request
against `max_total_allocated_cpus`, and releases it only when there is room.
Otherwise it cancels the held submission and retries in a later coordinator
cycle. This prevents new launcher jobs from exceeding the cap; it does not
cancel jobs already running or control jobs submitted outside the launcher
after its check.

The calibration `time` and `memory` values describe one model worker, matching
a DDS run. DDS runs one worker. PSO runs up to `pool` particle workers at once,
so the launcher multiplies both calibration memory and model MPI ranks by the
effective pool size. For example, `pool: 4`, `memory: "8G"`, and two MPI ranks
per model produce one Slurm job requesting `32G` and eight MPI ranks. Walltime
is not multiplied because the particle workers run concurrently. Validation
uses one worker and its own resource settings.

The launcher saves the PSO settings with each gage's configuration, as
`pso_settings_<gage_id>.yaml`, and the job runs with that copy, on the host and
in a container. An edit to your PSO settings file therefore does not reach
submitted jobs, or a coordinator that is already running. It applies to the
unfinished gages, with matching resources, the next time you start the launcher.

For either stage, `mem_per_cpu` can replace `memory` (do not set both). The
launcher multiplies it by the basin's requested MPI tasks per model and, for
calibration, by the effective PSO pool. It submits the result as one `--mem`
request. For example, `mem_per_cpu: "2G"`, eight partitions, and `pool: 6`
request `96G` and 48 MPI tasks; a 16-partition basin requests `192G` and 96
tasks. It is per requested MPI task, not per extra CPU Slurm might allocate
for memory. DDS and DDS
restarts use a pool of one. Validation also uses a pool of one, so eight MPI
tasks with `mem_per_cpu: "2G"` request `16G`.

`local.max_workers` counts launcher experiments, not PSO particles. Local PSO
concurrency can therefore reach `local.max_workers * pool` model simulations.

Source `sandbox_activate.sh` (with the settings file for this installation)
before invoking `sandbox-launcher`:

```bash
source /path/to/NextGenSandbox/sandbox_activate.sh
```

The launcher reuses the loaded `SANDBOX_PROFILE` automatically for local
Sandbox child commands,
the Slurm coordinator, and every Slurm worker. Jobs are submitted with
`--export=ALL`, so they also inherit `SANDBOX_SETTINGS` and load the same
settings file (for example, `sandbox_settings_intel.sh`). Set
`launcher.environment_script` only to override it; relative paths are resolved
from the launcher YAML.

This keeps the interactive session and every launcher process on the same
compiler/MPI stack and build directory. Do not also configure
`launcher.slurm.modules`; the launcher rejects that ambiguity.
`slurm.environment` remains available for literal values such as
`OMP_NUM_THREADS`; it does not run shell commands. Slurm can still leave a
submitted worker pending because of cluster priority, available nodes, memory,
or account limits.

### Run in a Container

With `launcher.container`, every `sandbox` command the launcher starts runs in
the [container image](container.md) with Apptainer (or SingularityCE):
`sandbox --conf` while it prepares experiments, and `sandbox --conf` and
`sandbox --run` in local runs and Slurm worker jobs. ngen, the models, and
t-route come from the image, so the computer running the launcher needs only
the Sandbox environment (`./bootstrap.sh --sandbox`) and Apptainer.

1. Make the image file once (see [Apptainer](container.md#apptainer-hpc)):

    ```bash
    apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox
    ```

    Use the image of the version you run the launcher from: `latest` for
    `main`, or a release's tag, such as `:1.2.3` for `v1.2.3`.

2. In `sandbox_settings.sh`, load only the Apptainer module, so the login
   node, the coordinator, and every worker job find it:

    ```bash
    module purge
    module load apptainer     # the name on your system
    export SANDBOX_BUILD_DIR="/scratch/me/sandbox_build"
    export SANDBOX_DATA_DIR="/scratch/me/sandbox_data"
    ```

    Leave out the compiler, MPI, NetCDF, and other modules that ngen is built
    with: the image has its own, and on some systems they conflict with the
    Apptainer module. If you also run without the container, see
    [Separate Settings for the Container](#separate-settings-for-the-container).

3. Name the image in the launcher YAML:

    ```yaml
    launcher:
      container:
        image: /scratch/me/nextgen-sandbox.sif
        # bind: [/project/me/basefiles]   # rarely needed, see below
    ```

    Relative paths are taken from the launcher YAML's folder.

The container sees these folders at their own paths, so the paths in your
configuration work unchanged:

- the campaign's output folder, its input folder, and the launcher YAML's
  folder;
- `SANDBOX_DATA_DIR`, which the launcher creates if it does not exist yet;
- the folders of the files the configuration names, such as your forcing,
  observation, and geopackage folders, wherever they are;
- the folder of `initialization.best_path` in your PSO settings, when given as
  a full path.

List a folder under `bind` only if the runs read something else from it: a
model `basefile` or `calib_params_file` given by its full path, or the folder
that files lead to when they are symbolic links.

Runs start with a clean environment (`--cleanenv`): only `SANDBOX_DATA_DIR`,
the job's temporary folder (`TMPDIR`, used by `outputs.local_routing_output`),
your USGS [API key](observations.md#api-key) (`API_USGS_PAT`, when it is set, for
example in `sandbox_settings.sh`), and the values in `slurm.environment` are
passed in. The key is not written to the job script or the logs, so keep it out
of `slurm.environment`. ngen runs with the
image's own OpenMPI on the job's node, as each worker job uses one node.
`sandbox-launcher check` shows the image, the container command it found, the
folders it mounts, and the data folder. It reports a data folder that is missing
and cannot be created.

`check` also starts the image and lets its own Sandbox check your
configuration, one gage for each formulation. So does the coordinator (or a
local run) once, before it prepares any gage; polling and `status` never start
the image for this. A campaign stops there when the image cannot run on that
computer, is not a NextGenSandbox image, or is of a version that does not accept
the configuration. `sandbox-launcher status` then shows the coordinator as
`FAILED`, and the reason is in the coordinator's `.err` log. `submit` itself only looks at the image file, so an empty or
wrong file stops before anything is submitted. An image of another version that
accepts the configuration is not reported, so keep the launcher and the image at
the same version.

#### Separate Settings for the Container

To use both your own build of ngen and the container, keep
`sandbox_settings.sh`, with the modules ngen was built with, as it is. Put the
container's settings from step 2 in a second file in the repository folder,
`sandbox_settings_container.sh`, with the same `SANDBOX_BUILD_DIR` as in
`sandbox_settings.sh`, so that both use the same Sandbox environment. Select it
in a new terminal, then submit container campaigns from there:

```bash
export SANDBOX_SETTINGS=sandbox_settings_container.sh
source ./sandbox_activate.sh
```

The campaign's jobs load the same settings file. Other terminals keep using
`sandbox_settings.sh`.

## Calibration Scenarios

An optional `launcher.calibration_scenarios` block calibrates each assigned
gage and formulation more than once: on selected years that share a label,
such as high-runoff or dry years, and optionally on the whole period. Each
scenario is a separate calibration with its own output folder,
`<output_dir>/<formulation>/<scenario>/<gage_id>`.

```yaml
launcher:
  calibration_scenarios:
    period:                         # years that may be selected
      start: "2013-10-01 00:00:00"
      end: "2023-09-30 23:00:00"
      spinup: "12 months"
      year_type: water_year         # or calendar_year
    full_period: true               # also calibrate on every year of the period

    source:
      file: "./year_classes.csv"    # one table for all gages
      gage_column: GID
      year_column: Water_Year
      label_column: Regime

    labels:                         # scenario name: label(s) in label_column
      high_runoff: High_Runoff_Response
      low_runoff: [Low_Runoff_Response, Very_Low_Runoff]

    min_years: 3                    # fewer matching years: the gage skips the scenario
    max_years: 5
    year_selection: first           # first, last, or middle

    execution:                      # optional
      mode: priority
      order: [full_period, high_runoff, low_runoff]
```

### The year table

`source.file` is one CSV for all gages, with one row per gage and year; you
provide it from your own classification. The path is relative to the launcher
file. The three columns are named by `gage_column`, `year_column`, and
`label_column`:

```text
GID,Water_Year,Regime
08070500,2015,High_Runoff_Response
08070500,2016,Low_Runoff_Response
01109403,2015,Unclassified_Missing_Signature
```

- Keep the leading zeros of gage IDs. Spreadsheets often drop them
  (`8070500`); the launcher then reports that the gage is not in the table.
- Labels are compared without regard to case. Labels that no scenario lists,
  rows without a label, and gages that are not in the campaign are ignored.
- A label under `labels` that no gage has in the table stops the launcher,
  listing the labels found, which catches misspellings.
- Years outside the period, and the spinup years at its start, are never
  selected.

### Scenarios

- `full_period: true` adds the `full_period` scenario, which calibrates on
  every year of the period, as a run without scenarios would. It needs no
  table.
- Each entry under `labels` adds a scenario that calibrates on the gage's
  years with that label, or with any of several labels given as a list.
  Scenario names use lowercase letters, numbers, periods, underscores, or
  hyphens; `full_period` is reserved.

For each label scenario, the launcher takes the gage's matching years in the
period and keeps up to `max_years` of them (all of them when `max_years` is not
set):

| `year_selection` | Keeps |
| --- | --- |
| `first` (default) | the earliest matching years |
| `last` | the latest matching years |
| `middle` | the matching years around the middle of the gage's matching years, one more before the middle when the count is uneven |

For example, with matching years 2001, 2004, 2005, 2009, 2012, 2015, and 2018
and `max_years: 5`, `first` keeps 2001 to 2012, `last` keeps 2005 to 2018, and
`middle` keeps 2004 to 2015.

The calibration simulates from the first kept year, minus spinup, to the end
of the last kept year, and scores only the kept years. Years between them are
simulated but not scored; later years are not simulated at all.

A gage with fewer matching years than `min_years` (default 1), or a gage that
is not in the table, skips that scenario; its other scenarios still run.
`sandbox-launcher check` lists every skipped scenario and why; `run`,
`dryrun`, `submit`, and `status` say how many were skipped.

### Execution order

Without an `execution` block, scenarios run with `mode: priority` in the
order they are configured: `full_period` first, then the labels as written.
`priority` admits scenarios in that order while still using remaining campaign
capacity when an earlier scenario cannot fit the configured limits; `parallel`
admits them in any order. An `order` must list every scenario once.

### Upgrading from regime_calibration

`launcher.regime_calibration` is replaced by `launcher.calibration_scenarios`,
and a launcher file that still has it stops with this list:

| `regime_calibration` | `calibration_scenarios` |
| --- | --- |
| `reference` | `period` |
| the `ref` scenario, always added | `full_period: true` |
| one CSV per gage, `<gage_id>` in `source.file` | one CSV for all gages, with `source.gage_column` |
| `source.regime_column` | `source.label_column` |
| `selection.regimes` | `labels` |
| `selection.max_years` | `max_years` |
| `selection.order: earliest` | `year_selection: first` |
| `selection.exclude_labels` | not needed: unlisted labels are ignored |

The `ref` scenario's outputs were in `<formulation>/ref/`; the
`full_period` scenario writes to `<formulation>/full_period/`.

## Run a Campaign

Check the configuration and resources first. This is read-only: it does not
create output directories, write generated configuration files, run models, or
submit jobs.

```bash
sandbox-launcher check --config launcher_dds.yaml
```

Preview resolved work without writing anything:

```bash
sandbox-launcher dryrun --backend local --config launcher_dds.yaml
sandbox-launcher dryrun --backend slurm --config launcher_dds.yaml
```

Run locally or submit from an HPC login node:

```bash
sandbox-launcher run --backend local --config launcher_dds.yaml
sandbox-launcher submit --config launcher_dds.yaml
```

The Slurm command creates a persistent, lightweight coordinator. It polls the
campaign every `poll_interval_seconds`, admits workers within the configured
limits, and fills capacity as workers finish. The coordinator does not run
ngen. It holds one CPU while active and relies on the partition's default
memory allocation unless optional `coordinator.memory` is provided.

Before its wallclock expires, the coordinator submits one successor dependent
on itself. This moves dependency scheduling from every worker wave to an
infrequent coordinator renewal. A campaign lock prevents overlapping
coordinators from submitting duplicate work. Do not submit generated worker
scripts manually.

Coordinator health is written atomically to:

```text
<output_dir>/launcher/<campaign_name>_coordinator_state.yaml
```

`sandbox-launcher status` reports its last heartbeat and next poll time. If a
campaign is intentionally stopped, cancel the coordinator before cancelling
workers so it cannot refill the released capacity.

## Status and Output

With calibration scenarios, status reads the year table once to know which
scenarios each gage runs. Scientific libraries are imported only
when data-processing functions need them, not at launcher startup. Launcher
YAML reads use PyYAML's compiled safe loader when available, with the Python
safe loader as a fallback; status continues to read current files, not a cache.

Use the compact campaign report:

```bash
sandbox-launcher status --summary --config launcher_dds.yaml
```

The summary skips iteration timing calculations and timing-cache updates. It
still checks experiment progress and completion to classify campaign states.

Use one row per gage/formulation/scenario for diagnosis:

```bash
sandbox-launcher status --detailed --config launcher_dds.yaml
sandbox-launcher status --running --config launcher_dds.yaml
sandbox-launcher status --out-of-memory --config launcher_dds.yaml
```

The summary distinguishes `COMPLETED`, `RUNNING`, `QUEUED`,
`WILL_BE_REQUEUED`, `NOT_SUBMITTED`, `TIMEOUT`, `OUT_OF_MEMORY`, `FAILED`,
`CANCELLED`, and `BLOCKED` (see [Blocked Experiments](#blocked-experiments)). The detailed view also reports calibration iteration progress and
estimated remaining calibration time when enough progress is available.
`--running` shows the same detailed columns for running experiments only,
along with their Slurm job IDs, using the detailed view's sorting order.
For active Slurm attempts, timing uses the recorded starting sample count
and job start time. Older DDS submissions can recover their starting
iteration from the job log. If that information is unavailable, status uses
the newest worker created during the current attempt. It shows `-` when no
such worker has completed an evaluation; old worker timestamps are not used
to bridge the downtime between attempts. No reset or resubmission is needed
to use this fallback.
For reused workers with unavailable attempt history, status records progress
in `<experiment_output_dir>/launcher_timing.json`. Run status once to establish
a baseline, then again after at least one further iteration (or PSO generation)
finishes. Timing is measured between those completed samples and is retained
on subsequent checks. A different job, worker, or reset progress starts a new
baseline. This does not require cancelling jobs or resetting the campaign.

Re-run `sandbox-launcher run` or `sandbox-launcher submit` with the same
configuration after a failure or wall-clock limit. Completed work is left
alone; incomplete calibrations use their available restart state.

The launcher submits Slurm workers with `--no-requeue`. After a worker fails,
an active coordinator can submit a new job, subject to the campaign's retry
and resource limits. This does not change the coordinator job's own requeue
policy or the policy of workers already submitted.

For DDS, the coordinator uses the existing restart path to pass the selected
checkpoint's worker directory to ngen-cal.

### When Work Stops

`sandbox-launcher status --summary` shows how many experiments are in each
state and whether the coordinator is running; `--detailed`, or a filter such as
`--out-of-memory`, shows which experiments they are. Worker logs are
`<output_dir>/logs/<worker_job_name>_<job_id>.out` and `.err`.

| Status shows | What happened | What the launcher does | What to do |
| --- | --- | --- | --- |
| `TIMEOUT` | The worker reached its walltime. | Submits it again; the calibration continues from its checkpoint. Timeouts do not count toward `max_failed_attempts`. | Nothing. If it times out again without finishing more iterations, increase `slurm.calibration.time` (or `slurm.validation.time`) and [submit again](#submit-again-with-new-settings). |
| `FAILED`, after a node failure | Slurm lost the node (`NODE_FAIL` or `BOOT_FAIL`). | Submits it again and counts one failed attempt. | Nothing, unless the retry limit is reached (below). |
| `FAILED`, other | The model or workflow stopped with an error. | Submits it again and counts one failed attempt. | Read the worker's `.err` log and fix the cause before the retry limit is reached. |
| `OUT_OF_MEMORY` | The worker needed more memory than it requested. | Submits it again with the same memory and counts one failed attempt. | Increase `slurm.calibration.memory` or `mem_per_cpu` (or the validation ones) and [submit again](#submit-again-with-new-settings). |
| `BLOCKED` | Its checkpoint or a progress file is unusable or missing, or validation was requested before calibration finished. | Skips it and runs the rest; never restarts it from iteration 0. Rebuilds an unreadable `best_params.txt` by itself when it can. | Unless status says the file will be rebuilt: restore the file, or deliberately restart it from iteration 0 by moving its worker directory aside (see [Blocked Experiments](#blocked-experiments)). |
| Coordinator heartbeat `BLOCKED`, "Automatic retry limits reached" | An experiment failed `max_failed_attempts` times since its last successful job. | Stops submitting that experiment; the coordinator ends when nothing else is left. | Fix the cause from its logs, then `sandbox-launcher submit --reset`. |
| `Coordinator status: MISSING while campaign work remains` | The coordinator ended: it was cancelled, failed, or stopped as `BLOCKED`. | Nothing; no new workers are submitted. | Check its log, `<output_dir>/logs/<campaign>_launcher_<job_id>.out`, the `.err` file next to it, and its state file, `<output_dir>/launcher/<campaign>_coordinator_state.yaml`, then `sandbox-launcher submit`. |

#### Submit Again With New Settings

A running coordinator keeps the settings it started with. To apply changed
memory or walltime, cancel the coordinator (status shows its job ID), then
submit again:

```bash
scancel <coordinator_job_id>
sandbox-launcher submit --config launcher_dds.yaml
```

Completed experiments are left alone, and incomplete calibrations continue
from their checkpoints. Add `--reset` only when the retry limit was reached.

#### What --reset Does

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

### Blocked Experiments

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

Launcher artifacts are written below `general.output_dir`:

```text
<output_dir>/
  launcher/
    <campaign>_worker.slurm
    <campaign>_submitted_jobs.jsonl
  logs/
    <campaign>_launcher_<job_id>.out
    <worker_job_name>_<job_id>.out
  <formulation>/
    configs/
    metadata/
    <gage_id>/
```

Campaigns with calibration scenarios add one folder per scenario, such as
`full_period` or `high_runoff`, below each formulation before their generated
configurations, metadata, and model outputs. The launcher does
not automatically append the formulation name to each gage directory. When an
explicit `simulation.label` is provided, it is appended instead; for example,
`label: dds` produces `<gage_id>_dds`. An omitted or empty label produces only
`<gage_id>`.
