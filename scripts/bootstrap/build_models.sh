#!/usr/bin/env bash

###############################################################
# Author      : Ahmad Jan Khattak [ajkhattak@gmail.com | September 10, 2024]
# Contributor : Sifan A. Koriche [sakoriche@ua.edu | December 18, 2024]

# NOTE: Put site settings (modules, compilers) in sandbox_settings.sh and
# source sandbox_activate.sh before building.

###############################################################
# Set build options below. Turn ON or OFF as needed.
# For first-time setup, build all components in the following order:
#   1. NGEN
#   2. MODELS
#   3. T-ROUTE


BUILD_NGEN=${NGEN:-OFF}
BUILD_MODELS=${MODELS:-OFF}
BUILD_TROUTE=${TROUTE:-OFF}
BUILD_CLEAN=${CLEAN:-false}
BUILD_JOBS=${SANDBOX_BUILD_JOBS:-2}
# REBUILD=true builds the requested components even when they are up to date.
SANDBOX_REBUILD=${REBUILD:-false}
# STATUS=ON only reports, for ./bootstrap.sh --check, whether each component is
# up to date; it builds nothing.
REPORT_STATUS=${STATUS:-OFF}

if ! [[ "$BUILD_JOBS" =~ ^[1-9][0-9]*$ ]]; then
    echo "Error: SANDBOX_BUILD_JOBS must be a positive integer; received '$BUILD_JOBS'."
    exit 1
fi

# NextGenSandbox releases build against tested revisions of ngen and of every
# model. Update a commit deliberately, after both tutorial stages run with the
# new version (docs/tutorial_offline.md, docs/tutorial_online.md). Model commits were taken from the tip of each repository's
# main/master branch when they were pinned.
readonly NGEN_REPOSITORY="https://github.com/NOAA-OWP/ngen"
readonly NGEN_COMMIT="dabd796f9f1f3a50e8e2ad2f085bbd06f5ef5584"
readonly TROUTE_SUBMODULE="$SANDBOX_DIR/extern/t-route"

# Models built from ngen's extern/ submodules. These commits replace the
# submodule commits recorded in NGEN_COMMIT.
readonly NOM_COMMIT="0242a96c2a90b2c1501ff56a1e457a932a49c8ac"    # NOAA-OWP/noah-owp-modular (main)
readonly CFE_COMMIT="f9182dfb3d81c407c66c5b782114173893c30cf2"    # NOAA-OWP/cfe (master)
readonly PET_COMMIT="6c410f2a8bc843043ad25e13239928031b8c5e64"    # NOAA-OWP/evapotranspiration (master)
readonly SFT_COMMIT="d7a4bdbbe773d79c5d5b81a1255e5288cec01e5b"    # NOAA-OWP/SoilFreezeThaw (master)
readonly SMP_COMMIT="8439392ef0562c88d641ebb493b389d2c2d43712"    # NOAA-OWP/SoilMoistureProfiles (main)

# Models cloned separately into ngen's extern/ directory.
readonly CASAM_REPOSITORY="https://github.com/NOAA-OWP/LGAR-C"
readonly CASAM_COMMIT="5981f7901ffab0121c889f551d5c2f9566126a2b"  # master
readonly SNOW17_REPOSITORY="https://github.com/NOAA-OWP/snow17"
readonly SNOW17_COMMIT="0228bca51b3ed3aea28c81a963879dd0ff74453f" # master
readonly SACSMA_REPOSITORY="https://github.com/NOAA-OWP/sac-sma"
readonly SACSMA_COMMIT="f3d7d4a9f9d38639252ba6d5a5b7efab773065f7" # master

# -------------------------------
# Override from command-line arguments
# Called by: ./bootstrap.sh --ngen --models --troute
# -------------------------------
for arg in "$@"; do
    key="${arg%%=*}"
    value="${arg#*=}"

    case "$key" in
        NGEN)   BUILD_NGEN="$value" ;;
        MODELS) BUILD_MODELS="$value" ;;
        TROUTE) BUILD_TROUTE="$value" ;;
        CLEAN)  BUILD_CLEAN="$value" ;;
        REBUILD) SANDBOX_REBUILD="$value" ;;
        STATUS) REPORT_STATUS="$value" ;;
        *) echo "Warning: unrecognized argument '$arg'" ;;
    esac
