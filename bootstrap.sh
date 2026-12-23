#!/usr/bin/env bash
#USAGE: ./bootstrap.sh --all
#       ./bootstrap.sh --check --sandbox --subset --ngen --models --troute

set -e
#set -x

BUILD_ALL=OFF
BUILD_CONTAINER=OFF
RUN_CHECK=OFF
BUILD_SANDBOX=OFF
BUILD_SUBSET=OFF
BUILD_NGEN=OFF
BUILD_MODELS=OFF
BUILD_TROUTE=OFF
BUILD_CLEAN=false
BUILD_REBUILD=false
# Steps that --all leaves out (--skip), space-separated.
SKIP_STEPS=""

COLOR_RESET=""
COLOR_GREEN=""
COLOR_YELLOW=""
COLOR_RED=""
COLOR_CYAN=""
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-}" != "dumb" ]; then
    COLOR_RESET=$'\033[0m'
    COLOR_GREEN=$'\033[32m'
    COLOR_YELLOW=$'\033[33m'
    COLOR_RED=$'\033[31m'
    COLOR_CYAN=$'\033[36m'
fi

RECOMMENDED_NEXT_STEPS=()

# Shared pixi discovery (find_pixi) used by --check and the build scripts.
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/bootstrap/pixi_envs.sh"

usage() {
    cat <<'EOF'
Usage:
  ./bootstrap.sh [OPTIONS]

Site settings, such as HPC modules, go in sandbox_settings.sh, which
sandbox_activate.sh creates on first use.

First-time install with one command:
  source ./sandbox_activate.sh
  ./bootstrap.sh --all
  source ./sandbox_activate.sh

The same, one step at a time:
  source ./sandbox_activate.sh
  ./bootstrap.sh --check
  ./bootstrap.sh --sandbox
  source ./sandbox_activate.sh
  ./bootstrap.sh --subset
  ./bootstrap.sh --ngen --models --troute
  ./bootstrap.sh --check

Options:
  --container Prepare host tools for Apptainer or SingularityCE; no Python or
              native model build. Then source ./sandbox_activate.sh again
  --all       Check the compilers, libraries, and tools the build needs, then
              build everything in order (--sandbox, --subset, --ngen,
              --models, --troute). Stops at the first problem; run it again
              to continue from there. Use alone, or with --skip, --rebuild,
              or --clean
  --skip STEP With --all: leave out one step (sandbox, subset, ngen,
              models, or troute). Repeat it, or list steps with commas:
              --skip subset,troute. Build a skipped step later with
              ./bootstrap.sh --STEP
  --check     Read-only diagnostic check
  --sandbox   Build Sandbox Python and forcing environments
  --subset    Build/install R subsetting dependencies
  --ngen      Build ngen
  --models    Build model libraries
  --troute    Build/install t-route
  --rebuild   Build the requested components even when they are up to date
  --clean     Delete build folders where supported, then rebuild
  -h, --help  Show this help message

Components that are already up to date are skipped: ngen, each model, and
t-route are rebuilt only when their pinned commit, the compilers, or (for
t-route) local source edits changed; pixi environments are checked against
pixi.lock; conda environments against their environment files.
EOF
}

# The steps of --all, in order.
readonly ALL_STEPS="sandbox subset ngen models troute"

# Add the steps named by --skip (a step, or steps separated by commas).
add_skip_steps() {
    local step
    if [ -z "$1" ]; then
        echo "--skip needs a step: sandbox, subset, ngen, models, or troute."
        exit 1
    fi
    for step in $(printf '%s' "$1" | tr ',' ' '); do
        case " $ALL_STEPS " in
            *" $step "*) ;;
            *)
                echo "--skip $step: unknown step. Steps: sandbox, subset, ngen, models, troute."
                exit 1
                ;;
        esac
        case " $SKIP_STEPS " in
            *" $step "*) ;;
            *) SKIP_STEPS="${SKIP_STEPS:+$SKIP_STEPS }$step" ;;
        esac
    done
}

# Parse args
while [ $# -gt 0 ]; do
    arg="$1"
    case $arg in
      -h|--help) usage; exit 0 ;;
      --all)     BUILD_ALL=ON ;;
      --container) BUILD_CONTAINER=ON ;;
      --check)   RUN_CHECK=ON ;;
      --sandbox) BUILD_SANDBOX=ON ;;
      --subset)  BUILD_SUBSET=ON ;;
      --ngen)    BUILD_NGEN=ON ;;
      --models)  BUILD_MODELS=ON ;;
      --troute)  BUILD_TROUTE=ON ;;
      --clean)   BUILD_CLEAN=true ;;
      --rebuild) BUILD_REBUILD=true ;;
      --skip)    add_skip_steps "${2:-}"; [ $# -gt 1 ] && shift ;;
      --skip=*)  add_skip_steps "${arg#--skip=}" ;;
      *) echo "Unknown option: $arg"; exit 1 ;;
  esac
  shift
done

if [ "$BUILD_ALL" = "ON" ]; then
    for option in "$BUILD_CONTAINER" "$RUN_CHECK" "$BUILD_SANDBOX" "$BUILD_SUBSET" "$BUILD_NGEN" "$BUILD_MODELS" "$BUILD_TROUTE"; do
        if [ "$option" = "ON" ]; then
            echo "--all builds every component in order; use it alone, or with --skip, --rebuild, or --clean."
            exit 1
        fi
    done
elif [ -n "$SKIP_STEPS" ]; then
    echo "--skip works with --all only. To build some steps, name them instead, for example:"
    echo "  ./bootstrap.sh --ngen --models --troute"
    exit 1
fi

echo "========================================="
echo "Configuration:"
echo "  ALL      : $BUILD_ALL"
echo "  CONTAINER: $BUILD_CONTAINER"
echo "  CHECK    : $RUN_CHECK"
echo "  SANDBOX  : $BUILD_SANDBOX"
echo "  SUBSET   : $BUILD_SUBSET"
echo "  NGEN     : $BUILD_NGEN"
echo "  MODELS   : $BUILD_MODELS"
echo "  TROUTE   : $BUILD_TROUTE"
if [ -n "$SKIP_STEPS" ]; then
    echo "  SKIP     : $SKIP_STEPS"
fi
echo "========================================="

