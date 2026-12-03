/* Ordinary NRO deployment: the disabled UI has an explicit failure path.
 * No installation, title registration, Hekate or boot payload code is linked.
 */
#include "launcher_forwarder.h"
#include "launcher_ui.h"
void launcher_forwarder_run(struct ui *ui, const struct wine_nx_launcher_options *options,
    const struct launcher_forwarder_game *game, char *key, size_t key_size,
    int (*pick)(void *, char *, size_t), void *opaque)
{
    (void)options; (void)game; (void)key; (void)key_size; (void)pick; (void)opaque;
    ui_message(ui, "Autorun", "Start AutorunV2.nro from hbmenu. HOME installation is unavailable in this port.");
}
