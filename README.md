# Pioneer VSX-528 for Home Assistant (1.0.1)

Custom integration using the receiver TCP control interface (default port 8102). Supports power, volume, mute, source selection, listening-mode group cycling, NET RADIO menu browsing, and optional local YTuner favorites.

## HACS custom repository
1. In HACS, add the repository URL as a custom **Integration** repository, then install.
2. Restart Home Assistant. Go to **Settings > Devices & services > Add integration > Pioneer VSX-528**.
3. Enter the receiver's IP and TCP port (default `8102`). Optionally set the YTuner `stations.ini` path, which must exist **inside the Home Assistant container** and be writable to add favorites.
