# Configuration Reference

Every setting of `sandbox_config.yaml`, in the order of the file. To write your
first configuration, follow [Configure a Project](configuration.md).

[configs/sandbox_config_reference.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/sandbox_config_reference.yaml)
has the same settings, ready to copy.

| Block | Sets | Read by |
| --- | --- | --- |
| [`general`](#general) | folders and gages | every command |
| [`subsetting`](#subsetting) | hydrofabric, DEM, vegetation | `--subset` |
| [`forcings`](#forcings) | forcing source and period | `--forc`, `--conf`, `--run` |
| [`observations`](#observations) | your own observed data | `--conf`, `--run` |
| [`calibration`](#calibration) | optimizer and objective | `--conf`, `--run` |
| [`formulations`](#formulations) | models | `--conf`, `--run` |
| [`simulation`](#simulation) | tasks, periods, outputs, processes | `--conf`, `--run` |

## Paths

Write a path in full, or relative to the folder of the configuration file, not
the folder you run `sandbox` in. `~` is your home folder. Variables such as
`$HOME` are not expanded.

```yaml
general:
  input_dir: "input"            # <folder of this file>/input
  output_dir: "../output"       # next to the folder of this file
```

These paths are relative to another folder:

| Setting | Relative to |
| --- | --- |
| a model's `basefile` and `calib_params_file` | Sandbox's model files in `configs/` |
| `subsetting.dem.output_dir` | each gage's input folder |
| `simulation.outputs.metadata.file` and `index_dir` | the output folder |

If your file has relative paths, `sandbox` writes a copy with full paths,
`.<name>.sandbox.yaml`. Don't edit the copy: it is written again on each run.

## `general`

| Field | Meaning |
|---|---|
| `input_dir` | Folder for the hydrofabric and forcing files. |
| `output_dir` | Folder for the generated files and results. |
| `resource_layout` | How `input_dir` is organized: `gage` or `resource`. See [Directory Layout](directory_layout.md). |
| `domain` | `conus`, `hi`, `ak`, or `prvi` (also `pr`, `vi`). One domain per project. Without it, Sandbox asks USGS for each gage's domain. |
| `divide_attributes` | Parquet file with the divide attributes. See [below](#divide-attributes-from-a-parquet-file). |
| `divide_attributes_mapping` | YAML file with the names and units of its columns, when they differ from the v2.2 hydrofabric. See [Use Your Own Attribute File](attribute_mapping.md). |
| `gages` | The project's gages. See [below](#gage-list). |

### Gage list

**IDs in the file.** Quote them, or YAML may change an ID with a leading zero:

```yaml
general:
  gages:
    option: ids
    ids: ["01308000", "01491000", "03366500"]
```

**IDs from a CSV file.** Other columns are ignored:

```yaml
general:
  gages:
    option: file
    file:
      path: "gages.csv"
      column: gage_id     # the default
```

**Geopackages you already have**, one per gage. Skip `sandbox --subset`:

```yaml
general:
  gages:
    option: gpkg
    gpkg:
      dir: "/path/to/gpkgs/hydrofabric_v2_<gage_id>_final.gpkg"
      select: ["50147800", "03366500"]  # optional
```

- `dir` can be a folder, one file, or a path with `<gage_id>` and `*`. Without
  it, Sandbox looks in `input_dir`.
- With a folder or one file, each file name must contain one gage ID, of 8 to 15
  digits.
- With `<gage_id>`, exactly one file must match each gage.

### Gages for one step

`subsetting.gages`, `forcings.gages`, and `simulation.gages` limit one step to some
of the project's gages: `all`, one quoted ID, or a list. For example, to run
only two:

```yaml
simulation:
  gages: ["01308000", "01491000"]
```

### Divide attributes from a parquet file

`sandbox --conf` reads soil, land cover, and terrain attributes from the
`divide-attributes` layer of each geopackage. To read them from a file instead:

```yaml
general:
  divide_attributes: "/path/to/combined_divide_attributes.parquet"
```

- It needs a `divide_id` column, one row for every divide of your gages, and the
  [columns that your models use](#divide-attributes-the-models-use). `--conf`
  stops and lists what is missing. If your file has other column names, see
  [Use Your Own Attribute File](attribute_mapping.md).
- One file can cover many gages.
- [`sandbox terrain`](terrain.md) writes such a file. It has only the terrain
  attributes when its geopackage has no `divide-attributes` layer.
- Divides of type `landscape` (`lnd-...`), inland sinks in Hydrofabric v4.0, are
  skipped with a warning.
- After changing the file, run `sandbox --conf` again.

LSTM and dHBV read their own attribute files, so they need neither the layer nor
this file.

### Divide attributes the models use

Only the attributes of the models in your formulation are needed. Sandbox has
its own name for each one.
[`configs/divide_attributes/hydrofabric_2.2.yaml`](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/divide_attributes/hydrofabric_2.2.yaml)
lists the hydrofabric column that holds it, its unit, and its default:

```yaml
soil_ksat: [geom_mean.dksat_soil_layers_stag.1, m/s, 3.38e-06]
```

| Attribute | Unit in the file | Default | Models |
|---|---|---|---|
| `soil_b` | dimensionless | 16 | CFE, SFT, SMP |
| `soil_ksat` | m/s | 3.38e-06 | CFE |
| `soil_psisat` | m | 0.355 | CFE, SFT, SMP |
| `soil_porosity` | m3/m3 | 0.439 | CFE, SFT, SMP |
| `soil_wilting_point` | m3/m3 | 0.066 | CFE |
| `soil_slope` | dimensionless | 1.0 | CFE |
| `soil_type` | dimensionless | 1 | CFE, CASAM, NOM, SFT, SMP |
| `vegetation_type` | dimensionless | 1 | NOM, PET |
| `vegetation_fractions` (optional) | dimensionless | `vegetation_type` | NOM, PET |
| `impervious` | percent | 0 | CFE |
| `elevation` | cm | 400 | PET, SNOW17 |
| `gw_max_storage` | mm | 10 | CFE |
| `gw_coeff` | m3/s | 1.8e-05 | CFE |
| `gw_expon` | dimensionless | 6.0 | CFE |
| `terrain_slope`, `terrain_aspect` | degrees | 0 | NOM |
| `giuh` | min | none | CFE, CASAM |
| `twi` | dimensionless | none | TOPMODEL |
| `width_dist` | m | none | TOPMODEL |
| `N_nash_surface` | dimensionless | none | CFE |
| `K_nash_surface` | 1/h | none | CFE |

- The default is used for divides whose value is empty, and `sandbox --conf`
  prints how many. An empty value without a default stops it, and so does a
  column that is not in the file, even if it has a default.
- `soil_slope` is how freely water drains from the bottom of the soil, from 0
  (no flow) to 1. It is not the slope of the terrain.
- `soil_type` is the STAS soil class number, and vegetation types are USGS
  class numbers.
- `vegetation_fractions` (`IVGTYP_nlcd`) is the updated vegetation type, and
  replaces `vegetation_type` where a file has it. It holds one type with a
  fraction of 1, or the main types with fractions that sum to 1. Without an
  [ensemble](#ensembles), the models use the type with the largest fraction.

## `subsetting`

Optional. Leave out the whole block to subset every gage from the NextGenSandbox
hydrofabric. Add it only for the settings you want to change.

| Field | Meaning |
|---|---|
| `hydrofabric.version` | `"2.2"`, the only supported version and the default. |
| `hydrofabric.gpkg_path` | Your own hydrofabric. Without it, the NextGenSandbox hydrofabric is used. |
| `hydrofabric.compute_divide_attributes` | Compute the model attributes from a DEM. Default `false`: the hydrofabric already has them. |
| `dem.input_file` | Your DEM file or VRT, in meters. Without it, Lynker Spatial's USGS 3DEP DEM is used. |
| `dem.output_dir` | Where to keep each gage's DEM, such as `dem`. Without it, the DEM is deleted. |
| `dem.aggregate_factor` | Coarsens the DEM by this whole number, 1 or more. |
| `vegetation.enabled` | Compute vegetation attributes. |
| `vegetation.nlcd_path` | NLCD raster. |
| `vegetation.classification_method` | `majority` or `fraction`. |
| `gages` | See [Gages for one step](#gages-for-one-step). |

The `dem` and `vegetation` settings are used only with
`compute_divide_attributes: true`.

### Hydrofabric sources

**The NextGenSandbox hydrofabric**, the default: CONUS, with the model attributes.
It is downloaded to `$SANDBOX_DATA_DIR/hydrofabric` the first time, or with
[Download Data](download.md). Leave out the `subsetting` block.

**Your own copy that has the attributes:**

```yaml
subsetting:
  hydrofabric:
    gpkg_path: "/shared/hydrofabric/my_hydrofabric.gpkg"
    compute_divide_attributes: false
```

**Lynker Spatial's hydrofabric.** Download `conus_nextgen.gpkg` from
[Lynker Spatial](https://www.lynker-spatial.com/data?path=hydrofabric%2Fv2.2%2F).
It has no model attributes, so they are computed. This takes longer, and needs
internet access:

```yaml
subsetting:
  hydrofabric:
    gpkg_path: "/path/to/conus_nextgen.gpkg"
    compute_divide_attributes: true
  dem:
    output_dir: dem
    aggregate_factor: 3
```

**With vegetation types from NLCD**, for example for a land-cover
[ensemble](#ensembles), add:

```yaml
subsetting:
  vegetation:
    enabled: true
    nlcd_path: "/path/to/Annual_NLCD_LndCov_2021_CU_C1V1.tif"
    classification_method: fraction
```

For terrain rasters of a whole region, use [`sandbox terrain`](terrain.md).

## `forcings`

| Field | Meaning |
|---|---|
| `time.start`, `time.end` | The forcing period. It must cover every simulation period. A date alone means `00:00:00`. |
| `format` | `.nc` or `.csv`. |
| `forcing_dir` | Forcing you already have: a folder, a NetCDF file, or a path with `<gage_id>` and `*`. |
| `use_corrected` | Use the corrected NetCDF file. Default `true`, recommended. |
| `rechunk` | Write a rechunked NetCDF copy, which ngen reads faster. |
| `gages` | See [Gages for one step](#gages-for-one-step). |

The corrected file has missing and invalid values filled in, and the
precipitation units that ngen needs to convert them. See
[Forcing Data](forcing.md).

### Forcing sources

**AORC, downloaded by `sandbox --forc`**, the default:

```yaml
forcings:
  format: ".nc"
  use_corrected: true
  rechunk: true
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

**NetCDF files you already have**, one per gage. Exactly one file must match each
gage:

```yaml
forcings:
  format: ".nc"
  forcing_dir: "/path/to/forcing/*<gage_id>*.nc"
  rechunk: false
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

With `rechunk: false`, skip `sandbox --forc`. With `rechunk: true`, run it once: it
writes the copy next to each file and downloads nothing.

**CSV files:** set `format: ".csv"`. `use_corrected` and `rechunk` are for NetCDF
only.

## `observations`

Without this block, calibration downloads streamflow from USGS. To use your own
files, add one entry for each variable, such as `streamflow` or `ET`:

| Field | Meaning |
|---|---|
| `layout` | `point` (a location), `lumped` (a basin average), or `distributed` (each divide). |
| `path` | CSV or Parquet file, with `<gage_id>`, `<variable>`, and `*`. Exactly one file must match. |
| `time_column` | Column with the time. |
| `value_column` | Column with the value. |
| `id_column` | Column with the divide ID, for `distributed`. |
| `units` | Units of the values. Required. Streamflow must be `m3/s` or `m3/sec`. |
| `simulated` | The model output to compare with. List it under `simulation.outputs.divide_variables`. |

**Streamflow:**

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

**Basin-average ET:**

```yaml
observations:
  ET:
    layout: lumped
    path: "/path/to/observations/ET/*<gage_id>*.parquet"
    time_column: value_time
    value_column: value
    units: "mm/d"
    simulated: ACTUAL_ET

simulation:
  outputs:
    divide_variables:
      ACTUAL_ET:
        units: "m/h"
```

**ET for each divide:** use `layout: distributed`, and add `id_column: divide_id`.
If the file has one column per divide, leave out `id_column` and `value_column`.

See [Observations and Objectives](observations.md) for file layouts and units.

## `calibration`

The calibration period is set in [`simulation.time`](#time-periods), not here.

| Field | Meaning |
|---|---|
| `optimizer.algorithm` | `dds` or `pso`. |
| `optimizer.iterations` | DDS iterations, or PSO generations. |
| `optimizer.random_seed` | A whole number. The same seed repeats the same search. |
| `optimizer.settings_file` | PSO settings, such as `"optimizers/pso.yaml"`. PSO only. |
| `objective.function` | One metric, several with weights, or your own function. |

**One metric:** `kge`, `nse`, or `nnse`:

```yaml
calibration:
  optimizer:
    algorithm: dds
    iterations: 400
    random_seed: 444
  objective:
    function: kge
```

**Several, with weights that add up to 1:**

```yaml
calibration:
  objective:
    function:
      kge: 0.5
      q10_skill: 0.3
      q90_skill: 0.2
```

The components are `kge`, `nse`, `nnse`, and, for streamflow only, `log_kge`,
`fdc`, `q10_skill`, `q90_skill`, and `nonzero_low_flow_log_mae`. See
[Weighted Objectives](calibration.md#weighted-objectives).

**Your own function**, by its Python import path. It takes the observed and
simulated `pandas.Series`, and returns a loss to minimize:

```yaml
calibration:
  objective:
    function: my_objectives.peak_weighted_loss
```

Parameter ranges are in `configs/calibration/`. See
[Model Calibration Parameter Files](calibration.md#model-calibration-parameter-files).

## `formulations`

`sandbox` needs exactly one formulation.
[Sandbox Launcher](launcher.md) can run several.

| Field | Meaning |
|---|---|
| `<name>.models` | The models, such as `"PET, CFE, T-ROUTE"`. `sandbox --formulations` lists them. |
| `<name>.verbosity` | `0`, unless debugging. |
| `<name>.model_instances` | Uses a variant of a model. See below. |
| `<name>.ensemble` | See [Ensembles](#ensembles). |
| `<name>.selection` | Sandbox Launcher only: which gages use it. `sandbox` ignores it. |

**A variant of a model.** Keep `CFE` in `models`, and choose CFE-X instead of the
default CFE-S:

```yaml
formulations:
  nom_cfe_x:
    models: "NOM, CFE, T-ROUTE"
    model_instances:
      CFE:
        - name: cfe-x
          basefile: config_cfe-x.yaml
          repo_name: cfe
          calib_params_block: cfex_params
          calib_params_file: cfe-x.yaml
```

See [Model Configuration](model_configuration.md) for these fields, for the model
templates in `configs/basefiles/`, and for
[LSTM](model_configuration.md#running-lstm) and
[dHBV](model_configuration.md#running-dhbv).

### Ensembles

A land-cover ensemble runs one member for each vegetation type of a divide:

```yaml
formulations:
  nom_cfe:
    models: "NOM, CFE, T-ROUTE"
    ensemble:
      enabled: true
      members: 2
      calib_params_groups:
        NOM: local     # calibrated for each member
        CFE: global    # shared by all members, the default
```

It needs the `IVGTYP_nlcd` attribute, from subsetting with
`vegetation.classification_method: fraction`. Set `members` to the number of
vegetation types kept for each divide.

## `simulation`

| Field | Meaning |
|---|---|
| `tasks` | What to run. See [Time periods](#time-periods). |
| `time` | When. See [Time periods](#time-periods). |
| `gages` | See [Gages for one step](#gages-for-one-step). |
| `label` | Added to the results folder: `pet_cfe` gives `<gage_id>_pet_cfe`. |
| `restart_dir` | For `[restart]`: the earlier gage output folder, worker folder, or `*_parameter_df_state.parquet` file. Can contain `<gage_id>`. |
| `partitioning` | See [Processes](#processes). |
| `outputs` | See [Outputs](#outputs). |

Results are in `<output_dir>/<formulation>/<gage_id>`.

### Time periods

| `tasks` | Does | Needs |
|---|---|---|
| `[control]` | Runs the model once. | `time.control` |
| `[calibration]` | Calibrates. | `time.calibration` |
| `[validation]` | Runs with the calibrated parameters. | `time.validations` |
| `[calibration, validation]` | Both, in order. | `time.calibration`, `time.validations` |
| `[restart]` | Continues a DDS calibration. | `time.calibration`, `restart_dir` |

Each period has:

| Field | Meaning |
|---|---|
| `start` | A date alone means `00:00:00`. |
| `spinup` | Warm-up that is not scored, such as `12 months`, `30 days`, or `0 h`. Write `months`, not `m`. |
| `evaluation` | The scored time after spinup, such as `1 year`. |
| `end` | Instead of `evaluation`: the last hour. |
| `name` | Validations only: its name in the results. |

A control run:

```yaml
simulation:
  tasks: [control]
  time:
    control:
      start: "2016-10-01"
      spinup: "12 months"
      evaluation: "3 years"
```

A calibration and a validation:

```yaml
simulation:
  tasks: [calibration, validation]
  time:
    calibration:
      start: "2015-10-01"
      spinup: "12 months"
      evaluation: "4 years"
    validations:
      - name: validation
        start: "2020-10-01"
        spinup: "12 months"
        evaluation: "1 year"
```

A restart (see [DDS Restart](calibration.md#dds-restart)):

```yaml
simulation:
  tasks: [restart]
  restart_dir: "/path/to/my_project/output/pet_cfe/<gage_id>_pet_cfe"
  time:
    calibration:
      start: "2016-10-01"
      spinup: "12 months"
      evaluation: "1 year"
```

### Selected calibration evaluation years

To score only some years, list them. The model still runs through the years
between:

```yaml
simulation:
  time:
    calibration:
      start: "2009-10-01"
      spinup: "12 months"
      end: "2020-09-30 23:00:00"
      evaluation:
        years: [2011, 2014, 2018, 2020]
        year_type: water_year      # or calendar_year, the default
```

- `end` is required, and every year must be complete between the end of spinup and
  `end`.
- Water year 2011 is October 2010 to September 2011.
- It works with `kge`, `nse`, `nnse`, and weighted objectives.

### Validation periods from a CSV file

One entry can create a validation for each year in a CSV file:

```yaml
simulation:
  time:
    validations:
      - name: water_year_split
        source: file
        file: "/path/to/year_tasks.csv"
        year_type: water_year
        year_column: year
        task_column: task_type
        select: valid
        spinup: "12 months"
        evaluation: "1 year"
```

```csv
year,task_type
2011,valid
2012,calib
2013,valid
```

It runs one validation for each row whose `task_column` equals `select`.

### Processes

| Field | Meaning |
|---|---|
| `partitioning.mode` | `serial` (one process) or `parallel`. |
| `partitioning.max_procs` | The most processes for a gage. |
| `partitioning.max_nexus_per_proc` | The most nexuses for each process. Small basins use fewer than `max_procs`. |

### Outputs

| Field | Meaning |
|---|---|
| `outputs.divide_variables` | Model variables to write for each divide, with their units. |
| `outputs.per_formulation_nexus_files` | One NetCDF file for all nexuses, instead of one CSV file each. Default `false`. Needs ngen built with NetCDF. |
| `outputs.calibration.retention` | `best` keeps the output of the best iteration; `all` keeps every one. |
| `outputs.local_routing_output` | Writes t-route output to the node's own disk during calibration. Default `false`. See [Job-local routing output](calibration.md#job-local-routing-output). |
| `outputs.metadata.enabled` | Writes a file that describes each run. |
| `outputs.metadata.file` | Its name. Default `simulation_metadata.yml`. |
| `outputs.metadata.index_dir` | Used by Sandbox Launcher. |

```yaml
simulation:
  outputs:
    divide_variables:
      ACTUAL_ET:
        units: "m/h"
      SNOW_WATER_EQUIVALENT:
        units: "mm"
```

`run_index.yml`, in the gage's output folder, says which worker folder belongs to
which calibration or validation.

## Check a Configuration

```bash
sandbox validate -i configs/my_project.yaml
```

```text
Checked configs/my_project.yaml: 2 errors, 1 warning
  ERROR   line 49: formulations.pet_cfe.verbosty: unknown key in formulations.pet_cfe. Did you mean 'verbosity'?
  ERROR   line 58: simulation.time.calibration.spinnup: unknown key in simulation.time.calibration. Did you mean 'spinup'?
  WARNING line 18: subsetting.hydrofabric.gpkg_path: still contains the placeholder <path_to>; replace it before running the step that uses it
```

- Errors stop a run. Warnings and notes don't.
- It first checks keys and values, then the periods, gage files, and models, and
  stops at the first problem there. `--schema-only` runs only the first part.
- Every `sandbox` command, and Sandbox Launcher, runs the first part before it
  starts.
- To keep an unused block, put `_` before its name, such as `_calibration_wet:`.
  Comment out a formulation instead: every entry there counts.

### Editor completion and checking

VS Code, with the **YAML** extension (Red Hat), completes keys and underlines
mistakes in files that start with this line, as the samples do:

```yaml
# yaml-language-server: $schema=./sandbox_config.schema.json
```

If your file is not in `configs/`, write the full path to
`configs/sandbox_config.schema.json`.

## Formulations and Launcher Configuration

A [Sandbox Launcher](launcher.md) file is the same configuration with a `launcher`
block, and a `selection` for each formulation. If it has one formulation, you can
also use it with `sandbox`, for example to prepare the inputs or debug one
gage. `sandbox` ignores `launcher` and `selection`.
