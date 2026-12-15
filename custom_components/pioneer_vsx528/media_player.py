from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)

from .const import DOMAIN, SOURCES

CODE_TO_SOURCE = {code: name for name, code in SOURCES.items()}


async def async_setup_entry(hass, entry, async_add_entities):
    client = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([PioneerPlayer(client, entry.title)])


class PioneerPlayer(MediaPlayerEntity):
    _attr_should_poll = False
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, client, name):
        self.client = client
        self._attr_name = name
        self._attr_unique_id = f"pioneer_vsx528_{client.host}_{client.port}"
        self._attr_source_list = list(SOURCES.keys())
        self._unsub = None

    async def async_added_to_hass(self):
        self._unsub = self.client.subscribe(self.async_write_ha_state)

    async def async_will_remove_from_hass(self):
        if self._unsub:
            self._unsub()

    @property
    def available(self):
        return self.client.connected

    @property
    def state(self):
        if self.client.power is None:
            return None
        return MediaPlayerState.ON if self.client.power else MediaPlayerState.OFF

    @property
    def volume_level(self):
        return self.client.volume

    @property
    def is_volume_muted(self):
        return self.client.muted

    @property
    def source(self):
        return CODE_TO_SOURCE.get(self.client.source_code)

    @property
    def source_list(self):
        return [name for name in SOURCES if name not in ("Video", "Pandora", "Favorites")]

    @property
    def extra_state_attributes(self):
        return {
            "netradio_title": self.client.title,
            "netradio_screen_type": self.client.screen_type,
            "netradio_playback": self.client.playback,
            "netradio_items": self.client.items,
            "netradio_start": self.client.start,
            "netradio_end": self.client.end,
            "netradio_total": self.client.total,
            "netradio_selected": self.client.selected,
            "ytuner_is_favorite": self.client.is_current_station_favorite(),
            "ytuner_genres": self.client.favorite_genres,
        }

    async def async_turn_on(self):
        await self.client.send("PO")

    async def async_turn_off(self):
        await self.client.send("PF")

    async def async_set_volume_level(self, volume):
        await self.client.send(f"{round(min(1.0, max(0.0, volume)) * 161):03d}VL")

    async def async_volume_up(self):
        await self.client.send("VU")

    async def async_volume_down(self):
        await self.client.send("VD")

    async def async_mute_volume(self, mute):
        await self.client.send("MO" if mute else "MF")

    async def async_select_source(self, source):
        code = SOURCES.get(source)
        if code and source not in ("Video", "Pandora", "Favorites"):
            await self.client.send(f"{code}FN")
