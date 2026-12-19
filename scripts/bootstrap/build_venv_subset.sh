#!/usr/bin/env bash
set -euo pipefail

# Subsetting on macOS uses the system R installation; this script builds the
# managed R environment for Linux only. Stop before doing anything else.
if [ "$(uname -s)" = "Darwin" ]; then
  cat >&2 <<'EOF'
./bootstrap.sh --subset is not supported on macOS.

On macOS, hydrofabric subsetting uses your own R installation. To set it up:

  1. Install R, if it is not already installed (either option):
       brew install --cask r-app
       or download R from https://cran.r-project.org/bin/macosx/
     Both install CRAN's R, which downloads ready-made packages. Avoid
     `brew install r`: it compiles every package from source.
  2. Install the subsetting packages (either option):
       Terminal:  source ./sandbox_activate.sh
                  Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
       RStudio:   open src/sandbox_subset/install_load_libs.R and click Source
  3. Confirm the packages are found:
       ./bootstrap.sh --check

sandbox --subset then uses the Rscript on your PATH.
Details: "Step 4" in docs/install_details.md (macOS section).
EOF
  exit 1
fi

find_conda_exe() {
  if command -v conda >/dev/null 2>&1; then
    command -v conda
    return
  fi

  if [ -n "${CONDA_EXE:-}" ] && [ -x "$CONDA_EXE" ]; then
    printf "%s\n" "$CONDA_EXE"
    return
  fi

  cat >&2 <<'EOF'
ERROR: conda was not found in PATH, and CONDA_EXE is not set.

Load the conda module first, for example:
  module load conda

If a conda environment is already active, make sure CONDA_EXE is set:
  echo "$CONDA_EXE"
EOF
  exit 127
}

on_error() {
  local status="$?"
  cat >&2 <<EOF

Subset environment setup failed.

Common causes on HPC systems:
  - conda is provided by a module that is not loaded in this shell
  - the home-directory conda cache is full or over quota
  - a previous failed conda/mamba solve left partial packages in ~/.conda/pkgs
  - an R package dependency could not be installed or compiled

This script sets conda package and environment caches under:
  $SANDBOX_BUILD_DIR/rvenv/conda_pkgs
  $SANDBOX_BUILD_DIR/rvenv/conda_envs

If the error mentions ~/.conda/pkgs or "Disk quota exceeded", clean the user's
home conda cache or set SANDBOX_BUILD_DIR to a project/scratch location with
enough space, then rerun:
  ./bootstrap.sh --subset
EOF
  exit "$status"
}

if [ -z "${SANDBOX_BUILD_DIR:-}" ] || [ -z "${SANDBOX_DIR:-}" ]; then
  cat >&2 <<'EOF'
ERROR: SANDBOX_DIR and SANDBOX_BUILD_DIR must be set before building subset dependencies.

Run:
  source ./sandbox_activate.sh

Then rerun:
  ./bootstrap.sh --subset
EOF
  exit 2
fi

# Locked subset environment from pixi.toml and pixi.lock (Linux only), unless
# SANDBOX_ENV_TOOL selects conda.
source "${SANDBOX_DIR}/scripts/bootstrap/pixi_envs.sh"
SANDBOX_TOOL="$(sandbox_env_tool)" || exit 2
if [ "$SANDBOX_TOOL" = "pixi" ] && [ "$(uname -s)" = "Linux" ] && ! PIXI_BIN="$(find_or_install_pixi)"; then
  print_pixi_install_hint >&2
  echo "Or build with your own conda: SANDBOX_ENV_TOOL=conda ./bootstrap.sh --subset" >&2
  exit 127
fi
if [ "$(uname -s)" = "Linux" ] && [ "$SANDBOX_TOOL" = "pixi" ]; then
  echo "Building the locked subset environment with pixi: $PIXI_BIN"
  SUBSET_ENV="${SANDBOX_BUILD_DIR}/rvenv/venv_subset"
  require_inactive_conda_environment "$SUBSET_ENV"
  if ! install_pixi_environment "$PIXI_BIN" subset "$SUBSET_ENV"; then
    cat >&2 <<'EOF'

The locked subset environment could not be installed. Check the pixi messages
above, and see "pixi Cannot Download Packages" in docs/diagnostics.md.
EOF
    exit 1
  fi
  # pixi run activates the environment, including its R compiler settings.
  if ! "$PIXI_BIN" run --manifest-path "${SANDBOX_DIR}/pixi.toml" --frozen -e subset \
    Rscript "${SANDBOX_DIR}/src/sandbox_subset/install_load_libs.R" --install; then
    cat >&2 <<'EOF'

The subset environment is installed, but its remaining R packages could not be
installed. This step downloads whitebox from CRAN, hfsubsetR and zonal from
GitHub, and the WhiteboxTools program, so it needs network access to
cloud.r-project.org, github.com and whiteboxgeo.com. Fix the error above,
then rerun:
  ./bootstrap.sh --subset
The locked environment is reused; only the missing R packages are installed.
EOF
    exit 1
  fi
  echo "Environment setup complete."
  exit 0
fi

trap on_error ERR

CONDA_EXE_PATH="$(find_conda_exe)"


export CONDA_NO_PLUGINS=true
# Disabling plugins also disables Conda's libmamba solver plugin. Use Conda's
# built-in solver for bootstrap operations; the subset environment itself is
# solved with the standalone mamba executable below.
export CONDA_SOLVER=classic
export CONDARC="${SANDBOX_CONDARC:-$SANDBOX_BUILD_DIR/condarc}"

mkdir -p "$(dirname "$CONDARC")"
touch "$CONDARC"
mkdir -p "${SANDBOX_BUILD_DIR}/rvenv/conda_envs"
mkdir -p "${SANDBOX_BUILD_DIR}/rvenv/conda_pkgs"

