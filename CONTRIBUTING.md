# Guidance on how to contribute

> NextGenSandbox is released under the Apache License 2.0 (see
> [LICENSE](LICENSE)). By submitting a pull request, you agree that your
> contribution is licensed under the same terms.

For normal use, no source edits, component-version changes, or Git commits are
required. First finish [installation](docs/install.md), the
[offline example](docs/tutorial_offline.md), and the
[full workflow](docs/tutorial_online.md). This guide is for users who then
want to understand or change the implementation.


There are two primary ways to help:
 - Using the issue tracker, and
 - Changing the code-base.


## Using the issue tracker

Use the issue tracker to suggest feature requests, report bugs, and ask questions.
This is also a great way to connect with the developers of the project as well
as others who are interested in this solution.

Use the issue tracker to find ways to contribute. Find a bug or a feature, mention in
the issue that you will take on that effort, then follow the _Changing the code-base_
guidance below.


## Changing the code-base

Generally speaking, you should fork this repository, make changes in your
own fork, and then submit a pull request. All new code should have associated
unit tests that validate implemented features and the presence or lack of defects.
Additionally, the code should follow any stylistic and architectural guidelines
prescribed by the project. In the absence of such guidelines, mimic the styles
and patterns in the existing code-base.


## Source layout

Source code lives under `src/`, in one folder per part of the workflow:

| Folder | Language | What it does |
|---|---|---|
| `src/sandbox_workflow/` | Python | The `sandbox` and `sandbox-launcher` commands: forcing, model and realization configs (`models/`), runs, calibration, evaluation, and the launcher (`launcher/`). Installed as the Python package `sandbox_workflow` (distribution name `ngen-sandbox`). |
| `src/sandbox_plugins/` | Python | ngen-cal plugins and objective functions that calibration and validation load: observation readers, objectives and metrics, and output savers. Installed as the Python package `sandbox_plugins`, part of `ngen-sandbox`; tests in `test/plugins/`. |
| `src/sandbox_subset/` | R | The subset step (`./bootstrap.sh --subset` builds its environment; `sandbox --subset` runs it): hydrofabric subsetting and divide attributes such as TWI, GIUH, slope, and aspect. Entry point: `main.R`. |

Import Sandbox code by package name, for example
`from sandbox_workflow.runner import Runner`, and use relative imports inside
the package. Do not add the repository folder to `sys.path`; the editable
install from `./bootstrap.sh --sandbox` makes the package importable.

`src/python/` and the root `sandbox.py` are temporary compatibility shims for
code and environments from before the rename. Do not add code there; they will
be removed in the next release.

## Changing dependencies

Python and R dependencies are defined in `pixi.toml` and locked in `pixi.lock`.
To add, remove, or change one:

1. Edit the matching feature in `pixi.toml` (`sandbox`, `forcing`, or
   `subset`), or run, for example, `pixi add --pypi --feature sandbox <package>`.
2. Run `pixi lock`.
3. Rebuild with `./bootstrap.sh --sandbox` (or `--subset`) and run the tests and
   smoke test.
4. Commit `pixi.toml` and `pixi.lock` together.

Do not edit `pixi.lock` by hand. If it conflicts during a merge, take either
version and run `pixi lock` again. `pixi update` upgrades every package within
the limits in `pixi.toml`; use it deliberately, because it can change results.

## Pinned source versions

Every model build uses fixed source commits, so two installations of the same
NextGenSandbox commit compile the same model code. No model build follows a
moving branch.

| Component | Where the pin is recorded |
|---|---|
| ngen and the ngen-provided models (Noah-OWP-Modular, CFE, PET, SoilFreezeThaw, SoilMoistureProfiles) | `*_COMMIT` variables in `scripts/bootstrap/build_models.sh` |
| CASAM (LGAR-C), Snow17, SAC-SMA | `*_REPOSITORY` and `*_COMMIT` variables in `scripts/bootstrap/build_models.sh` |
| t-route, ngen-cal, LSTM, dHBV2, forcing tools | Git submodule commits under `extern/` |
| hfsubsetR, zonal (R subsetting) | `github_packages` in `src/sandbox_subset/install_load_libs.R` |
| Python and R environments | `pixi.lock`, generated from `pixi.toml` |

`./bootstrap.sh --models` refuses to move a model checkout that has
uncommitted changes to tracked files. Commit or save those changes first.

To update a component, change its pin, rebuild it, and rerun the
[offline example](docs/tutorial_offline.md) and
[full workflow](docs/tutorial_online.md) before committing the new pin. A
changed pin triggers a rebuild. The formulation configuration check in GitHub
Actions reads model parameter tables at the pinned Noah-OWP-Modular and CASAM
commits, so a new pin is picked up automatically.

For Python or R dependency changes, use the steps under
[Changing dependencies](#changing-dependencies). Commit `pixi.toml` and
`pixi.lock` together; the build stops when they do not match.

## Changing t-route

The build compiles `extern/t-route` directly and installs it into the Sandbox
environment, including local source edits. It does not pull, switch branches,
or create a copy under `$NGEN_DIR`. Build artifacts and Linux compiler
compatibility patches are created directly in the submodule. Do not run two
t-route builds simultaneously from the same checkout.

Test local changes with `./bootstrap.sh --troute`. To share them, commit and
push the changes in `extern/t-route`, then commit the updated submodule
pointer in NextGenSandbox. For ordinary build recovery, see
[Rebuilding](docs/install_details.md#rebuilding).
