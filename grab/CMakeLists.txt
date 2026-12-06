cmake_minimum_required(VERSION 3.16)
project(ps5grab C)

set(CHIAKI_DIR "" CACHE PATH "chiaki-ng kaynak klasoru")
if(NOT CHIAKI_DIR)
	message(FATAL_ERROR "-DCHIAKI_DIR=<chiaki-ng> gerekli")
endif()

# Bagimliliklarin .a surumlerini sec: calisma imajinda yalniz glibc kalsin.
set(CMAKE_FIND_LIBRARY_SUFFIXES .a)

add_subdirectory(${CHIAKI_DIR} chiaki EXCLUDE_FROM_ALL)

find_package(PkgConfig REQUIRED)
pkg_search_module(PS5GRAB_JSONC REQUIRED json-c IMPORTED_TARGET)

add_executable(ps5grab ps5grab.c)
target_link_libraries(ps5grab chiaki-lib PkgConfig::PS5GRAB_JSONC)
install(TARGETS ps5grab DESTINATION bin)
