#!/usr/bin/env bash

# Checks for ./bootstrap.sh --all: what the build steps need, before they run.
# Sourced by bootstrap.sh, which defines status_ok, status_warn,
# compiler_family and mpi_wrapper_backend, and by then has sourced
# pixi_envs.sh.
#
# Each problem is reported with a hint. bootstrap.sh builds nothing while a
# problem remains, so a missing compiler or library is found in seconds rather
# than partway through the build.

PREREQ_PROBLEMS=()
PREREQ_HINTS=()

PREREQ_RELOAD="then run: source ./sandbox_activate.sh"

status_problem() {
    printf "  %b%-9s%b %s\n" "$COLOR_RED" "[PROBLEM]" "$COLOR_RESET" "$1"
}

# Record a problem: what is wrong, a hint, and optional details (such as the
# first lines of a compiler error) shown under it.
prereq_problem() {
    local problem="$1" hint="$2" details="${3:-}"
    status_problem "$problem"
    if [ -n "$details" ]; then
        printf '%s\n' "$details" | head -n 6 | sed 's/^/            /'
    fi
    PREREQ_PROBLEMS+=("$problem")
    PREREQ_HINTS+=("$hint")
}

prereq_reset() {
    PREREQ_PROBLEMS=()
    PREREQ_HINTS=()
}

# Print the problems found, each with its hint.
prereq_print_problems() {
    local index=0
    echo ""
    if [ "${#PREREQ_PROBLEMS[@]}" -eq 1 ]; then
        echo "1 problem to fix:"
    else
        echo "${#PREREQ_PROBLEMS[@]} problems to fix:"
    fi
    while [ "$index" -lt "${#PREREQ_PROBLEMS[@]}" ]; do
        printf "  %d. %s\n" "$((index + 1))" "${PREREQ_PROBLEMS[$index]}"
        printf '%s\n' "${PREREQ_HINTS[$index]}" | fold -s -w 74 | sed -e 's/[[:space:]]*$//' -e 's/^/     /'
        index=$((index + 1))
    done
}

# Succeed when dotted version $1 is at least $2.
version_at_least() {
    local -a have need
    local i a b
    IFS=. read -r -a have <<< "$1"
    IFS=. read -r -a need <<< "$2"
    for i in 0 1 2; do
        a="${have[$i]:-0}"
        b="${need[$i]:-0}"
        if [ "$((10#$a))" -gt "$((10#$b))" ]; then return 0; fi
        if [ "$((10#$a))" -lt "$((10#$b))" ]; then return 1; fi
    done
    return 0
}

# Run a compiler held in a variable that may also hold flags, such as
# CC="gcc -m64".
run_compiler() {
    local -a words
    read -r -a words <<< "$1"
    shift
    "${words[@]}" "$@"
}

# The Sandbox environment must be loaded: it reads sandbox_settings.sh, which
# loads the modules and sets the compilers that the other checks look at.
prereq_check_activation() {
    local repo="$1" profile
    if [ -z "${SANDBOX_PROFILE:-}" ] || [ ! -r "$SANDBOX_PROFILE" ]; then
        prereq_problem "The Sandbox environment is not loaded in this shell" \
            "Run: source ./sandbox_activate.sh. It loads sandbox_settings.sh, where site settings such as HPC modules go; set those first, then run ./bootstrap.sh --all again."
        return 1
    fi
    profile="$(cd "$(dirname "$SANDBOX_PROFILE")" && pwd -P)/$(basename "$SANDBOX_PROFILE")"
    if [ "$profile" != "$repo/sandbox_activate.sh" ]; then
        prereq_problem "This shell loaded $SANDBOX_PROFILE, not this repository's sandbox_activate.sh" \
            "Run: source ./sandbox_activate.sh. If that file is a copy of the old sandbox_profile.sh, see \"Switching From An Old sandbox_profile.sh\" in docs/diagnostics.md."
        return 1
    fi
    if [ "${SANDBOX_DIR:-}" != "$repo" ]; then
        prereq_problem "SANDBOX_DIR points to another repository: ${SANDBOX_DIR:-<not set>}" \
            "Run: source ./sandbox_activate.sh in this repository's folder."
        return 1
    fi
    status_ok "Sandbox environment loaded: $SANDBOX_PROFILE"
    if [ -n "${SANDBOX_SETTINGS:-}" ]; then
        status_ok "Settings: $SANDBOX_SETTINGS"
    else
        status_warn "No settings file is loaded; the defaults are used"
    fi
}

