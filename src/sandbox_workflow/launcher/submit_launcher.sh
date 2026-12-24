#!/usr/bin/env bash

set -euo pipefail


# ============================================================
# Internal Slurm coordinator submitted by `sandbox-launcher submit`.
# ============================================================

# -------------------------------
# SLURM DIRECTIVES (ignored locally)
# -------------------------------
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=1
#SBATCH --time=1-00:00:00
#SBATCH --job-name=sandbox_launcher


# ============================================================
# Detect execution environment
# ============================================================

if [ -z "${SLURM_JOB_ID:-}" ]; then
    echo "ERROR: This internal coordinator must be submitted by sandbox-launcher submit."
    echo "For local execution, use: sandbox-launcher run --backend local --config <file>"
    exit 1
fi
if [ -z "${LAUNCHER_CONFIG:-}" ]; then
    echo "ERROR: LAUNCHER_CONFIG was not provided by sandbox-launcher submit."
    exit 1
fi
RUN_ENV="slurm"
CONFIG_FILE="$LAUNCHER_CONFIG"

echo "==============================================="
echo " Sandbox Launcher Entry Script"
echo " Environment: $RUN_ENV"
echo " Host: $(hostname)"
echo " Time: $(date)"
echo " Launcher config: $CONFIG_FILE"
echo "==============================================="

if [ ! -f "$CONFIG_FILE" ]; then
    echo "ERROR: Launcher config file does not exist: $CONFIG_FILE"
    exit 1
fi

# ============================================================
# Configure Python Environment
# ============================================================

if [ -n "${SANDBOX_PROFILE:-}" ]; then
    if [ ! -r "$SANDBOX_PROFILE" ]; then
        echo "ERROR: Launcher environment script is not readable: $SANDBOX_PROFILE"
        exit 1
    fi
    echo "Environment profile: $SANDBOX_PROFILE"
    source "$SANDBOX_PROFILE"
fi

unset PYTHONPATH

if [ -z "${SANDBOX_ENV:-}" ]; then
    echo "ERROR: SANDBOX_ENV is not set. Configure launcher.environment_script"
    echo "or source sandbox_activate.sh before launching:"
    echo "  source ./sandbox_activate.sh"
    exit 1
fi

SANDBOX_LAUNCHER="$SANDBOX_ENV/bin/sandbox-launcher"
if [ "${1:-}" = "--container" ] && [ -x "$SANDBOX_BUILD_DIR/venv/launcher/bin/python" ]; then
    SANDBOX_LAUNCHER="$SANDBOX_DIR/scripts/bootstrap/container-cli/sandbox-launcher"
elif [ ! -x "$SANDBOX_ENV/bin/python" ] || [ ! -x "$SANDBOX_ENV/bin/sandbox" ] || [ ! -x "$SANDBOX_LAUNCHER" ]; then
    echo "ERROR: Incomplete Sandbox environment. Run ./bootstrap.sh --sandbox or ./bootstrap.sh --container."
    exit 1
else
    export PATH="$SANDBOX_ENV/bin:$PATH"
fi
echo "Launcher: $SANDBOX_LAUNCHER"


# ============================================================
# Run Python Launcher
# ============================================================

echo "[submit_launcher] Running in SLURM mode"
"$SANDBOX_LAUNCHER" "$@" run --backend slurm --coordinator --config "$CONFIG_FILE"

echo "[submit_launcher] Coordinator cycle completed"
