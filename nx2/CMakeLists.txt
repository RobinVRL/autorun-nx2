cmake_minimum_required(VERSION 3.18)
project(autorun_nx2_probe LANGUAGES C)

# This is the independently buildable Switch 2 platform bring-up target.
# The real upstream Wine runtime is in ../upstream/horizon-wine/.
if(NOT NINTENDO_SWITCH2)
    message(FATAL_ERROR "Autorun NX2 requires libounce's Switch2.cmake toolchain")
endif()

add_executable(autorun-nx2-probe probe.c)
set_target_properties(autorun-nx2-probe PROPERTIES
    SUFFIX ".elf"
    C_STANDARD 11
    C_STANDARD_REQUIRED YES
)
target_compile_options(autorun-nx2-probe PRIVATE -Wall -Wextra -Werror)
target_compile_definitions(autorun-nx2-probe PRIVATE AUTORUN_NX2_PROBE=1)
target_link_libraries(autorun-nx2-probe PRIVATE nx kaihen)
nx_create_nro(autorun-nx2-probe)

# Independent real OunceVK driver capability test. Creates a real Vulkan
# instance and queries the physical devices/extensions on Switch 2 hardware.
add_executable(autorun-nx2-vulkan-probe vulkan_probe.c)
set_target_properties(autorun-nx2-vulkan-probe PROPERTIES
    SUFFIX ".elf"
    C_STANDARD 11
    C_STANDARD_REQUIRED YES
)
target_compile_options(autorun-nx2-vulkan-probe PRIVATE -Wall -Wextra -Werror)
target_link_libraries(autorun-nx2-vulkan-probe PRIVATE vulkan nx)
nx_create_nro(autorun-nx2-vulkan-probe)