# A folder that the build creates, or its nearest existing parent, must be
# writable.
prereq_check_writable() {
    local label="$1" path="$2" variable="$3" parent="$2"
    while [ ! -e "$parent" ] && [ "$parent" != "/" ] && [ "$parent" != "." ]; do
        parent="$(dirname "$parent")"
    done
    if [ -d "$parent" ] && [ -w "$parent" ]; then
        status_ok "$label: $path"
    else
        prereq_problem "$label cannot be created or written: $path" \
            "Set $variable in sandbox_settings.sh to a folder you can write to (on HPC, project or scratch storage rather than a small home folder), $PREREQ_RELOAD."
    fi
}

prereq_check_sources() {
    local repo="$1" name path missing=""
    if ! command -v git >/dev/null 2>&1; then
        prereq_problem "git not found" "Install or load git, then run ./bootstrap.sh --all again."
        return
    fi
    while read -r name path; do
        [ -n "$path" ] || continue
        if [ -z "$(ls -A "$repo/$path" 2>/dev/null)" ]; then
            missing="$missing $path"
        fi
    done < <(git config -f "$repo/.gitmodules" --get-regexp '^submodule\..*\.path$' 2>/dev/null)
    if [ -z "$missing" ]; then
        status_ok "Submodules are downloaded"
    else
        prereq_problem "Submodules are not downloaded:$missing" \
            "Run: git submodule update --init --recursive. See \"Git Submodules Not Initialized\" in docs/diagnostics.md."
    fi
}

# pixi or conda, whichever builds the Python and R environments.
prereq_check_environment_tool() {
    local tool pixi_bin
    if ! tool="$(sandbox_env_tool 2>/dev/null)"; then
        prereq_problem "SANDBOX_ENV_TOOL=${SANDBOX_ENV_TOOL:-} is not supported" \
            "Set SANDBOX_ENV_TOOL to auto, pixi, or conda in sandbox_settings.sh, or remove it, $PREREQ_RELOAD."
        return
    fi
    if [ "$tool" = "pixi" ]; then
        if pixi_bin="$(find_pixi)"; then
            status_ok "pixi: $pixi_bin"
        elif ! pixi_lock_covers_this_computer; then
            prereq_problem "pixi is not installed, and Sandbox cannot install it on $(uname -s) $(uname -m)" \
                "Build with conda instead: set SANDBOX_ENV_TOOL=conda in sandbox_settings.sh, $PREREQ_RELOAD."
        elif command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1; then
            status_ok "pixi: not installed yet; step 1 installs pixi $SANDBOX_PIXI_VERSION into $(sandbox_pixi_dir)"
        else
            prereq_problem "curl or wget is needed to download pixi" \
                "Install or load curl or wget, then run ./bootstrap.sh --all again."
        fi
        if ! pixi_lock_covers_this_computer; then
            status_warn "pixi.lock has no environments for this computer; the locked pixi install may fail (SANDBOX_ENV_TOOL=pixi)"
        fi
        return
    fi
    if command -v conda >/dev/null 2>&1; then
        status_ok "conda: $(command -v conda)"
    elif [ -n "${CONDA_EXE:-}" ] && [ -x "$CONDA_EXE" ]; then
        status_ok "conda: $CONDA_EXE (from CONDA_EXE)"
    elif [ "${SANDBOX_ENV_TOOL:-auto}" = "conda" ]; then
        prereq_problem "conda not found; SANDBOX_ENV_TOOL=conda builds the environments with conda" \
            "Load or install conda (for example Miniforge), or remove SANDBOX_ENV_TOOL from sandbox_settings.sh to use pixi, $PREREQ_RELOAD."
    else
        prereq_problem "conda not found; pixi.lock has no environments for $(uname -s) $(uname -m), so the environments are built with conda" \
            "Load or install conda (for example Miniforge), $PREREQ_RELOAD."
    fi
}

