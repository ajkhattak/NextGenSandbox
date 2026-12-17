###############################################################
# Author : Ahmad Jan Khattak [ajkhattak@gmail.com | September 10, 2024]
# Contributor : Sifan A. Koriche [sakoriche@ua.edu | December 18, 2024]

# Clone NextGenSandbox repository
# git clone https://github.com/ajkhattak/NextGenSandbox && cd NextGenSandbox
# Called by: ./bootstrap.sh --sandbox
# Builds with pixi, or with the user's own conda (SANDBOX_ENV_TOOL=conda).

###############################################################

###### Config #######
BUILD_SANDBOX=${BUILD_SANDBOX:-ON}

# Validate environment
for var in \
    SANDBOX_DIR \
    SANDBOX_BUILD_DIR \
    SANDBOX_DATA_DIR \
    NGEN_DIR \
    SANDBOX_ENV \
    FORCING_ENV
do
    eval "value=\${$var}"

    if [ -z "$value" ]; then
        echo "ERROR: Missing environment variable: $var"
	echo "Source the Sandbox environment profile first:" >&2
	echo "  source ./sandbox_activate.sh" >&2
        return 1
    fi

done

SANDBOX_CONDARC="${SANDBOX_CONDARC:-$SANDBOX_BUILD_DIR/condarc}"
export SANDBOX_CONDARC

mkdir -p "$SANDBOX_BUILD_DIR"
mkdir -p "$SANDBOX_DATA_DIR"
touch "$SANDBOX_CONDARC"
export CONDARC="$SANDBOX_CONDARC"

echo "Sandbox dir       : $SANDBOX_DIR"
echo "Sandbox build dir : $SANDBOX_BUILD_DIR"
echo "Sandbox data dir  : $SANDBOX_DATA_DIR"
echo "Sandbox condarc   : $SANDBOX_CONDARC"
echo "Sandbox VENV      : $SANDBOX_ENV"
echo "Forcing VENV      : $FORCING_ENV"


############################################
# NEEDED WHEN HOME DIR HAS LIMITED STORAGE QUOTA (HPC SETTINGS)
############################################
export SCRATCH_BASE="$SANDBOX_BUILD_DIR"
mkdir -p "$SCRATCH_BASE/tmp" "$SCRATCH_BASE/pip_cache"

export TMPDIR="$SCRATCH_BASE/tmp"
export TEMP="$SCRATCH_BASE/tmp"
export TMP="$SCRATCH_BASE/tmp"
export PIP_CACHE_DIR="$SCRATCH_BASE/pip_cache"

#####################################################
print_build_status()
{
    local status="$1"
    local message="$2"
    printf "  [%s] %s\n" "$status" "$message"
}

find_conda_exe()
{
    if command -v conda >/dev/null 2>&1; then
        command -v conda
        return 0
    fi

    if [ -n "${CONDA_EXE:-}" ] && [ -x "$CONDA_EXE" ]; then
        printf "%s\n" "$CONDA_EXE"
        return 0
    fi

    return 1
}

summarize_sandbox_build()
{
    local sandbox_python="$SANDBOX_ENV/bin/python"
    local sandbox_command="$SANDBOX_ENV/bin/sandbox"
    local launcher_command="$SANDBOX_ENV/bin/sandbox-launcher"
    local forcing_python="$FORCING_ENV/bin/python"
    local failed=0

    echo ""
    echo "Sandbox build summary"
    echo "====================="

    if [ -x "$sandbox_python" ]; then
        print_build_status "OK" "Sandbox Python: $sandbox_python"
    else
        print_build_status "MISSING" "Sandbox Python: $sandbox_python"
        failed=1
    fi

    if [ -x "$sandbox_command" ]; then
        print_build_status "OK" "sandbox command: $sandbox_command"
    else
        print_build_status "MISSING" "sandbox command: $sandbox_command"
        failed=1
    fi

    if [ -x "$launcher_command" ]; then
        print_build_status "OK" "sandbox-launcher command: $launcher_command"
    else
        print_build_status "MISSING" "sandbox-launcher command: $launcher_command"
        failed=1
    fi

    if [ -x "$forcing_python" ]; then
        print_build_status "OK" "Forcing Python environment: $FORCING_ENV"
    else
        print_build_status "MISSING" "Forcing Python environment: $FORCING_ENV"
        failed=1
    fi

    echo ""

    if [ "$failed" -ne 0 ]; then
        echo "Sandbox build finished, but one or more expected environments were not found."
        echo "Run ./bootstrap.sh --check for a fuller diagnostic report."
        return 1
    fi

    echo "Sandbox build completed successfully."
    echo ""
    echo "Created environments:"
    echo "  Sandbox CLI : $SANDBOX_ENV"
    echo "  Forcing     : $FORCING_ENV"
}

