# Finds the NetCDF C library the way ngen's cmake/FindNetCDF.cmake does.
find_path(NetCDF_INCLUDE_DIR NAMES netcdf.h)
find_library(NetCDF_LIBRARY NAMES netcdf)

if(NetCDF_INCLUDE_DIR AND EXISTS "${NetCDF_INCLUDE_DIR}/netcdf_meta.h")
    file(STRINGS "${NetCDF_INCLUDE_DIR}/netcdf_meta.h" _netcdf_ver
        REGEX "#define[ \t]+NC_VERSION_(MAJOR|MINOR|PATCH)")
    string(REGEX REPLACE ".*NC_VERSION_MAJOR *\([0-9]*\).*" "\\1" _major "${_netcdf_ver}")
    string(REGEX REPLACE ".*NC_VERSION_MINOR *\([0-9]*\).*" "\\1" _minor "${_netcdf_ver}")
    string(REGEX REPLACE ".*NC_VERSION_PATCH *\([0-9]*\).*" "\\1" _patch "${_netcdf_ver}")
    set(NetCDF_VERSION "${_major}.${_minor}.${_patch}")
endif()

include(FindPackageHandleStandardArgs)
find_package_handle_standard_args(NetCDF
    REQUIRED_VARS NetCDF_LIBRARY NetCDF_INCLUDE_DIR)