url_reachable() {
    if command -v curl >/dev/null 2>&1; then
        curl -s -o /dev/null -I --max-time 15 "$1"
    else
        wget -q --spider --timeout=15 --tries=1 "$1"
    fi
}

prereq_check_internet() {
    local host unreachable=""
    if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
        status_warn "Internet access was not checked: neither curl nor wget is installed"
        return
    fi
    for host in github.com conda.anaconda.org pypi.org; do
        if ! url_reachable "https://$host"; then
            unreachable="$unreachable $host"
        fi
    done
    if [ -z "$unreachable" ]; then
        status_ok "Internet access: github.com, conda.anaconda.org, pypi.org"
    else
        prereq_problem "No internet access to:$unreachable" \
            "The build downloads ngen, the models, and the Python and R packages. Run it on a computer or node with internet access (on HPC, usually a login node). If your site uses a web proxy, export HTTPS_PROXY first. See \"pixi Cannot Download Packages\" in docs/diagnostics.md."
    fi
}

prereq_check_mpi_wrappers() {
    local missing=""
    PREREQ_MPI_C="$(command -v mpicc 2>/dev/null || true)"
    PREREQ_MPI_CXX="$(command -v mpicxx 2>/dev/null || command -v mpic++ 2>/dev/null || true)"
    PREREQ_MPI_FC="$(command -v mpifort 2>/dev/null || command -v mpif90 2>/dev/null || true)"
    [ -n "$PREREQ_MPI_C" ] || missing="$missing mpicc"
    [ -n "$PREREQ_MPI_CXX" ] || missing="$missing mpicxx"
    [ -n "$PREREQ_MPI_FC" ] || missing="$missing mpifort"
    PREREQ_MPI_MISSING="$missing"
    if [ -z "$missing" ]; then
        status_ok "MPI compiler wrappers: $PREREQ_MPI_C, $PREREQ_MPI_CXX, $PREREQ_MPI_FC"
    else
        prereq_problem "MPI compiler wrappers not found:$missing" \
            "ngen, the models, and t-route are built with MPI. Load an MPI module built with your compilers in sandbox_settings.sh (or install MPI; see docs/prerequisites.md), $PREREQ_RELOAD."
    fi
}

# Build a small test program with the compiler in variable $1. Sets
# PREREQ_COMPILER_OK to 1 when it works.
prereq_check_compiler() {
    local variable="$1" label="$2" source_name="$3" source_text="$4" flags="$5" hint="$6"
    local wrapper="$7" tmp="$8"
    local value="${!variable:-}" output family backend wrapper_family version
    local -a words
    PREREQ_COMPILER_OK=0
    if [ -z "$value" ]; then
        prereq_problem "$label compiler: $variable is not set" \
            "sandbox_activate.sh sets $variable to the MPI compiler wrapper when MPI is loaded. Load MPI in sandbox_settings.sh, or set $variable there, $PREREQ_RELOAD."
        return
    fi
    read -r -a words <<< "$value"
    if ! command -v "${words[0]}" >/dev/null 2>&1; then
        prereq_problem "$label compiler not found: $variable=$value" "$hint"
        return
    fi
    printf '%s\n' "$source_text" > "$tmp/$source_name"
    # shellcheck disable=SC2086 # flags holds separate compiler options
    if ! output="$(cd "$tmp" && run_compiler "$value" $flags "$source_name" -o "$tmp/${source_name%.*}.out" 2>&1)"; then
        prereq_problem "$label compiler $variable=$value cannot build a test program" "$hint" "$output"
        return
    fi
    family="$(compiler_family "$value")"
    backend=""
    if [ -n "$wrapper" ]; then
        backend="$(mpi_wrapper_backend "$wrapper")"
    fi
    if [ -n "$backend" ] && [ "$backend" != "<unable to determine>" ]; then
        wrapper_family="$(compiler_family "$backend")"
        if [ "$family" != "$wrapper_family" ]; then
            prereq_problem "$variable=$value uses $family, but the MPI wrapper $wrapper uses $wrapper_family" \
                "Use the same compiler family as MPI: remove $variable from sandbox_settings.sh to use the MPI wrapper, or load an MPI built with $family, $PREREQ_RELOAD. See \"MPI Compiler Variables Are Not Set\" in docs/diagnostics.md."
            return
        fi
    fi
    version="$(run_compiler "$value" --version 2>/dev/null | head -n 1)"
    status_ok "$label compiler: $variable=$value${version:+ ($version)}"
    PREREQ_COMPILER_OK=1
}