done


# --clean deletes the build folders first, so it always rebuilds.
if [ "$BUILD_CLEAN" = true ]; then
    SANDBOX_REBUILD=true
fi
export SANDBOX_REBUILD

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/build_records.sh"

readonly MODEL_NAMES="noah-owp-modular cfe evapotranspiration SoilFreezeThaw SoilMoistureProfiles CASAM snow17 sac-sma"
# Models whose source is one of ngen's submodules. Checking out ngen moves them to
# ngen's submodule commits, and building ngen (NGEN_WITH_EXTERN_ALL) rebuilds
# some of them there, so they are built again at their pinned commits afterwards.
readonly NGEN_SUBMODULE_MODELS="noah-owp-modular cfe evapotranspiration SoilFreezeThaw SoilMoistureProfiles"

# Pinned commit for each model.
pinned_model_commit() {
    case "$1" in
        noah-owp-modular)     echo "$NOM_COMMIT" ;;
        cfe)                  echo "$CFE_COMMIT" ;;
        evapotranspiration)   echo "$PET_COMMIT" ;;
        SoilFreezeThaw)       echo "$SFT_COMMIT" ;;
        SoilMoistureProfiles) echo "$SMP_COMMIT" ;;
        CASAM)                echo "$CASAM_COMMIT" ;;
        snow17)               echo "$SNOW17_COMMIT" ;;
        sac-sma)              echo "$SACSMA_COMMIT" ;;
        *) echo "Error: no pinned commit for model: $1" >&2; return 1 ;;
    esac
}

###############################################################
# What each component is built from (its build record), and whether its output
# exists. Bump a component's "recipe" when its build options change, so
# existing builds are rebuilt.

# ngen embeds the Sandbox's Python, so its record includes that environment.
ngen_expected_record() {
    printf "recipe=1\ncommit=%s\nnetcdf_root=%s\nboost_root=%s\n%s\n%s" \
        "$NGEN_COMMIT" "${NETCDF_ROOT:-}" "${BOOST_ROOT:-}" \
        "$(compiler_fingerprint)" "$(python_fingerprint)"
}

ngen_is_built() {
    [ -x "$SANDBOX_BUILD_DIR/ngen/cmake_build/ngen" ]
}

model_dir() {
    printf "%s\n" "$NGEN_DIR/extern/$1/$1"
}

model_expected_record() {
    printf "recipe=1\ncommit=%s\n%s" "$(pinned_model_commit "$1")" "$(compiler_fingerprint)"
}

model_is_built() {
    local build="$(model_dir "$1")/cmake_build"
    [ -d "$build" ] && [ -n "$(find "$build" -maxdepth 3 \( -name 'lib*.so*' -o -name 'lib*.dylib' \) -print -quit 2>/dev/null)" ]
}

# t-route's compiled extensions are installed into the Sandbox environment.
troute_expected_record() {
    printf "recipe=1\ncommit=%s\nlocal_edits=%s\nnetcdf_root=%s\n%s\n%s" \
        "$(git -C "$TROUTE_SUBMODULE" rev-parse HEAD 2>/dev/null)" \
        "$(git -C "$TROUTE_SUBMODULE" diff HEAD 2>/dev/null | sha256_stdin)" \
        "${NETCDF_ROOT:-}" "$(compiler_fingerprint)" "$(python_fingerprint)"
}

troute_is_built() {
    "$SANDBOX_ENV/bin/python" -c "import nwm_routing" >/dev/null 2>&1
}

