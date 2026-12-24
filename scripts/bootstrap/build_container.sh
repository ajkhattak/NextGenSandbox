#!/usr/bin/env bash

set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$SCRIPT_DIR/sandbox_env.sh"
source "$SCRIPT_DIR/pixi_envs.sh"

if [ "$(uname -s)-$(uname -m)" != "Linux-x86_64" ]; then
    echo "ERROR: --container prepares Linux x86-64 hosts. Use Docker setup on a Mac."
    exit 1
fi
if ! command -v apptainer >/dev/null 2>&1 && ! command -v singularity >/dev/null 2>&1; then
    echo "ERROR: Load your site's Apptainer or SingularityCE module in sandbox_settings.sh,"
    echo "then source ./sandbox_activate.sh and rerun ./bootstrap.sh --container."
    exit 1
fi

PIXI_BIN="$(find_or_install_pixi)" || exit 1
install_pixi_environment "$PIXI_BIN" container "$SANDBOX_BUILD_DIR/venv/container"
for tool in mksquashfs unsquashfs squashfuse; do
    if [ ! -x "$SANDBOX_BUILD_DIR/venv/container/bin/$tool" ]; then
        echo "ERROR: Container helper was not installed: $tool"
        exit 1
    fi
done

install_pixi_environment "$PIXI_BIN" launcher "$SANDBOX_BUILD_DIR/venv/launcher"
"$SCRIPT_DIR/container-cli/sandbox-launcher" --container --help >/dev/null

echo "Container host tools and Sandbox Launcher are ready."
echo "Run: source ./sandbox_activate.sh"
echo "After pulling nextgen-sandbox.sif, verify it with: sandbox --container --help"