prereq_check_compilers() {
    local tmp="$1"
    prereq_check_mpi_wrappers
    prereq_check_compiler CC "C" "sandbox_check.c" \
        'int main(void) { return 0; }' "" \
        "Check that the compiler and MPI modules load in sandbox_settings.sh, $PREREQ_RELOAD." \
        "$PREREQ_MPI_C" "$tmp"
    PREREQ_C_OK="$PREREQ_COMPILER_OK"
    prereq_check_compiler CXX "C++17" "sandbox_check.cpp" \
        '#include <optional>
#include <string_view>
int main() { std::optional<int> one = 1; std::string_view ok = "ok"; return (*one == 1 && ok.size() == 2) ? 0 : 1; }' \
        "-std=c++17" \
        "ngen needs a C++ compiler with C++17 support. Load a newer compiler, and an MPI built with it, in sandbox_settings.sh, $PREREQ_RELOAD." \
        "$PREREQ_MPI_CXX" "$tmp"
    PREREQ_CXX_OK="$PREREQ_COMPILER_OK"
    prereq_check_compiler FC "Fortran" "sandbox_check.f90" \
        'program sandbox_check
end program sandbox_check' "" \
        "The models and t-route need a Fortran compiler, such as gfortran or Intel Fortran. Load one, and an MPI built with it, in sandbox_settings.sh, $PREREQ_RELOAD." \
        "$PREREQ_MPI_FC" "$tmp"
    PREREQ_FC_OK="$PREREQ_COMPILER_OK"
}

prereq_check_cmake() {
    local version
    if ! command -v cmake >/dev/null 2>&1; then
        prereq_problem "CMake not found" \
            "ngen and the models need CMake 3.17 or newer. Load a CMake module in sandbox_settings.sh, or install CMake, $PREREQ_RELOAD."
        return 1
    fi
    version="$(cmake --version 2>/dev/null | sed -n '1s/^cmake version \([0-9][0-9.]*\).*/\1/p')"
    if [ -n "$version" ] && version_at_least "$version" 3.17; then
        status_ok "CMake $version: $(command -v cmake)"
        return 0
    fi
    prereq_problem "CMake ${version:-of unknown version} is older than 3.17: $(command -v cmake)" \
        "Load a newer CMake module in sandbox_settings.sh, or install a newer CMake, $PREREQ_RELOAD."
    return 1
}

prereq_library_hint() {
    case "$1" in
        MPI) echo "ngen needs MPI 3.0 or newer. Load an MPI module built with your C++ compiler in sandbox_settings.sh, $PREREQ_RELOAD." ;;
        Boost) echo "ngen needs the headers of Boost 1.86 or newer. Load a Boost module, or set BOOST_ROOT to an unpacked Boost release, in sandbox_settings.sh, $PREREQ_RELOAD. See docs/prerequisites.md." ;;
        SQLite3) echo "ngen needs SQLite3 with its headers (the development package). Load or install it, $PREREQ_RELOAD." ;;
        UDUNITS2) echo "ngen needs UDUNITS2 with its headers. Load or install it; if it is in a folder CMake does not search, set UDUNITS2_ROOT to that folder in sandbox_settings.sh, $PREREQ_RELOAD." ;;
        NetCDF) echo "ngen needs the NetCDF C library with its headers, in NETCDF_ROOT or a folder CMake searches (such as those in CMAKE_PREFIX_PATH). Load the NetCDF C module in sandbox_settings.sh (or install NetCDF C), $PREREQ_RELOAD." ;;
        *) echo "See docs/prerequisites.md." ;;
    esac
}

