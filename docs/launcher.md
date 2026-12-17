# Sandbox Launcher

Sandbox Launcher expands one project configuration into independent Sandbox
runs across many gages, formulations, and optional calibration scenarios. Use
it after a normal single-gage `sandbox --conf` and `sandbox --run` succeeds.
It prepares per-gage configuration files, resumes incomplete calibrations,
submits Slurm jobs when requested, and reports campaign progress. It does not
subset hydrofabric or download forcing data.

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

The example calibrates and validates every assigned gage and formulation. For
reference, wet, and dry calibration scenarios, start from
`configs/launcher/launcher_config_regime.yaml` instead (see
[Regime Calibration](#regime-calibration)).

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

## Regime Calibration

An optional `launcher.regime_calibration` block expands each assigned
formulation/gage into reference, wet, and dry calibration scenarios. Reference
uses every post-spinup year; wet and dry select regime years from the supplied
CSV and create the smallest simulation window that includes those years and
spinup.

Start from
[configs/launcher/launcher_config_regime.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/launcher/launcher_config_regime.yaml),
which is the starter example plus this block:

```bash
cp "$SANDBOX_DIR/configs/launcher/launcher_config_regime.yaml" launcher_regime.yaml
```

It needs one CSV per gage, which you provide from your own regime
classification, at `source.file`. The path is relative to the launcher file,
and `<gage_id>` stands for each gage ID. Each CSV has a year column and a
regime column, named by `year_column` and `regime_column`:

```text
Water_Year,Regime
2015,Wet
2016,Dry
2017,Wet
```

Without these files, the launcher stops with `Regime source file not found`
and the path it expected. The block looks like this:

```yaml
launcher:
  regime_calibration:
    execution:
      mode: priority
      order: [ref, wet, dry]
    reference:
      start: "2013-10-01 00:00:00"
      end: "2023-09-30 23:00:00"
      spinup: "12 months"
      year_type: water_year
    source:
      file: "./clusters/<gage_id>_annual_signatures_clusters.csv"
      year_column: Water_Year
      regime_column: Regime
    selection:
      max_years: 5
      order: earliest
      regimes:
        wet: Wet
        dry: Dry
      exclude_labels:
        - Unclassified_Missing_Signature
```

`exclude_labels` explicitly permits known unusable source labels without
assigning those years to a calibration regime. For example, a year labeled
`Unclassified_Missing_Signature` lacks the signatures needed for classification
and should not be forced into wet/dry or low/high. The reference scenario still
spans its configured period; excluded years are omitted only from the selected
regime evaluation years. Labels that are neither configured under `regimes` nor
listed under `exclude_labels` remain errors, which catches misspellings and
unexpected classifier output.

`priority` admits scenarios in the listed order while still using remaining
campaign capacity when an earlier scenario cannot fit the configured limits.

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

Status resolves regime scenario names from the campaign configuration without
reloading per-basin regime-year CSVs. Full regime-year selection and validation
still run for submission and execution. Scientific libraries are imported only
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

### Blocked Experiments

An experiment is `BLOCKED` when the launcher cannot use its saved state: its
calibration checkpoint is unreadable or missing, or validation was requested
before its calibration finished. The launcher skips that experiment, prints
why and how to fix it, and keeps running the rest of the campaign. It never
restarts a blocked experiment from iteration 0 on its own.

List blocked experiments with the fix for each:

```bash
sandbox-launcher status --blocked --config launcher_dds.yaml
```

To continue a blocked calibration, restore a valid
`*_parameter_df_state.parquet` checkpoint in the worker directory that status
names. To start that experiment over from iteration 0, move its worker
directory aside. A running coordinator picks up the fixed experiment at its
next poll. When only blocked or retry-limited experiments remain, the
coordinator stops with state `BLOCKED`; submit the campaign again after fixing
them.

To forget previous Slurm failures, cancellations, and retry counts before
submitting incomplete work again, reset the campaign history:

```bash
sandbox-launcher submit --reset --config launcher_dds.yaml
```

Reset refuses to run while a worker or coordinator for the campaign is active.
It archives the submission history and coordinator heartbeat below
`<output_dir>/launcher/archive/`, but preserves logs, generated configurations,
checkpoints, and model outputs. Completed experiments therefore remain
complete, while failed or cancelled experiments become eligible for another
submission.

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

Regime campaigns add `ref`, `wet`, and `dry` below each formulation before
their generated configurations, metadata, and model outputs. The launcher does
not automatically append the formulation name to each gage directory. When an
explicit `simulation.label` is provided, it is appended instead; for example,
`label: dds` produces `<gage_id>_dds`. An omitted or empty label produces only
`<gage_id>`.
