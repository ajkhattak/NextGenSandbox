# Test NextGenSandbox Changes

These tests are intended for contributors and developers. A user installing
NextGenSandbox only needs `./bootstrap.sh --check` and the
[first run](./tutorial_offline.md).

Load the Sandbox environment, with the same settings file used to build the
installation, before running the test suites:

```bash
source ./sandbox_activate.sh
```

Run the NextGenSandbox tests:

```bash
python -m pytest
```

Pytest is configured to discover the project suite under `test/` without
collecting executable test utilities shipped by external submodules.

Run the tests of the ngen-cal plugins in `src/sandbox_plugins`:

```bash
python -m pytest test/plugins
```

Run the upstream ngen-cal tests when its submodule is initialized:

```bash
python -m pytest extern/ngen-cal/python/ngen_cal/tests
```

The standard Sandbox build installs the `test` dependency extra, including
`pytest` and `pytest-mock`.

## Configuration Check for Every Formulation

`test/test_formulation_configs.py` runs `sandbox --conf` and then
`sandbox --run --dryrun` for every formulation listed by
`sandbox --formulations`, on the small test basin in `test/input/01308000`. It
covers a control run and calibration with validation. It checks that both
steps finish, that every file the realizations point to exists, and that the
ngen-cal configuration points to the realization and hydrofabric and has
calibration parameters. A new formulation is checked as soon as it is
registered; the test needs no changes.

The test does not run ngen and needs no build, network access, or saved
expected outputs: shared libraries, the forcing file, and trained LSTM and dHBV
models are stand-ins created in a temporary folder. LSTM and dHBV formulations
are checked as control runs, the only way the workflow runs ML models. The test
therefore shows that Sandbox writes complete configurations for every
formulation, not that every model runs.

Configuration generation reads three model parameter tables: Noah-OWP-Modular's
`SOILPARM.TBL` and `MPTABLE.TBL`, and CASAM's `vG_params_stat_nom_ordered.dat`.
After `source ./sandbox_activate.sh` in a built installation, the test reads
them from `$NGEN_DIR`. Without a build, download them at the commits pinned in
`scripts/bootstrap/build_models.sh` (the script uses curl, or wget if curl is
not installed), then point the test to them:

```bash
bash test/fetch_model_tables.sh /tmp/model_tables
SANDBOX_TEST_MODEL_TABLES=/tmp/model_tables python -m pytest test/test_formulation_configs.py
```

Without the tables, the test is skipped with these instructions. GitHub Actions
downloads the tables and runs the test on every pull request.

## Full Workflow Check (Online)

The [first run](./tutorial_offline.md) uses data that ships in the repository.
The [full workflow](./tutorial_online.md) checks the steps that download data
as well: hydrofabric subsetting, forcing preparation, a calibration that
downloads USGS streamflow, and LSTM and dHBV runs. Its page lists the scores
to expect. It needs the datasets from [Download Data](./download.md).

## Check That a Model Runs

No automated test runs every model. The [first run](./tutorial_offline.md)
runs PET, CFE, and t-route, and the [full workflow](./tutorial_online.md) adds
LSTM and dHBV. Before relying on another formulation,
especially LSTM or dHBV, run it once on your installation: a short control run
(`simulation.tasks: [control]`) of one gage, with `sandbox --conf` and
`sandbox --run` (see [Run a Project](./workflow.md)). For LSTM and dHBV, first
follow [Running LSTM](./model_configuration.md#running-lstm) or
[Running dHBV](./model_configuration.md#running-dhbv).

## MPI and Restart Check

`test/smoke_test_mpi_restart.py` runs ngen on the data of the
[first run](./tutorial_offline.md), without downloads, in about half a minute:

- A control run on 1 process and on 3 MPI processes must give the same flow.
- A calibration on 3 MPI processes is stopped partway. A
  [restart](./calibration.md#dds-restart) must continue it from its checkpoint,
  in the same worker folder, to the last iteration.

```bash
python test/smoke_test_mpi_restart.py --work /path/to/new_folder
```

To check a container image instead, put the command that runs it after `--`:

```bash
python3 test/smoke_test_mpi_restart.py --work /path/to/new_folder -- \
  apptainer run --cleanenv nextgen-sandbox.sif
```

The logs stay in the `--work` folder. The computer or job needs 3 cores.
GitHub Actions runs it with Apptainer on every container build, before the
image is published. Pull requests that change the build or container files, such
as `docker/`, `bootstrap.sh`, `scripts/bootstrap/`, `pixi.lock`, or a submodule,
build and test the images too, without publishing them. For another branch,
start the "Container" workflow by hand on GitHub. The test does not check Slurm,
several nodes, PSO, or the launcher.

## Check For Runtime Errors

Lint the code for errors that break it when it runs, such as undefined names
or missing imports:

```bash
pixi exec ruff check .
```

The checked rules are listed in `ruff.toml`. GitHub Actions runs the same check,
plus the ngen-cal plugin tests, on every pull request.

## Preview Documentation Locally

Documentation contributors can preview the published site without changing the
Sandbox environments:

```bash
python -m venv .venv-docs
source .venv-docs/bin/activate
python -m pip install -r docs/requirements.txt
mkdocs serve
```

Open `http://127.0.0.1:8000` in a browser. MkDocs rebuilds the preview when a
documentation file changes. Run the same strict build used by GitHub Actions
before submitting documentation changes:

```bash
mkdocs build
```

The generated `site/` directory is ignored by Git.
