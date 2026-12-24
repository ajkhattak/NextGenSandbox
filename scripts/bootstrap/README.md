# Bootstrap Internals

These scripts and environment definitions implement the repository-level
`bootstrap.sh` commands. They are internal entry points and are not intended to
be run directly.

- `build_sandbox.sh` builds the Sandbox and forcing Python environments.
- `build_container.sh` installs the Linux image helpers and a private launcher
  Python environment (`./bootstrap.sh --container`). Activation exposes
  `sandbox --container` and `sandbox-launcher --container` without putting
  the launcher's Python on `PATH` or building model and forcing environments.
- `build_venv_subset.sh` builds the R subsetting environment.
- `pixi_envs.sh` installs the locked environments from the repository's
  `pixi.toml` and `pixi.lock` and links them to the paths the workflow uses.
  When the output is not a terminal, it prints progress lines during an install.
  When no pixi is found, it installs a pinned pixi release
  (`SANDBOX_PIXI_VERSION`, checked against its SHA-256) into
  `$SANDBOX_BUILD_DIR/pixi`. On computers that `pixi.lock` does not cover, or
  with `SANDBOX_ENV_TOOL=conda`, the two build scripts build with the user's
  own conda instead (`SANDBOX_ENV_TOOL`: auto, pixi, or conda).
- `build_models.sh` builds ngen and model libraries in the build directory,
  and builds t-route directly in `extern/t-route` into the active environment.
  New source checkouts fetch only the pinned commits, with shallow ngen
  submodules. Existing full-history checkouts are reused without truncation.
- `sandbox_env.sh` is the internal, non-persistent path initializer sourced
  by `sandbox_activate.sh` in the repository root.
- `conda/` contains the environment definitions for the conda build.
- `build_records.sh` records what each component was built from, in
  `$SANDBOX_BUILD_DIR/.build_records/`, so builds skip components that are
  up to date (`./bootstrap.sh --rebuild` builds them anyway).

Users source `sandbox_activate.sh` from the repository root and keep their
site settings in `sandbox_settings.sh`; the internal scripts never modify
shell startup files.

Use `./bootstrap.sh --help` from the repository root for supported setup
commands.
