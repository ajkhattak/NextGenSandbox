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
#
# SANDBOX_ENV_TOOL chooses the tool that builds the environments:
#   auto (default)  pixi, installed into the build folder if it is not found;
#                   conda on computers that pixi.lock does not cover, even
#                   when pixi is installed there
#   pixi            locked environments from pixi.lock
#   conda           your own conda or mamba, from scripts/bootstrap/conda/

# pixi installed into $SANDBOX_BUILD_DIR/pixi when none is found: a fixed
# version, checked against the SHA-256 checksum published with that release.
SANDBOX_PIXI_VERSION="0.87.0"

# Folder that holds the pixi installed by Sandbox.
sandbox_pixi_dir() {
    printf "%s\n" "${SANDBOX_BUILD_DIR:-${SANDBOX_DIR:-.}/build}/pixi"
}

# Print the pixi executable, or fail when pixi is unavailable. Looks on PATH,
# then in the installer's locations ($PIXI_BIN_DIR, $PIXI_HOME/bin and
# ~/.pixi/bin), then in the copy Sandbox installs in the build folder.
find_pixi() {
    local candidate

    if command -v pixi >/dev/null 2>&1; then
        command -v pixi
        return 0
    fi

    for candidate in \
        "${PIXI_BIN_DIR:+$PIXI_BIN_DIR/pixi}" \
        "${PIXI_HOME:+$PIXI_HOME/bin/pixi}" \
        "${HOME:+$HOME/.pixi/bin/pixi}" \
        "$(sandbox_pixi_dir)/bin/pixi"; do
        if [ -n "$candidate" ] && [ -x "$candidate" ]; then
            printf "%s\n" "$candidate"
            return 0
        fi
    done

    return 1
}

# Print the pixi release name and its SHA-256 checksum for this computer.
# Only the platforms that pixi.lock covers: Linux x86-64 and Apple Silicon.
pixi_release() {
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64)
            echo "x86_64-unknown-linux-musl 8b101f60fcd7a3792e5788f92477f9e5d77ab7aa57f30ab25e244fbf7bac6aa7"
            ;;
        Darwin-arm64)
            echo "aarch64-apple-darwin 7883851c1e442d13745b3a1c83c18a760869e55519e6e85177c359faf48d29f1"
            ;;
        *)
            return 1
            ;;
    esac
}

# Succeed when pixi.lock has environments for this computer.
pixi_lock_covers_this_computer() {
    local macos_major

    pixi_release >/dev/null || return 1
    if [ "$(uname -s)" = "Darwin" ]; then
        macos_major="$(sw_vers -productVersion 2>/dev/null | cut -d. -f1)"
        [ -n "$macos_major" ] && [ "$macos_major" -ge 14 ] 2>/dev/null || return 1
    fi
    return 0
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    else
        shasum -a 256 "$1" | cut -d' ' -f1
    fi
}

# Download pixi $SANDBOX_PIXI_VERSION into $SANDBOX_BUILD_DIR/pixi/bin, check
# it, and print its path. Messages go to stderr.
install_pixi() {
    local release target expected url dir tmp archive actual

    if ! release="$(pixi_release)"; then
        echo "ERROR: Sandbox cannot install pixi on $(uname -s) $(uname -m)." >&2
        return 1
    fi
    target="${release%% *}"
    expected="${release#* }"
    url="https://github.com/prefix-dev/pixi/releases/download/v${SANDBOX_PIXI_VERSION}/pixi-${target}.tar.gz"
    dir="$(sandbox_pixi_dir)"

    mkdir -p "$dir/bin" || return 1
    tmp="$(mktemp -d "$dir/download.XXXXXX")" || return 1
    archive="$tmp/pixi.tar.gz"

    echo "Installing pixi $SANDBOX_PIXI_VERSION into $dir" >&2
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "$archive" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$archive" "$url"
    else
        echo "ERROR: curl or wget is needed to download pixi." >&2
        rm -rf "$tmp"
        return 1
    fi || {
        echo "ERROR: Could not download pixi from $url" >&2
        echo "  Check that this computer can reach github.com." >&2
        rm -rf "$tmp"
        return 1
    }

    actual="$(sha256_of "$archive")"
    if [ "$actual" != "$expected" ]; then
        echo "ERROR: The pixi download does not match its published checksum." >&2
        echo "  expected $expected" >&2
        echo "  got      $actual" >&2
        rm -rf "$tmp"
        return 1
    fi

    if ! tar -xzf "$archive" -C "$tmp" pixi || ! mv -f "$tmp/pixi" "$dir/bin/pixi"; then
        echo "ERROR: Could not unpack pixi into $dir/bin" >&2
        rm -rf "$tmp"
        return 1
    fi
    chmod +x "$dir/bin/pixi"
    rm -rf "$tmp"
    printf "%s\n" "$dir/bin/pixi"
}

