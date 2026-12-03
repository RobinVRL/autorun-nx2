/* NX2 has no verified HOME-menu forwarder installer. Fail closed. */
#include <switch.h>
#include "forwarder.h"

void (*wine_nx_forwarder_report)(const char *line);

unsigned long long wine_nx_forwarder_title_id(const char *nro_path, const char *args)
{
    (void)nro_path;
    (void)args;
    return 0;
}

unsigned long long wine_nx_forwarder_game_title_id(unsigned int game_id)
{
    (void)game_id;
    return 0;
}

unsigned int wine_nx_forwarder_install(const struct wine_nx_forwarder *request, const char **step)
{
    (void)request;
    if (step) *step = "HOME-menu forwarders are unavailable on NX2";
    if (wine_nx_forwarder_report) wine_nx_forwarder_report("HOME-menu forwarders are unavailable on NX2");
    return MAKERESULT(Module_Libnx, LibnxError_NotInitialized);
}