# For ./bootstrap.sh --check: one "OK|WARN<tab>message" line per component.
report_component() {
    local name="$1" label="$2" expected="$3" built="$4" step="$5" changes
    if [ "$built" != yes ]; then
        printf "WARN\t%s: not built yet (./bootstrap.sh %s)\n" "$label" "$step"
        return
    fi
    changes="$(build_record_changes "$name" "$expected")"
    if [ -z "$changes" ]; then
        printf "OK\t%s: up to date\n" "$label"
    elif [ "$changes" = "no record of an earlier build" ] && [ "$step" = --models ] \
        && [ "$(git -C "$(model_dir "$label")" rev-parse HEAD 2>/dev/null)" != "$(pinned_model_commit "$label")" ]; then
        # For example, after ngen was checked out again (NGEN_SUBMODULE_MODELS).
        printf "WARN\t%s: not at its pinned commit (./bootstrap.sh %s)\n" "$label" "$step"
    elif [ "$changes" = "no record of an earlier build" ] && [ "$step" = --models ]; then
        printf "OK\t%s: built (recorded at the next ./bootstrap.sh %s)\n" "$label" "$step"
    elif [ "$changes" = "no record of an earlier build" ]; then
        printf "OK\t%s: built; the next ./bootstrap.sh %s rebuilds it once to record it\n" "$label" "$step"
    else
        printf "WARN\t%s: out of date, %s changed (./bootstrap.sh %s)\n" "$label" "$changes" "$step"
    fi
}

yes_if() { if "$@"; then echo yes; else echo no; fi; }

if [ "$REPORT_STATUS" = "ON" ]; then
    report_component ngen ngen "$(ngen_expected_record)" "$(yes_if ngen_is_built)" --ngen
    any_model_built=no
    for model in $MODEL_NAMES; do
        model_is_built "$model" && any_model_built=yes
    done
    if [ "$any_model_built" = no ]; then
        printf "WARN\tmodels: not built yet (./bootstrap.sh --models)\n"
    else
        for model in $MODEL_NAMES; do
            report_component "models/$model" "$model" "$(model_expected_record "$model")" \
                "$(yes_if model_is_built "$model")" --models
        done
    fi
    report_component troute t-route "$(troute_expected_record)" "$(yes_if troute_is_built)" --troute
    exit 0
fi

###############################################################
# Check if current active venv matches the sandbox venv

# Determine current active environment
if [ -n "$VIRTUAL_ENV" ]; then
    CURRENT_ENV=$(realpath "$VIRTUAL_ENV" 2>/dev/null)
elif [ -n "$CONDA_PREFIX" ]; then
    CURRENT_ENV=$(realpath "$CONDA_PREFIX" 2>/dev/null)
else
    CURRENT_ENV=""
fi

# Compare resolved paths: a pixi-built SANDBOX_ENV is a link to its prefix.
EXPECTED_ENV=$(realpath "$SANDBOX_ENV" 2>/dev/null || printf "%s\n" "$SANDBOX_ENV")

if [ "$CURRENT_ENV" != "$EXPECTED_ENV" ]; then
    echo "Error: This script must be run inside the sandbox environment:"
    echo "Expected: $SANDBOX_ENV"
    echo "Current : ${CURRENT_ENV:-<none>}"
    exit 1
fi

###############################################################


###############################################################
# Helpers: check out pinned model revisions

# Refuse to move a checkout that has uncommitted changes to tracked files.
# Untracked build directories (for example cmake_build/) are allowed.
require_clean_checkout() {
    local repo_dir="$1"
    local label="$2"

    if ! git -C "$repo_dir" diff --quiet \
        || ! git -C "$repo_dir" diff --cached --quiet; then
        echo "Error: The existing $label checkout contains local changes: $repo_dir"
        echo "Commit or preserve those changes before rebuilding $label."
        return 1
    fi
}

# Check out a pinned commit, fetching it first when it is not available locally.
checkout_commit() {
    local repo_dir="$1"
    local commit="$2"
    local label="$3"
    local -a fetch_options=(--no-tags)

    if ! git -C "$repo_dir" cat-file -e "${commit}^{commit}" 2>/dev/null; then
        # Keep new and shallow checkouts small without truncating existing full clones.
        if [ "$(git -C "$repo_dir" rev-parse --is-shallow-repository)" = true ] \
            || ! git -C "$repo_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
            fetch_options+=(--depth 1)
        fi
        echo "Fetching pinned $label commit: $commit"
        git -C "$repo_dir" fetch "${fetch_options[@]}" origin "$commit" || return 1
    fi

    echo "Checking out pinned $label commit: $commit"
    git -C "$repo_dir" checkout --quiet --detach "$commit" || return 1
}

