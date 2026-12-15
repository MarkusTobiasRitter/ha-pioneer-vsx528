# Pioneer VSX-528 for Home Assistant (0.2.0 beta 1)

Custom integration using the receiver TCP control interface (default port 8102). Supports power, volume, mute, source selection, listening-mode group cycling, NET RADIO menu browsing, and optional local YTuner favorites.

## HACS custom repository
1. Create a public GitHub repository named `ha-pioneer-vsx528` and upload the **contents** of this folder to its root.
2. Replace `OWNER` in `custom_components/pioneer_vsx528/manifest.json` with your GitHub username.
3. In HACS, add the repository URL as a custom **Integration** repository, then install.
4. Restart Home Assistant. Go to **Settings > Devices & services > Add integration > Pioneer VSX-528**.
5. Enter the receiver's IP and TCP port (default `8102`). Optionally set the YTuner `stations.ini` path, which must exist **inside the Home Assistant container** and be writable to add favorites.

## Migrating from the YAML version
**Back up the entire existing integration and Home Assistant configuration first.** Remove the old `pioneer_vsx528:` block from `configuration.yaml` before restarting with this release. Do not run the old and new versions concurrently. The entity unique ID uses the existing `pioneer_vsx528_<host>_<port>` pattern to minimize entity-ID changes, but verify your dashboard entity after migration.

The Lovelace card is distributed separately and is **not** included in this repository. Your existing card can continue to use the `pioneer_vsx528.menu`, `pioneer_vsx528.sound_group`, and `pioneer_vsx528.add_favorite` services.

## Notes
- Beta release: syntax-checked, not yet tested against a live receiver / Home Assistant instance.
- The setup wizard checks TCP connectivity, not the exact receiver model.
- The YTuner favorites file is a local path. For a Docker installation, mount the file into the Home Assistant container.
- Only one receiver can be configured in this beta.
- Video, Pandora and Favorites are hidden from the source selector; the YTuner favorites feature is retained.
