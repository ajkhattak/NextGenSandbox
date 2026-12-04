All notable changes to this project will be documented in this file.
We follow the [Semantic Versioning 2.0.0](http://semver.org/) format.


## Unreleased

### Upgrade notes

- **New activation script: `source ./sandbox_activate.sh`.** It replaces the
  `sandbox_profile.sh` copy that earlier versions asked you to make from
  `configs/sandbox_profile.sh`. Your old copy keeps working after `git pull`,
  but it no longer receives updates, and `./bootstrap.sh --check` warns about
  it, listing the lines you added or changed in it. To switch, run
  `source ./sandbox_activate.sh` (it creates `sandbox_settings.sh`), paste only
  those listed lines into `sandbox_settings.sh`, and delete the old copy. See
  "Switching From An Old sandbox_profile.sh" in `docs/diagnostics.md`.
- **Environments are now built with pixi.** Install pixi once
  (`docs/install.md`), then rebuild: `./bootstrap.sh --sandbox`, and on Linux
  `./bootstrap.sh --subset`. Afterwards rebuild the compiled components that
  depend on the Python environment: `./bootstrap.sh --ngen --models --troute`.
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
- `./bootstrap.sh --subset` is no longer supported on macOS. Install the
  subsetting R packages into your own R installation instead (see Step 4 in
  `docs/install.md`).

### Added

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

### Removed

- `configs/sandbox_profile.sh`. Use `sandbox_activate.sh` with site settings in
  `sandbox_settings.sh`.

### Fixed

- Crashes from missing imports in the non-hourly observations plugin, the
  landcover tiling ensemble path, and `download_nwm_streamflow.py`.
- `ngen_cal_finish` hooks missing `self` in two plugins; the simulated and
  observed CSV is still written after every run.
- `download_nwm_streamflow.py` no longer imports `dataretrieval.nwis`, which
  `dataretrieval` 1.5 removed.