export CONDA_ENVS_PATH="${SANDBOX_BUILD_DIR}/rvenv/conda_envs"
export CONDA_PKGS_DIRS="${SANDBOX_BUILD_DIR}/rvenv/conda_pkgs"
export MAMBA_ROOT_PREFIX="${SANDBOX_BUILD_DIR}/rvenv/mamba_root"

eval "$("$CONDA_EXE_PATH" shell.bash hook)"

conda config --file "$CONDARC" --remove-key channels >/dev/null 2>&1 || true
conda config --file "$CONDARC" --remove-key envs_dirs >/dev/null 2>&1 || true
conda config --file "$CONDARC" --remove-key pkgs_dirs >/dev/null 2>&1 || true
conda config --file "$CONDARC" --append channels conda-forge
conda config --file "$CONDARC" --append channels defaults
conda config --file "$CONDARC" --set channel_priority strict
conda config --file "$CONDARC" --set env_prompt '({name})'
conda config --file "$CONDARC" --set safety_checks disabled
conda config --file "$CONDARC" --append envs_dirs "${SANDBOX_BUILD_DIR}/rvenv/conda_envs"
conda config --file "$CONDARC" --append pkgs_dirs "${SANDBOX_BUILD_DIR}/rvenv/conda_pkgs"

echo "Subset conda envs : ${CONDA_ENVS_PATH}"
echo "Subset conda pkgs : ${CONDA_PKGS_DIRS}"
echo "Subset condarc    : ${CONDARC}"

if [ ! -d "${SANDBOX_BUILD_DIR}/rvenv/mamba" ]; then
  conda create -y -p "${SANDBOX_BUILD_DIR}/rvenv/mamba" -c conda-forge mamba
fi

eval "$("${SANDBOX_BUILD_DIR}/rvenv/mamba/bin/mamba" shell hook --shell bash)"
set +u; mamba activate "${SANDBOX_BUILD_DIR}/rvenv/mamba"; set -u

SUBSET_ENV="${SANDBOX_BUILD_DIR}/rvenv/venv_subset"
SUBSET_RSCRIPT="${SUBSET_ENV}/bin/Rscript"
# A pixi build leaves a link here; build a separate conda environment instead.
# Only the link is removed; the pixi environment stays in pixi_envs.
if [ -L "$SUBSET_ENV" ]; then
  echo "Replacing the link to the pixi subset environment with a conda environment: $SUBSET_ENV"
  rm "$SUBSET_ENV"
fi
CONDA_SUBDIR="$(conda info | awk -F: '/platform/{gsub(/^[ \t]+|[ \t]+$/, "", $2); print $2; exit}')"
LOCKFILE="${SANDBOX_DIR}/scripts/bootstrap/conda/venv_subset.${CONDA_SUBDIR}.lock"
GENERATE_LOCKFILE=false

lockfile_matches_platform() {
  local lockfile="$1"
  grep -q "^# platform: ${CONDA_SUBDIR}$" "$lockfile"
}

if [ -d "$SUBSET_ENV" ] && [ ! -x "$SUBSET_RSCRIPT" ]; then
  cat >&2 <<EOF
ERROR: Existing subset environment is incomplete: $SUBSET_ENV

The directory exists, but Rscript was not found at:
  $SUBSET_RSCRIPT

This usually happens after a failed conda/mamba solve or a disk-quota
interruption. Remove the incomplete subset environment and rerun:

  conda env remove -p "$SUBSET_ENV"
  ./bootstrap.sh --subset

If conda cannot remove it, delete only this incomplete build artifact:
  rm -rf "$SUBSET_ENV"
EOF
  exit 3
fi

if [ ! -x "$SUBSET_RSCRIPT" ]; then
  # Use lockfile if available (fast), otherwise solve from YAML (slow, first time)
  if [ -f "$LOCKFILE" ]; then
    if ! lockfile_matches_platform "$LOCKFILE"; then
      echo "ERROR: Subset lockfile does not match platform ${CONDA_SUBDIR}: $LOCKFILE" >&2
      exit 4
    fi
    echo "Using lockfile for ${CONDA_SUBDIR} — skipping solver"
    conda create -y -p "$SUBSET_ENV" --file "$LOCKFILE"
  else
    echo "No lockfile found — solving from YAML (this will be slow once)"
    mamba env create -y -p "$SUBSET_ENV" \
      -f "${SANDBOX_DIR}/scripts/bootstrap/conda/venv_subset.yaml"
    GENERATE_LOCKFILE=true
  fi
fi

# hfsubsetR depends on nhdplusTools -> hydroloom -> RANN. Install the Conda
# binary instead of compiling CRAN RANN with the environment's newer C++
# compiler. This also updates environments created from an older lockfile.
if ! "$SUBSET_RSCRIPT" -e \
  'quit(status = if (requireNamespace("RANN", quietly = TRUE)) 0 else 1)' \
  >/dev/null 2>&1; then
  echo "Installing binary RANN dependency for hfsubsetR..."
  "${SANDBOX_BUILD_DIR}/rvenv/mamba/bin/mamba" install -y \
    -p "$SUBSET_ENV" --override-channels -c conda-forge r-rann
fi

if [ "$GENERATE_LOCKFILE" = true ]; then
  # Capture the final Conda environment after required binary repairs.
  conda list -p "$SUBSET_ENV" --explicit > "$LOCKFILE"
fi

set +u; mamba activate "$SUBSET_ENV"; set -u

"$SUBSET_RSCRIPT" "${SANDBOX_DIR}/src/sandbox_subset/install_load_libs.R" --install
echo "Environment setup complete."