source "$SANDBOX_DIR/scripts/bootstrap/pixi_envs.sh"
source "$SANDBOX_DIR/scripts/bootstrap/build_records.sh"

#####################################################
# Locked environments from pixi.toml and pixi.lock (preferred)
build_sandbox_with_pixi()
{
    local pixi_bin="$1"

    echo "Building locked environments with pixi: $pixi_bin ($("$pixi_bin" --version))"

    require_inactive_conda_environment "$SANDBOX_ENV" || return 1
    require_inactive_conda_environment "$FORCING_ENV" || return 1

    # The Sandbox environment installs packages from these submodules.
    git -C "$SANDBOX_DIR" submodule update --init --recursive || return 1

    if ! install_pixi_environment "$pixi_bin" sandbox "$SANDBOX_ENV" \
        || ! install_pixi_environment "$pixi_bin" forcing "$FORCING_ENV"; then
        echo "" >&2
        echo "A locked environment could not be installed. Check the pixi messages above," >&2
        echo "and see the pixi sections of docs/diagnostics.md (network access, proxies," >&2
        echo "an out-of-date pixi.lock, or an unsupported platform)." >&2
        return 1
    fi

    summarize_sandbox_build
}

#####################################################
# Replace a link left by a pixi build with a new conda environment. Only the
# link is removed; the pixi environment stays under $SANDBOX_BUILD_DIR/pixi_envs.
replace_pixi_link()
{
    local env_path="$1"

    if [ -L "$env_path" ]; then
        echo "Replacing the link to the pixi environment with a conda environment: $env_path"
        rm "$env_path" || return 1
    fi
}

# Create the conda environment at a path from an environment file, or update it.
create_or_update_conda_environment()
{
    local solver="$1"
    local env_path="$2"
    local env_file="$3"

    replace_pixi_link "$env_path" || return 1
    if [ -d "$env_path" ] && [ ! -d "$env_path/conda-meta" ]; then
        # An environment built by an earlier version with Python venv.
        local backup
        backup="${env_path}.pre-conda.$(date +%Y%m%d%H%M%S)"
        mv "$env_path" "$backup" || return 1
        echo "Moved the previous environment to: $backup"
        echo "Delete it once the new environment works."
    fi
    if [ ! -d "$env_path" ]; then
        echo "Creating conda environment at $env_path"
        "$solver" env create -y -p "$env_path" -f "$env_file"
    else
        echo "Updating conda environment at $env_path"
        "$solver" env update -p "$env_path" -f "$env_file"
    fi
}

#####################################################
# What the conda environments are built from. pixi environments need no record:
# pixi itself skips an install that already matches pixi.lock.
conda_environments_expected_record()
{
    local conda_dir="$SANDBOX_DIR/scripts/bootstrap/conda" file
    printf "recipe=1\n"
    for file in "$conda_dir/venv_sandbox.yaml" "$conda_dir/venv_forcing.yaml" \
        "$conda_dir/requirements_forcing.txt" "$SANDBOX_DIR/pyproject.toml"; do
        printf "%s=%s\n" "$(basename "$file")" "$(sha256_stdin < "$file" 2>/dev/null)"
    done
    printf "ngen-cal=%s\n" "$(git -C "$SANDBOX_DIR/extern/ngen-cal" rev-parse HEAD 2>/dev/null)"
}