# --subset is Linux-only (macOS uses the system R). Stop before any step runs,
# so a combined request does not fail partway through a long build.
if [ "$BUILD_SUBSET" = "ON" ] && [ "$(uname -s)" = "Darwin" ]; then
    echo ""
    "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/bootstrap/build_venv_subset.sh" || true
    if [ "$RUN_CHECK" = "ON" ] || [ "$BUILD_SANDBOX" = "ON" ] || [ "$BUILD_NGEN" = "ON" ] \
        || [ "$BUILD_MODELS" = "ON" ] || [ "$BUILD_TROUTE" = "ON" ]; then
        echo "" >&2
        echo "No steps were run. Rerun the other options without --subset." >&2
    fi
    exit 1
fi

status_ok() {
    printf "  %b%-9s%b %s\n" "$COLOR_GREEN" "[OK]" "$COLOR_RESET" "$1"
}

status_set() {
    printf "  %b%-9s%b %s\n" "$COLOR_CYAN" "[SET]" "$COLOR_RESET" "$1"
}

status_warn() {
    printf "  %b%-9s%b %s\n" "$COLOR_YELLOW" "[WARN]" "$COLOR_RESET" "$1"
}

status_fail() {
    printf "  %b%-9s%b %s\n" "$COLOR_RED" "[MISSING]" "$COLOR_RESET" "$1"
}

add_recommendation() {
    local recommendation="$1"
    local existing

    for existing in "${RECOMMENDED_NEXT_STEPS[@]}"; do
        if [ "$existing" = "$recommendation" ]; then
            return
        fi
    done
    RECOMMENDED_NEXT_STEPS+=("$recommendation")
}

recommendation_priority() {
    case "$1" in
        *"SANDBOX_ENV_TOOL"*) echo 5 ;;
        *"sandbox_activate.sh"*|*"sandbox_settings.sh"*) echo 10 ;;
        *"Install pixi"*) echo 15 ;;
        *"--sandbox"*) echo 20 ;;
        *"conda activate"*|*"bin/activate"*) echo 25 ;;
        *"--subset"*|*"Install R packages"*|*"Install R and"*) echo 30 ;;
        *"Set MPI compiler wrappers"*) echo 35 ;;
        *"--ngen"*) echo 40 ;;
        *"--models"*) echo 50 ;;
        *"--troute"*) echo 60 ;;
        *"submodule"*) echo 70 ;;
        *) echo 80 ;;
    esac
}

print_recommended_next_steps() {
    local index=1
    local recommendation
    local recommendation_order
    local priority

    echo "Recommended Next Steps"
    echo "======================"
    if [ "${#RECOMMENDED_NEXT_STEPS[@]}" -eq 0 ]; then
        status_ok "No action required."
        return
    fi

    for priority in 5 10 15 20 25 30 35 40 50 60 70 80; do
        for recommendation in "${RECOMMENDED_NEXT_STEPS[@]}"; do
            recommendation_order="$(recommendation_priority "$recommendation")"
            if [ "$recommendation_order" -eq "$priority" ]; then
                printf "  %d. %s\n" "$index" "$recommendation"
                index=$((index + 1))
            fi
        done
    done
}

check_command() {
    local cmd="$1"
    local label="$2"

    if command -v "$cmd" >/dev/null 2>&1; then
        status_ok "$label: $(command -v "$cmd")"
        return 0
    fi

    status_fail "$label: command '$cmd' not found"
    return 1
}

check_dir() {
    local path="$1"
    local label="$2"

    if [ -d "$path" ]; then
        if [ -w "$path" ]; then
            status_ok "$label: $path"
        else
            status_warn "$label exists but is not writable: $path"
        fi
    else
        status_fail "$label does not exist yet: $path"
    fi
}

check_file() {
    local path="$1"
    local label="$2"

    if [ -f "$path" ]; then
        status_ok "$label: $path"
    else
        status_fail "$label not found: $path"
    fi
}

show_path_value() {
    local var="$1"
    local value="$2"

    if [ -n "${!var:-}" ]; then
        status_set "$var: $value"
    else
        status_warn "$var is not set in the current shell; using default: $value"
    fi
}

check_expected_dir() {
    local path="$1"
    local label="$2"
    local setup_hint="$3"

    if [ -d "$path" ]; then
        if [ -w "$path" ]; then
            status_ok "$label exists: $path"
        else
            status_warn "$label exists but is not writable: $path"
        fi
    else
        status_warn "$label does not exist yet: $path"
        if [ -n "$setup_hint" ]; then
            echo "           Run: $setup_hint"
            add_recommendation "Run: $setup_hint"
        fi
    fi
}

mpi_wrapper_backend() {
    local wrapper="$1"
    local backend=""

    if backend=$("$wrapper" --showme:command 2>/dev/null) && [ -n "$backend" ]; then
        printf "%s\n" "$backend"
        return
    fi

    if backend=$("$wrapper" -show 2>/dev/null) && [ -n "$backend" ]; then
        printf "%s\n" "${backend%% *}"
        return
    fi

    printf "%s\n" "<unable to determine>"
}

check_compiler_variable() {
    local variable="$1"
    local recommended_wrapper="$2"
    local value="${!variable:-}"

    if [ -z "$value" ]; then
        status_warn "$variable is not set; recommended for MPI builds: $recommended_wrapper"
        return 1
    fi

    if command -v "$value" >/dev/null 2>&1; then
        status_ok "$variable: $value -> $(command -v "$value")"
        return 0
    fi

    status_fail "$variable points to a command that is not available: $value"
    return 1
}

cmake_cache_value() {
    local cache_file="$1"
    local key="$2"

    sed -n "s/^${key}:[^=]*=//p" "$cache_file" | head -n 1
}

compiler_family() {
    local command_text="$1"
    local executable="${command_text%% *}"
    local name="${executable##*/}"

    case "$name" in
        mpicc|mpicxx|mpic++|mpifort|mpif90)
            compiler_family "$(mpi_wrapper_backend "$executable")"
            ;;
        clang++*) printf "%s\n" "clang++" ;;
        clang*) printf "%s\n" "clang" ;;
        g++*|c++*) printf "%s\n" "g++" ;;
        gcc*) printf "%s\n" "gcc" ;;
        gfortran*) printf "%s\n" "gfortran" ;;
        *) printf "%s\n" "$name" ;;
    esac
}

check_compiler_matches_mpi() {
    local variable="$1"
    local wrapper_backend="$2"
    local value="${!variable:-}"

    if [ -z "$value" ] || [ -z "$wrapper_backend" ] \
        || [ "$wrapper_backend" = "<unable to determine>" ]; then
        return 0
    fi

    if [ "$(compiler_family "$value")" != "$(compiler_family "$wrapper_backend")" ]; then
        status_warn "$variable uses $(compiler_family "$value"), but its MPI wrapper uses $(compiler_family "$wrapper_backend")"
        return 1
    fi

    return 0
}