# Pin a model that ngen provides as a submodule. Run from $NGEN_DIR.
checkout_pinned_submodule() {
    local submodule_path="$1"
    local commit="$2"
    local label="$3"

    if [ -e "$submodule_path/.git" ]; then
        require_clean_checkout "$submodule_path" "$label" || return 1
    else
        git submodule update --init --depth 1 "$submodule_path" || return 1
    fi

    checkout_commit "$submodule_path" "$commit" "$label"
}

# Clone a model repository, or reuse an existing clone, at a pinned commit.
clone_pinned() {
    local repo_url="$1"
    local dest_dir="$2"
    local commit="$3"
    local label="$4"

    if [ -d "$dest_dir/.git" ]; then
        require_clean_checkout "$dest_dir" "$label" || return 1
    elif [ -e "$dest_dir" ]; then
        echo "Error: $label destination exists but is not a Git repository: $dest_dir"
        return 1
    else
        echo "Cloning $label source: $repo_url"
        git init --quiet "$dest_dir" || return 1
        git -C "$dest_dir" remote add origin "$repo_url" || return 1
    fi

    checkout_commit "$dest_dir" "$commit" "$label"
}

# Clone ngen or restore an existing clone to the revision tested with Sandbox.
checkout_pinned_ngen() {
    local dest_dir="$1"
    local -a submodule_options=()

    if [ -d "$dest_dir/.git" ]; then
        if ! git -C "$dest_dir" diff --quiet --ignore-submodules=all \
            || ! git -C "$dest_dir" diff --cached --quiet --ignore-submodules=all; then
            echo "Error: The existing ngen checkout contains local changes: $dest_dir"
            echo "Commit or preserve those changes before rebuilding ngen."
            return 1
        fi
    elif [ -e "$dest_dir" ]; then
        echo "Error: ngen destination exists but is not a Git repository: $dest_dir"
        return 1
    else
        echo "Cloning pinned ngen source: $NGEN_REPOSITORY"
        git init --quiet "$dest_dir" || return 1
        git -C "$dest_dir" remote add origin "$NGEN_REPOSITORY" || return 1
    fi

    checkout_commit "$dest_dir" "$NGEN_COMMIT" ngen || return 1
    if [ "$(git -C "$dest_dir" rev-parse --is-shallow-repository)" = true ]; then
        submodule_options+=(--depth 1)
    fi
    git -C "$dest_dir" submodule sync --recursive || return 1
    git -C "$dest_dir" submodule update --init --recursive "${submodule_options[@]}" || return 1
}

build_ngen()
{
    local expected
    expected="$(ngen_expected_record)"
    # No adoption of builds without a record: ngen embeds the Sandbox Python,
    # and its CMake cache cannot show whether that environment was replaced
    # behind the same path, so such a build is rebuilt once.
    component_needs_build ngen ngen "$expected" "$(yes_if ngen_is_built)" || return 0
    remove_build_record ngen

    pushd "$SANDBOX_BUILD_DIR" >/dev/null || return 1

    if [ "$BUILD_CLEAN" = true ]; then
        echo "Cleaning ngen repo"
        rm -rf ngen
    fi

    checkout_pinned_ngen "ngen" || {
        popd >/dev/null || true
        return 1
    }
    # The checkout moved these models off their pinned commits: forget their
    # builds, so the models step (next in --all) builds them again.
    local model
    for model in $NGEN_SUBMODULE_MODELS; do
        remove_build_record "models/$model"
    done
    NGEN_MOVED_MODELS=true

    cd ngen || return 1

    export builddir="cmake_build"
    rm -rf ${builddir}
    cmake -DCMAKE_BUILD_TYPE=Release \
	  -DNGEN_WITH_BMI_FORTRAN=ON \
	  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
	  -DNGEN_WITH_NETCDF=ON \
	  -DNGEN_WITH_SQLITE=ON \
	  -DNGEN_WITH_ROUTING=ON \
	  -DNGEN_WITH_EXTERN_ALL=ON  \
	  -DNGEN_WITH_TESTS=ON \
          -DNGEN_QUIET=ON \
	  -DNGEN_WITH_MPI=ON \
	  -DNetCDF_ROOT=${NETCDF_ROOT}/lib \
	  -B ${builddir} \
	  -S . || { popd >/dev/null; return 1; }

    cmake --build "${builddir}" --target ngen --parallel "$BUILD_JOBS" \
        || { popd >/dev/null; return 1; }
    popd >/dev/null || return 1
    write_build_record ngen "$expected"
}


