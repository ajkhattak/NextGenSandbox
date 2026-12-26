# Calibration Configuration

This guide explains the `calibration` block in `sandbox_config.yaml`,
algorithm-specific settings, model parameter files under
`configs/calibration/`, and calibration output settings.

## Calibration Block

The top-level `calibration` block controls how ngen-cal searches parameters and
which objective it minimizes:

```yaml
calibration:
  optimizer:
    algorithm: dds
    iterations: 400
    random_seed: 444
  objective:
    function: kge
```

Sandbox combines this block with the active model parameter files and resolved
run paths when it writes `ngen-cal_calib_config.yaml`. The generated file is a
run artifact and does not need to be maintained by the user.

## Main Fields

| Field | Meaning |
|---|---|
| `optimizer.algorithm` | Search algorithm: `dds` or `pso`. |
| `optimizer.iterations` | Number of DDS iterations or PSO generations. |
| `optimizer.random_seed` | Integer random seed for reproducibility. |
| `optimizer.settings_file` | PSO settings file. Used only for `algorithm: pso`. |
| `objective.function` | One metric (`kge`, `nse`, or `nnse`), a weighted metric mapping, or a custom Python import path. |

The bundled efficiency metrics calculate `1 - metric` per variable. A
multi-variable objective combines the variable losses with an L2 norm. All
objectives are minimized by ngen-cal.

