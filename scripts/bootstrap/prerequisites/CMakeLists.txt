# Library checks for ./bootstrap.sh --all. They look for the libraries ngen
# needs the way ngen's CMakeLists.txt looks for them, so a missing one is
# reported before the build starts. Nothing is required here: each check
# prints one line,
#   SANDBOX_PREREQ|<name>|OK|<message>   or   SANDBOX_PREREQ|<name>|MISSING|<message>
# and scripts/bootstrap/check_prerequisites.sh turns them into a report.
# Keep the find_package calls in step with ngen's (scripts/bootstrap/build_models.sh
# pins the ngen commit).
cmake_minimum_required(VERSION 3.17...3.26)
# The same search policies as ngen: <PackageName>_ROOT and <PACKAGENAME>_ROOT,
# as variables or environment variables, such as NETCDF_ROOT and BOOST_ROOT.
cmake_policy(SET CMP0074 NEW)
if(POLICY CMP0144)
    cmake_policy(SET CMP0144 NEW)
endif()
project(sandbox_prerequisites LANGUAGES C CXX)
list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}")

function(sandbox_report name status message)
    message(STATUS "SANDBOX_PREREQ|${name}|${status}|${message}")
endfunction()

find_package(MPI 3.0 COMPONENTS CXX QUIET)
if(MPI_CXX_FOUND)
    sandbox_report(MPI OK "MPI ${MPI_CXX_VERSION} for C++")
else()
    sandbox_report(MPI MISSING "MPI 3.0 or newer for C++ was not found")
endif()

set(Boost_USE_STATIC_LIBS OFF)
set(Boost_USE_MULTITHREADED ON)
set(Boost_USE_STATIC_RUNTIME OFF)
find_package(Boost 1.86.0 QUIET)
if(Boost_FOUND)
    sandbox_report(Boost OK "Boost ${Boost_VERSION}: ${Boost_INCLUDE_DIRS}")
else()
    find_package(Boost QUIET)
    if(Boost_FOUND)
        sandbox_report(Boost MISSING "Boost ${Boost_VERSION} was found (${Boost_INCLUDE_DIRS}), but ngen needs 1.86 or newer")
    else()
        sandbox_report(Boost MISSING "Boost 1.86 or newer was not found")
    endif()
endif()

find_package(SQLite3 QUIET)
if(SQLite3_FOUND)
    sandbox_report(SQLite3 OK "SQLite3 ${SQLite3_VERSION}: ${SQLite3_INCLUDE_DIRS}")
else()
    sandbox_report(SQLite3 MISSING "SQLite3 (library and headers) was not found")
endif()

find_package(UDUNITS2 QUIET)
if(UDUNITS2_FOUND)
    sandbox_report(UDUNITS2 OK "UDUNITS2: ${UDUNITS2_INCLUDE_DIR}")
else()
    sandbox_report(UDUNITS2 MISSING "UDUNITS2 (library and headers) was not found")
endif()

find_package(NetCDF QUIET)
if(NetCDF_FOUND)
    sandbox_report(NetCDF OK "NetCDF C ${NetCDF_VERSION}: ${NetCDF_INCLUDE_DIR}")
else()
    sandbox_report(NetCDF MISSING "The NetCDF C library and headers were not found")
endif()
