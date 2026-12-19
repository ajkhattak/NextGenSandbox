# Finds UDUNITS2 the way ngen's cmake/FindUDUNITS2.cmake does.
find_library(UDUNITS2_LIBRARY udunits2
    PATHS "${UDUNITS2_ROOT}/lib")
get_filename_component(UDUNITS2_LIBRARY_DIR "${UDUNITS2_LIBRARY}" PATH)
find_path(UDUNITS2_INCLUDE_DIR udunits2.h
    PATHS "${UDUNITS2_ROOT}/include"
    HINTS "${UDUNITS2_LIBRARY_DIR}/../include"
    PATH_SUFFIXES "udunits2")

include(FindPackageHandleStandardArgs)
find_package_handle_standard_args(UDUNITS2
    DEFAULT_MSG UDUNITS2_LIBRARY UDUNITS2_INCLUDE_DIR)