# The libraries ngen looks for, found the way ngen's CMake build finds them
# (scripts/bootstrap/prerequisites).
prereq_check_libraries() {
    local repo="$1" tmp="$2" log="$2/libraries.log" name status message
    local -a args=(-S "$repo/scripts/bootstrap/prerequisites" -B "$tmp/libraries")
    if [ -n "${NETCDF_ROOT:-}" ]; then
        args+=("-DNetCDF_ROOT=$NETCDF_ROOT/lib")
    fi
    if ! cmake "${args[@]}" >"$log" 2>&1; then
        prereq_problem "CMake could not check the libraries with CC=${CC:-} and CXX=${CXX:-}" \
            "See the CMake output above. The compilers must work with CMake; see \"ngen Or Model Build Missing\" in docs/diagnostics.md." \
            "$(grep -v '^--' "$log" | grep -v '^[[:space:]]*$' | head -n 6)"
        return
    fi
    while IFS='|' read -r _ name status message; do
        if [ "$status" = "OK" ]; then
            status_ok "$message"
        elif [ "$name" = "MPI" ] && [ -n "${PREREQ_MPI_MISSING:-}" ]; then
            # Already reported: the MPI compiler wrappers are missing.
            continue
        else
            prereq_problem "$message" "$(prereq_library_hint "$name")"
        fi
    done < <(sed -n 's/^-- \(SANDBOX_PREREQ|\)/\1/p' "$log")
}

# NetCDF-Fortran: nf-config, NETCDF_ROOT, and a netcdf module that the Fortran
# compiler can read (it must be built with the same compiler).
prereq_check_netcdf_fortran() {
    local tmp="$1" flags output
    if ! command -v nf-config >/dev/null 2>&1; then
        prereq_problem "NetCDF-Fortran's nf-config not found" \
            "The models and t-route need NetCDF-Fortran. Load the netcdf-fortran module built with your Fortran compiler in sandbox_settings.sh (or install it), $PREREQ_RELOAD."
        return
    fi
    status_ok "NetCDF-Fortran: $(command -v nf-config) ($(nf-config --version 2>/dev/null | head -n 1))"
    if [ -z "${NETCDF_ROOT:-}" ]; then
        prereq_problem "NETCDF_ROOT is not set" \
            "sandbox_activate.sh sets NETCDF_ROOT from nf-config. Source it again after loading NetCDF, or set NETCDF_ROOT in sandbox_settings.sh, $PREREQ_RELOAD."
    elif [ ! -d "$NETCDF_ROOT" ]; then
        prereq_problem "NETCDF_ROOT does not exist: $NETCDF_ROOT" \
            "Set NETCDF_ROOT in sandbox_settings.sh to the NetCDF-Fortran installation (nf-config --prefix), $PREREQ_RELOAD."
    fi
    if [ "${PREREQ_FC_OK:-0}" -ne 1 ]; then
        return
    fi
    flags="$(nf-config --fflags 2>/dev/null)"
    printf '%s\n' 'program sandbox_netcdf_check' '  use netcdf' '  implicit none' \
        '  print *, trim(nf90_inq_libvers())' 'end program sandbox_netcdf_check' > "$tmp/sandbox_netcdf_check.f90"
    # shellcheck disable=SC2086 # flags holds separate compiler options
    if output="$(cd "$tmp" && run_compiler "$FC" $flags -c sandbox_netcdf_check.f90 -o sandbox_netcdf_check.o 2>&1)"; then
        status_ok "The Fortran compiler reads NetCDF-Fortran's netcdf module"
    else
        prereq_problem "FC=$FC cannot use NetCDF-Fortran's netcdf module" \
            "NetCDF-Fortran must be built with the same Fortran compiler as FC. Load the netcdf-fortran module built with that compiler in sandbox_settings.sh, $PREREQ_RELOAD." \
            "$output"
    fi
}

# Whether ./bootstrap.sh --all --skip left out this step.
prereq_step_skipped() {
    case " ${SKIP_STEPS:-} " in
        *" $1 "*) return 0 ;;
    esac
    return 1
}