The calibration period may evaluate selected noncontiguous calendar or water
years while retaining a continuous simulation. See
[Selected calibration evaluation years](configuration_reference.md#selected-calibration-evaluation-years).

## Weighted Objectives

Use a metric-to-weight mapping to construct an objective:

```yaml
calibration:
  objective:
    function:
      kge: 0.5
      q10_skill: 0.3
      q90_skill: 0.2
```

The supported components are:

| Metric | Loss | Applies to |
|---|---|---|
| `kge` | `1 - KGE` | Every observation variable |
| `nse` | `1 - NSE` | Every observation variable |
| `nnse` | `1 - NNSE` | Every observation variable |
| `log_kge` | `1 - KGE(log10(values))` | Streamflow only |
| `fdc` | Relative flow-duration-curve error | Streamflow only |
| `q10_skill` | `1 - skill`, where skill is `1 - abs((sim Q10 - obs Q10) / obs Q10)` | Streamflow only |
| `q90_skill` | `1 - skill`, where skill is `1 - abs((sim Q90 - obs Q90) / obs Q90)` | Streamflow only |
| `nonzero_low_flow_log_mae` | Mean absolute error of `log10(sim) - log10(obs)` where observed positive streamflow is below its 30th percentile | Streamflow only |

The weighted objective is
`sqrt(sum((weight * component_loss)^2))`. Weights must be finite and greater
than zero and must sum to `1.0`.

The FDC component uses the default high-flow exceedances
`(0.01, 0.05, 0.10)` and low-flow exceedances `(0.70, 0.90, 0.95)`. Each FDC
point contributes to the root-mean-square relative error.
Q10 and Q90 use flow-exceedance notation: Q10 is the flow exceeded 10% of the
time (the 90th percentile), while Q90 is exceeded 90% of the time (the 10th
percentile).
The `nonzero_low_flow_log_mae` component uses only observed streamflow greater
than `1e-6` and below the 30th percentile of positive observed streamflow.

## DDS Restart

Sandbox uses the selected calibration checkpoint to generate DDS restart
configuration, including its exact worker directory. Other calibration and
validation workers can remain in the output directory. If the run index cannot
identify one checkpoint, select an explicit state file rather than deleting
other workers. Missing or ambiguous restart state produces an error instead
of silently starting at iteration zero.

This requires the updated ngen-cal submodule. After updating it, run
`./bootstrap.sh --sandbox` before submitting restarts.

## PSO Parameters

Set `algorithm: pso` and point `settings_file` to a PSO settings YAML. Relative
paths are resolved from the directory containing the project sandbox config.
When omitted, the default is `configs/optimizers/pso.yaml`. Launcher campaigns
run with a copy saved for each gage; see
[Launcher Reference](launcher_reference.md#time-and-memory).

```yaml
calibration:
  optimizer:
    algorithm: pso
    iterations: 40
    random_seed: 444
    settings_file: "optimizers/pso.yaml"
  objective:
    function: kge
```

The referenced file contains only PSO-specific tuning values:

```yaml
particles: 20
pool: 4
options:
  c1: 1.5
  c2: 2.0
  w: 0.9
options_schedule:
  type: linear
  end:
    c1: 0.5
    c2: 2.5
    w: 0.4
initialization:
  best_path: /path/to/previous/pso_global_best
  nearby_fraction: 0.5
  noise_fraction: 0.1
particle_reset:
  enabled: true
  patience: 10
  reset_fraction: 1.0
  preserve_global_best: true
```

`particles` is the number of candidate parameter sets evaluated each PSO
generation. Each particle owns an isolated ngen-cal worker directory and runs
one ngen simulation per generation.

`pool` is the maximum number of particle simulations run concurrently. If ngen
itself uses MPI parallelism, approximate CPU demand is `pool * ngen_parallel`.
For Slurm launcher runs, `slurm.calibration.memory` is interpreted per particle
worker. The launcher multiplies that memory and the model's MPI ranks by the
effective pool size, capped by `particles`.

`options` are the starting PSO coefficients:

- `w`: inertia weight, controlling momentum from the previous velocity.
- `c1`: cognitive coefficient, pulling particles toward their own best known
  position.
- `c2`: social coefficient, pulling particles toward the global best known
  position.

`options_schedule` is optional. With `type: linear`, the listed coefficients
linearly move from their starting values in `options` to the values in `end`
over the PSO iterations:

```text
factor = iteration / total_iterations
value = start - factor * (start - end)
```

The schedule is recorded in `pso_options_log.txt`.

`initialization` is optional. When `best_path` points to a previous DDS worker,
PSO reads `best_params.txt` and `*_parameter_df_state.parquet` and uses that
best parameter set as particle 0. When `best_path` points to a previous
`pso_global_best` directory, PSO can use its saved best parameter state. If
`best_path` is omitted or cannot be read, particle 0 uses the `init` values
from the calibration parameter blocks.

`nearby_fraction` controls how many particles are initialized near the seed.
`noise_fraction` controls the standard deviation of the perturbation as a
fraction of each parameter range. Remaining particles are initialized randomly
within bounds.

When the Sandbox Launcher finds an incomplete PSO run, it creates a
per-experiment copy of the PSO settings, sets `initialization.best_path` to the
saved state under `pso_global_best`, and starts a new swarm for the full
configured iteration count. This is a warm start from the best parameter
vector, not an exact continuation of particle positions, velocities, and
personal-best histories. The shared PSO settings file is not modified.

`particle_reset` is optional and is disabled when omitted. It can reinitialize
particles whose personal-best cost has not improved for `patience` consecutive
generations:

- `enabled`: enables or disables particle reset.
- `patience`: number of consecutive generations without a personal-best
  improvement before a particle becomes eligible. The default is `10`.
- `reset_fraction`: fraction of the eligible stagnant particles to reset. The
  default `1.0` resets all eligible particles, not the entire swarm. When less
  than `1.0`, particles with the worst personal-best costs are reset first.
- `preserve_global_best`: excludes the current global-best particle from reset.
  The default is `true`.

Reset particles receive a new random position within the parameter bounds,
zero velocity, and a cleared personal-best cost. The swarm's global best is
retained. Each reset is recorded in `pso_particle_reset_log.txt`, including the
generation, particle index, previous personal-best cost, and new position.

PSO writes several progress artifacts in the run directory:

- `pso_progress.json`: current global best and the latest generation's particle
  results.
- `pso_global_best/`: copy of the particle worker that produced the best result.
- `pso_global_best_log.txt`: best-so-far score/cost after each generation.
- `pso_options_log.txt`: scheduled `w`, `c1`, and `c2` values by generation.
- `pso_particle_reset_log.txt`: particles reinitialized after personal-best
  stagnation. This file is created only when a reset occurs.

## Model Calibration Parameter Files

Model calibration parameter files live under:

```text
configs/calibration/
```

Each file contains one or more named parameter blocks. A model instance points
to a block using `calib_params_block`.

```yaml
formulations:
  nom_cfe_x:
    models: "NOM, CFE, T-ROUTE"
    model_instances:
      CFE:
        - name: cfe-x
          calib_params_block: "cfex_params"
```

That block must exist in one of the files under `configs/calibration/`:

```yaml
cfex_params:
  - name: b
    min: 0.0
    max: 15
    init: 4.05
```

Parameters use a linear calibration scale by default. Keep `min`, `max`, and
`init` in the physical/model units expected by the model. To search a parameter
in base-10 logarithmic space, set `scale: log10`; Sandbox converts those
physical values to log10 space before writing the generated ngen-cal config.
ngen-cal then converts sampled values back to physical space before writing the
ngen realization:

```yaml
cfes_params:
  - name: Cgw
    scale: log10
    min: 1.8e-06
    max: 0.0018
    init: 0.00018
```

For `scale: log10`, `min`, `max`, and `init` must be positive, and `init` must
fall within the physical min/max range.

If a model has no calibratable parameters for a workflow, leave
`calib_params_block` empty in its model instance.

## Calibration Output Retention

Calibration output retention is configured in `sandbox_config.yaml` under
`simulation.outputs`:

```yaml
simulation:
  outputs:
    calibration:
      retention: best  # options: best, all
```

With `retention: best`, divide-level outputs retain only `output_best`, and
plugin outputs such as simulation-observation files keep the first iteration
and the current best iteration.

With `retention: all`, outputs are stored by iteration. This is useful for
diagnostics but can require substantial storage for long or highly distributed
calibrations.

### Job-local routing output

To avoid writing temporary t-route NetCDF files to shared storage on every
evaluation, enable:

```yaml
simulation:
  outputs:
    local_routing_output: true
    calibration:
      retention: best
```

Rebuild the Sandbox Python environment (`./bootstrap.sh --sandbox`) with the
updated ngen-cal submodule, and regenerate the experiment configurations before
enabling this option. It applies to calibration, restart, and validation, not
standalone control runs. Default shared-storage behavior is unchanged.

Worker setup creates a unique directory under the compute job's writable
`TMPDIR`, copies the routing configuration into the shared worker directory,
and directs both t-route and ngen-cal to the same local NetCDF. Hourly sampling
and routing loop size are unchanged. Do not set a fixed `/local/job_ID` path in
the basefiles. Multi-node Slurm allocations are rejected; all processes for an
experiment must have access to the same node-local filesystem.

Retained routing results are copied to a temporary file in the shared retention
directory, then atomically published before the local source is deleted.
Best-only and all-iteration retention policies still apply; validation output
is retained. Non-retained routing files are deleted locally. Empty temporary
directories are left for job cleanup. Checkpoints, metrics, parameter files,
and other model outputs remain on shared storage. A restart prepares fresh
local paths and reruns unfinished evaluations; old node-local files are not
required. This does not change the optimizer's checkpoint algorithm.

Before scaling up, compare hourly values with local output disabled/enabled,
run two PSO generations with concurrent workers and validation, then test a
checkpoint restart in a new allocation. Verify retained outputs remain readable
after the original temporary directory is removed. Compare routing output time
and campaign throughput with pool size, memory, and loop size held constant.

### Per-candidate streamflow diagnostics

The metrics plugin writes lightweight scalar diagnostics for every evaluated
candidate to each worker's `metrics.parquet`. Calibration hydrographs remain
limited to iteration 0 and the current best candidate when `retention: best`;
storing every hydrograph is not required for these diagnostics.

The defaults add NNSE, KGE components, percent bias, Q10 and Q90 errors, a
six-point flow-duration-curve error, nonzero low-flow log MAE, zero/false/missed
flow rates, mean peak timing, mean absolute percentage peak error (MAPPE), and
missed-peak percentage. Peak diagnostics reproduce the NeuralHydrology metric
definitions using NumPy, pandas, and SciPy, so NeuralHydrology is not required
in the sandbox environment.

Optional settings are available under `simulation.outputs.metrics`:

```yaml
simulation:
  outputs:
    calibration:
      retention: best
    metrics:
      minimum_flow: 1.0e-6
      peak_metrics: true
      peak_percentile: 80
      peak_window: 12
      peak_resolution: 1h
```

`peak_window` is measured in samples and `peak_resolution` controls the units
reported by `mean_peak_timing`. The default pair therefore uses a +/-12-hour
search window and reports timing error in hours for hourly output.

Metrics are restricted to `evaluation_start` through `evaluation_stop`, so a
preceding spinup interval is simulated but not scored. This behavior is shared
by DDS and PSO. A DDS worker stores iterations as columns in one metrics file;
PSO stores each particle's metrics in its isolated worker directory, with the
generation/particle mapping recorded by the launcher in `pso_progress.json`.
