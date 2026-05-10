# Minimal CMakeLists for building only the egorec_reader Python extension
# Used by Dockerfile.gpu — avoids requiring librealsense2 / turbojpeg
cmake_minimum_required(VERSION 3.16)
project(egorec_reader_ext LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(PkgConfig REQUIRED)
pkg_check_modules(ZSTD REQUIRED IMPORTED_TARGET libzstd)
pkg_check_modules(AVCODEC REQUIRED IMPORTED_TARGET libavcodec)
pkg_check_modules(AVUTIL REQUIRED IMPORTED_TARGET libavutil)
pkg_check_modules(SWSCALE REQUIRED IMPORTED_TARGET libswscale)

include(FetchContent)

# Zdepth depth compressor (disable tests to avoid build errors)
set(BUILD_TESTING OFF CACHE BOOL "" FORCE)
set(ZDEPTH_BUILD_TESTS OFF CACHE BOOL "" FORCE)
# Exclude test targets via EXCLUDE_FROM_ALL
set(FETCHCONTENT_QUIET ON)
if(NOT TARGET zstd)
    add_library(zstd INTERFACE)
    target_link_libraries(zstd INTERFACE PkgConfig::ZSTD)
endif()
install(TARGETS zstd EXPORT zdepth)
FetchContent_Declare(zdepth
    GIT_REPOSITORY https://github.com/catid/Zdepth.git
    GIT_TAG        master
)
FetchContent_GetProperties(zdepth)
if(NOT zdepth_POPULATED)
    FetchContent_Populate(zdepth)
    add_subdirectory(${zdepth_SOURCE_DIR} ${zdepth_BINARY_DIR} EXCLUDE_FROM_ALL)
endif()

# pybind11
FetchContent_Declare(pybind11
    GIT_REPOSITORY https://github.com/pybind/pybind11.git
    GIT_TAG        v2.13.6
)
FetchContent_MakeAvailable(pybind11)

find_package(Python3 COMPONENTS Interpreter Development REQUIRED)

# Build the extension module
pybind11_add_module(egorec_reader
    ${EGO_RECORDER_SRC}/src/python/egorec_reader.cpp
    ${EGO_RECORDER_SRC}/src/compression/zdepth_compressor.cpp
)
target_include_directories(egorec_reader PRIVATE ${EGO_RECORDER_SRC}/src)
target_link_libraries(egorec_reader PRIVATE
    zdepth
    PkgConfig::ZSTD
    PkgConfig::AVCODEC
    PkgConfig::AVUTIL
    PkgConfig::SWSCALE
)
set_target_properties(egorec_reader PROPERTIES
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
)
