# syntax=docker/dockerfile:1
#
# NextGenSandbox image: ngen, the models, t-route, and the Sandbox and forcing
# environments, built by ./bootstrap.sh exactly as on any Linux computer.
#
# Build from the repository folder, with its submodules checked out:
#   docker build -f docker/Dockerfile -t nextgen-sandbox .
# The full image, which adds the R subsetting environment (sandbox --subset):
#   docker build -f docker/Dockerfile --build-arg SANDBOX_SKIP= -t nextgen-sandbox:full .
#
# Guide: docs/container.md
#
# Two stages: "build" installs the build prerequisites (docs/prerequisites.md)
# and runs ./bootstrap.sh --all; the final image has their runtime libraries
# only, and the repository with its build folder at the same path,
# /opt/sandbox, because the environments and the builds hold absolute paths.

ARG UBUNTU_VERSION=24.04

# -----------------------------------------------------------------------------
# Build stage
# -----------------------------------------------------------------------------
FROM ubuntu:${UBUNTU_VERSION} AS build

SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ARG DEBIAN_FRONTEND=noninteractive

# The build prerequisites of docs/prerequisites.md, and Git and curl for the
# bootstrap (it clones ngen and the models, and downloads pixi).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential gfortran cmake git curl ca-certificates bzip2 \
        openmpi-bin libopenmpi-dev \
        libnetcdf-dev libnetcdff-dev \
        libudunits2-dev libsqlite3-dev libexpat1-dev \
    && rm -rf /var/lib/apt/lists/*

# ngen needs Boost 1.86 or newer, and only its headers; Ubuntu 24.04 has 1.83.
ARG BOOST_VERSION=1.88.0
ARG BOOST_SHA256=46d9d2c06637b219270877c9e16155cbd015b6dc84349af064c088e9b5b12f7b
RUN boost="boost_${BOOST_VERSION//./_}" \
    && curl -fsSL -o /tmp/boost.tar.bz2 \
        "https://archives.boost.io/release/${BOOST_VERSION}/source/${boost}.tar.bz2" \
    && echo "${BOOST_SHA256}  /tmp/boost.tar.bz2" | sha256sum -c - \
    && tar -xjf /tmp/boost.tar.bz2 -C /opt "${boost}/boost" \
    && mv "/opt/${boost}" /opt/boost \
    && rm /tmp/boost.tar.bz2

WORKDIR /opt/sandbox
COPY . /opt/sandbox

# Build steps that --all leaves out (./bootstrap.sh --all --skip, steps
# separated by commas). The default image has no R subsetting environment;
# SANDBOX_SKIP= (empty) builds the full image, with every step.
ARG SANDBOX_SKIP=subset
ARG SANDBOX_BUILD_JOBS=4
ENV BOOST_ROOT=/opt/boost

# One step, so the downloads and the intermediate build files removed at the
# end never reach a layer.
RUN export SANDBOX_BUILD_JOBS="${SANDBOX_BUILD_JOBS}" \
    && source ./sandbox_activate.sh \
    && ./bootstrap.sh --all ${SANDBOX_SKIP:+--skip "${SANDBOX_SKIP}"} \
    && rm -rf build/pixi_cache build/pip_cache build/tmp \
    && find build/ngen \( -name '*.o' -o -name '*.a' \) -type f -delete

# -----------------------------------------------------------------------------
# Final image
# -----------------------------------------------------------------------------
FROM ubuntu:${UBUNTU_VERSION}

SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ARG DEBIAN_FRONTEND=noninteractive

# Runtime libraries of the build prerequisites, OpenMPI's mpirun, and Git and
# curl for ./bootstrap.sh --check and downloads.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl git \
        openmpi-bin libopenmpi3t64 \
        libnetcdf19t64 libnetcdff7 \
        libudunits2-0 libsqlite3-0 libexpat1 libgfortran5 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /opt/sandbox /opt/sandbox

# Downloaded data (sandbox download, the hydrofabric) goes to /data, and your
# project is in /work: mount host folders there.
# OpenMPI refuses to run as root, Docker's default user, unless told it may;
# its single-copy shared memory transport needs a permission containers lack.
ENV SANDBOX_DATA_DIR=/data \
    OMPI_ALLOW_RUN_AS_ROOT=1 \
    OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1 \
    OMPI_MCA_btl_vader_single_copy_mechanism=none
RUN mkdir -p /data /work && chmod 1777 /data /work

# Every library ngen, the models, and t-route link to is in the image. In the
# full image, the R subsetting packages and WhiteboxTools pass the same check
# sandbox --subset runs before subsetting.
ARG SANDBOX_SKIP=subset
RUN source /opt/sandbox/sandbox_activate.sh >/dev/null \
    && missing="$( { ldd "$NGEN_DIR/cmake_build/ngen"; \
        find "$NGEN_DIR/extern" -path '*cmake_build*' -name '*.so*' -type f -exec ldd {} \; ; \
        find "$SANDBOX_ENV"/lib/python3*/site-packages -path '*troute*' -name '*.so' -type f -exec ldd {} \; ; \
        } | grep 'not found' | sort -u || true)" \
    && if [ -n "$missing" ]; then echo "Missing libraries:"; echo "$missing"; exit 1; fi \
    && sandbox --help >/dev/null \
    && python -c "import nwm_routing, torch" \
    && case ",${SANDBOX_SKIP}," in \
        *,subset,*) ;; \
        *) subset_env="$SANDBOX_BUILD_DIR/rvenv/venv_subset" \
            && PATH="$subset_env/bin:$PATH" \
                R_LIBS_USER="$subset_env/lib/R/library" \
                PROJ_LIB="$subset_env/share/proj" \
                "$subset_env/bin/Rscript" \
                "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --check ;; \
    esac

WORKDIR /work
ENTRYPOINT ["/bin/bash", "/opt/sandbox/docker/entrypoint.sh"]
CMD ["bash"]
