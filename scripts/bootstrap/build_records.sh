# Build records: what each compiled component was built from, so that
# ./bootstrap.sh skips a component that is already up to date and rebuilds it
# when something it depends on changed (a pinned commit, the compilers, local
# source edits). --rebuild builds the requested components regardless.
#
# Each record is a few "key=value" lines in
#   $SANDBOX_BUILD_DIR/.build_records/<name>
# written after a successful build. Sourced by build_models.sh and
# build_sandbox.sh.

build_record_file() {
    printf "%s\n" "${SANDBOX_BUILD_DIR:?}/.build_records/$1"
}

sha256_stdin() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum | cut -d' ' -f1
    else
        shasum -a 256 | cut -d' ' -f1
    fi
}

# The compilers a build uses: the resolved path of CC, CXX, and FC, and the
# first line of each one's --version (which changes with the compiler module).
compiler_fingerprint() {
    local var value path
    for var in CC CXX FC; do
        eval "value=\${$var:-}"
        if [ -z "$value" ]; then
            printf "%s=\n" "$var"
            continue
        fi
        path="$(command -v "$value" 2>/dev/null || printf "%s" "$value")"
        printf "%s=%s | %s\n" "$var" "$path" "$("$value" --version 2>/dev/null | head -n 1)"
    done
}

# The Sandbox Python environment that ngen embeds and t-route installs into: its
# location, its Python major.minor version, and its NumPy major version (the
# parts whose change breaks compiled code; patch releases do not).
python_fingerprint() {
    local env_dir="${SANDBOX_ENV:-}" python resolved="" py="" np=""
    python="$env_dir/bin/python"
    if [ -x "$python" ]; then
        resolved="$(cd "$env_dir" 2>/dev/null && pwd -P)"
        py="$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
        np="$("$python" -c 'import numpy; print(numpy.__version__.split(".")[0])' 2>/dev/null)"
    fi
    printf "python_env=%s\npython=%s\nnumpy=%s\n" "$resolved" "$py" "$np"
}

write_build_record() {
    local file
    file="$(build_record_file "$1")"
    mkdir -p "$(dirname "$file")" || return 1
    printf "%s\n" "$2" > "$file"
}

remove_build_record() {
    rm -f "$(build_record_file "$1")"
}

# Print what differs between a component's record and the expected inputs, as
# a short phrase such as "commit, CC" ("" when they match).
build_record_changes() {
    local file line key changed=""
    file="$(build_record_file "$1")"
    if [ ! -f "$file" ]; then
        printf "no record of an earlier build"
        return
    fi
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        if ! grep -qxF -- "$line" "$file"; then
            key="${line%%=*}"
            changed="${changed:+$changed, }$key"
        fi
    done <<EOF
$2
EOF
    printf "%s" "$changed"
}

# Decide whether a component must be built; print why when it is skipped or
# rebuilt. Arguments: record name, label, expected record, and "yes" when the
# component's output exists. Returns 0 to build, 1 to skip.
# SANDBOX_REBUILD=true (./bootstrap.sh --rebuild or --clean) always builds.
component_needs_build() {
    local name="$1" label="$2" expected="$3" built="$4" changes

    if [ "${SANDBOX_REBUILD:-false}" = true ]; then
        echo "$label: rebuilding (--rebuild)"
        return 0
    fi
    if [ "$built" != yes ]; then
        echo "$label: not built yet; building"
        return 0
    fi
    changes="$(build_record_changes "$name" "$expected")"
    if [ -z "$changes" ]; then
        echo "$label is up to date; skipping. Use --rebuild to build it again."
        return 1
    fi
    if [ "$changes" = "no record of an earlier build" ]; then
        echo "$label: no build record yet; rebuilding once to record it"
    else
        echo "$label: $changes changed since it was built; rebuilding"
    fi
    return 0
}

# Print one CMake cache value, or nothing.
cmake_cached_value() {
    local cache="$1" key="$2"
    [ -f "$cache" ] || return 0
    sed -n "s/^${key}:[^=]*=//p" "$cache" | head -n 1
}

# Succeed when a CMake build in $1 was configured with the current CC, CXX, and
# FC (compilers the cache does not record are not compared). Used to adopt
# builds made before build records existed.
cmake_build_uses_current_compilers() {
    local cache="$1/CMakeCache.txt" var key value cached
    [ -f "$cache" ] || return 1
    for var in CC:CMAKE_C_COMPILER CXX:CMAKE_CXX_COMPILER FC:CMAKE_Fortran_COMPILER; do
        eval "value=\${${var%%:*}:-}"
        key="${var#*:}"
        cached="$(cmake_cached_value "$cache" "$key")"
        [ -n "$cached" ] && [ -n "$value" ] || continue
        [ "$cached" = "$(command -v "$value" 2>/dev/null || printf "%s" "$value")" ] || return 1
    done
    return 0
}

# Adopt a build made before build records existed: record it when its
# checkout is at the pinned commit and CMake used the current compilers. Used
# for the models only; ngen and t-route are rebuilt once instead.
adopt_existing_build() {
    local name="$1" label="$2" expected="$3" checkout="$4" commit="$5" cmake_dir="$6"

    [ -f "$(build_record_file "$name")" ] && return 1
    [ "$(git -C "$checkout" rev-parse HEAD 2>/dev/null)" = "$commit" ] || return 1
    cmake_build_uses_current_compilers "$cmake_dir" || return 1
    write_build_record "$name" "$expected" || return 1
    echo "$label is already built at its pinned commit; recorded it and skipping. Use --rebuild to build it again."
}