check_python_import() {
    local python_bin="$1"
    local module="$2"
    local label="$3"
    local setup_hint="${4:-./bootstrap.sh --sandbox}"

    if [ ! -x "$python_bin" ]; then
        status_fail "$label: sandbox Python not found"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
        return
    fi

    if "$python_bin" -c "import $module" >/dev/null 2>&1; then
        status_ok "$label"
    else
        status_fail "$label"
        add_recommendation "Run: $setup_hint"
    fi
}

check_aiohttp_version() {
    local python_bin="$1"
    local result
    local status

    if [ ! -x "$python_bin" ]; then
        status_fail "aiohttp version: sandbox Python not found"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
        return
    fi

    set +e
    result=$("$python_bin" - <<'PY'
import importlib.metadata as md
import sys

try:
    version = md.version("aiohttp")
except md.PackageNotFoundError:
    print("MISSING aiohttp not installed")
    sys.exit(1)

major, minor, *_ = version.split(".")
if (int(major), int(minor)) >= (3, 14):
    print(f"WARN aiohttp {version}; expected <3.14 for hydrotools NWIS cache compatibility")
    sys.exit(2)

print(f"OK aiohttp {version}")
PY
)
    status="$?"
    set -e

    case "$status" in
        0) status_ok "${result#OK }" ;;
        2)
            status_warn "${result#WARN }"
            add_recommendation "Run: ./bootstrap.sh --sandbox"
            ;;
        *)
            status_fail "${result#MISSING }"
            add_recommendation "Run: ./bootstrap.sh --sandbox"
            ;;
    esac
}

check_r_package() {
    local rscript_bin="$1"
    local package="$2"
    local label="${3:-R}"

    if [ ! -x "$rscript_bin" ]; then
        return
    fi

    if "$rscript_bin" -e "quit(status = ifelse(requireNamespace('$package', quietly = TRUE), 0, 1))" >/dev/null 2>&1; then
        status_ok "$label package '$package'"
    else
        status_fail "$label package '$package'"
        R_PACKAGE_CHECK_FAILED=1
    fi
}

show_old_profile_changes() {
    # List the lines a user added or changed in a copy of the old
    # configs/sandbox_profile.sh template, by comparing the copy with the
    # template version in Git history that it differs from least.
    local copy="$1" repo="$2" commit best_commit="" best_count="" count template best lines
    OLD_PROFILE_UNCHANGED=0
    if ! command -v git >/dev/null 2>&1 || ! git -C "$repo" rev-parse --git-dir >/dev/null 2>&1; then
        echo "           This folder is not a Git clone (or Git is not installed), so your"
        echo "           changes cannot be listed."
        echo "           Move the lines you added or changed yourself: module loads and any"
        echo "           SANDBOX_BUILD_DIR, CC, CXX, FC, NETCDF_ROOT, BOOST_ROOT or PIXI_HOME"
        echo "           settings."
        return 0
    fi
    template="$(mktemp)" || return 0
    best="$(mktemp)" || { rm -f "$template"; return 0; }
    for commit in $(git -C "$repo" log --format=%h -- configs/sandbox_profile.sh 2>/dev/null); do
        git -C "$repo" show "$commit:configs/sandbox_profile.sh" >"$template" 2>/dev/null || continue
        count="$(diff -b "$template" "$copy" | grep -c '^[<>]' || true)"
        if [ -z "$best_count" ] || [ "$count" -lt "$best_count" ]; then
            best_count="$count"
            best_commit="$commit"
            cp "$template" "$best"
        fi
        if [ "$count" -eq 0 ]; then
            break
        fi
    done
    if [ -z "$best_commit" ]; then
        echo "           The old template is not in this clone's Git history (for example, a"
        echo "           shallow clone), so your changes cannot be listed. Move the lines you"
        echo "           added or changed yourself: module loads and any SANDBOX_BUILD_DIR, CC,"
        echo "           CXX, FC, NETCDF_ROOT, BOOST_ROOT or PIXI_HOME settings."
    elif [ "$best_count" -eq 0 ]; then
        OLD_PROFILE_UNCHANGED=1
        echo "           This copy is the unchanged template from commit $best_commit, so there is"
        echo "           nothing to move. Delete it."
    else
        lines="$(diff -b "$best" "$copy" | sed -n 's/^> //p' | grep -v -e '^[[:space:]]*$' -e '^[[:space:]]*#' || true)"
        if [ -n "$lines" ]; then
            echo "           Lines you added or changed (compared with the template from commit"
            echo "           $best_commit). Move these into sandbox_settings.sh:"
            printf '%s\n' "$lines" | head -n 40 | sed 's/^/             /'
            if [ "$(printf '%s\n' "$lines" | wc -l)" -gt 40 ]; then
                echo "             ... (more lines; see the full comparison below)"
            fi
        else
            echo "           You only changed comments or removed lines from the template (commit"
            echo "           $best_commit); there are no settings to move."
        fi
        echo "           Full comparison:"
        echo "             git show $best_commit:configs/sandbox_profile.sh | diff - $copy"
    fi
    rm -f "$template" "$best"
}

