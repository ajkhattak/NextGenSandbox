# Diagnostics

Start with the read-only check:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

It marks each item, and ends with a list of recommended next steps:

| Mark | Meaning |
| --- | --- |
| `[OK]` | Found, and works. |
| `[SET]` | A path is set. It may not be built yet. |
| `[WARN]` | A later step may need it. |
| `[MISSING]` | Fix it before the step that uses it. |

## Find Your Message

| Message | Go to |
| --- | --- |
| `sandbox: command not found`, `No module named 'sandbox'`, `The Sandbox environment is not loaded`, `only partly loaded`, `not fully loaded`, `mpirun was not found` | [Sandbox Environment Is Not Loaded](#sandbox-environment-is-not-loaded) |
| `Loaded an old profile copy` | [Switching From An Old sandbox_profile.sh](#switching-from-an-old-sandbox_profilesh) |
| `Not initialized: ... extern/` | [Git Submodules Not Initialized](#git-submodules-not-initialized) |
| `[PROBLEM]`, or `--all` stops | [One-Command Install Stops](#one-command-install-stops) |
| `could not install pixi` | [pixi Could Not Be Installed](#pixi-could-not-be-installed) |
| A timeout or failed connection to `conda.anaconda.org`, `pypi.org`, or `github.com` | [pixi Cannot Download Packages](#pixi-cannot-download-packages) |
| `lock file not up-to-date` | [Lock File Not Up To Date](#lock-file-not-up-to-date) |
| `platform is not supported`, or `gdal-config` not found | [Platform Not Supported By pixi.lock](#platform-not-supported-by-pixilock) |
| `Disk quota exceeded` | [pixi Disk Usage](#pixi-disk-usage) |
| `[MISSING] subset R package` | [Missing Subsetting R Packages](#missing-subsetting-r-packages) |
| `ngen executable not found`, `nwm_routing import (t-route)` missing | [ngen Or Model Build Missing](#ngen-or-model-build-missing) |
| `terminated by kill signal` | [Compiler Terminated by a Kill Signal](#compiler-terminated-by-a-kill-signal) |
| `Failed building wheel for troute.network`, or `libmpifort` not found | [Intel Compilers With OpenMPI](#intel-compilers-with-openmpi) |
| `GLIBCXX_... not found`, `CXXABI_... not found` | [Linux C++ Runtime Or Compiler Mismatch](#linux-c-runtime-or-compiler-mismatch) |
| `undefined symbol` | [Python Model Fails With `undefined symbol`](#python-model-fails-with-undefined-symbol) |
| `this computer cannot reach` | [This Computer Cannot Reach The Data](#this-computer-cannot-reach-the-data) |
| `Could not download the hydrofabric`, `Not enough free space`, `does not match its checksum` | [The Hydrofabric Download Fails](#the-hydrofabric-download-fails) |
| A `subsetting_error.txt` file | [Subsetting Failed For A Gage](#subsetting-failed-for-a-gage) |
| `Forcing generation failed` | [Forcing Download Or Network Failure](#forcing-download-or-network-failure) |

For problems with a campaign, see
[When Work Stops](launcher.md#when-work-stops). For the container, see
[Container on HPC](container_hpc.md).

## Environment

### Sandbox Environment Is Not Loaded

In every new terminal, from the repository folder:

```bash
source ./sandbox_activate.sh
```

If `sandbox` is still not found, build the environment with
`./bootstrap.sh --sandbox`.

On HPC, also run it in the shell of every interactive job (`salloc` or `srun`).
That shell can find `sandbox` but miss your modules, so `sandbox` stops with
`only partly loaded` (native) or `not fully loaded` (`--container`). If the
message returns after you load the environment, add the missing module, MPI or
Apptainer, to `sandbox_settings.sh`.

### Switching From An Old sandbox_profile.sh

Your settings now go in `sandbox_settings.sh`, and `sandbox_activate.sh` does the
rest. To move them:

1. In a new terminal, list the lines you had added or changed:

    ```bash
    source ./sandbox_profile.sh
    ./bootstrap.sh --check
    ```

2. In another new terminal, create the settings file:

    ```bash
    source ./sandbox_activate.sh
    ```

3. Paste the listed lines into `sandbox_settings.sh`, and source
   `sandbox_activate.sh` again.
4. When `./bootstrap.sh --check` shows `Activation script:` without warnings,
   delete the old file.

Also check these:

- **A second profile**, such as `sandbox_profile_intel.sh`: put its lines in
  `sandbox_settings_intel.sh`, and run
  `export SANDBOX_SETTINGS=sandbox_settings_intel.sh` before activating.
- **A launcher file** with `launcher.environment_script`: remove the setting.
- **Your `.bashrc` or `.zshrc`**: remove a line that sources
  `scripts/bootstrap/sandbox_env.sh`.
- **The check cannot list the lines**, in a shallow clone: look for `module`
  commands, `SANDBOX_BUILD_DIR`, compilers, `NETCDF_ROOT`, `BOOST_ROOT`, and
  `PIXI_HOME`.

### A Previous Environment Was Moved Aside

`Moved the previous environment to: ...` is normal after an upgrade from conda.
Rebuild what was in the old one:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --ngen --models --troute
```

When the [first run](tutorial_offline.md) works, delete the old copies:

```bash
rm -rf "$SANDBOX_BUILD_DIR"/venv/*.pre-pixi.* "$SANDBOX_BUILD_DIR"/rvenv/*.pre-pixi.*
```

## Installation

### One-Command Install Stops

- **Before building:** a prerequisite is missing. Fix each `[PROBLEM]` line, using
  the hints at the end.
- **During a step:** read the step's log,
  `$SANDBOX_BUILD_DIR/logs/bootstrap_all_<number>_<step>.log`, and find its message
  in the table above.

Then run `./bootstrap.sh --all` again. Finished steps are skipped.

If you are sure a check is wrong, build one step at a time with the
[Quick Path](install_native.md#quick-path), which does not run the checks.

### Git Submodules Not Initialized

```bash
git submodule update --init --recursive
```

### pixi Could Not Be Installed

The line before the message gives the reason:

| Message | What to do |
| --- | --- |
| `Could not download pixi` | Use a node with internet access, or set `HTTPS_PROXY`. |
| `does not match its published checksum` | Run the build again. |
| `cannot install pixi on <system>` | [Build with conda](install_details.md#build-with-conda-instead-of-pixi). |

You can also install [pixi](https://pixi.sh) yourself. If it is not on your `PATH`
or in `~/.pixi/bin`, set `PIXI_HOME` in `sandbox_settings.sh`.

### pixi Cannot Download Packages

- Build on a node with internet access, usually a login node.
- If your site uses a web proxy, set it first:

    ```bash
    export HTTPS_PROXY="http://proxy.example.org:3128"
    export HTTP_PROXY="$HTTPS_PROXY"
    ```

- If your site inspects HTTPS traffic, ask your administrators how command-line
  tools should trust its certificate.

Then run the same command again. Packages already downloaded are reused.

### Lock File Not Up To Date

`pixi.toml` and `pixi.lock` don't match.

- If you did not change the dependencies: `git checkout -- pixi.toml`
- If you did: run `pixi lock`, build again, and commit both files.

After a merge conflict in `pixi.lock`, keep either version and run `pixi lock`.

### Platform Not Supported By pixi.lock

pixi covers Linux on x86-64, and Apple Silicon Macs with macOS 14 or later. On
other computers, use conda:

```bash
SANDBOX_ENV_TOOL=conda ./bootstrap.sh --sandbox
```

### pixi Disk Usage

The Sandbox environment takes about 4.2 GB on Linux, and the downloads about as
much again. On HPC, set `SANDBOX_BUILD_DIR` in `sandbox_settings.sh` to project or
scratch storage.

To delete old downloads:

```bash
source ./sandbox_activate.sh
pixi clean cache
```

Don't delete `pixi_envs`: it holds the environments.

### Missing Subsetting R Packages

```bash
./bootstrap.sh --subset
```

On macOS, use your own R instead:

```bash
Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
```

### Subset R Packages Fail After The Environment Installs

The last R packages come from `cloud.r-project.org`, `github.com`, and
`whiteboxgeo.com`. Use a node that can reach them, then run
`./bootstrap.sh --subset` again.

If `download from 'https://api.github.com/...' failed` appears on a node that
can reach them, the connection may be too slow: R stops a download after 10
minutes. Allow more time, in seconds:

```bash
export R_DEFAULT_INTERNET_TIMEOUT=1800
./bootstrap.sh --subset
```

### Subset Build Cannot Find Conda Or Hits Home Quota

Only when you build with conda. Load your site's conda module first:

```bash
module load conda
./bootstrap.sh --subset
```

If it fills your home folder, clean `~/.conda/pkgs`, and set `SANDBOX_BUILD_DIR` to
project or scratch storage.

## Building ngen and the Models

### ngen Or Model Build Missing

```bash
./bootstrap.sh --ngen --models --troute
```

For one component, use only its option, such as `--troute`.

### MPI Compiler Variables Are Not Set

```bash
export CC="$(command -v mpicc)"
export CXX="$(command -v mpicxx)"
export FC="$(command -v mpifort)"
export F90="$FC"
./bootstrap.sh --check
```

- Use one compiler family for MPI, NetCDF, and the build. GCC with OpenMPI is the
  safest choice.
- If ngen was built with another family, rebuild:
  `./bootstrap.sh --ngen --models --troute --clean`
- Keep an Intel build in its own `SANDBOX_BUILD_DIR`.

### Compiler Terminated by a Kill Signal

The node ran out of memory. Build with one process:

```bash
export SANDBOX_BUILD_JOBS=1
./bootstrap.sh --ngen --models
```

### Intel Compilers With OpenMPI

All three commands must show the compiler and OpenMPI you loaded:

```bash
mpicc --showme:command
mpifort --showme:command
mpifort --showme:link
```

If t-route still fails, look for the first linker error above
`Failed building wheel for troute.network`. The last error only says that the
command failed.

## Running

### Test Without Running

After `sandbox --conf`, show what would run, without starting it:

```bash
sandbox --dryrun -i configs/my_project.yaml
```

### Linux C++ Runtime Or Compiler Mismatch

ngen found the C++ library of your compiler module, which is older than the one
Sandbox needs. `sandbox_activate.sh` sets the right one:

1. Open a new terminal and run `source ./sandbox_activate.sh`.
2. Remove lines that set `LD_LIBRARY_PATH` or `LD_PRELOAD` from your `.bashrc`.
3. Run `./bootstrap.sh --check`.

If you start ngen yourself, see
[Testing ngen directly on Slurm](#testing-ngen-directly-on-slurm).

### Python Model Fails With `undefined symbol`

LSTM or dHBV loaded a library from the wrong place. Look at which ones are used:

```bash
echo "$LD_PRELOAD" | tr ':' '\n'
echo "$LD_LIBRARY_PATH" | tr ':' '\n'
```

- **They show two `venv/sandbox/lib` folders:** two Sandbox installations are
  loaded. Open a new terminal, and source `sandbox_activate.sh` of the one you
  want. If the other comes back, remove it from your `.bashrc`.
- **`LD_PRELOAD` has no `libexpat.so.1`:** source `sandbox_activate.sh` again.
- **The error names another library:** add that library from `$SANDBOX_ENV/lib` to
  `LD_PRELOAD`, and [report it](https://github.com/ajkhattak/NextGenSandbox/issues).

### Testing ngen directly on Slurm

Start it with `mpirun`, also for one process:

```bash
source ./sandbox_activate.sh
mpirun -np 1 "$NGEN_DIR/cmake_build/ngen" <ngen-arguments>
```

If the command that Sandbox printed has a partition file, keep it as the last
argument.

## Preparing Data

### This Computer Cannot Reach The Data

Compute nodes usually have no internet access. Run the step on a login node, or an
interactive node with internet access.

| Step | Needs | Unless |
| --- | --- | --- |
| `--forc` | AORC forcing on Amazon S3 | `forcings.forcing_dir` names your own files |
| `--subset` | The hydrofabric on Zenodo | it is already downloaded, or `gpkg_path` is set |
| `--subset` | Lynker Spatial's data on Amazon S3 | `compute_divide_attributes` is `false` |
| `--subset` | USGS | `general.domain` is set |
| `--subset` | Your own `gpkg_path` or `dem.input_file` | it is a local file |

If the computer does have access, for example through a proxy that the check
does not know, skip the check with `SANDBOX_SKIP_NETWORK_CHECK=1`.

### The Hydrofabric Download Fails

| Message | What to do |
| --- | --- |
| `Not enough free space` | It needs 8.2 GB. Set `SANDBOX_DATA_DIR` in `sandbox_settings.sh` to a larger disk. |
| `does not match its checksum` | Run the command again. |
| `Could not download the hydrofabric` | Run `sandbox download hydrofabric` on a node with internet access. |
| `gpkg_path does not exist` | Correct the path, or remove `gpkg_path` to use the NextGenSandbox hydrofabric. |

### Subsetting Failed For A Gage

Read `<input_dir>/failed_gages/<gage_id>/subsetting_error.txt`. Common causes:

- The gage ID is wrong, or not in the hydrofabric.
- `gpkg_path` is another hydrofabric version.
- The DEM path is wrong.
- R packages are missing; see
  [Missing Subsetting R Packages](#missing-subsetting-r-packages).

If many gages wait at the metadata lookup, set `general.domain`.

### Forcing Download Or Network Failure

- Check that this computer has internet access.
- Check that AORC covers your `forcings.time` period.
- The data service may be down: try again later.
