# Configure a Project

Each NextGenSandbox project is described by one file, `sandbox_config.yaml`.
It sets where inputs and results go, which USGS gages (basins) to model, which
models to run, and over which periods. Every `sandbox` command reads it.

- Use the [Quick Setup](#quick-setup) to create your first configuration. It
  follows the blocks of `configs/sandbox_config.yaml` from top to bottom.
- Use the [Details](#details) sections to learn what each setting does and how
  to change the defaults.

When the configuration is ready, continue to [Run a Project](workflow.md).

## Before You Begin

Finish the [installation](install.md) and the
[first run](tutorial_offline.md). The first run's configuration,
`examples/tutorial/1_offline/sandbox_config.yaml`, is a complete small example
to compare with as you write your own.

Most settings in the starter file can stay as they are. For a first project,
you set these:

| Block | Setting | What to set |
|---|---|---|
| `general` | `input_dir`, `output_dir` | Folders for inputs and for results |
| `general` | `gages.ids` | Your USGS gage IDs |
| `forcings` | `time.start`, `time.end` | The forcing period |
| `observations` | `streamflow` | When calibration runs without internet access, as on most HPC compute nodes, or for more than a few gages |
| `calibration` | `optimizer.iterations` | For a real calibration, more than the starter's 10 |
| `simulation` | `time` | The calibration and validation periods |
| `simulation` | `partitioning.max_procs` | How many processes ngen may use |

The other files under `configs/`, such as calibration parameter ranges and
model templates, work as shipped; you do not need to edit them.

## Quick Setup

Run the commands from the repository folder with the Sandbox environment
loaded (`source ./sandbox_activate.sh`).

### 1. Copy the starter configuration

```bash
cp configs/sandbox_config.yaml configs/my_project.yaml
```

Steps 2 to 8 edit `configs/my_project.yaml` one block (top-level section) at a
time, in the order of the file. Each snippet shows the part of the block to
edit. Keep the indentation, using spaces, not tabs.

Keep the copy in `configs/`: editors such as VS Code then check it as you type
(see [Editor completion and checking](#editor-completion-and-checking)).

### 2. `general`: folders and gages

```yaml
general:
  input_dir: "/path/to/my_project/input"
  output_dir: "/path/to/my_project/output"
  resource_layout: gage
  domain: conus
  gages:
    option: ids
    ids: ["01308000"]
```

- Replace the two `<...>` placeholders. `input_dir` holds each gage's
  hydrofabric and forcing files; `output_dir` holds model files and results.
  Write a full path, or a path relative to this file's folder (see
  [Paths in the configuration](#paths-in-the-configuration)). Sandbox creates
  the folders when it needs them. On HPC systems, use project or scratch
  storage.
- List your USGS gage IDs under `ids`, each in quotes, for example
  `ids: ["01308000", "01491000"]`.
- Keep `resource_layout: gage` and `domain: conus`. The NextGenSandbox
  hydrofabric covers the contiguous United States (CONUS).

To read gage IDs from a CSV file or use geopackages you already have, see
[`general`](#general).

### 3. `subsetting`: hydrofabric

No change needed. `sandbox --subset` cuts each gage's basin out of the
NextGenSandbox CONUS hydrofabric. It downloads the hydrofabric (2.4 GB) into
`$SANDBOX_DATA_DIR/hydrofabric` the first time; if you followed
[Download Data](download.md), it is already there.

To use your own hydrofabric file, Lynker Spatial's hydrofabric, or geopackages
you already have, see [`subsetting`](#subsetting).

### 4. `forcings`: forcing period

```yaml
forcings:
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

Set `start` and `end` to cover every period you set in step 8, from the
earliest `start` to the end of the last period. `sandbox --forc` prepares the
forcing data for this period. Keep the other settings.

See [`forcings`](#forcings) to use forcing files you already have.

### 5. `observations`: observed data

Keep `observations: {}` for one or a few gages when calibration runs where
there is internet access: calibration then downloads each gage's streamflow
from the USGS Water Data API.

Set the block instead when calibration runs without internet access, as on
most HPC compute nodes (for example in Slurm jobs, including those Sandbox
Launcher submits), or for more than a few gages, where USGS request limits
make a download in every calibration unreliable. Point it to the folder for
the streamflow files; you download them into it in
[Prepare streamflow](workflow.md#prepare-streamflow) of Run a Project:

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/my_project/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

`sandbox validate` does not need the files yet; `sandbox --conf` does. To
calibrate against your own streamflow, ET, or other data files, see
[`observations`](#observations).

### 6. `calibration`: optimizer and objective

No change needed to try the workflow. The starter searches the model
parameters with DDS for 10 iterations, enough for a quick test, and scores
each run with KGE. For a real calibration, raise `iterations`, for example to
`400`.

For PSO, other objectives, or several weighted objectives, see
[`calibration`](#calibration).

### 7. `formulations`: models

```yaml
formulations:
  pet_cfe:
    models: "PET, CFE, T-ROUTE"
```

Keep `"PET, CFE, T-ROUTE"`, or choose another formulation from the list that
`sandbox --formulations` prints; [formulations.md](formulations.md) describes
them. Keep one formulation in the file. Its name, `pet_cfe`, is the folder
under `output_dir` that holds the results; you can rename it.

!!! note "LSTM and dHBV need trained-model files"
    LSTM and dHBV are trained machine-learning models. Besides this file, they
    read a trained model and a table of divide attributes:

    - **dHBV:** `sandbox --conf` downloads both into
      `$SANDBOX_DATA_DIR/dhbv2` the first time (165 MB).
    - **LSTM:** its trained model comes with NextGenSandbox, and
      `sandbox --conf` downloads its attributes into `$SANDBOX_DATA_DIR/lstm`
      the first time (37 MB).

    Where `--conf` runs without internet access, as on most HPC compute
    nodes, first run `sandbox download dhbv` or `sandbox download lstm` on a
    login node.

    They are not calibrated: they run as control runs, so also set
    `simulation.time.control` (see [Time periods](#time-periods)). See
    [Running LSTM](model_configuration.md#running-lstm) and
    [Running dHBV](model_configuration.md#running-dhbv).

To change model settings or parameter files, see
[`formulations`](#formulations).

### 8. `simulation`: tasks, periods, and processes

```yaml
simulation:
  tasks: [calibration, validation]
  time:
    calibration:
      start: "2016-10-01 00:00:00"
      spinup: "12 months"
      evaluation: "1 year"
    validations:
      - name: validation
        start: "2018-10-01 00:00:00"
        spinup: "12 months"
        evaluation: "1 year"
  partitioning:
    mode: parallel
    max_nexus_per_proc: 25
    max_procs: 3
```

- `tasks: [calibration, validation]` calibrates the model, then runs it with
  the calibrated parameters over the validation period. To run the model once
  without calibration, see [Time periods](#time-periods).
- Each period starts at `start`, warms up the model for `spinup`, then is
  scored over `evaluation`. In the starter, calibration runs from October 2016
  to September 2018 and validation from October 2018 to September 2020. Keep
  your periods inside the forcing period from step 4.
- Set `max_procs` to the number of processes ngen may use for a gage, no more
  than the CPU cores you have.

Results go to `<output_dir>/pet_cfe/<gage_id>_pet_cfe`, named after the
formulation and `simulation.label`. For output and other options, see
[`simulation`](#simulation).

### 9. Check the file

```bash
sandbox validate -i configs/my_project.yaml
```

A ready file reports:

```text
Checked configs/my_project.yaml: no problems found.
```

Otherwise the check lists each problem with its line number. Fix the errors
and run it again; warnings and notes do not stop a run. Before the first
`sandbox --subset`, a note that `input_dir` does not exist yet is expected. See
[Check a configuration](#check-a-configuration).

The configuration is ready. Continue to [Run a Project](workflow.md).

## Details

These sections describe every setting in the order of the configuration file,
each with an example, then the configuration check, Sandbox Launcher
configurations, and the model files the configuration selects. The files
`sandbox --conf` generates are described in
[Run a Project](workflow.md#step-3-generate-model-configuration).

### Configuration files

NextGenSandbox provides two project configuration samples:

| File | Purpose |
|---|---|
| `configs/sandbox_config.yaml` | Minimal starter configuration for a typical project. |
| `configs/sandbox_config_reference.yaml` | Complete, correctly indented reference with optional fields and alternative input methods ready to uncomment. |

Supporting directories provide model defaults:

| Location | Purpose |
|---|---|
| `configs/calibration/*.yaml` | Calibratable parameter names, bounds, initial values, and scales for supported models. |
| `configs/optimizers/*.yaml` | Algorithm-specific tuning settings, such as PSO swarm coefficients. |
| `configs/basefiles/*` | Model configuration templates used to generate run-specific model files. |

The supporting files work without modification for their default model
instances. Edit them only when you need different parameter ranges, initial
conditions, model switches, static attributes, or trained-model paths.

Edit a copy of a sample, not the sample itself (see
[Quick Setup](#quick-setup), step 1).

### How the file is organized

[configs/sandbox_config.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/sandbox_config.yaml)
holds the common settings. When you need another gage source, observation layout, optimizer, model
instance, or task type, copy the prepared structure from
[configs/sandbox_config_reference.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/sandbox_config_reference.yaml).
Both files use the same seven top-level sections:

```yaml
general:
  # Project directories, resource layout, and complete gage list

subsetting:
  # Hydrofabric and optional DEM/vegetation preparation

forcings:
  # Forcing source, period, format, and selected gages

observations:
  # Optional local streamflow, ET, SWE, or other observations

calibration:
  # Optimizer, iteration count, random seed, and objective function

formulations:
  # Named model setup(s) and model-instance customization

simulation:
  # Tasks, time periods, outputs, and processor settings
```

This guide calls each top-level section a **block**. For example, `general` is
a block. A setting inside a block is a **field**. For example, `input_dir` is a
field in the `general` block and may be referred to as `general.input_dir`.

YAML indentation defines which fields belong to a block. Use spaces rather than
tabs and preserve the indentation shown in the distributed sample.

#### Which settings each command uses

NextGenSandbox runs in stages. Each command reads the sections relevant to that
stage; it does not use every setting in the file.

| Command | Purpose | Sections read from `sandbox_config.yaml` |
|---|---|---|
| `sandbox --subset` | Create gage-specific hydrofabric files. | `general`, `subsetting` |
| `sandbox --forc` | Download or prepare forcing data. | `general`, `forcings` |
| `sandbox --conf` | Generate model and realization files. | `general`, `forcings`, `observations`, `calibration`, `formulations`, `simulation` |
| `sandbox --dryrun` | Show the prepared run without executing it. | `general`, `forcings`, `observations`, `calibration`, `formulations`, `simulation` |
| `sandbox --run` | Execute the configured simulation or calibration. | `general`, `forcings`, `observations`, `calibration`, `formulations`, `simulation` |

### `general`

The `general` block defines project-wide paths, resource organization, and the
full set of gages available to workflow steps.

| Field | Meaning |
|---|---|
| `input_dir` | Root directory for reusable resources, including hydrofabric and forcing files. A full path, or relative to this file's folder; `sandbox --subset` creates the folder if it does not exist. |
| `output_dir` | Root directory for generated configurations, realizations, simulation outputs, and calibration artifacts. A full path, or relative to this file's folder. |
| `resource_layout` | Resource organization. Options: `gage` or `resource`. Use one layout consistently within a project. |
| `domain` | Common project domain: `conus`, `hi`, `ak`, or `prvi`. `pr` and `vi` are accepted as aliases for `prvi`. Set this for batch subsetting to avoid a USGS metadata request for every gage. |
| `divide_attributes` | Optional parquet file with the divide attributes that `sandbox --conf` reads, instead of the `divide-attributes` layer of each geopackage. See [Divide attributes from a parquet file](#divide-attributes-from-a-parquet-file). |
| `gages.option` | How the project gage set is defined. Options: `ids`, `file`, or `gpkg`. |
| `gages.ids` | Gage ID list used with `option: ids`. Quote IDs so leading zeros are preserved. USGS gage IDs may contain 8 to 15 digits. |
| `gages.file.path` | CSV file used with `option: file`. |
| `gages.file.column` | CSV column containing gage IDs. |
| `gages.gpkg.dir` | Existing geopackage directory, individual geopackage, or path template used with `option: gpkg`. A custom template must contain `<gage_id>`, for example `/path/to/*_<gage_id>_*.gpkg`. If omitted, Sandbox searches `input_dir` using `resource_layout`. |
| `gages.gpkg.select` | Optional subset selected from the discovered geopackages. |

`general.gages` is the authoritative project gage set. The `gages` fields under
`subsetting`, `forcings`, and `simulation` only filter that set for an
individual workflow stage. A step filter accepts:

- `all`
- one quoted gage ID
- a list of quoted gage IDs

For example, to subset every gage but prepare forcing and run only two:

```yaml
general:
  gages:
    option: ids
    ids: ["01308000", "01491000", "03366500"]
subsetting:
  gages: all
forcings:
  gages: ["01308000", "01491000"]
simulation:
  gages: ["01308000", "01491000"]
```

#### Gage list

`general.gages.option` chooses where the project's gages come from. CSV and
geopackage discovery belong only under `general.gages`.

**IDs in the file**, `option: ids`:

```yaml
general:
  domain: conus
  gages:
    option: ids
    ids: ["01308000", "01491000", "03366500"]
```

**IDs from a CSV file**, `option: file`, for a long list or one you share
between projects, such as the gage file of a Sandbox Launcher campaign:

```yaml
general:
  domain: conus
  gages:
    option: file
    file:
      path: "gages.csv"   # relative to this file's folder, or a full path
      column: gage_id     # the default
```

```csv
gage_id,group_name
01308000,humid
01491000,humid
03366500,dry
```

Sandbox reads the column as text, so leading zeros stay, and ignores the
other columns.

**Geopackages you already have**, `option: gpkg`, one per gage, for example
from an earlier project; then skip `sandbox --subset`. When `gages.gpkg.dir`
points to a directory or one file, each filename must contain exactly one
numeric gage ID with 8 to 15 digits. For custom filenames or locations, use
`<gage_id>` in the path template:

```yaml
general:
  domain: conus
  gages:
    option: gpkg
    gpkg:
      dir: "/path/to/gpkgs/hydrofabric_v2_<gage_id>_final.gpkg"
      select: ["50147800", "03366500"]  # optional
```

Ordinary `*` wildcards may appear around `<gage_id>`, as in
`/path/to/gpkgs/*_<gage_id>_*.gpkg`. Sandbox requires exactly one matching file
for every selected gage and reports missing or duplicate matches. The explicit
template is used throughout configuration generation, forcing preparation, and
simulation; it does not need to follow `general.resource_layout`. Other
characters are literal, so `_` in the template does not match `-` in a filename.

For subsetting many gages from a local source geopackage, set
`general.domain`. Sandbox then uses that domain for every selected gage
and does not contact USGS to discover state codes. When `domain` is omitted,
Sandbox retains the per-gage USGS lookup as a fallback. Use separate projects
when a batch spans more than one hydrofabric domain.

See [directory_layout.md](./directory_layout.md) for the paths produced by the
`gage` and `resource` layouts.

### Paths in the configuration

Write each path in the configuration as a full path, starting with `/`, or
relative to the folder of the configuration file. `~` is your home folder.
Relative paths are taken from the file's folder, not from the folder you run
`sandbox` in, so a project folder with its configuration and data can be moved
or shared, and runs from anywhere:

```yaml
general:
  input_dir: "input"            # <folder of this file>/input
  output_dir: "../output"       # next to the folder of this file
observations:
  streamflow:
    path: "obs/<gage_id>.csv"   # <folder of this file>/obs/...
```

This applies to `general.input_dir`, `general.output_dir`,
`general.gages.file.path`, `general.gages.gpkg.dir`,
`subsetting.hydrofabric.gpkg_path`, `subsetting.dem.input_file`,
`subsetting.vegetation.nlcd_path`, `forcings.forcing_dir`, each
`observations.<variable>.path`, `calibration.optimizer.settings_file`,
`simulation.restart_dir`, and each `simulation.time.validations` `file`.
Sandbox and Sandbox Launcher read them the same way.

Some paths have a base folder of their own and keep it: a model's `basefile`
and `calib_params_file` (Sandbox's model files), `subsetting.dem.output_dir`
(each gage's input folder), and `simulation.outputs.metadata.file` and
`index_dir` (the output folder). Environment variables such as `$HOME` are not
expanded; `sandbox validate` reports them in `input_dir` and `output_dir`.

When a configuration has relative paths, `sandbox` writes a copy with full
paths next to it, `.<name>.sandbox.yaml`, and every step reads that copy,
including the R subsetting and parallel jobs. Edit your own file, not the
copy: `sandbox` writes it again on each run.

### `subsetting`

The `subsetting` block controls `sandbox --subset`. It selects gage-specific
geopackages from a source hydrofabric and can optionally calculate DEM-derived
and vegetation attributes.

| Field | Meaning |
|---|---|
| `hydrofabric.version` | Source hydrofabric version. NextGenSandbox supports `"2.2"` only, the default. Leave the `hydrofabric` block out to subset from the NextGenSandbox hydrofabric. |
| `hydrofabric.gpkg_path` | Source hydrofabric geopackage. Its version must match `hydrofabric.version`. Leave it out to use the [NextGenSandbox hydrofabric](https://zenodo.org/records/25265509), which `sandbox --subset` downloads to `$SANDBOX_DATA_DIR/hydrofabric` the first time. |
| `hydrofabric.compute_divide_attributes` | Compute DEM-derived divide attributes during subsetting. Default `false`, for a geopackage that already contains them, such as the [NextGenSandbox hydrofabric](https://zenodo.org/records/25265509). Set `true` to subset from Lynker Spatial's hydrofabric; the attributes are then computed from `dem` (and `vegetation`, if enabled), which needs internet access. |
| `dem.input_file` | Your own DEM file or VRT, with elevations in meters, used when `compute_divide_attributes` is `true`. When omitted, Sandbox uses Lynker Spatial's USGS 3DEP DEM, `s3://lynker-spatial/gridded/3DEP/USGS_seamless_DEM_13.vrt`. |
| `dem.output_dir` | Retained DEM output location. Use `dem` for the project resource layout or an explicit path; use null/empty to remove temporary DEM files. |
| `dem.aggregate_factor` | Integer greater than or equal to 1 used to coarsen DEM resolution. |
| `vegetation.enabled` | Enable vegetation attribute calculation. |
| `vegetation.nlcd_path` | NLCD raster used when vegetation calculation is enabled. |
| `vegetation.classification_method` | Vegetation classification method: `majority` or `fraction`. |
| `gages` | Optional filter on `general.gages`. |

#### Hydrofabric sources

**The NextGenSandbox hydrofabric**, the default. Leave `gpkg_path` out.
Sandbox uses the CONUS hydrofabric in `$SANDBOX_DATA_DIR/hydrofabric` from
[Download Data](download.md), and downloads it there the first time if it is
missing. It is Lynker Spatial's hydrofabric 2.2 with the model attributes
already added, so subsetting only cuts out each gage's basin:

```yaml
subsetting:
  hydrofabric:
    version: "2.2"
    compute_divide_attributes: false
  gages: all
```

**A hydrofabric file of your own that has the attributes**, such as a shared
copy of the NextGenSandbox hydrofabric:

```yaml
subsetting:
  hydrofabric:
    gpkg_path: "/shared/hydrofabric/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg"
    compute_divide_attributes: false
```

**Lynker Spatial's hydrofabric.** Download `conus_nextgen.gpkg` from
[Lynker Spatial](https://www.lynker-spatial.com/data?path=hydrofabric%2Fv2.2%2F).
It has no model attributes, so subsetting computes them (GIUH, TWI, width
function, Nash parameters, terrain slope and aspect) from a DEM, which takes
longer and needs internet access. Give your own DEM file or VRT, or leave
`input_file` out to use Lynker Spatial's USGS 3DEP DEM:

```yaml
subsetting:
  hydrofabric:
    gpkg_path: "/path/to/conus_nextgen.gpkg"
    compute_divide_attributes: true
  dem:
    input_file: "/path/to/dem.vrt"   # or leave out: Lynker Spatial's 3DEP DEM
    output_dir: dem                  # keep each gage's DEM; null deletes it
    aggregate_factor: 3              # coarsen the DEM by 3 first
```

**Vegetation types from NLCD**, computed with the other attributes, for
example for a land-cover ensemble (see [`formulations`](#formulations)):

```yaml
subsetting:
  hydrofabric:
    gpkg_path: "/path/to/conus_nextgen.gpkg"
    compute_divide_attributes: true
  vegetation:
    enabled: true
    nlcd_path: "/path/to/Annual_NLCD_LndCov_2021_CU_C1V1.tif"
    classification_method: fraction   # or majority
```

**Geopackages you already have:** skip `sandbox --subset` and list them with
`general.gages.option: gpkg` (see [Gage list](#gage-list)). To generate terrain
rasters and attributes for a whole region, such as `hi_ngen.gpkg`, use
[`sandbox terrain`](terrain.md).

#### Divide attributes from a parquet file

`sandbox --conf` reads soil, groundwater, land cover, and terrain attributes for
each divide. By default they come from the `divide-attributes` layer of each
gage's geopackage. To read them from a parquet file instead, such as one written
by [`sandbox terrain`](terrain.md), name it under `general`:

```yaml
general:
  divide_attributes: "/path/to/combined_divide_attributes.parquet"
```

One file can cover a whole region: each gage uses the rows of its own divides,
matched by `divide_id`. The geopackages then need no `divide-attributes` layer,
and one that exists is not read. The file must have:

- a `divide_id` column, with one row for every divide of the selected gages;
- the same columns as the layer. `sandbox terrain` writes them all only when its
  geopackage has a `divide-attributes` layer. Otherwise its file has the terrain
  attributes alone, and `--conf` stops and lists what is missing.

Divides of type `landscape` (`lnd-…`), the inland sinks in Hydrofabric v4.0, have no
flowpath. `--conf` skips them with a warning, so the file does not need them.

After changing the file, run `sandbox --conf` again. `--run` does not read it.
LSTM and dHBV read their own attribute files, as before.

### `forcings`

The `forcings` block controls forcing download, discovery, format, period, and
optional NetCDF rechunking.

| Field | Meaning |
|---|---|
| `format` | Forcing format: `.nc` or `.csv`. |
| `use_corrected` | Select corrected NetCDF forcing from Sandbox-managed forcing directories. Recommended; default: `true`. An explicit custom filename template must itself match exactly one file. |
| `rechunk` | Create or reuse a rechunked NetCDF file during `sandbox --forc` for faster ngen reads. When `true`, later steps pass the prepared rechunked file to ngen. |
| `time.start` | First forcing timestamp. A date without a time defaults to `00:00:00`. |
| `time.end` | Last forcing timestamp. A date without a time defaults to `00:00:00`. |
| `gages` | Optional filter on `general.gages`. |
| `forcing_dir` | Optional external forcing directory, NetCDF path template, or single NetCDF file. A flat multi-gage directory can use `/path/to/forcing/*<gage_id>*.nc`. |

#### Forcing sources

**AORC forcing that `sandbox --forc` downloads**, the starter:

```yaml
forcings:
  format: ".nc"
  use_corrected: true
  rechunk: true
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
  gages: all
```

**NetCDF forcing you already have**, one file per gage, outside `input_dir`:

```yaml
forcings:
  format: ".nc"
  rechunk: false
  forcing_dir: "/path/to/forcing/*<gage_id>*.nc"
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

With `rechunk: false`, skip `sandbox --forc`. With `rechunk: true`, run it
once: it writes a rechunked copy next to each file and downloads nothing.
For a single gage, `forcing_dir` may name the file itself.

**CSV forcing:** `sandbox --forc` writes CSV files instead of NetCDF.
`use_corrected` and `rechunk` apply to NetCDF only:

```yaml
forcings:
  format: ".csv"
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

When `forcing_dir` is omitted, Sandbox derives the location from `input_dir`
and `resource_layout`. For one selected gage, `forcing_dir` may point directly
to one `.nc` file. For multiple gages outside the project resource tree, use
the `<gage_id>` placeholder in the directory or filename. Ordinary `*`
wildcards are supported in an external NetCDF filename template. Characters
outside `<gage_id>` are literal. A custom filename template must match exactly
one file per gage; Sandbox does not choose among source, corrected, and
rechunked independent matches. With `rechunk: true`, the exact base file and
its Sandbox-generated `*_rechunked.nc` sibling are treated as one logical
resource. Run `sandbox --forc` to create or refresh that sibling. Configuration
and simulation steps only select it; they do not rechunk forcing.

For NetCDF downloaded with `sandbox --forc`, Sandbox preserves the original and
writes a sibling file named `*_corrected.nc`. The correction fills missing
values along the time dimension, replaces invalid radiation and air-temperature
values through interpolation, and sets the precipitation units metadata to
`mm/hr`. With `use_corrected: true`, later configuration and run steps
select this corrected file. Setting it to `false` selects the original NetCDF
file; it does not prevent the forcing step from creating the corrected copy.

Using the corrected file is recommended. The downloaded raw NetCDF may not
declare `mm/hr` as the precipitation units. Without that metadata, ngen cannot
convert precipitation when a model expects units other than `mm/hr`. The raw
file may therefore work only when the model already expects `mm/hr`.

When both correction and rechunking are used, the file selected by ngen is
typically named `*_corrected_rechunked.nc`.

Every simulation period must fall within the configured forcing period. See
[forcing.md](./forcing.md) for correction details, external forcing examples,
and rechunking behavior.

### `observations`

The optional `observations` block provides local data to ngen-cal plugins.
Multiple variables, such as streamflow and ET, may be configured together.

| Field | Meaning |
|---|---|
| `<variable>.layout` | Observation layout: `point` for a location series, `lumped` for an already aggregated basin series, or `distributed` for sub-basin values. |
| `<variable>.path` | CSV or Parquet path. Supports `<gage_id>`, `<variable>`, and surrounding `*` wildcards, for example `/path/to/observations/ET/*<gage_id>*.parquet`. A wildcard path must match exactly one file per variable and gage. |
| `<variable>.time_column` | Timestamp column. |
| `<variable>.value_column` | Value column for point, basin, or long-format distributed data. |
| `<variable>.id_column` | Divide ID column for long-format distributed data. |
| `<variable>.units` | Observation units. Required for local observations. |
| `<variable>.simulated` | Divide output variable corresponding to the observation. |

#### Observation examples

**Streamflow downloaded with `sandbox download usgs_streamflow`** or
`download_usgs_streamflow.py` (see
[Prepare streamflow](workflow.md#prepare-streamflow)):

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/my_project/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

**Basin-average ET as well**, `layout: lumped`. `simulated` names the model
output it is compared with; list that output under
`simulation.outputs.divide_variables`:

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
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

**ET for each divide**, `layout: distributed`, with one row per time and
divide (long format):

```yaml
observations:
  ET:
    layout: distributed
    path: "/path/to/observations/ET/*<gage_id>*.parquet"
    time_column: value_time
    id_column: divide_id
    value_column: value
    units: "mm/d"
    simulated: ACTUAL_ET
```

For one column per divide (wide format), leave out `id_column` and
`value_column`. Sandbox weights the divides by area into one basin series.

If the block is empty, ngen-cal uses its default streamflow observation
behavior. Local streamflow must use `m3/s` or `m3/sec`. Multi-variable
calibration uses the objective selected under `calibration.objective`.

See [observations.md](./observations.md) for supported file layouts, spatial
aggregation, units, time alignment, and simulation-observation output.

### `calibration`

The `calibration` block controls the parameter search and objective used for
calibration and validation. It is separate from `simulation.time.calibration`,
which defines the calibration time window.

```yaml
calibration:
  optimizer:
    algorithm: dds
    iterations: 400
    random_seed: 444
  objective:
    function: kge
```

| Field | Meaning |
|---|---|
| `optimizer.algorithm` | Search algorithm: `dds` or `pso`. |
| `optimizer.iterations` | Number of DDS iterations or PSO generations. Must be greater than zero. |
| `optimizer.random_seed` | Integer random seed used for reproducibility. |
| `optimizer.settings_file` | PSO settings YAML. Used only with `algorithm: pso`; a relative path is resolved from the project config directory. |
| `objective.function` | One metric (`kge`, `nse`, or `nnse`), a weighted metric mapping, or a custom Python import path. |

To emphasize several aspects of streamflow behavior, construct a weighted
objective:

```yaml
calibration:
  objective:
    function:
      kge: 0.5
      q10_skill: 0.3
      q90_skill: 0.2
```

Available components are `kge`, `nse`, `nnse`, `log_kge`, `fdc`,
`q10_skill`, `q90_skill`, and `nonzero_low_flow_log_mae`. `log_kge`, `fdc`,
`q10_skill`, `q90_skill`, and `nonzero_low_flow_log_mae` apply only to
streamflow. Q10 is the flow exceeded 10% of the time, and Q90 is the flow
exceeded 90% of the time. The FDC component
evaluates both high-flow exceedances `(0.01, 0.05, 0.10)` and low-flow
exceedances `(0.70, 0.90, 0.95)`. `nonzero_low_flow_log_mae` evaluates mean
absolute log10 error only where observed streamflow is greater than `1e-6` and
below the 30th percentile of positive observed streamflow.

Sandbox objectives are losses minimized internally. For PSO, keep
swarm-specific values outside the project config:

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

For an objective of your own, give its Python import path. The function takes
the observed and simulated `pandas.Series` and returns a loss to minimize, and
its module must be importable in the Sandbox environment:

```yaml
calibration:
  objective:
    function: my_objectives.peak_weighted_loss
```

See [calibration.md](./calibration.md) for DDS, PSO settings, custom objectives,
and model parameter files.

### `formulations`

The `formulations` block defines named model setups and optional custom model
instances. Regular Sandbox commands require one entry. Launcher campaigns may
define multiple entries, each with a gage `selection`.

`selection` is interpreted only by Sandbox Launcher. For a regular Sandbox
run, select gages with `simulation.gages`.

| Field | Meaning |
|---|---|
| `<name>.models` | Comma-separated supported components, such as `"PET, CFE, T-ROUTE"`. |
| `<name>.verbosity` | Model/configuration verbosity. Use `0` unless debugging. |
| `<name>.model_instances` | Optional overrides or additional instances for a model family. |
| `<name>.ensemble.enabled` | Enable ensemble/member configuration generation. |
| `<name>.ensemble.members` | Number of ensemble members. Required and positive when the ensemble is enabled. |
| `<name>.ensemble.calib_params_groups` | Parameter scope for ensemble members, such as `local` or `global`. |
| `<name>.selection` | Launcher-only gage assignment: `all` or a mapping of `ids` and/or CSV `groups`. |

To use another configured instance of a model, such as CFE-X instead of the
default CFE-S, keep `CFE` in `models` and select the instance:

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

A land-cover ensemble runs one member per vegetation type of each divide:

```yaml
formulations:
  nom_cfe:
    models: "NOM, CFE, T-ROUTE"
    ensemble:
      enabled: true
      members: 2
      calib_params_groups:
        NOM: local     # calibrated per member
        CFE: global    # shared by all members
```

Land-cover ensembles require the `IVGTYP_nlcd` divide attribute. Generate it
with `subsetting.vegetation.classification_method: fraction`, and set
`ensemble.members` to the number of vegetation fractions retained per divide.
Models omitted from `calib_params_groups` use globally shared calibration
parameters.

List the registered formulation components with:

```bash
sandbox --formulations
```

Use `CFE` as the formulation component. Select CFE-S, CFE-X, or a custom CFE
variant through `model_instances`.

```yaml
formulations:
  pet_cfe:
    models: "PET, CFE, T-ROUTE"
    model_instances: {}
```

LSTM and dHBV, the machine-learning models, also read a trained model and a
table of divide attributes, set in `configs/basefiles/config_lstm.yaml` and
`config_dhbv.yaml`. Before it generates any file, `sandbox --conf` checks that
these files exist, downloads the default ones the first time, and otherwise
stops with a message that names the missing file and where it looked. These formulations
run as control runs, even when `simulation.tasks` asks for calibration.

See [model_configuration.md](./model_configuration.md) for instance fields,
variant validation, basefiles, shared libraries,
[LSTM](./model_configuration.md#running-lstm), and
[dHBV](./model_configuration.md#running-dhbv).

### `simulation`

The `simulation` block defines the task, selected gages, time windows,
partitioning, and output behavior.

| Field | Meaning |
|---|---|
| `tasks` | Workflow task as a string (`control`) or list (`[control]`, `[calibration]`, `[validation]`, `[restart]`, or `[calibration, validation]`). |
| `gages` | Optional filter on `general.gages`. |
| `label` | Label appended to each gage ID when naming its simulation output directory. For example, `pet_cfe` produces `<gage_id>_pet_cfe`. |
| `time.control` | Time period for a control run. |
| `time.calibration` | Time period used for calibration. |
| `time.validations` | One or more validation period definitions. |
| `restart_dir` | Restart source output directory, worker directory, or exact `*_parameter_df_state.parquet` file. Supports `<gage_id>`. |
| `outputs.per_formulation_nexus_files` | Request one NetCDF nexus-output file per formulation instead of per-nexus CSV files. Defaults to `false`. |
| `outputs.divide_variables` | BMI variables written to divide CSV files. Each variable requires units. |
| `outputs.calibration.retention` | Calibration output retention: `best` or `all`. |
| `outputs.local_routing_output` | Optional job-local t-route NetCDF output for calibration/restart/validation. Defaults to `false`; requires writable `TMPDIR`, updated ngen-cal, and single-node execution. Not supported with ensemble calibration. |
| `outputs.metadata.enabled` | Write run metadata during configuration generation. |
| `outputs.metadata.file` | Metadata filename inside each gage output directory. Default: `simulation_metadata.yml`. |
| `outputs.metadata.index_dir` | Optional metadata index used by Sandbox Launcher. |
| `partitioning.mode` | ngen execution mode: `serial` or `parallel`. |
| `partitioning.max_nexus_per_proc` | Maximum nexus count assigned to one process in parallel mode. |
| `partitioning.max_procs` | Maximum number of ngen processes. |

An example with every output setting:

```yaml
simulation:
  label: pet_cfe
  outputs:
    per_formulation_nexus_files: true
    divide_variables:
      ACTUAL_ET:
        units: "m/h"
      SNOW_WATER_EQUIVALENT:
        units: "mm"
    calibration:
      retention: all          # every iteration's output; best keeps the best only
    local_routing_output: false
    metadata:
      enabled: true
      file: simulation_metadata.yml
```

`partitioning` sets how ngen runs a gage. Serial runs one process; parallel
splits the basin into up to `max_procs` processes, at most
`max_nexus_per_proc` nexuses each:

```yaml
simulation:
  partitioning:
    mode: serial
```

```yaml
simulation:
  partitioning:
    mode: parallel
    max_nexus_per_proc: 25
    max_procs: 8
```

Set `outputs.per_formulation_nexus_files: true` to reduce the number of nexus
output files written by ngen. Sandbox writes the setting as the top-level
`per_formulation_nexus_files` realization option and configures t-route to read
the resulting `formulation_default_nexuses.nc` file. The option is disabled by
default and requires an ngen build with NetCDF support.

#### Time periods

Control, calibration, and manually defined validation periods use the same
fields:

| Field | Meaning |
|---|---|
| `name` | Validation name used in generated files and `run_index.yml`. |
| `start` | Simulation start. A date without a time defaults to `00:00:00`. |
| `spinup` | Duration before model evaluation, such as `12 months`, `30 days`, or `0 h`. Use `month` or `months`, not `m`, for months. |
| `evaluation` | Model evaluation duration after spinup. For calibration, it may instead select complete calendar or water years. |
| `end` | Optional inclusive simulation end. It overrides the duration form of `evaluation` and is required when selecting years. |

Example:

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

Sandbox assumes hourly model timesteps when converting durations to inclusive
end timestamps.

Required periods depend on `tasks`:

| Task | Required settings |
|---|---|
| `[control]` | `time.control` |
| `[calibration]` | `time.calibration` |
| `[validation]` | One or more `time.validations` entries |
| `[calibration, validation]` | `time.calibration` and one or more `time.validations` entries |
| `[restart]` | `time.calibration` and `restart_dir` |

To continue a DDS calibration from its checkpoint, use a restart. It reads
`time.calibration` like a calibration, and `restart_dir` names the earlier gage
output folder, worker folder, or `*_parameter_df_state.parquet` file (see
[DDS Restart](calibration.md#dds-restart)):

```yaml
simulation:
  tasks: [restart]
  time:
    calibration:
      start: "2016-10-01 00:00:00"
      spinup: "12 months"
      evaluation: "1 year"
  restart_dir: "/path/to/my_project/output/pet_cfe/<gage_id>_pet_cfe"
```

To run the model once, without calibration, use a control run:

```yaml
simulation:
  tasks: [control]
  time:
    control:
      start: "2016-10-01"
      spinup: "12 months"
      evaluation: "3 years"
```

#### Selected calibration evaluation years

Calibration can run continuously over a long period while calculating its
objective from selected, noncontiguous years only:

```yaml
simulation:
  tasks: [calibration]
  time:
    calibration:
      start: "2009-10-01"
      spinup: "12 months"
      end: "2020-09-30 23:00:00"
      evaluation:
        years: [2011, 2014, 2018, 2020]
        year_type: water_year
```

The model still runs continuously through the unselected years so its states
remain physically continuous. Sandbox combines the aligned values from all
selected years and calculates the objective once. Unselected years do not
contribute to the objective.

`year_type` may be `water_year` or `calendar_year` and defaults to
`calendar_year`. Water year 2011 spans October 1, 2010 through September 30,
2011. An explicit `end` is required, and every selected year must be fully
contained in the post-spinup calibration evaluation interval. Selected-year
evaluation supports the bundled `kge`, `nse`, and `nnse` objectives and weighted
metric mappings.

#### Validation periods from a CSV file

A validation entry may create several validation windows from one CSV:

```yaml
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

The CSV contains one row per year:

```csv
year,task_type
2011,valid
2012,calib
2013,valid
```

`year_type` may be `water_year` or `calendar_year`. For water year 2011, the
simulation begins on October 1, 2010. Sandbox selects rows whose task value
matches `select` and creates one named validation run per selected year.

During calibration or validation, `sandbox --run` writes `run_index.yml` under
the gage output directory. It maps each named calibration or validation to its
timestamped ngen-cal worker directory.

### Check a configuration

`sandbox validate -i configs/my_project.yaml` lists every problem at once, each
with its line number:

```text
Checked configs/my_project.yaml: 2 errors, 1 warning
  ERROR   line 49: formulations.pet_cfe.verbosty: unknown key in formulations.pet_cfe. Did you mean 'verbosity'?
  ERROR   line 58: simulation.time.calibration.spinnup: unknown key in simulation.time.calibration. Did you mean 'spinup'?
  WARNING line 18: subsetting.hydrofabric.gpkg_path: still contains the placeholder <path_to>; replace it before running the step that uses it
```

It checks two things, in order:

1. **Keys, types, and values:** unknown or misspelled keys, missing required
   keys, values of the wrong type (for example `rechunk: yes please`), values
   outside the allowed set (for example `retention: some`), unreplaced `<...>`
   placeholders, `general.input_dir` or `general.output_dir` empty or written
   with an environment variable such as `$HOME`, gage IDs written as numbers, and keys
   from older versions with what to use instead.
2. **Settings that depend on each other or on small files:** time periods,
   gage lists and gage files, calibration settings, and the formulation. This
   part stops at its first problem and runs only when the first part passes.

Errors stop a run; warnings do not. Notes, such as an unused `general.gages.file`
block when `option` is `ids`, or a `general.input_dir` that does not exist yet,
appear only in `sandbox validate`. Every `sandbox`
command also runs the first part before it starts, so a misspelled key stops the
command at once instead of being ignored. Sandbox Launcher runs the same check on
its configuration before it submits any job. Add `--schema-only` to
`sandbox validate` to run only the first part.

To keep an unused block in the file, for example an alternative calibration
period, comment it out or start its name with `_`; the check ignores such keys:

```yaml
simulation:
  time:
    calibration:
      start: "2016-10-01 00:00:00"
      spinup: "12 months"
      evaluation: "1 year"
    _calibration_wet:          # kept for later; ignored
      start: "2013-10-01 00:00:00"
      spinup: "12 months"
      evaluation: "2 years"
```

Formulation names are the exception: every entry under `formulations` counts,
so comment out a formulation you are not running.

!!! note "Quote gage IDs"
    YAML reads an unquoted ID made only of the digits 0-7 with a leading zero,
    such as `01234567`, as an octal number, so the ID silently changes. Always
    quote gage IDs: `ids: ["01234567"]`. The check reports unquoted numeric IDs.

#### Editor completion and checking

`configs/sandbox_config.schema.json` describes every key, so editors can
complete keys and underline mistakes as you type. In VS Code, install the
**YAML** extension (Red Hat). Configuration files that start with this line
use the schema automatically:

```yaml
# yaml-language-server: $schema=./sandbox_config.schema.json
```

The path is relative to the configuration file. The distributed samples already
have the line, so a copy in `configs/` works as it is. For a copy in another
folder, point the line to the schema with a full path:

```yaml
# yaml-language-server: $schema=/path/to/NextGenSandbox/configs/sandbox_config.schema.json
```

The schema is generated from `src/sandbox_workflow/config_schema.py`; a test
keeps the two in step.

### Formulations and Launcher configuration

Every configuration uses `formulations` and `simulation.tasks`. A regular
`sandbox` command requires exactly one named formulation. Sandbox Launcher can
use multiple named formulations and adds a `launcher` block for scheduling:

```yaml
formulations:
  nom_cfe_s:
    models: "NOM, CFE, T-ROUTE"
    selection: all

launcher:
  local:
    max_workers: 2
```

Each launcher formulation also includes a `selection` that assigns gages to
that model setup. When a launcher configuration contains exactly one named
formulation, it can also be passed directly to `sandbox`, for example to
prepare resources or to debug one basin with the campaign file. Sandbox reads
it the way the launcher does:

- it ignores the `launcher` block and `selection`, and uses `general.gages`
  plus `simulation.gages`;
- it takes relative paths from the file's folder, as in every configuration
  (see [Paths in the configuration](#paths-in-the-configuration)).

The workflow steps read these settings from `.<name>.sandbox.yaml`, which
`sandbox` writes next to the launcher file `<name>.yaml` on each run; edit the
launcher file, not that one. A configuration with multiple formulations must
use `sandbox-launcher`.

Both Sandbox and Sandbox Launcher write each simulation beneath its named
formulation: `<output_dir>/<formulation>/<gage_id>`. An optional
`simulation.label` changes the final directory to `<gage_id>_<label>`.
Launcher calibration scenarios add one level between the formulation and gage:
`<output_dir>/<formulation>/<scenario>/<gage_id>`.

`simulation.tasks` accepts `[control]`, `[calibration]`,
`[validation]`, `[restart]`, or `[calibration, validation]`; Launcher supports
the calibration and validation choices. It translates each selected
formulation and task into a per-gage Sandbox configuration it executes.

Start from
[configs/launcher/launcher_config.yaml](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/launcher/launcher_config.yaml)
and see the [Sandbox Launcher guide](launcher.md) for selection rules, Slurm
settings, calibration scenarios, and campaign status.

### Supporting model defaults

#### Calibration parameter files

Files under `configs/calibration/` define parameter names, physical bounds,
initial values, and optional scales. For `scale: log10`, keep `min`, `max`, and
`init` in physical model units; Sandbox converts them internally for ngen-cal.

Each model instance identifies its parameter block and parameter file. Models
without calibratable parameters do not require a file.

See [calibration.md](./calibration.md#model-calibration-parameter-files).

#### Model basefiles

Files under `configs/basefiles/` are templates for generated model
configuration files. Edit them when a run needs different model initialization
values, switches, static attributes, or trained-model locations.

See [model_configuration.md](./model_configuration.md#model-basefiles).

### Reference guides

| Topic | Guide |
|---|---|
| Resource and output directory structures | [directory_layout.md](./directory_layout.md) |
| Forcing files and rechunking | [forcing.md](./forcing.md) |
| Supported formulations | [formulations.md](./formulations.md) |
| Model instances and basefiles | [model_configuration.md](./model_configuration.md) |
| Observations and objective functions | [observations.md](./observations.md) |
| Calibration, DDS, PSO, and parameter files | [calibration.md](./calibration.md) |
| Common errors | [diagnostics.md](./diagnostics.md) |

## Next: Run a Project

Continue to [Run a Project](./workflow.md) to prepare each gage's
hydrofabric, forcing, and streamflow, generate the model files, and run the
simulation or calibration.