run_check() {
    local script_dir
    local sandbox_dir
    local sandbox_build_dir
    local sandbox_data_dir
    local sandbox_condarc
    local ngen_dir
    local sandbox_env
    local forcing_env
    local subset_env
    local active_env=""
    local expected_env=""
    local activate_command=""
    local os_name
    local R_PACKAGE_CHECK_FAILED=0

    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    sandbox_dir="${SANDBOX_DIR:-$script_dir}"
    sandbox_build_dir="${SANDBOX_BUILD_DIR:-$sandbox_dir/build}"
    sandbox_data_dir="${SANDBOX_DATA_DIR:-$sandbox_dir/data}"
    sandbox_condarc="${SANDBOX_CONDARC:-$sandbox_build_dir/condarc}"
    ngen_dir="${NGEN_DIR:-$sandbox_build_dir/ngen}"
    sandbox_env="${SANDBOX_ENV:-$sandbox_build_dir/venv/sandbox}"
    forcing_env="${FORCING_ENV:-$sandbox_build_dir/venv/forcing}"
    subset_env="$sandbox_build_dir/rvenv/venv_subset"
    os_name="$(uname -s)"

    echo ""
    echo "Bootstrap Check"
    echo "==============="
    echo "This check is read-only; it does not install packages or create directories."
    echo ""

    echo "Configured Paths"
    if [ "$sandbox_dir" != "$script_dir" ]; then
        status_warn "SANDBOX_DIR points to a different repository: $sandbox_dir"
        echo "           Current repository: $script_dir"
        add_recommendation "Load the environment for this repository: source ./sandbox_activate.sh"
    fi
    show_path_value "SANDBOX_DIR" "$sandbox_dir"
    show_path_value "SANDBOX_BUILD_DIR" "$sandbox_build_dir"
    show_path_value "SANDBOX_DATA_DIR" "$sandbox_data_dir"
    show_path_value "SANDBOX_CONDARC" "$sandbox_condarc"
    show_path_value "NGEN_DIR" "$ngen_dir"
    echo "           [SET] means the path is configured, not that the component is built."
    echo ""

    echo "Path Availability"
    check_dir "$sandbox_dir" "SANDBOX_DIR"
    check_expected_dir "$sandbox_build_dir" "SANDBOX_BUILD_DIR" "./bootstrap.sh --sandbox"
    check_expected_dir "$sandbox_data_dir" "SANDBOX_DATA_DIR" "./bootstrap.sh --sandbox"
    if [ -f "$sandbox_condarc" ]; then
        status_ok "SANDBOX_CONDARC exists: $sandbox_condarc"
    else
        status_warn "SANDBOX_CONDARC does not exist yet: $sandbox_condarc"
        echo "           It will be created by: ./bootstrap.sh --sandbox"
    fi
    check_expected_dir "$ngen_dir" "NGEN_DIR build root" "./bootstrap.sh --ngen"
    echo ""

    echo "Environment Setup"
    local repo_profile="$script_dir/sandbox_activate.sh"
    if [ -n "${SANDBOX_PROFILE:-}" ] && [ -r "$SANDBOX_PROFILE" ]; then
        if [ "$(cd "$(dirname "$SANDBOX_PROFILE")" && pwd -P)/$(basename "$SANDBOX_PROFILE")" = "$repo_profile" ]; then
            status_ok "Activation script: $SANDBOX_PROFILE"
        else
            status_warn "Loaded an old profile copy: $SANDBOX_PROFILE"
            echo "           Copies made from the old configs/sandbox_profile.sh template no longer"
            echo "           receive updates. To switch, run: source ./sandbox_activate.sh (it"
            echo "           creates sandbox_settings.sh), move only the lines you added or changed"
            echo "           into sandbox_settings.sh, then delete the old copy. See \"Switching"
            echo "           From An Old sandbox_profile.sh\" in docs/diagnostics.md."
            show_old_profile_changes "$SANDBOX_PROFILE" "$script_dir"
            if [ "$OLD_PROFILE_UNCHANGED" -eq 1 ]; then
                add_recommendation "Delete your unchanged old profile copy ($SANDBOX_PROFILE) and use: source ./sandbox_activate.sh"
            else
                add_recommendation "Switch from your old profile copy: source ./sandbox_activate.sh, move the lines listed under Environment Setup into sandbox_settings.sh, then delete the copy (docs/diagnostics.md)"
            fi
        fi
        if [ -n "${SANDBOX_SETTINGS:-}" ] && [ -r "$SANDBOX_SETTINGS" ]; then
            status_ok "Settings file: $SANDBOX_SETTINGS"
        else
            status_warn "No settings file is loaded; defaults are used"
            echo "           Site settings such as HPC modules go in sandbox_settings.sh."
        fi
    else
        status_warn "The Sandbox environment is not loaded"
        echo "           Load it: source ./sandbox_activate.sh"
        echo "           Site settings such as HPC modules go in sandbox_settings.sh."
        add_recommendation "Load the Sandbox environment: source ./sandbox_activate.sh"
    fi

    for var in SANDBOX_DIR SANDBOX_BUILD_DIR SANDBOX_DATA_DIR SANDBOX_ENV FORCING_ENV NGEN_DIR; do
        if [ -n "${!var:-}" ]; then
            status_ok "$var is set: ${!var}"
        else
            status_warn "$var is not set in the current shell"
            add_recommendation "Load the Sandbox environment: source ./sandbox_activate.sh"
        fi
    done
    echo ""

    echo "System Tools"
    check_command git "git"
    local pixi_bin=""
    local env_tool=""
    if env_tool="$(sandbox_env_tool 2>/dev/null)"; then
        status_ok "Environment build tool: $env_tool (SANDBOX_ENV_TOOL=${SANDBOX_ENV_TOOL:-auto})"
    else
        status_fail "SANDBOX_ENV_TOOL=${SANDBOX_ENV_TOOL:-} is not supported; use auto, pixi, or conda"
        add_recommendation "Set SANDBOX_ENV_TOOL to auto, pixi, or conda in sandbox_settings.sh, or remove it"
    fi
    if pixi_bin="$(find_pixi)"; then
        status_ok "pixi: $pixi_bin ($("$pixi_bin" --version 2>/dev/null || echo "version unknown"))"
    elif [ "$env_tool" = "pixi" ]; then
        if pixi_lock_covers_this_computer; then
            status_ok "pixi: not installed yet; ./bootstrap.sh --sandbox installs pixi $SANDBOX_PIXI_VERSION into $(sandbox_pixi_dir)"
        else
            status_fail "pixi not found, and Sandbox cannot install it on $(uname -s) $(uname -m)"
            add_recommendation "Build with conda instead: set SANDBOX_ENV_TOOL=conda in sandbox_settings.sh"
        fi
    fi
    if ! pixi_lock_covers_this_computer; then
        if [ "$env_tool" = "conda" ] && [ "${SANDBOX_ENV_TOOL:-auto}" != "conda" ]; then
            status_warn "pixi.lock has no environments for this computer; environments will be built with conda"
        elif [ "$env_tool" = "pixi" ] && [ -n "$pixi_bin" ]; then
            status_warn "pixi.lock has no environments for this computer; the locked pixi install may fail (SANDBOX_ENV_TOOL=pixi)"
            add_recommendation "Unless you added this computer to pixi.lock, build with conda: remove SANDBOX_ENV_TOOL=pixi or set it to conda"
        fi
    fi
    if [ "$env_tool" = "conda" ]; then
        if command -v conda >/dev/null 2>&1; then
            status_ok "conda: $(command -v conda)"
        elif [ -n "${CONDA_EXE:-}" ] && [ -x "$CONDA_EXE" ]; then
            status_ok "conda: $CONDA_EXE (from CONDA_EXE)"
        else
            status_fail "conda not found; building without pixi requires conda"
            add_recommendation "Load or install conda (for example Miniforge), or unset SANDBOX_ENV_TOOL to use pixi"
        fi
        if command -v mamba >/dev/null 2>&1; then
            status_ok "mamba: $(command -v mamba)"
        else
            status_warn "mamba not found; conda solves the environments, which is slower"
        fi
    fi
    if [ -f "${SANDBOX_ENV:-}/pyvenv.cfg" ] && [ ! -d "${SANDBOX_ENV:-}/conda-meta" ]; then
        status_warn "The Sandbox environment was built with Python venv, which is no longer supported"
        echo "           Rebuild it with pixi or conda: ./bootstrap.sh --sandbox"
        add_recommendation "Rebuild the Sandbox environment with pixi or conda: ./bootstrap.sh --sandbox"
    fi
    if command -v Rscript >/dev/null 2>&1; then
        status_ok "Rscript: $(command -v Rscript)"
    else
        if [ "$(uname -s)" = "Darwin" ]; then
            status_warn "Rscript not found in PATH; subsetting on macOS needs the system R"
        else
            status_warn "Rscript not found in PATH; this is OK on Linux, where --subset builds its own R environment"
        fi
    fi
    echo ""

    echo "Build Toolchain"
    if ! check_command cmake "cmake"; then
        add_recommendation "Install or load CMake in sandbox_settings.sh"
    fi
    if command -v nf-config >/dev/null 2>&1; then
        status_ok "NetCDF Fortran config: $(command -v nf-config)"
    else
        status_fail "NetCDF Fortran config 'nf-config' not found"
        add_recommendation "Load NetCDF Fortran in sandbox_settings.sh"
    fi
    if [ -n "${NETCDF_ROOT:-}" ]; then
        if [ -d "$NETCDF_ROOT" ]; then
            status_ok "NETCDF_ROOT: $NETCDF_ROOT"
        else
            status_fail "NETCDF_ROOT does not exist: $NETCDF_ROOT"
            add_recommendation "Set a valid NETCDF_ROOT in sandbox_settings.sh"
        fi
    else
        status_fail "NETCDF_ROOT is not set"
        add_recommendation "Set NETCDF_ROOT in sandbox_settings.sh"
    fi

    local mpi_c=""
    local mpi_cxx=""
    local mpi_fortran=""
    local mpi_c_backend=""
    local mpi_cxx_backend=""
    local mpi_fortran_backend=""
    mpi_c="$(command -v mpicc 2>/dev/null || true)"
    mpi_cxx="$(command -v mpicxx 2>/dev/null || command -v mpic++ 2>/dev/null || true)"
    mpi_fortran="$(command -v mpifort 2>/dev/null || command -v mpif90 2>/dev/null || true)"

    if [ -n "$mpi_c" ]; then
        mpi_c_backend="$(mpi_wrapper_backend "$mpi_c")"
        status_ok "MPI C wrapper: $mpi_c -> $mpi_c_backend"
    else
        status_fail "MPI C wrapper 'mpicc' not found"
    fi
    if [ -n "$mpi_cxx" ]; then
        mpi_cxx_backend="$(mpi_wrapper_backend "$mpi_cxx")"
        status_ok "MPI C++ wrapper: $mpi_cxx -> $mpi_cxx_backend"
    else
        status_fail "MPI C++ wrapper 'mpicxx' or 'mpic++' not found"
    fi
    if [ -n "$mpi_fortran" ]; then
        mpi_fortran_backend="$(mpi_wrapper_backend "$mpi_fortran")"
        status_ok "MPI Fortran wrapper: $mpi_fortran -> $mpi_fortran_backend"
    else
        status_fail "MPI Fortran wrapper 'mpifort' or 'mpif90' not found"
    fi

    local compiler_settings_ok=1
    check_compiler_variable "CC" "${mpi_c:-mpicc}" || compiler_settings_ok=0
    check_compiler_variable "CXX" "${mpi_cxx:-mpicxx}" || compiler_settings_ok=0
    check_compiler_variable "FC" "${mpi_fortran:-mpifort}" || compiler_settings_ok=0
    if [ -n "${F90:-}" ]; then
        check_compiler_variable "F90" "\$FC" || compiler_settings_ok=0
    else
        status_warn "F90 is not set; recommended: export F90=\"\$FC\""
        compiler_settings_ok=0
    fi
    check_compiler_matches_mpi "CC" "$mpi_c_backend" || compiler_settings_ok=0
    check_compiler_matches_mpi "CXX" "$mpi_cxx_backend" || compiler_settings_ok=0
    check_compiler_matches_mpi "FC" "$mpi_fortran_backend" || compiler_settings_ok=0
    if [ "$compiler_settings_ok" -eq 0 ]; then
        echo "           Before building ngen/models, set:"
        echo "             export CC=\"${mpi_c:-\$(command -v mpicc)}\""
        echo "             export CXX=\"${mpi_cxx:-\$(command -v mpicxx)}\""
        echo "             export FC=\"${mpi_fortran:-\$(command -v mpifort)}\""
        echo '             export F90="$FC"'
        add_recommendation "Set MPI compiler wrappers (CC, CXX, FC, and F90) before building ngen/models"
    fi

    local cmake_cache="$ngen_dir/cmake_build/CMakeCache.txt"
    if [ -f "$cmake_cache" ]; then
        local cached_compiler=""
        local wrapper_backend=""
        local toolchain_mismatch=0
        for compiler_key in CMAKE_C_COMPILER CMAKE_CXX_COMPILER CMAKE_Fortran_COMPILER; do
            cached_compiler="$(cmake_cache_value "$cmake_cache" "$compiler_key")"
            if [ -n "$cached_compiler" ]; then
                status_ok "ngen $compiler_key: $cached_compiler"
                case "$compiler_key" in
                    CMAKE_C_COMPILER) wrapper_backend="$mpi_c_backend" ;;
                    CMAKE_CXX_COMPILER) wrapper_backend="$mpi_cxx_backend" ;;
                    CMAKE_Fortran_COMPILER) wrapper_backend="$mpi_fortran_backend" ;;
                esac
                if [ -n "$wrapper_backend" ] \
                    && [ "$wrapper_backend" != "<unable to determine>" ] \
                    && [ "$(compiler_family "$cached_compiler")" != "$(compiler_family "$wrapper_backend")" ]; then
                    status_warn "$compiler_key uses $(compiler_family "$cached_compiler"), but its MPI wrapper uses $(compiler_family "$wrapper_backend")"
                    toolchain_mismatch=1
                fi
            else
                status_warn "ngen build does not record $compiler_key"
            fi
        done
        if [ "$toolchain_mismatch" -ne 0 ]; then
            echo "           Rebuild the compiled components after exporting the MPI wrappers shown above."
            add_recommendation "Rebuild ngen/models with the MPI compiler wrappers: ./bootstrap.sh --ngen --models --troute --clean"
        fi
    else
        status_warn "ngen CMake compiler record not found; ngen has not been configured yet"
    fi
    echo ""

    echo "Sandbox Environments"
    if [ -x "$sandbox_env/bin/python" ]; then
        status_ok "Sandbox Python: $sandbox_env/bin/python"

        expected_env="$(cd "$sandbox_env" && pwd -P)"
        if [ -n "${VIRTUAL_ENV:-}" ]; then
            if [ -d "$VIRTUAL_ENV" ]; then
                active_env="$(cd "$VIRTUAL_ENV" && pwd -P)"
            else
                active_env="$VIRTUAL_ENV"
            fi
        elif [ -n "${CONDA_PREFIX:-}" ]; then
            if [ -d "$CONDA_PREFIX" ]; then
                active_env="$(cd "$CONDA_PREFIX" && pwd -P)"
            else
                active_env="$CONDA_PREFIX"
            fi
        fi

        if [ "$active_env" = "$expected_env" ]; then
            status_ok "Sandbox environment is active"
        else
            status_warn "Sandbox environment is not active"
            echo "           Expected: $expected_env"
            echo "           Current : ${active_env:-<none>}"
            if [ -f "$sandbox_env/conda-meta/pixi" ]; then
                activate_command="source ./sandbox_activate.sh"
            elif [ -d "$sandbox_env/conda-meta" ]; then
                activate_command="conda activate \"$sandbox_env\""
            else
                activate_command="source \"$sandbox_env/bin/activate\""
            fi
            echo "           Run: $activate_command"
            add_recommendation "Run: $activate_command"
        fi

    else
        status_fail "Sandbox Python env not found: $sandbox_env"
        echo "           Run: ./bootstrap.sh --sandbox"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
    fi
    if [ -x "$sandbox_env/bin/sandbox" ]; then
        status_ok "sandbox command: $sandbox_env/bin/sandbox"
    else
        status_fail "sandbox command not found in sandbox env"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
    fi
    if [ -x "$sandbox_env/bin/sandbox-launcher" ]; then
        status_ok "sandbox-launcher command: $sandbox_env/bin/sandbox-launcher"
    else
        status_fail "sandbox-launcher command not found in sandbox env"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
    fi
    if [ -x "$forcing_env/bin/python" ]; then
        status_ok "Forcing Python: $forcing_env/bin/python"
    else
        status_fail "Forcing Python env not found: $forcing_env"
        echo "           Run: ./bootstrap.sh --sandbox"
        add_recommendation "Run: ./bootstrap.sh --sandbox"
    fi
    if [ "$os_name" = "Darwin" ]; then
        # macOS subsetting uses the system R; there is no managed environment.
        if command -v Rscript >/dev/null 2>&1; then
            status_ok "Subset Rscript (system R on macOS): $(command -v Rscript)"
        else
            status_warn "Rscript not found; subsetting on macOS uses the system R"
            echo "           Install R (brew install --cask r-app, or https://cran.r-project.org/bin/macosx/), then run:"
            echo "             Rscript \$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R --install"
            echo "           or, in RStudio, open src/sandbox_subset/install_load_libs.R and click Source."
            add_recommendation "Install R and the subset R packages: brew install --cask r-app (or https://cran.r-project.org/bin/macosx/), then run: Rscript \$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R --install"
        fi
    elif [ -x "$subset_env/bin/Rscript" ]; then
        status_ok "Subset Rscript: $subset_env/bin/Rscript"
    elif command -v Rscript >/dev/null 2>&1; then
        status_warn "Subset R env not found: $subset_env"
        echo "           System Rscript is available and will be checked below."
        echo "           On HPC/Linux, run ./bootstrap.sh --subset if you want the managed subset R env."
        echo "           A loaded R module is OK only if the same module is loaded for sandbox --subset."
    else
        status_warn "Subset R env not found: $subset_env"
        echo "           Run: ./bootstrap.sh --subset"
        add_recommendation "Run: ./bootstrap.sh --subset"
    fi
    echo ""

    echo "Python Packages"
    check_python_import "$sandbox_env/bin/python" "sandbox_workflow" "sandbox_workflow import (Sandbox package)"
    check_python_import "$sandbox_env/bin/python" "ngen.cal" "ngen.cal import"
    check_python_import "$sandbox_env/bin/python" "ngen.config" "ngen.config import"
    check_python_import "$sandbox_env/bin/python" "sandbox_plugins" "sandbox_plugins import (ngen-cal plugins)"
    check_python_import "$sandbox_env/bin/python" "nwm_routing" "nwm_routing import (t-route)" "./bootstrap.sh --troute"
    check_python_import "$sandbox_env/bin/python" "pytest" "pytest import"
    check_aiohttp_version "$sandbox_env/bin/python"
    echo ""

    echo "R Packages"
    if [ "$os_name" != "Darwin" ] && [ -x "$subset_env/bin/Rscript" ]; then
        check_r_package "$subset_env/bin/Rscript" "sf" "subset R"
        check_r_package "$subset_env/bin/Rscript" "terra" "subset R"
        check_r_package "$subset_env/bin/Rscript" "hfsubsetR" "subset R"
        check_r_package "$subset_env/bin/Rscript" "zonal" "subset R"
    elif command -v Rscript >/dev/null 2>&1; then
        check_r_package "$(command -v Rscript)" "sf" "system R"
        check_r_package "$(command -v Rscript)" "terra" "system R"
        check_r_package "$(command -v Rscript)" "hfsubsetR" "system R"
        check_r_package "$(command -v Rscript)" "zonal" "system R"
    else
        status_warn "No Rscript available for package checks"
    fi
    if [ "$R_PACKAGE_CHECK_FAILED" -ne 0 ]; then
        if [ "$os_name" = "Darwin" ]; then
            add_recommendation "Install R packages: Rscript \$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R --install"
        else
            add_recommendation "Run: ./bootstrap.sh --subset"
        fi
    fi
    echo ""

    echo "Build Artifacts"
    if [ -x "$ngen_dir/cmake_build/ngen" ]; then
        status_ok "ngen executable: $ngen_dir/cmake_build/ngen"
        if [ "$os_name" = "Linux" ] && [ -f "$sandbox_env/lib/libstdc++.so.6" ]; then
            local runtime_library_path
            local runtime_preload
            local linkage_output
            runtime_library_path="$sandbox_env/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
            runtime_preload="$sandbox_env/lib/libstdc++.so.6${LD_PRELOAD:+:$LD_PRELOAD}"
            linkage_output="$(
                LD_LIBRARY_PATH="$runtime_library_path" \
                LD_PRELOAD="$runtime_preload" \
                ldd "$ngen_dir/cmake_build/ngen" 2>&1 || true
            )"
            if grep -q "not found" <<< "$linkage_output"; then
                status_fail "ngen has unresolved shared-library dependencies"
                grep "not found" <<< "$linkage_output" | sed 's/^/           /'
                add_recommendation "Load the compiler, MPI, NetCDF, and UDUNITS modules used to build ngen"
            else
                status_ok "ngen shared-library dependencies resolve with the Sandbox runtime"
            fi
        fi
    else
        status_warn "ngen executable not found: $ngen_dir/cmake_build/ngen"
        echo "           Run: ./bootstrap.sh --ngen"
        add_recommendation "Run: ./bootstrap.sh --ngen"
    fi
    if [ -d "$ngen_dir/extern" ]; then
        status_ok "ngen extern directory: $ngen_dir/extern"
    else
        status_warn "ngen extern directory not found yet"
    fi
    echo ""

    # Whether ngen, each model, and t-route match what they would be built from
    # now (scripts/bootstrap/build_records.sh).
    echo "Build Status"
    local status_line status_kind status_text
    while IFS= read -r status_line; do
        [ -n "$status_line" ] || continue
        status_kind="${status_line%%$'\t'*}"
        status_text="${status_line#*$'\t'}"
        if [ "$status_kind" = "OK" ]; then
            status_ok "$status_text"
        else
            status_warn "$status_text"
            case "$status_text" in
                *"(./bootstrap.sh "*")")
                    status_text="${status_text##*\(}"
                    add_recommendation "Run: ${status_text%\)}"
                    ;;
            esac
        fi
    done < <(STATUS=ON bash "$sandbox_dir/scripts/bootstrap/build_models.sh" 2>/dev/null)
    echo ""

    echo "Submodules"
    if git -C "$sandbox_dir" submodule status >/dev/null 2>&1; then
        while read -r line; do
            case "$line" in
                -*)
                    status_fail "Not initialized: $line"
                    add_recommendation "Initialize submodules: git submodule update --init --recursive"
                    ;;
                +*)
                    status_warn "Different commit than index: $line"
                    add_recommendation "Review submodule state: git submodule status"
                    ;;
                *)
                    status_ok "$line"
                    ;;
            esac
        done < <(git -C "$sandbox_dir" submodule status)
    else
        status_warn "Unable to read git submodule status"
        add_recommendation "Review repository and submodule paths: git submodule status"
    fi
    echo ""
    print_recommended_next_steps
    echo ""
}

