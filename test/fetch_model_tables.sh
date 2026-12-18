#!/usr/bin/env bash
# Download the model parameter tables that config generation reads, at the
# commits pinned in scripts/bootstrap/build_models.sh, for
# test/test_formulation_configs.py when no ngen build is available (as in CI).
#
# Usage:
#   bash test/fetch_model_tables.sh <folder>
#   SANDBOX_TEST_MODEL_TABLES=<folder> python -m pytest test/test_formulation_configs.py
#
# Uses curl if it is installed, otherwise wget.
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: bash test/fetch_model_tables.sh <folder>" >&2
    exit 2
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
build_models="$repo_root/scripts/bootstrap/build_models.sh"

pinned() {
    local value
    value="$(sed -n "s/^readonly $1=\"\([^\"]*\)\".*/\1/p" "$build_models")"
    if [[ -z "$value" ]]; then
        echo "Could not read $1 from $build_models" >&2
        exit 1
    fi
    printf '%s\n' "$value"
}

nom_commit="$(pinned NOM_COMMIT)"
casam_commit="$(pinned CASAM_COMMIT)"
casam_repository="$(pinned CASAM_REPOSITORY)"
casam_repository="${casam_repository#https://github.com/}"

download() {
    local url="$1" target="$2"
    if command -v curl >/dev/null 2>&1; then
        curl --fail --silent --show-error --location --retry 3 -o "$target" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget --quiet --tries=3 -O "$target" "$url"
    else
        echo "Install curl or wget to download the model tables." >&2
        exit 1
    fi
}

mkdir -p "$1"
raw="https://raw.githubusercontent.com"
download "$raw/NOAA-OWP/noah-owp-modular/$nom_commit/parameters/SOILPARM.TBL" "$1/SOILPARM.TBL"
download "$raw/NOAA-OWP/noah-owp-modular/$nom_commit/parameters/MPTABLE.TBL" "$1/MPTABLE.TBL"
download "$raw/$casam_repository/$casam_commit/data/vG_params_stat_nom_ordered.dat" "$1/vG_params_stat_nom_ordered.dat"
echo "Model tables written to $1"
