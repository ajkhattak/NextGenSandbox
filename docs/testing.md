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
To check the steps that download data as well, hydrofabric subsetting and
forcing preparation, run the workflow smoke test:

```bash
python test/sandbox_test.py --all
```

It subsets gage 01308000, prepares its forcing from AORC, generates the
configurations, and runs a short simulation. The first run downloads the
NextGenSandbox CONUS hydrofabric from
[Zenodo](https://zenodo.org/records/25265509) (2.4 GB, about 8.2 GB of free
space while it is unpacked) into `$SANDBOX_DATA_DIR/hydrofabric`; later runs
reuse it. To download it ahead of time, for example on an HPC login node, run
`sandbox download hydrofabric`. To test with another hydrofabric file, add
`--gpkg <path/to/file.gpkg>`. Expected final message:

```text
SUCCESS: NextGenSandbox smoke test completed. Installation and the core workflow are ready.
```

## Check That a Model Runs

No automated test runs every model. The [first run](./tutorial_offline.md)
and the workflow smoke test run one formulation, PET, CFE, and t-route. Before relying on another formulation,
especially LSTM or dHBV, run it once on your installation: a short control run
(`simulation.tasks: [control]`) of one gage, with `sandbox --conf` and
`sandbox --run` (see [Run a Project](./workflow.md)). For LSTM and dHBV, first
follow [Running LSTM](./model_configuration.md#running-lstm) or
[Running dHBV](./model_configuration.md#running-dhbv).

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