if [ "$RUN_CHECK" = "ON" ]; then
    run_check
fi


###############################################################
# --all: check the prerequisites, then build each component in order. It stops
# at the first problem. Every step skips what is already up to date, so running
# --all again after a fix continues with the step that failed.

# Whether --skip left out this step of --all.
all_step_skipped() {
    case " $SKIP_STEPS " in
        *" $1 "*) return 0 ;;
    esac
    return 1
}

# The --all command as given, to run again after a fix.
all_command() {
    if [ -n "$SKIP_STEPS" ]; then
        echo "./bootstrap.sh --all --skip $(printf '%s' "$SKIP_STEPS" | tr ' ' ',')"
    else
        echo "./bootstrap.sh --all"
    fi
}

all_step_title() {
    case "$1" in
        sandbox) echo "Python environments" ;;
        subset)  echo "Subsetting environment" ;;
        ngen)    echo "ngen" ;;
        models)  echo "Models" ;;
        troute)  echo "t-route" ;;
    esac
}

all_step_hints() {
    case "$1" in
        sandbox) cat <<'HINT'
Common causes: no access to conda-forge or PyPI, a full disk or home-folder
quota, or a pixi.lock that does not match pixi.toml. See in docs/diagnostics.md:
  "pixi Cannot Download Packages"
  "pixi Disk Usage"
  "Lock File Not Up To Date"
