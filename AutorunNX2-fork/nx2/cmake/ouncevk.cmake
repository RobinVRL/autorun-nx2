# This is the real Wine Vulkan Unix bridge. OunceVK is statically linked; it
# supplies vkGet*ProcAddr and the NN VI surface, not mesa-switch's ICD API.
target_sources(wine-win32u-real PRIVATE ../dlls/win32u/winnx_vulkan.c)
target_compile_definitions(wine-win32u-real PRIVATE WINE_NX_MESA_SWITCH WINE_NX_OUNCEVK)
target_compile_definitions(wine-virtual-real PRIVATE WINE_NX_MESA_SWITCH WINE_NX_OUNCEVK)
target_compile_definitions(wine-nx-runtime PRIVATE WINE_NX_MESA_SWITCH WINE_NX_OUNCEVK)
target_sources(wine-nx-runtime PRIVATE source/vulkan_probe.c)
add_library(wine-winevulkan-unix-real OBJECT
    ../dlls/winevulkan/vulkan.c ../dlls/winevulkan/vulkan_thunks.c
    source/winevulkan_unix.c)
target_compile_definitions(wine-winevulkan-unix-real PRIVATE
    ${WINE_SWITCH_NTDLL_DEFS} WINE_NX_OUNCEVK
    __wine_unix_call_funcs=wine_nx_winevulkan_unix_funcs
    __wine_unix_call_wow64_funcs=wine_nx_winevulkan_wow64_unix_funcs)
target_compile_options(wine-winevulkan-unix-real PRIVATE
    -std=gnu11 -ffunction-sections -fdata-sections -Werror=implicit-function-declaration)
target_include_directories(wine-winevulkan-unix-real PRIVATE
    ${WINE_SWITCH_WIN32U_INCLUDES} "${CMAKE_CURRENT_SOURCE_DIR}/../dlls/winevulkan")
target_sources(wine-nx-runtime PRIVATE $<TARGET_OBJECTS:wine-winevulkan-unix-real>)
# OunceVK's GL archive includes the Vulkan core. Linking the separate Vulkan
# archive as well pulls two definitions of the native entry points.
set(SWITCH_EGL "${PORTLIBS_SWITCH2}/lib/libouncevk-gl.a")
set(SWITCH_GLAPI "")
set(SWITCH_DRM_NOUVEAU "")
foreach(lib ouncevk-gl)
    if(NOT EXISTS "${PORTLIBS_SWITCH2}/lib/lib${lib}.a")
        message(FATAL_ERROR "Missing Switch 2 graphics/JIT library: lib${lib}.a")
    endif()
endforeach()
# libkaihen.a is INPUT(kaihen-jit.o), not an archive; CMake may repeat library
# dependencies. Supply that object exactly once as an executable source.
if(NOT EXISTS "${PORTLIBS_SWITCH2}/lib/kaihen-jit.o")
    message(FATAL_ERROR "Missing Switch 2 kaihen-jit.o")
endif()
target_sources(wine-nx-runtime PRIVATE "${PORTLIBS_SWITCH2}/lib/kaihen-jit.o")
# Do not add mesa-switch ICD, NAK shader-compiler wrappers, LSFG, or Switch 1
# nouveau archives. GPU sharing has a truthful unsupported path in the driver.