# Print the pixi executable, installing pixi into the build folder first when
# none is found.
find_or_install_pixi() {
    find_pixi || install_pixi
}

# Print the tool that builds the environments, pixi or conda, from
# SANDBOX_ENV_TOOL. Fails, with a message, for an unsupported value.
sandbox_env_tool() {
    case "${SANDBOX_ENV_TOOL:-auto}" in
        auto | "")
            # pixi.lock decides, not whether pixi is installed: pixi cannot
            # install locked environments for a computer the lock does not cover.
            if pixi_lock_covers_this_computer; then
                echo pixi
            else
                echo conda
            fi
            ;;
        pixi | conda)
            echo "$SANDBOX_ENV_TOOL"
            ;;
        legacy)
            echo "ERROR: SANDBOX_ENV_TOOL=legacy is no longer supported." >&2
            echo "Set SANDBOX_ENV_TOOL=conda to build with conda, or unset it to use pixi." >&2
            return 1
            ;;
        *)
            echo "ERROR: SANDBOX_ENV_TOOL must be auto, pixi, or conda (it is '$SANDBOX_ENV_TOOL')." >&2
            return 1
            ;;
    esac
}

# Printed when pixi is neither found nor installable.
print_pixi_install_hint() {
    echo "Sandbox could not install pixi into $(sandbox_pixi_dir)."
    echo "Install it yourself, without administrator rights, using either command:"
    echo "  curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash"
    echo "  wget -qO- https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash"
    echo "To install it outside ~/.pixi, add PIXI_HOME=/path/to/pixi before bash in"
    echo "that command and set the same PIXI_HOME in sandbox_settings.sh."
    echo "Then source sandbox_activate.sh and rerun this step. See docs/install.md."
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

# Seconds between progress lines while pixi installs (shorter in tests).
SANDBOX_PROGRESS_SECONDS="${SANDBOX_PROGRESS_SECONDS:-30}"

# Print a size given in KB as MB or GB.
readable_kb() {
    local mb=$(($1 * 1024 / 1000000))

    if [ "$mb" -ge 1000 ]; then
        printf "%s.%s GB\n" "$((mb / 1000))" "$((mb % 1000 / 100))"
    else
        printf "%s MB\n" "$mb"
    fi
}

# Succeed while the script that started the install runs. Ctrl+C does not reach
# background jobs, and kill -0 also succeeds for a script that has ended but is
# not yet cleaned up by its parent (state Z).
build_is_running() {
    case "$(ps -o stat= -p "$$" 2>/dev/null)" in
        *Z*) return 1 ;;
    esac
    kill -0 "$$" 2>/dev/null
}

# Print how long an install has run and how much the package cache has grown,
# first after 10 seconds, then every $SANDBOX_PROGRESS_SECONDS. Runs in the
# background until it is stopped, or until the build that started it is gone.
report_install_progress() {
    local env_name="$1"
    local cache_dir="$2"
    local next=10 measure=true first=true
    local size start_kb="" kb began message

    # Only the progress lines go to the build's output. sleep and du do not keep
    # it open, so a finished or interrupted build does not wait for them.
    exec 3>&1 >/dev/null 2>&1
    SECONDS=0
    if [ "$next" -gt "$SANDBOX_PROGRESS_SECONDS" ]; then
        next="$SANDBOX_PROGRESS_SECONDS"
    fi

    while true; do
        kb=""
        if [ "$measure" = true ]; then
            began="$SECONDS"
            # du reports an error for files that pixi removes meanwhile.
            size="$(exec 3>&-; exec du -sk "$cache_dir")" || true
            kb="${size%%[!0-9]*}"
            start_kb="${start_kb:-${kb:-0}}"
            # Measuring is slow on some shared disks: show only the time there.
            [ $((SECONDS - began)) -le 5 ] || measure=false
        fi

        if [ "$SECONDS" -ge "$next" ]; then
            message="  Still installing $env_name: $((SECONDS / 60)) min $((SECONDS % 60)) s"
            if [ -n "$kb" ] && [ "$kb" -gt "$start_kb" ]; then
                message="$message, $(readable_kb $((kb - start_kb))) added to the package cache"
            fi
            echo "$message" >&3
            if [ "$first" = true ]; then
                echo "  A first install downloads its packages, which can take several minutes." >&3
                first=false
            fi
            next=$((SECONDS + SANDBOX_PROGRESS_SECONDS))
        fi

        while [ "$SECONDS" -lt "$next" ]; do
            sleep 1 3>&-
            build_is_running || return 0
        done
    done
}