HINT
            ;;
        subset) cat <<'HINT'
The messages above list the common causes. See in docs/diagnostics.md:
  "Subset Build Cannot Find Conda Or Hits Home Quota"
  "Subset R Packages Fail After The Environment Installs"
HINT
            ;;
        ngen) cat <<'HINT'
The CMake or compiler messages above name the problem, such as a library that
was not found or compilers that do not match MPI. A compiler "terminated by
kill signal" ran out of memory: set SANDBOX_BUILD_JOBS=1 in
sandbox_settings.sh, or build on a node with more memory. See in
docs/diagnostics.md:
  "Compiler terminated by a kill signal"
  "MPI Compiler Variables Are Not Set"
HINT
            ;;
        models) cat <<'HINT'
The CMake or compiler messages above name the model and the problem, often
the Fortran compiler or NetCDF-Fortran. See in docs/diagnostics.md:
  "Intel compilers with OpenMPI"
  "Compiler terminated by a kill signal"
HINT
            ;;
        troute) cat <<'HINT'
t-route builds Fortran and Cython extensions with NetCDF-Fortran (nf-config)
and the Sandbox Python. See in docs/diagnostics.md:
  "Intel compilers with OpenMPI"
  "Linux C++ Runtime Or Compiler Mismatch"
HINT
            ;;
    esac
}