# macOS: t-route is built with Homebrew's gcc and netcdf-fortran.
prereq_check_homebrew() {
    local formula prefix
    if ! command -v brew >/dev/null 2>&1; then
        prereq_problem "Homebrew not found" \
            "On macOS, t-route is built with Homebrew's gcc and netcdf-fortran (see docs/prerequisites.md). Install them, then run ./bootstrap.sh --all again."
    else
        for formula in gcc netcdf-fortran; do
            prefix="$(brew --prefix "$formula" 2>/dev/null || true)"
            if [ -n "$prefix" ] && [ -d "$prefix" ]; then
                status_ok "Homebrew $formula: $prefix"
            else
                prereq_problem "Homebrew's $formula is not installed" \
                    "On macOS, t-route is built with Homebrew's gcc and netcdf-fortran (see docs/prerequisites.md). Install $formula, then run ./bootstrap.sh --all again."
            fi
        done
    fi
}

# macOS: Homebrew for t-route, and your own R with the subsetting packages
# for subsetting. A step left out with ./bootstrap.sh --all --skip is not
# checked.
prereq_check_macos() {
    local rscript package missing=""
    if ! prereq_step_skipped troute; then
        prereq_check_homebrew
    fi
    if prereq_step_skipped subset; then
        return
    fi

    rscript="$(command -v Rscript 2>/dev/null || true)"
    if [ -z "$rscript" ]; then
        prereq_problem "Rscript not found; on macOS, subsetting uses your own R" \
            "Install R from https://cran.r-project.org/bin/macosx/, then the subsetting packages: Rscript src/sandbox_subset/install_load_libs.R --install. See \"Step 4\" in docs/install_details.md."
        return
    fi
    for package in sf terra hfsubsetR zonal; do
        if ! "$rscript" -e "quit(status = ifelse(requireNamespace('$package', quietly = TRUE), 0, 1))" >/dev/null 2>&1; then
            missing="$missing $package"
        fi
    done
    if [ -z "$missing" ]; then
        status_ok "R subsetting packages: $rscript"
    else
        prereq_problem "R packages for subsetting are missing:$missing" \
            "Install them: Rscript src/sandbox_subset/install_load_libs.R --install (or open that file in RStudio and click Source). See \"Missing Subsetting R Packages\" in docs/diagnostics.md."
    fi
}

# Everything the build steps need. Prints a report and returns non-zero when
# any problem was found.
check_build_prerequisites() {
    local repo="$1" tmp
    prereq_reset
    echo ""
    echo "Build Prerequisites"
    echo "==================="
    echo "Checked before anything is built; see docs/prerequisites.md."
    echo ""
    echo "Environment"
    if ! prereq_check_activation "$repo"; then
        return 1
    fi
    prereq_check_writable "Build folder" "$SANDBOX_BUILD_DIR" SANDBOX_BUILD_DIR
    prereq_check_writable "Data folder" "${SANDBOX_DATA_DIR:-$repo/data}" SANDBOX_DATA_DIR
    prereq_check_sources "$repo"
    prereq_check_environment_tool
    prereq_check_internet
    echo ""

    tmp="$(mktemp -d "${TMPDIR:-/tmp}/sandbox_prerequisites.XXXXXX")" || return 1
    echo "Compilers"
    prereq_check_compilers "$tmp"
    echo ""
    echo "Build Tools and Libraries"
    if prereq_check_cmake; then
        if [ "${PREREQ_C_OK:-0}" -eq 1 ] && [ "${PREREQ_CXX_OK:-0}" -eq 1 ]; then
            prereq_check_libraries "$repo" "$tmp"
        else
            status_warn "ngen's libraries are checked once the C and C++ compilers work"
        fi
    fi
    prereq_check_netcdf_fortran "$tmp"
    if [ "$(uname -s)" = "Darwin" ]; then
        if ! prereq_step_skipped subset || ! prereq_step_skipped troute; then
            echo ""
            echo "macOS"
            prereq_check_macos
        fi
    fi
    rm -rf "$tmp"

    [ "${#PREREQ_PROBLEMS[@]}" -eq 0 ]
}
