#!/usr/bin/env bash

# Helpers for building the locked environments defined in pixi.toml and
# pixi.lock. Sourced by build_sandbox.sh and build_venv_subset.sh.
#
# Each environment is installed under $SANDBOX_BUILD_DIR/pixi_envs (project or
# scratch storage on HPC) and linked to the path the workflow already uses:
#   sandbox -> $SANDBOX_ENV
#   forcing -> $FORCING_ENV
#   subset  -> $SANDBOX_BUILD_DIR/rvenv/venv_subset
#
# Set SANDBOX_ENV_TOOL=legacy to build unlocked environments with conda/pip.

# Print the pixi executable, or fail when pixi is unavailable or disabled.
find_pixi() {
    if [ "${SANDBOX_ENV_TOOL:-auto}" = "legacy" ]; then
        return 1
    fi

    if command -v pixi >/dev/null 2>&1; then
        command -v pixi
        return 0
    fi

    if [ -x "$HOME/.pixi/bin/pixi" ]; then
        printf "%s\n" "$HOME/.pixi/bin/pixi"
        return 0
    fi

    return 1
}

print_pixi_install_hint() {
    echo "pixi was not found. NextGenSandbox builds locked environments with pixi."
    echo "Install it (no administrator rights needed), then rerun this step:"
    echo "  curl -fsSL https://pixi.sh/install.sh | bash"
    echo "See https://pixi.sh for other installation methods."
}

# Point an environment path at a pixi prefix. A previous environment found at
# that path is moved aside rather than deleted.
link_pixi_environment() {
    local prefix="$1"
    local link_path="$2"
    local backup

    if [ -L "$link_path" ]; then
        ln -sfn "$prefix" "$link_path" || return 1
    elif [ -e "$link_path" ]; then
        backup="${link_path}.pre-pixi.$(date +%Y%m%d%H%M%S)"
        mv "$link_path" "$backup" || return 1
        echo "Moved the previous environment to: $backup"
        echo "Delete it once the new environment works."
        ln -s "$prefix" "$link_path" || return 1
    else
        mkdir -p "$(dirname "$link_path")" || return 1
        ln -s "$prefix" "$link_path" || return 1
    fi

    echo "Linked $link_path -> $prefix"
}

# Install one environment exactly as recorded in pixi.lock and link it.
install_pixi_environment() {
    local pixi_bin="$1"
    local env_name="$2"
    local link_path="$3"
    local manifest="$SANDBOX_DIR/pixi.toml"
    local prefix

    export PIXI_CACHE_DIR="${PIXI_CACHE_DIR:-$SANDBOX_BUILD_DIR/pixi_cache}"

    # Keep environments on build storage instead of inside the repository.
    (
        cd "$SANDBOX_DIR" &&
        "$pixi_bin" config set --local detached-environments \
            "$SANDBOX_BUILD_DIR/pixi_envs" >/dev/null
    ) || return 1

    echo "Installing locked pixi environment: $env_name"
    # --locked stops with an error if pixi.toml changed without `pixi lock`.
    "$pixi_bin" install --manifest-path "$manifest" --locked -e "$env_name" \
        || return 1

    prefix="$("$pixi_bin" run --manifest-path "$manifest" --frozen \
        -e "$env_name" printenv CONDA_PREFIX)" || return 1
    if [ -z "$prefix" ] || [ ! -d "$prefix" ]; then
        echo "ERROR: Could not locate the pixi environment '$env_name'." >&2
        return 1
    fi

    link_pixi_environment "$prefix" "$link_path"
}

# Refuse to replace a non-pixi environment that is active in this shell.
require_inactive_legacy_environment() {
    local env_path="$1"
    local active="${VIRTUAL_ENV:-${CONDA_PREFIX:-}}"

    if [ -z "$active" ] || [ -L "$env_path" ] || [ ! -d "$env_path" ] \
        || [ ! -d "$active" ]; then
        return 0
    fi

    if [ "$(cd "$active" && pwd -P)" = "$(cd "$env_path" && pwd -P)" ]; then
        echo "ERROR: The previous Sandbox environment is active in this shell:" >&2
        echo "  $env_path" >&2
        echo "Deactivate it, then rerun the build:" >&2
        echo "  conda deactivate   # or: deactivate" >&2
        return 1
    fi
}