# Run one step's build. run_all sends its output to the terminal and the
# step's log.
run_all_step() {
    case "$1" in
        sandbox)
            ( set -e; BUILD_SANDBOX=ON; source ./scripts/bootstrap/build_sandbox.sh )
            ;;
        subset)
            ./scripts/bootstrap/build_venv_subset.sh
            ;;
        ngen)
            bash ./scripts/bootstrap/build_models.sh NGEN=ON CLEAN="$BUILD_CLEAN" REBUILD="$BUILD_REBUILD"
            ;;
        models)
            bash ./scripts/bootstrap/build_models.sh MODELS=ON CLEAN="$BUILD_CLEAN" REBUILD="$BUILD_REBUILD"
            ;;
        troute)
            bash ./scripts/bootstrap/build_models.sh TROUTE=ON CLEAN="$BUILD_CLEAN" REBUILD="$BUILD_REBUILD"
            ;;
    esac
}

# Activate the environment that step 1 built, in this shell, for the steps
# after it. The settings file is not read again: the shell that started
# ./bootstrap.sh has loaded it, and its module commands may not work here.
activate_built_environment() {
    local repo="$1" status current expected
    echo ""
    echo "Loading the Sandbox environment for the next steps"
    export SANDBOX_ACTIVATE_ENV_ONLY=1
    set +e
    source "$repo/sandbox_activate.sh"
    status=$?
    set -e
    unset SANDBOX_ACTIVATE_ENV_ONLY
    if [ "$status" -ne 0 ]; then
        return 1
    fi
    if [ -n "${VIRTUAL_ENV:-}" ]; then
        current="$(realpath "$VIRTUAL_ENV" 2>/dev/null || printf '%s' "$VIRTUAL_ENV")"
    else
        current="$(realpath "${CONDA_PREFIX:-}" 2>/dev/null || printf '%s' "${CONDA_PREFIX:-}")"
    fi
    expected="$(realpath "$SANDBOX_ENV" 2>/dev/null || printf '%s' "$SANDBOX_ENV")"
    if [ "$current" != "$expected" ]; then
        echo "The active Python environment is ${current:-<none>}, not $expected."
        if [ -n "${VIRTUAL_ENV:-}" ]; then
            echo "Deactivate the other environment (VIRTUAL_ENV=$VIRTUAL_ENV) first."
        fi
        return 1
    fi
}