# A failed fetch alone can mean a missing package. Retry only transport errors
# and temporary HTTP failures, keeping the same lockfile and package cache.
pixi_install_with_retries() (
    local log attempt status
    log=$(mktemp "${TMPDIR:-/tmp}/sandbox-pixi.XXXXXX") || return 1
    trap 'rm -f "$log"' EXIT
    set -o pipefail

    for attempt in 1 2 3; do
        if "$@" 2>&1 | tee "$log" >&2; then
            return 0
        else
            status=$?
        fi
        if (( attempt == 3 || status >= 128 )) || ! grep -Eiq \
            -e 'error reading a body from connection|stream error received|unexpected EOF' \
            -e 'connection (reset|closed)|timed out|temporary failure in name resolution' \
            -e 'HTTP[^0-9]*(408|429|500|502|503|504)([^0-9]|$)' "$log"; then
            return "$status"
        fi
        echo "Temporary Pixi download failure. Retrying in 5 seconds (attempt $((attempt + 1))/3)." >&2
        sleep 5 || return 1
    done
)

# Capturing diagnostics through tee disables Pixi's terminal progress bars.
run_pixi_install() {
    local pixi_bin="$1"
    local env_name="$2"
    local reporter="" status=0
    shift 2

    report_install_progress "$env_name" "$PIXI_CACHE_DIR" &
    reporter=$!
    pixi_install_with_retries "$pixi_bin" install "$@" -e "$env_name" || status=$?
    kill "$reporter" 2>/dev/null || true
    wait "$reporter" 2>/dev/null || true
    return "$status"
}

# Install one environment exactly as recorded in pixi.lock and link it.
install_pixi_environment() {
    local pixi_bin="$1"
    local env_name="$2"
    local link_path="$3"
    local manifest="$SANDBOX_DIR/pixi.toml"
    local prefix

    export PIXI_CACHE_DIR="${PIXI_CACHE_DIR:-$SANDBOX_BUILD_DIR/pixi_cache}"

    # Keep environments on build storage instead of inside the repository. The
    # checkout's .pixi/config.toml only says that environments are detached,
    # which is the same for every build; each build passes its own folder in
    # this variable. Builds with separate build folders (GCC and Intel, say) can
    # then install at the same time without changing each other's destination.
    # pixi uses this path as given, never moving it to node-local scratch.
    export PIXI_CACHE_DETACHED_ENVIRONMENTS_DIR="$SANDBOX_BUILD_DIR/pixi_envs"
    if ! grep -Eqs '^[[:space:]]*detached-environments[[:space:]]*=[[:space:]]*true[[:space:]]*$' \
        "$SANDBOX_DIR/.pixi/config.toml"; then
        (
            cd "$SANDBOX_DIR" &&
            "$pixi_bin" config set --local detached-environments true >/dev/null
        ) || return 1
    fi

    echo "Installing locked pixi environment: $env_name"
    # --locked stops with an error if pixi.toml changed without `pixi lock`.
    run_pixi_install "$pixi_bin" "$env_name" --manifest-path "$manifest" --locked \
        || return 1

    prefix="$("$pixi_bin" run --manifest-path "$manifest" --frozen \
        -e "$env_name" printenv CONDA_PREFIX)" || return 1
    if [ -z "$prefix" ] || [ ! -d "$prefix" ]; then
        echo "ERROR: Could not locate the pixi environment '$env_name'." >&2
        return 1
    fi

    link_pixi_environment "$prefix" "$link_path"
}

# Refuse to replace a conda environment that is active in this shell.
require_inactive_conda_environment() {
    local env_path="$1"
    local active="${VIRTUAL_ENV:-${CONDA_PREFIX:-}}"

    if [ -z "$active" ] || [ -L "$env_path" ] || [ ! -d "$env_path" ] \
        || [ ! -d "$active" ]; then
        return 0
    fi

    if [ "$(cd "$active" && pwd -P)" = "$(cd "$env_path" && pwd -P)" ]; then
        echo "ERROR: The conda Sandbox environment is active in this shell:" >&2
        echo "  $env_path" >&2
        echo "Deactivate it, then rerun the build:" >&2
        echo "  conda deactivate   # or, for an older Python venv: deactivate" >&2
        return 1
    fi
}
