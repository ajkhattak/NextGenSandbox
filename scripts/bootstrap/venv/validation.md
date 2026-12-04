# Environment Setup Validation

NextGenSandbox uses one environment setup workflow on local computers and
HPC systems. From the repository root:

On HPC systems, use GCC with a matching GCC-built OpenMPI stack for the routine
build. Keep optional Intel builds in a distinct settings file and
`SANDBOX_BUILD_DIR`; do not mix raw GNU compilers with Intel-backed MPI
wrappers.

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

`sandbox_activate.sh` is part of the repository and is not edited. Its defaults use
`build/` and `data/` under the repository. Site settings go in
`sandbox_settings.sh`, which it creates on first use and Git ignores.
On an HPC system, add the module commands there and place
`SANDBOX_BUILD_DIR` on project or scratch storage.

`sandbox_activate.sh`:

- locates the repository in Bash and zsh;
- loads `sandbox_settings.sh` (or the file named by `SANDBOX_SETTINGS`);
- exports the Sandbox build, data, environment, and ngen paths;
- selects loaded MPI compiler wrappers unless compilers are set in the
  settings file;
- derives `NETCDF_ROOT` from `nf-config` when available;
- activates the Sandbox environment (pixi, Conda, or Python virtual environment);
- never modifies `.bashrc`, `.bash_profile`, or `.zshrc`.

Before `./bootstrap.sh --sandbox` has run, it reports that the Python
environment does not exist. This is expected. Build it and source
`sandbox_activate.sh` again:

```bash
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

The second source activates the new environment. Verify:

```bash
./bootstrap.sh --check
command -v sandbox
```

The check should report the activation script and settings file and should resolve `sandbox` inside
`$SANDBOX_ENV/bin`. Run the check after each major installation stage and
whenever a build or workflow command fails.

For separate compiler stacks, create one settings file per stack (selected with
`SANDBOX_SETTINGS`) and give each one a distinct `SANDBOX_BUILD_DIR`, such as `build/gcc` and `build/intel`.