all_step_failed() {
    local index="$1" step="$2" log="$3" rerun=""
    if [ "$BUILD_CLEAN" = true ]; then
        rerun=" without --clean, so the finished steps are kept"
    elif [ "$BUILD_REBUILD" = true ]; then
        rerun=" without --rebuild, so the finished steps are kept"
    fi
    echo ""
    echo "========================================="
    echo "Step $index of 5 did not finish: $(all_step_title "$step") (./bootstrap.sh --$step)"
    echo "========================================="
    if [ -n "$log" ]; then
        echo "Its output is also saved in $log"
        echo ""
    fi
    all_step_hints "$step"
    echo ""
    if [ "$index" -eq 1 ]; then
        echo "After fixing it, run $(all_command) again$rerun."
    else
        echo "After fixing it, run $(all_command) again$rerun."
        echo "Steps 1-$((index - 1)) are checked again and skipped where they are up to date,"
        echo "so the build continues with step $index. To run only this step instead:"
        echo "  source ./sandbox_activate.sh"
        echo "  ./bootstrap.sh --$step"
    fi
}

run_all() {
    local repo step index=0 status log

    repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    cd "$repo"
    source "$repo/scripts/bootstrap/check_prerequisites.sh"
    if ! check_build_prerequisites "$repo"; then
        prereq_print_problems
        echo ""
        echo "Nothing was built. Fix the problems above, then run $(all_command) again."
        return 1
    fi
    echo ""
    echo "All build prerequisites were found."

    mkdir -p "$SANDBOX_BUILD_DIR/logs"
    for step in $ALL_STEPS; do
        index=$((index + 1))
        echo ""
        echo "========================================="
        echo "[$index/5] $(all_step_title "$step") (./bootstrap.sh --$step)"
        echo "========================================="
        if all_step_skipped "$step"; then
            echo "Skipped (--skip $step)."
            # The steps after it still need the Python environment.
            if [ "$step" = "sandbox" ] && ! activate_built_environment "$repo"; then
                echo ""
                echo "--skip sandbox needs the Python environments built already."
                echo "Run ./bootstrap.sh --sandbox first, or leave out --skip sandbox."
                return 1
            fi
            continue
        fi
        if [ "$step" = "subset" ] && [ "$(uname -s)" = "Darwin" ]; then
            echo "On macOS, subsetting uses your own R; its packages were checked above."
            continue
        fi
        log="$SANDBOX_BUILD_DIR/logs/bootstrap_all_${index}_${step}.log"
        set +e
        run_all_step "$step" 2>&1 | tee "$log"
        status="${PIPESTATUS[0]}"
        set -e
        if [ "$status" -ne 0 ]; then
            all_step_failed "$index" "$step" "$log"
            return 1
        fi
        if [ "$step" = "sandbox" ] && ! activate_built_environment "$repo"; then
            all_step_failed "$index" "$step" ""
            return 1
        fi
    done

    echo ""
    echo "========================================="
    if [ -n "$SKIP_STEPS" ]; then
        echo "All 5 steps finished, except the skipped ones: $SKIP_STEPS"
    else
        echo "All 5 steps finished"
    fi
    echo "========================================="
    run_check
    echo ""
    echo "Setup is complete. Next:"
    echo "  1. Load the Sandbox environment in this terminal, and in each new one:"
    echo "       source ./sandbox_activate.sh"
    echo "  2. First run, offline (under a minute; docs/tutorial_offline.md):"
    echo "       sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml"
    echo "       python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml"
    echo "  3. Download the data for the full workflow (2.6 GB, once; docs/download.md):"
    echo "       sandbox download all"
    echo "  4. Full workflow, online: docs/tutorial_online.md"
    if [ -n "$SKIP_STEPS" ]; then
        echo ""
        echo "Skipped with --skip: $SKIP_STEPS. To build them later:"
        echo "  ./bootstrap.sh$(for step in $SKIP_STEPS; do printf ' --%s' "$step"; done)"
    fi
}


# Run steps
# --clean deletes build folders first, so it always rebuilds.
if [ "$BUILD_CLEAN" = true ]; then
    BUILD_REBUILD=true
fi
export SANDBOX_REBUILD="$BUILD_REBUILD"

if [ "$BUILD_ALL" = "ON" ]; then
    run_all
    exit 0
fi

if [ "$BUILD_CONTAINER" = "ON" ]; then
    bash ./scripts/bootstrap/build_container.sh
fi

if [ "$BUILD_SANDBOX" = "ON" ]; then
    source ./scripts/bootstrap/build_sandbox.sh
fi

if [ "$BUILD_SUBSET" = "ON" ]; then
    ./scripts/bootstrap/build_venv_subset.sh
fi

if [ "$BUILD_NGEN" = "ON" ] || [ "$BUILD_MODELS" = "ON" ] || [ "$BUILD_TROUTE" = "ON" ]; then
    bash ./scripts/bootstrap/build_models.sh \
        NGEN="$BUILD_NGEN" \
        MODELS="$BUILD_MODELS" \
        TROUTE="$BUILD_TROUTE" \
        CLEAN="$BUILD_CLEAN" \
        REBUILD="$BUILD_REBUILD"
fi