build_troute()
{
    local compiler_status=0
    local fc_version
    local setup_file

    if [ ! -f "$TROUTE_SUBMODULE/compiler.sh" ]; then
        echo "Error: t-route submodule is not initialized: $TROUTE_SUBMODULE"
        echo "Run: git submodule update --init --recursive extern/t-route"
        return 1
    fi
    # The record includes local edits to the t-route source, which are built
    # in. A t-route built before build records existed is rebuilt once.
    component_needs_build troute t-route "$(troute_expected_record)" \
        "$(yes_if troute_is_built)" || return 0
    remove_build_record troute

    echo "Building t-route from: $TROUTE_SUBMODULE"
    pushd "$TROUTE_SUBMODULE" >/dev/null || return 1

    ##hot patch nc config to nf config
    #sed -i 's/nc-config/nf-config/g' src/kernel/reservoir/makefile
    MAKEFILE_PATH="src/kernel/reservoir/makefile"
    
    # Only patch on Linux
    if [ "$(uname)" = "Linux" ]; then
	# Check if nf-config is available
	if command -v nf-config &>/dev/null; then
            NETCDF_FORTRAN_CONFIG="nf-config"
	else
            echo "Error: nf-config not found on Linux."
            exit 1
	fi

        echo "Patching $MAKEFILE_PATH to use $NETCDF_FORTRAN_CONFIG..."
        sed -i "s/nc-config/$NETCDF_FORTRAN_CONFIG/g" "$MAKEFILE_PATH"

        # t-route assumes Intel compilers use Intel MPI's libmpifort. OpenMPI
        # does not provide that library, and these extensions only need libmpi.
        fc_version="$("${FC}" --version 2>&1 || true)"
        if [[ "$fc_version" == *Intel* || "$fc_version" == *ifort* || "$fc_version" == *ifx* ]] \
            && "${FC}" --showme:link >/dev/null 2>&1; then
            echo "Configuring t-route for Intel compilers with OpenMPI..."
            for setup_file in src/troute-network/setup.py src/troute-routing/setup.py; do
                sed -i "s/'mpifort','mpi'/'mpi'/g" "$setup_file"
            done
        fi

    fi

    if [[ "$(uname)" == "Darwin" ]]; then
	NETCDF=$(brew --prefix netcdf-fortran)/include LIBRARY_PATH=$(brew --prefix gcc)/lib/gcc/current/:$(brew --prefix)/lib:$LIBRARY_PATH FC=$FC CC=$CC F90=$FC ./compiler.sh no-e || compiler_status=$?
    else
	export NETCDF=${NETCDF_ROOT}/include
	./compiler.sh no-e || compiler_status=$?
    fi

    popd
    if [ "$compiler_status" -eq 0 ] && troute_is_built; then
        # Recorded after the build, which patches t-route's makefile and setup
        # files on Linux; those patches are then part of the recorded state.
        write_build_record troute "$(troute_expected_record)"
    fi
    return "$compiler_status"
}



