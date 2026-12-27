All notable changes to this project will be documented in this file.
We follow the [Semantic Versioning 2.0.0](http://semver.org/) format.


## Unreleased

### Upgrade notes

- **Calibration scores change slightly without local streamflow files.** When a
  run downloads the USGS streamflow itself, each hourly value is now the average
  of the readings of the hour before, as in `sandbox download usgs_streamflow`.
  Before, it was the single reading on the hour, so the same run scored
  differently with and without files. Hours without readings are now left out of
  the score; before, they took the nearest reading, however old. Start calibrations of such runs again
  rather than resuming them, and do not compare their scores with earlier ones.
  Runs with their own streamflow files do not change.
- **NOM needs `terrain_slope` and `terrain_aspect`.** `sandbox --conf` stops
  when NOM is in the formulation and the divide attributes lack them. Before,
  it used `mean.slope_1km` as the terrain slope without saying so. That column
  is CFE's soil drainage factor, from 0 to 1, not a slope in degrees. This
  affects geopackages subset before Sandbox computed the two columns. Run
  `sandbox --subset` again for these gages, then `--conf` and any calibration.
- **`formulations.<name>.schema_type` is removed.** A configuration that sets it
  stops with "unknown key"; delete the line. With `dangermond` it divided the
  elevation by 100 once more. For files with other column names, use the new
  `general.divide_attributes_mapping`.
- **Recompute geopackages subset with `compute_divide_attributes: true`.** Two
  errors affected the computed attributes (`giuh`, `twi`, `width_dist`,
  `N_nash_surface`, `K_nash_surface`, `terrain_slope`, `terrain_aspect`, and in
  some geopackages `IVGTYP_nlcd`); see "Fixed". Values could be saved to the wrong divides, and with the default
  DEM, elevations were 100 times too small. Run `sandbox --subset` again for
  these gages, then `--conf` and any calibration.
- **Use the corrected NextGenSandbox CONUS hydrofabric.** The earlier file,
  `conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg`
  (https://zenodo.org/records/25265509), was made with the first of these errors:
  the same attributes are on the wrong divides in every VPU, and `IVGTYP_nlcd`
  in 10 of the 21. Sandbox now uses
  `conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg`
  (https://zenodo.org/records/25584824); nothing else in it changed. Run
  `sandbox download hydrofabric`, on a login node on HPC, then repeat `--subset`,
  `--conf`, and any calibration. If your configuration sets `gpkg_path` to the
  earlier file, remove the setting or point it to the new file. You can then
  delete the earlier file from `$SANDBOX_DATA_DIR/hydrofabric` (5.8 GB).
- **Repeat LSTM runs with the corrected attributes file.** The earlier
  `conus_div_attributes_hfv2.2_for_lstm.parquet` had the slopes on the wrong
  divides, and in degrees; the LSTM was trained with slopes in m/km. Sandbox now
  uses `conus_div_attributes_hfv2.2_for_lstm_20261223.parquet`, from the same
  Zenodo record. Run `sandbox download lstm`, then `--conf` and `--run`. If you
  have your own copy of `config_lstm.yaml`, set `attributes_file` in it to the
  new file.
- **Linux: rebuild the Sandbox environment for the CPU-only PyTorch.** On
  Linux, PyTorch now comes from PyTorch's CPU-only index
  (`torch 2.12.1+cpu`) instead of PyPI, whose Linux build also installs the
  CUDA libraries and Triton: about 2.4 GB less to download (183 MB instead
  of 2.6 GB). Run `./bootstrap.sh --sandbox`, or `./bootstrap.sh --all`: pixi
  removes the 19 CUDA and Triton packages. ngen and t-route are not rebuilt,
  and LSTM and dHBV give the same results, since Sandbox runs them on the
  CPU. They can no longer use a GPU on Linux. macOS is unchanged.
- **ngen is pinned to a newer commit; rebuild it.** The pin moves from
  `cdf43350f6` to `dabd796f9f`, four commits later, where NOAA-OWP/ngen pull
  request #998 rewrote how catchment (divide) output is written. Run
  `./bootstrap.sh --all`, or `./bootstrap.sh --ngen --models`: ngen is rebuilt
  because its commit changed, then Noah-OWP-Modular, CFE, PET, SoilFreezeThaw,
  and SoilMoistureProfiles are rebuilt at their pinned commits. Simulations
  are unchanged. The divide CSV files keep their names, folder, and columns;
  their values are now written with 9 significant digits instead of 6
  decimals (for example `6.05218869e-05` and `0` instead of `0.000061` and
  `0.000000`), which matters only to scripts that read them as fixed-width
  text.
- **Paths in a configuration may be relative to the configuration file's
  folder.** `general.input_dir`, `general.output_dir`, the gage list file,
  `general.gages.gpkg.dir`, `subsetting.hydrofabric.gpkg_path`,
  `subsetting.dem.input_file`, `subsetting.vegetation.nlcd_path`,
  `forcings.forcing_dir`, the observation files, the PSO settings file,
  `simulation.restart_dir`, and validation period files can be written
  relative to the file's folder, or with `~`; Sandbox and Sandbox Launcher read
  them the same way. Before, `sandbox validate` rejected a relative or `~`
  `input_dir` and `output_dir`; the observation files and validation period
  files were already taken from the file's folder; and a relative forcing,
  gage list, hydrofabric, DEM, NLCD or restart path was taken from the folder
  `sandbox` was run in. Configurations with full paths work as before. One
  change to check: a relative `forcing_dir`, gage list file, `gpkg_path`,
  `dem.input_file`, `nlcd_path` or `restart_dir` that relied on the folder
  `sandbox` was run in now points into
  the configuration's folder; write it as a full path, or relative to the
  configuration. A configuration with relative paths is read through a copy
  with full paths, `.<name>.sandbox.yaml`, written next to it on each run, as
  launcher files already were. `$HOME` and other environment variables are
  still not expanded. See "Paths" in
  `docs/configuration_reference.md`.
- **`launcher.regime_calibration` is replaced by
  `launcher.calibration_scenarios`.** The new block calibrates each gage on
  selected years for any labels, not only wet and dry, from one CSV for all
  gages (`source.gage_column`) instead of one CSV per gage. Scenarios are
  listed under `labels` (scenario name: label, or a list of labels); labels
  that are not listed are ignored, so `exclude_labels` is gone. The `ref`
  scenario is now optional, as `full_period: true`, and writes to
  `<formulation>/full_period/` instead of `<formulation>/ref/`. New:
  `min_years`, below which a gage skips a scenario and `sandbox-launcher check`
  says why, and `year_selection: first | last | middle`. `execution` is
  optional. A launcher file with `regime_calibration` stops with the renames;
  see `docs/calibration_scenarios.md`.
- **`./bootstrap.sh` skips components that are already up to date.** ngen,
  each model, t-route, and conda environments are rebuilt only when what they
  are built from changed (a pinned commit, the compilers, the Sandbox Python
  environment for ngen and t-route, local t-route edits, environment files).
  Add `--rebuild` to build them anyway. Existing model builds are kept when
  they match their pinned commit and the current compilers; ngen and t-route
  are rebuilt once. `./bootstrap.sh --check` has a new **Build Status**
  section. See "Rebuilding" in `docs/install_details.md`.
- **`sandbox --subset` downloads the hydrofabric when `gpkg_path` is not
  set.** `subsetting.hydrofabric.gpkg_path` is now optional. Without it,
  `--subset` uses the NextGenSandbox CONUS hydrofabric
  (https://zenodo.org/records/25584824), downloading it once (2.4 GB) into
  `$SANDBOX_DATA_DIR/hydrofabric` before any parallel runs start.
  `sandbox download hydrofabric` downloads it ahead of time. A configured
  `gpkg_path` is used as before, and a missing one now stops `--subset` at
  once. The smoke test no longer needs `--gpkg`. On HPC systems, set
  `SANDBOX_DATA_DIR` to project or scratch storage in `sandbox_settings.sh`.
  Each downloaded dataset keeps an empty hidden `.<name>.lock` file next to
  it, so jobs and users that share the folder download it only once.
- **`subsetting.hydrofabric.compute_divide_attributes` now defaults to
  `false`.** The documented hydrofabric is now the NextGenSandbox CONUS
  hydrofabric on Zenodo (https://zenodo.org/records/25584824), which already
  contains the model attributes. If you subset from Lynker Spatial's original
  geopackage, set `compute_divide_attributes: true` in your configuration;
  otherwise `sandbox --conf` stops and names the missing attributes.
- **Configuration files are now checked before every `sandbox` command.**
  Unknown or misspelled keys, wrong types, values outside the allowed set, and
  unreplaced `<...>` placeholders in `general` now stop the command with a list
  of every problem and its line number; earlier versions ignored unknown keys.
  After pulling, run `sandbox validate -i <your config>` on each project
  configuration and fix what it reports. To keep an unused block, comment it
  out or start its name with `_` (for example `_calibration_wet`). Sandbox
  Launcher runs the same check before it submits jobs. Older flat time keys
  (`calibration_time` and similar) still work, with a warning.
  `$HOME` and other environment variables in `general.input_dir` and
  `general.output_dir` are now an error; write a full path, a path relative to
  the configuration's folder, or `~`.
- **`sandbox-launcher` runs in the container only with `--container`.** Before,
  a `launcher.container` block in the launcher configuration was enough. Now
  the block only sets the image and extra mounts, and without the flag the
  campaign runs natively, with no warning. Add `--container` to each command,
  for example `sandbox-launcher --container submit --config <file>`.
- **`sandbox-launcher` needs `--config <file>`.** Without it, or when a
  `launcher_config.yaml` was not found, the launcher used the example in
  `configs/launcher/`. Both now stop with an error.
- **New activation script: `source ./sandbox_activate.sh`.** It replaces the
  `sandbox_profile.sh` copy that earlier versions asked you to make from
  `configs/sandbox_profile.sh`. Your old copy keeps working after `git pull`,
  but it no longer receives updates, and `./bootstrap.sh --check` warns about
  it, listing the lines you added or changed in it. To switch, run
  `source ./sandbox_activate.sh` (it creates `sandbox_settings.sh`), paste only
  those listed lines into `sandbox_settings.sh`, and delete the old copy. See
  "Switching From An Old sandbox_profile.sh" in `docs/diagnostics.md`.
- **Python package renamed: `src.python` is now `sandbox_workflow`.** The
  Python code moved from `src/python/` to `src/sandbox_workflow/`, and the R
  subsetting scripts from `src/R/` to `src/sandbox_subset/`. After pulling, run
  `./bootstrap.sh --sandbox` once so the environment installs the renamed
  package (shown as `ngen-sandbox` by `pip list` and `pixi list`). The
  `sandbox` and `sandbox-launcher` commands, configuration files, and outputs
  are unchanged. Until you rebuild, both commands keep working and print a
  reminder. In your own scripts, replace `src.python` with `sandbox_workflow`
  in imports, for example `from sandbox_workflow.runner import Runner`; old
  imports keep working for this release with a warning when the repository
  folder is on the import path. R paths such as
  `src/R/install_load_libs.R` become `src/sandbox_subset/install_load_libs.R`.
- **Environments are built with pixi; conda is the alternative, and the
  Python `venv` build was removed.** `./bootstrap.sh --sandbox` (and, on
  Linux, `--subset`) installs the locked environments from `pixi.lock`. When
  it finds no pixi, it downloads pixi 0.87.0 into `$SANDBOX_BUILD_DIR/pixi`,
  checks its published checksum, and uses it; an existing pixi is used first.
  After pulling, run `./bootstrap.sh --sandbox`, on Linux
  `./bootstrap.sh --subset`, and then `./bootstrap.sh --ngen --models --troute`:
  ngen and t-route are rebuilt because they depend on the Python environment,
  and model builds that are still up to date are skipped. `SANDBOX_ENV_TOOL`
  takes `auto` (the default: pixi, or conda on computers that `pixi.lock` does
  not cover), `pixi`, or `conda`; a missing pixi no longer makes the build fall
  back to conda. `SANDBOX_ENV_TOOL=legacy` stops with a message, so replace it
  with `SANDBOX_ENV_TOOL=conda`. The conda build no longer needs a system
  Python 3.11, and it replaces a link left by a pixi build instead of
  installing into the pixi environment. An environment built earlier with
  Python `venv` keeps working until you rebuild it with
  `./bootstrap.sh --sandbox`, which moves it aside; `./bootstrap.sh --check`
  reports it. The conda environment files moved from
  `scripts/bootstrap/venv/` to `scripts/bootstrap/conda/`.
- **Parallel subsetting and forcing moved into the `sandbox` command.**
  `tools/batch/run_sandbox_resources_parallel.sh` was removed; add `--jobs`
  to the step instead. For example,
  `tools/batch/run_sandbox_resources_parallel.sh --step forc --config configs/my_project.yaml --jobs 4`
  becomes `sandbox --forc -i configs/my_project.yaml --jobs 4`. `--resume`,
  `--log-dir`, and `--allow-oversubscribe` work as before. The Slurm job
  header is gone: both steps need internet access, which HPC compute nodes
  usually lack, so run them on an interactive or login node.
- **ngen-cal plugins moved: `ngen_cal_plugins` is now `sandbox_plugins`.** The
  plugins moved from `plugins/ngen_cal_plugins/` to `src/sandbox_plugins/` and
  are now part of the `ngen-sandbox` package; their tests moved to
  `test/plugins/`. After pulling, run `./bootstrap.sh --sandbox` once so the
  environment drops the separate `ngen-cal-plugins` package. Calibration,
  restart, and validation write a fresh ngen-cal configuration that names
  `sandbox_plugins`, so earlier output folders keep working. If you run
  ngen-cal by hand on a configuration written by an earlier version, replace
  `ngen_cal_plugins` with `sandbox_plugins` in it. An objective named by import
  path in your calibration settings (`ngen_cal_plugins.objectives.<name>`) is
  translated, with a note, for this release; replace it with
  `sandbox_plugins.objectives.<name>`.
- **USGS data now come from the USGS Water Data API.** USGS decommissions the
  legacy NWIS WaterServices on February 22, 2027, with outages on January 27
  and February 15-17. The new API limits requests per hour, so each user needs
  their own free key: register at https://api.waterdata.usgs.gov/signup/ and add
  `export API_USGS_PAT="your-key"` to `sandbox_settings.sh`. Without a key, only
  a few requests per hour are allowed; the tools explain what to do when USGS
  refuses a request. Calibration runs without local streamflow
  observations now download them through the new API as well. For many gages,
  download observations once with `utils/python/download_usgs_streamflow.py`
  and configure them in the `observations` block. See "USGS Water Data API" in
  `docs/observations.md`.
- `./bootstrap.sh --subset` is no longer supported on macOS. Install the
  subsetting R packages into your own R installation instead (see Step 4 in
  `docs/install_details.md`).
- **`test/sandbox_test.py` is removed; the tutorial replaces it.** Instead of
  `python test/sandbox_test.py --all`, run the first run
  (`docs/tutorial_offline.md`) to check an installation, and the full workflow
  (`docs/tutorial_online.md`) to check the steps that download data. The full
  workflow runs each `sandbox` step as its own command, so
  `sandbox_test.py --subset`, `--forc`, `--conf` and `--run` have no
  replacement to learn: they are the `sandbox` options. Its configuration,
  `test/configs/sandbox_config.yaml`, is removed with it;
  `examples/tutorial/2_online/sandbox_config.yaml` runs the same gage.

### Added

- `./bootstrap.sh` shows progress while pixi installs an environment: after 10
  seconds, and then every 30, a line with the time and how much the package
  cache has grown. pixi hides its own progress bars when its output is also
  saved to a log, so `./bootstrap.sh --all` looked stuck during the first
  install. In a terminal, `--sandbox` and `--subset` keep pixi's progress bars.
- `general.divide_attributes` names a parquet file from which `sandbox --conf`
  reads the divide attributes, instead of the `divide-attributes` layer of each
  geopackage. One file can cover a whole region; rows are matched by `divide_id`.
  Without it, nothing changes. See "Divide attributes from a parquet file" in
  `docs/configuration_reference.md`.
- `general.divide_attributes_mapping` names a YAML file with the column, unit,
  and default of each divide attribute, so `sandbox --conf` can read attribute
  files with any column names, without code changes. A unit that is not the one
  Sandbox needs is an error; units are not converted yet. `sandbox validate`
  lists every problem in the mapping, and columns that the parquet file lacks.
  Without the setting, the names of the v2.2 hydrofabric are used. See
  `docs/attribute_mapping.md`.
- `sandbox terrain GPKG --dem FILE --output DIR` generates the terrain rasters
  (TWI, GIUH travel time, flowpath length, slope, aspect) for the whole area of
  a geopackage, and writes the attributes of each divide to
  `<name>_divide_attributes.parquet`. It needs no gage ID or
  `divide-attributes` layer, and does not change the geopackage. For several
  geopackages, `sandbox terrain -i FILE` reads `configs/terrain_config.yaml`,
  which can also combine their attributes in one parquet file. Hawaii,
  Alaska, and Puerto Rico use their own projections. Rasters from an earlier
  run, or in the folder given with `--rasters`, are reused; `--rebuild` generates
  them again. With an NLCD raster (`--nlcd`), it also computes the vegetation type
  (`IVGTYP_nlcd`). With `base_gpkg` and `output_gpkg` in the configuration file,
  it writes the attributes to a copy of a geopackage. See `docs/terrain.md`.
- Container images (preview), `ghcr.io/ajkhattak/nextgen-sandbox`: ngen, the
  models, t-route, and the Sandbox and forcing environments, built from
  `docker/Dockerfile` by `./bootstrap.sh --all --skip subset` on Ubuntu 24.04
  with OpenMPI. The full image (`:full`; `--build-arg SANDBOX_SKIP=`) adds the
  R subsetting environment, for `sandbox --subset`. Their entry point loads
  the environment; options alone go to `sandbox`, and `/work` and `/data` are
  for your project and the downloaded data. A GitHub Actions workflow
  (`.github/workflows/container.yml`) builds both, checks the R subsetting
  packages in the full one, and checks the first tutorial run's scores in
  each. It also runs the default image with Apptainer, on 3 MPI processes and
  with a calibration that is stopped and restarted
  (`test/smoke_test_mpi_restart.py`; see "MPI and Restart Check" in
  `docs/testing.md`). Pull requests that change the build or container files run
  the same checks. On `main` it then publishes them as `latest` and `full`, and
  as `sha-<commit>` and `sha-<commit>-full`, which are never replaced; a version
  tag `v1.2.3` as `1.2.3`, `1.2`, `1.2.3-full` and `1.2-full`. `docs/container.md`
  is the guide for Docker, and `docs/container_hpc.md` for the setup on HPC.
  Campaigns then follow the same steps as without the container, in
  `docs/launcher.md`.
- `sandbox-launcher --container` runs every `sandbox` command of a Sandbox Launcher
  campaign in the container image with Apptainer (or SingularityCE):
  `--conf` while preparing, and `--conf` and `--run` in local runs and Slurm
  worker jobs. `./bootstrap.sh --container` installs the host helpers and
  lightweight launcher. Use `--container` after `sandbox` or `sandbox-launcher`
  to select the image. The optional `launcher.container` block only overrides
  the image and mounts; it no longer selects the runtime. The campaign's output and input
  folders, the launcher YAML's folder, `SANDBOX_DATA_DIR` (created if it does
  not exist yet), the folders of the files the configuration names (forcing,
  observations, geopackages), the folder a PSO run starts from
  (`initialization.best_path`), and those in `launcher.container.bind` are
  mounted at their own paths; runs start with a clean environment, plus the
  job's temporary folder (`TMPDIR`), which `outputs.local_routing_output`
  needs, and your USGS API key (`API_USGS_PAT`), if set. The launcher checks the
  image once when a campaign starts, and in `sandbox-launcher --container check`: that it
  runs, and that its Sandbox accepts the campaign's configuration. It shows the
  commits of the image and the launcher, and at each start saves them in
  `<output_dir>/launcher/<campaign_name>_container_image.jsonl`, so a campaign
  can be reproduced; it warns when a campaign continues with an image of another
  commit. Without the flag, execution is native. The Container
  workflow also runs the first tutorial run read-only and as a user, as
  Apptainer does. See `docs/container_hpc.md`, and
  "Container" in `docs/launcher_reference.md`.
- `sandbox results <output folder>` exports the completed calibrations and
  validations of a project or campaign to two files in its `summary/` folder:
  `metrics.parquet`, with the scores of the best calibration iteration and of
  each validation, and `streamflow.parquet`, with their observed and simulated
  flows. With the container, use `sandbox --container results`. See "Export
  Results" in `docs/workflow.md`.
- `sandbox download usgs_streamflow -i <config>` downloads the streamflow a
  Sandbox or Sandbox Launcher configuration needs: its gages, from the start
  of its first simulation period (spinup included) to the end of its last, into
  the folder of `observations.streamflow.path`. It shows them and asks before
  it downloads (`--yes` for scripts). `--jobs` downloads up to 3 gages at a
  time, and `--skip-existing` resumes. `sandbox download all` does not include
  it. For a longer record or another folder, use
  `utils/python/download_usgs_streamflow.py` as before.
- A Sandbox Launcher example, `examples/tutorial/3_launcher`: five gages read
  from a CSV file, calibrated on water year 2016 (5 DDS iterations) and
  validated on water year 2017, each after a 3-month spinup, with PET, CFE, and
  t-route.
  It uses the models built on your computer or, with `--container`, the
  container image. The new
  `docs/tutorial_launcher.md`, optional step 8 of Getting Started, describes it.
- `./bootstrap.sh --all --skip STEP` leaves out a step of `--all`
  (`sandbox`, `subset`, `ngen`, `models`, or `troute`), and that step's
  prerequisite checks: on macOS, R for `subset` and Homebrew for `troute`.
  Repeat it, or list steps with commas (`--skip subset,troute`). A run that
  stops tells you to rerun with the same `--skip`, and a finished run names
  the skipped steps and the command that builds them later. `--skip` works
  with `--all` only. See "Install With One Command" in `docs/install.md`.
- A first run, offline: `examples/tutorial/1_offline` runs gage 01308000
  (three divides) for water year 2017 with PET, CFE, and t-route, from data
  that ships in the repository (`data/`: the basin's geopackage, its forcing,
  and its USGS streamflow, 1.7 MB): no downloads and no internet, in under a
  minute. `examples/tutorial/plot_hydrograph.py` plots the run against the
  observations and prints its KGE and NSE. The new
  `docs/tutorial_offline.md` runs it and walks through the outputs; it is step
  2 of Getting Started, after the installation.
  `examples/tutorial/make_offline_data.py` (for maintainers) writes the data
  from the files the full workflow makes.
- The full workflow, online: `examples/tutorial/2_online` runs the same gage
  with every input prepared: `sandbox --subset` and `sandbox --forc`, then a
  CFE calibration (2 DDS iterations) that downloads the USGS streamflow, and
  LSTM and dHBV control runs on the same inputs (three configurations, one per
  formulation). `plot_hydrograph.py` takes several configurations and plots
  their runs on one hydrograph, the best calibration run for a calibration.
  The new `docs/tutorial_online.md` is step 4 of Getting Started.
- `docs/nextgen_primer.md`, "NextGen in 5 Minutes", optional step 0 of Getting
  Started: the NextGen framework (with a figure from the AGU 2026 poster), a
  glossary of the terms Sandbox uses (hydrofabric, divide, flowpath, nexus, forcing,
  formulation, realization, BMI, t-route, calibration), and a diagram of how
  each `sandbox` command turns a gage into streamflow. The documentation now
  renders Mermaid diagrams and definition lists.
- `sandbox download all` downloads every dataset (the hydrofabric, dhbv, and
  lstm) and skips those already downloaded. `sandbox download --list` shows
  the data folder, each dataset's size, and whether it is downloaded, without
  downloading anything. The new `docs/download.md`, step 3 of Getting Started,
  describes each dataset and what needs it.

- `./bootstrap.sh --all` installs everything with one command: the Python
  environments, the subsetting environment, ngen, the models, and t-route, in
  that order. Before building, it checks what the build needs and lists every
  problem with a hint: `sandbox_activate.sh` loaded, writable build folders,
  submodules, pixi or conda, internet access, the MPI wrappers, the C, C++17,
  and Fortran compilers (each builds a small test program), CMake, the
  libraries ngen needs (found the way ngen's build finds them), and
  NetCDF-Fortran's `netcdf` module. It stops at the first build step that
  fails, with hints and the step's log in `$SANDBOX_BUILD_DIR/logs/`; running
  it again continues with that step. The step-by-step commands are unchanged;
  see "Install With One Command" in `docs/install.md`.
- `sandbox --conf` downloads dHBV's trained model (MHPI's dHBV 2.1 MTS,
  `dhbv_2.1_mts.zip`) and divide attributes (`dhbv_attrs.parquet`, 164 MB) into
  `$SANDBOX_DATA_DIR/dhbv2` the first time a dHBV formulation needs them, and
  the LSTM divide attributes
  (`conus_div_attributes_hfv2.2_for_lstm_20261223.parquet`, 39 MB, from Zenodo)
  into `$SANDBOX_DATA_DIR/lstm`. `sandbox download dhbv`
  and `sandbox download lstm` download them ahead of time, for example on a
  login node. Before it generates any file, `--conf` also checks the LSTM and
  dHBV files and stops with a message that names a missing file, where it
  looked, and how to get it, instead of a traceback. See "Running LSTM" and
  "Running dHBV" in `docs/model_configuration.md`.
- `sandbox validate`, which checks a configuration file and lists every
  problem with its line number.
- `--jobs N` for `sandbox --subset` and `sandbox --forc`, which runs N gages at
  a time, with `--resume` to skip gages that already succeeded.
- A check before `sandbox --subset` and `sandbox --forc` that the data sources
  they download from can be reached. Without internet access, for example on
  an HPC compute node, the step now stops at once with one message naming each
  unreachable source, instead of failing for every gage.
  `SANDBOX_SKIP_NETWORK_CHECK=1` skips it.
- `test/test_formulation_configs.py`, which runs `sandbox --conf` and
  `sandbox --run --dryrun` for every supported formulation on the test basin
  and checks the files they write, without an ngen build. GitHub Actions runs
  it on every pull request, with model parameter tables downloaded by
  `test/fetch_model_tables.sh` at the pinned model commits.
- `configs/sandbox_config.schema.json`, generated from
  `src/sandbox_workflow/config_schema.py`, for key completion and checking in
  editors such as VS Code with the YAML extension.

- `sandbox_plugins.usgs_observations_plugin.UsgsWaterDataObservations`, which
  supplies USGS streamflow from the Water Data API when no local observations
  are configured, in place of ngen-cal's built-in WaterServices provider. It
  averages the readings of each hour.
- `--skip-existing` for `download_usgs_streamflow.py`, to resume after the
  hourly request limit without downloading finished gages again.

- `sandbox_activate.sh`, a tracked activation script that is updated with the
  repository, and the site settings file `sandbox_settings.sh` it creates on
  first use from `configs/sandbox_settings.example.sh`. Select another settings
  file with `SANDBOX_SETTINGS`, for example for a separate Intel build.
- Locked Python and R environments (`pixi.toml`, `pixi.lock`) for the Sandbox,
  forcing, and subset environments. The system no longer needs Python or conda.
- Runtime-error lint check (`ruff.toml`) and ngen-cal plugin tests in CI.
- `dataretrieval` and `s3fs` in the Sandbox environment, for
  `utils/python/download_nwm_streamflow.py`.
- pixi troubleshooting sections in `docs/diagnostics.md`.

### Changed

- The starter, tutorial, and launcher configurations no longer have a
  `subsetting` block. It was already optional: without it, `sandbox --subset`
  cuts every gage from the NextGenSandbox hydrofabric. Existing configurations
  work as before, and `configs/sandbox_config_reference.yaml` lists the settings.
- `sandbox --conf` needs only the divide attributes that the models in the
  formulation use, and names the models that need a missing one. LSTM and dHBV
  runs no longer need a `divide-attributes` layer. Column names in geopackages
  and parquet files, calibration parameters, and the generated configurations
  do not change. Sandbox now has one name and unit for each attribute; see
  "Divide attributes the models use" in `docs/configuration_reference.md`.
- The defaults for empty divide attributes are now listed, with each column and
  its unit, in `configs/divide_attributes/hydrofabric_2.2.yaml`, and
  `sandbox --conf` prints how many divides use one. Two values changed; see
  "Fixed". An empty value without a default (`giuh`, `twi`, `width_dist`,
  `N_nash_surface`, `K_nash_surface`) stops `--conf` with the attribute's name.
- The tutorial's basin file, `examples/tutorial/1_offline/data/gage_01308000.gpkg`,
  is subset from the corrected hydrofabric, so the expected scores in
  `docs/tutorial_offline.md` and `docs/tutorial_online.md` changed.
- `docs/configuration.md` has only the steps to write a configuration. Every
  setting is in the new `docs/configuration_reference.md`. `docs/diagnostics.md`
  starts with a table that leads from an error message to its fix.
- The Sandbox Launcher guide, `docs/launcher.md`, has only the steps to run a
  campaign, in order. Every setting is in the new `docs/launcher_reference.md`,
  and calibration scenarios have their own page, `docs/calibration_scenarios.md`.
- `sandbox --conf` takes `lengthkm` from `flowpaths` when `divides` has no such
  column, as in Hydrofabric v4.0, and skips v4.0's `landscape` divides (inland
  sinks without a flowpath) with a warning. Hydrofabric v2.2 is not affected.
- `./bootstrap.sh --all` ends with your next steps: load the environment, the
  first run (`examples/tutorial/1_offline`), `sandbox download all`, then the
  full workflow (`docs/tutorial_online.md`). It no longer suggests
  `python test/sandbox_test.py --all`.
- Getting Started has seven steps: Install, First Run (Offline), Download
  Data, Full Workflow (Online), Configure Your Project, Run Your Project, and
  Scale with Launcher. Each page ends with the next.
- Configure Your Project and Run Your Project divide the work: the first says
  what to put in the configuration, the second runs it, for many gages, with
  links between them instead of repeated text. `docs/configuration.md`'s
  Details now show an example for each choice: gage IDs from a list, a CSV
  file, or existing geopackages; step gage filters; each hydrofabric source,
  DEM and NLCD vegetation; downloaded, existing, and CSV forcing; point,
  lumped, and distributed observations; a custom objective; model instances
  and land-cover ensembles; restart; and the output and partitioning
  settings. `docs/workflow.md` adds "Prepare streamflow", which downloads
  every gage's USGS streamflow before calibration with
  `download_usgs_streamflow.py`, and keeps its input steps short: the
  hydrofabric sources moved to `docs/configuration.md`, the commands to
  download the hydrofabric by hand to `docs/download.md`, and the generated
  ngen-cal files from `docs/configuration.md` to `docs/workflow.md`.
- The installation guide is shorter: `docs/install.md` keeps "Install With One
  Command" and the step-by-step Quick Path, whose last step is now
  `./bootstrap.sh --check`, and points to the first run. The detailed steps
  (site settings and HPC toolchains, pixi and conda, the subsetting
  dependencies on Linux and macOS, the builds, rebuilding, and the pinned
  versions) moved to the new `docs/install_details.md`, "Install in Detail"
  under Help, with Build Prerequisites. The Getting Started steps are numbered
  in the navigation.
- `docs/prerequisites.md` asks for a C++17 compiler, which is what ngen's build
  requires, instead of C++20 and GCC 11.
- Downloads say when they can take a while: a download of 10 MB or more, such
  as the hydrofabric, asks for patience, its progress lines show the time
  taken so far, and unpacking shows the size. `sandbox --forc` prints a line
  as it starts downloading AORC forcing for each gage.
- `configs/basefiles/config_aorc.yaml` and
  `configs/basefiles/config_sacsma.namelist.input` use placeholders instead of
  paths from one computer. Sandbox fills these paths in for each gage, so runs
  are not affected.
- Documentation: `docs/prerequisites.md` lists the compilers and libraries
  ngen and the models are built with (MPI, CMake, NetCDF, Boost, UDUNITS2,
  SQLite3) and their minimum versions; `docs/install.md` refers to it before
  the ngen build. The basin drainage-area check moved from `docs/workflow.md`
  to its own page, `docs/basin_area_check.md`. `docs/testing.md` no longer
  claims that the smoke test runs every model; it runs PET, CFE, and t-route,
  and the page explains how to check another formulation. `docs/launcher.md` has a
  recovery table ("When Work Stops") for timeouts, node failures, out of
  memory, blocked checkpoints, the retry limit, and a missing coordinator, and
  says what `--reset` does and does not reset.
- `download_usgs_streamflow.py` no longer averages discharge from different
  USGS time series of one gage into the hourly values. When a gage reports
  several series, the utility, like the calibration plugin, uses the series
  USGS marks as primary (reviewed and approved) and joins series that follow
  one another. If series overlap otherwise, the gage fails with a list of its
  series, and the new `--time-series-id` option chooses one. See "Gages With
  Several Discharge Series" in `docs/observations.md`.
- dHBV (`extern/dhbv2`) moves from 0.5.3 to 0.6.3 and runs MHPI's dHBV 2.1 MTS
  trained model, which replaces 2.0, so dHBV results change. dHBV 0.5.3 could
  not load its model with the current dmg and hydrodl2 packages (`'Hbv_2_mts'
  object has no attribute 'low_freq_model'`). 0.6.3 also fixes how the BMI
  loads the model and the latitude units of the Hargreaves PET, and adds
  warm-start and serialization for ngen. After updating, run
  `git submodule update --init extern/dhbv2`.
- `utils/python/download_usgs_streamflow.py`,
  `utils/python/check_hydrofabric_basin_area.py`, and
  `src/sandbox_subset/qaqc_model_attributes.R` read from the USGS Water Data API
  instead of NWIS WaterServices. Command-line options and output files are
  unchanged. `install_load_libs.R` updates `dataRetrieval` when the installed
  version lacks the Water Data API functions.

- ngen models (Noah-OWP-Modular, CFE, PET, SoilFreezeThaw,
  SoilMoistureProfiles, CASAM/LGAR-C, Snow17, SAC-SMA), the hfsubsetR and zonal
  R packages, and the NetCDF releases in `utils/setup_ec2.sh` are pinned to
  fixed versions instead of following moving branches.
- `bootstrap.sh --check` reports pixi, the activation script and settings file,
  and profile copies made from the old template, listing the lines the user
  added or changed by comparing the copy with the template in Git history.
- The Python package is installed as `sandbox_workflow` (distribution
  `ngen-sandbox`) from `src/sandbox_workflow/`; the R subsetting scripts live
  in `src/sandbox_subset/`. Code no longer adds the repository folder to
  `sys.path`. `bootstrap.sh --check` verifies that `sandbox_workflow` imports.
- macOS setup recommends CRAN's R (`brew install --cask r-app`) or RStudio for
  subsetting.
- `configs/sandbox_config.yaml` runs 10 DDS iterations instead of 400, so a
  first run finishes quickly. Raise `calibration.optimizer.iterations` for a
  real calibration.

### Removed

- `test/sandbox_test.py` and `test/configs/sandbox_config.yaml`: run the
  tutorial's two stages instead (see the upgrade notes).
- `extern/ngen_cal_conf/` and `src/sandbox_subset/hf_basin_dem_twi.R`: unused
  scripts with paths from one computer.
- `utils/python/download_dhbv_attributes.py`: use `sandbox download dhbv`. It
  saved the files in a folder `sandbox --conf` did not search.
- `configs/sandbox_profile.sh`. Use `sandbox_activate.sh` with site settings in
  `sandbox_settings.sh`.

### Fixed

- `sandbox --subset --gage <id>` works when the `subsetting` block is empty. It
  stopped with a `TypeError`.
- `sandbox --conf` with NOM or PET reads an `IVGTYP_nlcd` column with one
  vegetation type per divide, as `classification_method: majority` writes. It
  stopped with a `TypeError`.
- `sandbox --conf` with NOM or PET uses `mode.IVGTYP` for divides whose
  `IVGTYP_nlcd` is empty, 244 of the 831,777 in CONUS. It stopped with a
  `TypeError`.
- The defaults for two empty divide attributes were in the wrong unit.
  `mean.elevation` is now 4 m instead of 4 cm, and `mean.Zmax`, CFE's maximum
  groundwater storage, 10 mm instead of 0.01 mm. In CONUS, one divide has an
  empty `mean.Zmax` and none an empty `mean.elevation`.
- `sandbox` now stops at the start, before any download or generated file, when
  the environment is only partly loaded, and prints the command that loads it.
  This happens in an interactive Slurm job, whose shell can inherit the
  variables and `PATH` but not the modules; before, `--run` failed later with
  `mpirun was not found`. `sandbox --container` and `sandbox-launcher
  --container` do the same when Apptainer or the environment is missing. Source
  `sandbox_activate.sh` again after updating, so that it notes the environment's
  `mpirun`.
- `./bootstrap.sh --subset` no longer fails on slow connections with
  `download from 'https://api.github.com/repos/mikejohnson51/zonal/...' failed`.
  R stopped every download after 60 seconds; the R package installation now
  allows 10 minutes, or longer with `R_DEFAULT_INTERNET_TIMEOUT`.
- PSO launcher jobs now always run with the settings (`particles`, `pool`, and
  the rest) that their MPI tasks and memory were requested for. The launcher
  saves them with each gage's configuration, as `pso_settings_<gage_id>.yaml`.
  Before, the job read the settings file when it started: in a container without
  `calibration.optimizer.settings_file`, that was the image's own default, and an
  edit made while a job waited in the queue changed its pool but not its
  resources. Unfinished campaigns get the copy the next time the launcher starts.
- Running a `control` simulation again in the same output folder no longer stops
  ngen when `simulation.outputs.per_formulation_nexus_files` is `true`. ngen does
  not replace an existing `formulation_default_nexuses.nc`; `sandbox --run` now
  removes the old one first. Calibration and validation were not affected.
- The documentation now selects a second settings file with
  `export SANDBOX_SETTINGS=sandbox_settings_<name>.sh`, then
  `source ./sandbox_activate.sh`. Written on one line without `export`, as
  before, the choice ended with that command, so Sandbox Launcher jobs loaded
  `sandbox_settings.sh` instead. If you submit campaigns with a second settings
  file, use the two commands.
- Sandbox Launcher Slurm jobs no longer end within seconds, without a message,
  while loading `sandbox_activate.sh`. It happened when the Sandbox environment
  had no `etc/conda/activate.d` folder, which not every environment has: the
  coordinator's log stopped after "Environment profile", its `.err` file was
  empty, and `sandbox-launcher status` showed the coordinator as `MISSING`.
- On Linux, `./bootstrap.sh --subset` no longer compiles the duckdb R package
  from source, which took about 40 minutes on four cores. CRAN's
  dataRetrieval now imports duckdb, so installing hfsubsetR from GitHub built
  it; the locked subset environment now has duckdb from conda-forge.
- On macOS, ngen no longer crashes with a segmentation fault on basins with
  more than one divide when no divide output is written
  (`simulation.outputs.divide_variables: {}`, the default). The crash came from
  ngen's handling of disabled catchment output at the old pin; the new ngen
  pin no longer has that code. Linux builds were not affected.
- `sandbox --subset` with `compute_divide_attributes: true` saves each computed
  attribute to its own divide. They were written by row position, although the
  calculation returns the divides sorted by ID, so a geopackage with divides in
  another order got values that belong to other divides.
- The default DEM (`USGS_seamless_DEM_13.vrt`) is no longer multiplied by 0.01.
  It is in meters, not centimeters, so slopes were about 100 times too small,
  which also changed TWI. Your own `dem.input_file` was not affected.
- Building ngen no longer leaves models at ngen's own commits. Checking out
  ngen moves the models in its submodules (Noah-OWP-Modular, CFE, PET,
  SoilFreezeThaw, SoilMoistureProfiles) to the commits ngen records, and
  ngen's build rebuilt some of them there, such as PET, while
  `./bootstrap.sh --models` and `--check` still reported them as up to date.
  Now an ngen build forgets those models' builds, so the next
  `./bootstrap.sh --models` (the next step of `--all`) builds them again at
  their pinned commits; `./bootstrap.sh --ngen` on its own says so, and
  `--check` reports a model that is not at its pinned commit.
- `./bootstrap.sh --ngen` and `--troute` end with an error status when the
  build fails. A failed ngen build could end with a success status before.
- The starter launcher configuration, `configs/launcher/launcher_config.yaml`,
  stopped at once with `Regime source file not found`: it switched on regime
  calibration, which needs per-gage year/regime CSVs that are not shipped. It
  now runs ordinary calibration and validation, under the campaign name
  `launcher_dds`. To calibrate on selected years, add a
  `calibration_scenarios` block (see the upgrade note above).
- One experiment with an unusable calibration checkpoint, or an unreadable
  `best_params.txt` or `pso_progress.json`, no longer stops a launcher
  campaign. The coordinator used to stop with state `FAILED` and
  schedule nothing else. The launcher now marks that experiment `BLOCKED`,
  prints how to recover it, and runs the rest of the campaign; it never
  restarts it from iteration 0 on its own. An unreadable `best_params.txt` is
  rebuilt automatically when it can be: for DDS from `objective_log.txt` and
  the checkpoint, keeping the damaged file; a PSO run resumes from its saved
  swarm in `pso_progress.json`. `sandbox-launcher status --blocked`
  lists blocked experiments with the fix for each. Validation requested before
  calibration finished is reported the same way. See "Blocked Experiments" in
  `docs/launcher_reference.md`.
- `sandbox` runs a Sandbox Launcher configuration with one formulation, as the
  documentation describes, so the campaign file can prepare resources or debug
  one basin. It rejected the `launcher` block and each formulation's
  `selection`; it now ignores them and takes relative paths from the file's
  folder, as the launcher does, writing the resulting settings to
  `.<name>.sandbox.yaml` next to the file for the workflow steps. Also,
  `subsetting.hydrofabric` may be left out: it defaults to the NextGenSandbox
  hydrofabric 2.2.
- dHBV runs stopped when ngen started Python, with `undefined symbol:
  XML_SetAllocTrackerActivationThreshold`: ngen's UDUNITS library from the HPC
  modules had already loaded an older expat than the Sandbox Python needs.
  `sandbox --run` and `sandbox_activate.sh` now preload the Sandbox
  environment's `libexpat.so.1`, as they do its `libstdc++.so.6`.
- `sandbox_activate.sh` removes other Sandbox environments from `PATH`,
  `LD_LIBRARY_PATH`, `LIBRARY_PATH`, and `LD_PRELOAD`, and puts its own first.
  After two checkouts were sourced in one shell, ngen could load Python from
  one environment and libraries from the other, and stop with an
  `undefined symbol` error when it started LSTM or dHBV. `sandbox` now stops
  with an explanation when the library paths still name another environment.
- `sandbox --conf` finds the trained LSTM that comes in the `extern/lstm`
  submodule, which the default `configs/basefiles/config_lstm.yaml` names; it
  looked only in `$SANDBOX_DATA_DIR/lstm` and the repository folder.
- dHBV formulations now run as control runs, like LSTM: ML models are never
  calibrated. Earlier versions sent a dHBV formulation with
  `simulation.tasks: [calibration, validation]` to ngen-cal with no parameters
  to adjust. Set `simulation.time.control` for these formulations.
- `sandbox --conf` crashed for the `NOM, CFE, SMP, SFT` and
  `NOM, CASAM, SMP, SFT` formulations. SMP again uses the conceptual soil
  storage model with CFE and the layered one with CASAM, and SFT takes its ice
  fraction scheme from the coupled CFE (Schaake without CFE).
- The optional CFE spatial parameters (a `spatial:` section such as
  `[refkdt]`, commented out in the shipped CFE basefiles) now stop
  `sandbox --conf` with a message that the feature is not ready yet; they need
  more work and testing. Earlier versions crashed with
  `'SandboxContext' object has no attribute 'gdf'`. CFE configuration
  generation without them is not affected.
- Crashes from missing imports in the non-hourly observations plugin, the
  landcover tiling ensemble path, and `download_nwm_streamflow.py`.
- `ngen_cal_finish` hooks missing `self` in two plugins; the simulated and
  observed CSV is still written after every run.
- `download_nwm_streamflow.py` no longer imports `dataretrieval.nwis`, which
  `dataretrieval` 1.5 removed.
- Python could crash with `Segmentation fault` (exit code 139) when it exited
  after reading or writing parquet files, for example at the end of an
  ngen-cal run, even though the work had finished. pyarrow 11, pinned in the
  Sandbox environment, never shut down its S3 client; the Sandbox packages now
  shut it down before Python exits.