conda_environments_built()
{
    local env_path
    for env_path in "$SANDBOX_ENV" "$FORCING_ENV"; do
        [ ! -L "$env_path" ] && [ -d "$env_path/conda-meta" ] && [ -x "$env_path/bin/python" ] \
            || return 1
    done
}

#####################################################
# Unlocked environments with the user's own conda (or mamba)
build_sandbox_with_conda()
{
    local conda_dir="$SANDBOX_DIR/scripts/bootstrap/conda"
    local solver
    local expected built=no

    expected="$(conda_environments_expected_record)"
    conda_environments_built && built=yes
    if ! component_needs_build conda-environments "The conda environments" "$expected" "$built"; then
        summarize_sandbox_build
        return
    fi
    remove_build_record conda-environments

    if ! CONDA_EXE_PATH="$(find_conda_exe)"; then
        echo "ERROR: conda was not found in PATH, and CONDA_EXE is not set." >&2
        echo "Install pixi (see above), or load or install conda (for example Miniforge)," >&2
        echo "then source sandbox_activate.sh and rerun: ./bootstrap.sh --sandbox" >&2
        return 1
    fi
    eval "$("$CONDA_EXE_PATH" shell.bash hook)"

    # Prefer mamba if available
    if command -v mamba &>/dev/null; then
        solver="mamba"
    else
        solver="conda"
    fi
    echo "Building environments with $solver: $CONDA_EXE_PATH"

    ############################################
    # SANDBOX ENV
    ############################################
    create_or_update_conda_environment "$solver" "$SANDBOX_ENV" "$conda_dir/venv_sandbox.yaml" \
        || return 1

    conda activate "$SANDBOX_ENV"

    # To remove conda env long prefix
    conda config --env --set env_prompt '({name})'

    SANDBOX_PYTHON="$SANDBOX_ENV/bin/python"
    if [ ! -x "$SANDBOX_PYTHON" ]; then
        echo "ERROR: Sandbox Python was not created: $SANDBOX_PYTHON" >&2
        return 1
    fi

    "$SANDBOX_PYTHON" -m pip install -e '.[test]'

    # Install the dependency versions pinned by the NextGenSandbox repository.
    git submodule update --init --recursive

    "$SANDBOX_PYTHON" -m pip install 'extern/ngen-cal/python/ngen_cal[netcdf,pso]'
    "$SANDBOX_PYTHON" -m pip install extern/ngen-cal/python/ngen_conf
    "$SANDBOX_PYTHON" -m pip install -e ./extern/lstm
    "$SANDBOX_PYTHON" -m pip install -e ./extern/dhbv2
    "$SANDBOX_PYTHON" -m pip install 'aiohttp<3.14'

    echo "Sandbox Python Environment Created ($SANDBOX_ENV)"
    conda deactivate

    ############################################
    # FORCING
    ############################################
    echo "Creating the forcing downloader environment ($FORCING_ENV)"
    create_or_update_conda_environment "$solver" "$FORCING_ENV" "$conda_dir/venv_forcing.yaml" \
        || return 1

    summarize_sandbox_build || return 1
    write_build_record conda-environments "$expected"
}

#####################################################
build_sandbox()
{
    local tool

    tool="$(sandbox_env_tool)" || return 1

    if [ "$tool" = "pixi" ]; then
        if ! PIXI_BIN="$(find_or_install_pixi)"; then
            print_pixi_install_hint
            echo "Or build with your own conda: SANDBOX_ENV_TOOL=conda ./bootstrap.sh --sandbox"
            return 1
        fi
        build_sandbox_with_pixi "$PIXI_BIN"
        return
    fi

    if [ "${SANDBOX_ENV_TOOL:-auto}" != "conda" ]; then
        echo "pixi.lock has no environments for this computer ($(uname -s) $(uname -m));"
        echo "building with conda instead. Conda environments are not locked."
        echo ""
    fi
    build_sandbox_with_conda
}


############################################
# ENTRY POINT
############################################
if [[ "$BUILD_SANDBOX" == "ON" ]]; then
    echo "=== Building NextGen Sandbox ==="
    build_sandbox
else
    echo "BUILD_SANDBOX=OFF - skipping"
fi