build_models() {

    set -e  # exit on error
    pushd "$NGEN_DIR" >/dev/null || return 1

    builddir="cmake_build"

    # Helper: build with cmake
    cmake_build() {
        local src="$1"
        local build="$2"
        shift 2

	if [ "$BUILD_CLEAN" = true ]; then
            echo "Cleaning build directory: $build"
            rm -rf "$build"
        fi

	cmake -B "$build" -S "$src" "$@"
        cmake --build "$build" --parallel "$BUILD_JOBS"
	
    }


    # Model loop
    local expected
    for model in $MODEL_NAMES; do
	echo "#-----------------------------------------------"
        echo "# Building model: $model"
	echo "#---------------------------------- -------------"

        expected="$(model_expected_record "$model")"
        if model_is_built "$model" && adopt_existing_build "models/$model" "$model" "$expected" \
            "extern/$model/$model" "$(pinned_model_commit "$model")" "extern/$model/$model/$builddir"; then
            continue
        fi
        if ! component_needs_build "models/$model" "$model" "$expected" "$(yes_if model_is_built "$model")"; then
            continue
        fi
        remove_build_record "models/$model"

        case "$model" in

        noah-owp-modular)
            checkout_pinned_submodule "extern/$model/$model" \
                "$(pinned_model_commit "$model")" "$model" || return 1
            cmake_build "extern/$model" "extern/$model/$model/$builddir" \
                -DCMAKE_BUILD_TYPE=Release -DNGEN_IS_MAIN_PROJECT=ON
            ;;

        cfe|SoilFreezeThaw|SoilMoistureProfiles)
            checkout_pinned_submodule "extern/$model/$model" \
                "$(pinned_model_commit "$model")" "$model" || return 1
            cmake_build "extern/$model/$model" "extern/$model/$model/$builddir" \
                -DNGEN=ON -DCMAKE_BUILD_TYPE=Release
            ;;

        evapotranspiration)
            checkout_pinned_submodule "extern/$model/$model" \
                "$(pinned_model_commit "$model")" "$model" || return 1
            cmake_build "extern/$model/$model" "extern/$model/$model/$builddir" \
                -DCMAKE_BUILD_TYPE=Release
            ;;

        CASAM)
            clone_pinned "$CASAM_REPOSITORY" "extern/$model/$model" \
                "$CASAM_COMMIT" "$model" || return 1
            cmake_build "extern/$model/$model" "extern/$model/$model/$builddir" \
                -DNGEN=ON -DCMAKE_BUILD_TYPE=Release
            ;;

        snow17)
            clone_pinned "$SNOW17_REPOSITORY" "extern/$model/$model" \
                "$SNOW17_COMMIT" "$model" || return 1
            cmake_build "extern/$model/$model" "extern/$model/$model/$builddir" \
                -DCMAKE_BUILD_TYPE=Release -DISO_C_FORTRAN_BMI_PATH=$NGEN_DIR/extern/iso_c_fortran_bmi
            ;;

        sac-sma)
            clone_pinned "$SACSMA_REPOSITORY" "extern/$model/$model" \
                "$SACSMA_COMMIT" "$model" || return 1
            cp "extern/$model/$model/ngen_files/sacbmi.pc.in" \
               "extern/$model/$model/ngen_files/CMakeLists.txt" \
               "extern/$model" 2>/dev/null || true

            cmake_build "extern/$model" "extern/$model/$model/$builddir" \
                -DCMAKE_BUILD_TYPE=Release
            ;;

        *)
            echo "Unknown model: $model"
            ;;
        esac
        write_build_record "models/$model" "$expected"
    done

    popd >/dev/null || return 1
}

# Stop at the first component that does not build, with an error status, so
# ./bootstrap.sh (and --all) can tell. build_models stops by itself: it runs
# with set -e, which does not work inside an if or || test.
if [ "$BUILD_NGEN" == "ON" ]; then
    echo "Building ngen..."
    if ! build_ngen; then
        echo "Error: ngen did not build; see the messages above." >&2
        exit 1
    fi
    if [ "${NGEN_MOVED_MODELS:-false}" = true ] && [ "$BUILD_MODELS" != "ON" ]; then
        echo "Checking out ngen moved these models to ngen's own versions:"
        echo "  $NGEN_SUBMODULE_MODELS"
        echo "Build them again at their pinned versions: ./bootstrap.sh --models"
        echo "(./bootstrap.sh --all does this in its next step.)"
    fi
fi
if [ "$BUILD_MODELS" == "ON" ]; then
    echo "Building models..."
    build_models
fi
if [ "$BUILD_TROUTE" == "ON" ]; then
    echo "Building troute..."
    if ! build_troute; then
        echo "Error: t-route did not build; see the messages above." >&2
        exit 1
    fi
fi
