"""Pioneer VSX-528 integration using a persistent TCP connection."""
import asyncio
from datetime import timedelta
import json
import logging
import os
import re
import urllib.parse
import urllib.request

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
import voluptuous as vol

from .const import DOMAIN, MODES

_LOGGER = logging.getLogger(__name__)

DEFAULT_STATIONS_INI = "/config/ytuner/config/stations.ini"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _normalize_name(name: str) -> str:
    s = (name or "").strip().lower()
    return re.sub(r"\s+", " ", s)


class PioneerClient:
    def __init__(self, hass, host, port, stations_ini=DEFAULT_STATIONS_INI):
        self.hass, self.host, self.port = hass, host, port
        self.stations_ini = stations_ini
        self.connected = False
        self.power = None
        self.volume = None
        self.muted = None
        self.source_code = None
        self.title = ""
        self.screen_type = None
        self.playback = {}
        self.items = []
        self.start = 1
        self.end = 0
        self.total = 0
        self.selected = None
        self._reader = None
        self._writer = None
        self._task = None
        self._lock = asyncio.Lock()
        self._listeners = []
        self._page_items = {}
        self._expected = None
        self._got = 0
        self.favorite_genres = []
        self.favorite_stations = []
        self._last_ini_mtime = None

    def _reload_favorites_sync(self, force: bool = False):
        if not self.stations_ini or not os.path.exists(self.stations_ini):
            self.favorite_genres = []
            self.favorite_stations = []
            self._last_ini_mtime = None
            return
        try:
            mtime = os.path.getmtime(self.stations_ini)
            if not force and self._last_ini_mtime == mtime:
                return
            genres = []
            stations = []
            with open(self.stations_ini, "r", encoding="utf-8-sig", errors="ignore") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith(("#", ";")):
                        continue
                    if line.startswith("[") and line.endswith("]"):
                        sec = line[1:-1].strip()
                        if sec and sec not in genres:
                            genres.append(sec)
                    elif "=" in line:
                        name = line.split("=", 1)[0].strip()
                        if name:
                            stations.append(name)
            self.favorite_genres = genres
            self.favorite_stations = stations
            self._last_ini_mtime = mtime
        except Exception as err:
            _LOGGER.debug("Could not read stations.ini (%s): %s", self.stations_ini, err)

    async def reload_favorites(self, force: bool = True):
        await self.hass.async_add_executor_job(self._reload_favorites_sync, force)
        self.notify()

    def is_current_station_favorite(self) -> bool:
        station = _normalize_name(self.playback.get("station") or "")
        if not station:
            return True
        return any(_normalize_name(s) == station for s in self.favorite_stations)

    def _resolve_stream_url_sync(self, station_name: str) -> str | None:
        query = urllib.parse.quote(station_name)
        url = f"https://de1.api.radio-browser.info/json/stations/byname/{query}?limit=5&hidebroken=true&order=votes&reverse=true"
        req = urllib.request.Request(url, headers={"User-Agent": "HomeAssistant-PioneerVSX528/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if isinstance(data, list) and data:
                    target = _normalize_name(station_name)
                    for entry in data:
                        if _normalize_name(entry.get("name", "")) == target:
                            return entry.get("url_resolved") or entry.get("url")
                    return data[0].get("url_resolved") or data[0].get("url")
        except Exception as err:
            _LOGGER.warning("RadioBrowser lookup failed for '%s': %s", station_name, err)
        return None

    def _write_favorite_sync(self, station_name: str, genre: str, stream_url: str):
        os.makedirs(os.path.dirname(self.stations_ini), exist_ok=True)
        lines = []
        if os.path.exists(self.stations_ini):
            with open(self.stations_ini, "r", encoding="utf-8-sig", errors="ignore") as f:
                lines = f.read().splitlines()

        target_sec = genre.strip()
        target_station_norm = _normalize_name(station_name)

        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith(("#", ";", "[")) and "=" in stripped:
                existing_name = stripped.split("=", 1)[0].strip()
                if _normalize_name(existing_name) == target_station_norm:
                    self._reload_favorites_sync(force=True)
                    return

        new_entry = f"{station_name}={stream_url}"
        sec_idx = None
        insert_idx = None

        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                sec_name = stripped[1:-1].strip()
                if sec_idx is not None:
                    insert_idx = i
                    break
                if sec_name.lower() == target_sec.lower():
                    sec_idx = i

        if sec_idx is not None:
            if insert_idx is None:
                insert_idx = len(lines)
            while insert_idx > sec_idx + 1 and not lines[insert_idx - 1].strip():
                insert_idx -= 1
            lines.insert(insert_idx, new_entry)
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"[{target_sec}]")
            lines.append(new_entry)

        with open(self.stations_ini, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

        self._reload_favorites_sync(force=True)

    async def add_current_to_favorites(self, genre: str, custom_url: str | None = None):
        await self.hass.async_add_executor_job(self._reload_favorites_sync, False)
        station = (self.playback.get("station") or "").strip()
        if not station:
            raise ValueError("Kein laufender Sender erkannt")
        if self.is_current_station_favorite():
            raise ValueError(f"'{station}' ist bereits in den Favoriten gespeichert")
        genre_clean = (genre or "").strip() or "Favoriten"

        stream_url = (custom_url or "").strip()
        if not stream_url:
            stream_url = await self.hass.async_add_executor_job(
                self._resolve_stream_url_sync, station
            )
        if not stream_url:
            raise ValueError(f"Stream-URL für '{station}' konnte nicht automatisch ermittelt werden")

        await self.hass.async_add_executor_job(
            self._write_favorite_sync, station, genre_clean, stream_url
        )
        self.notify()

    def subscribe(self, callback):
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    def notify(self):
        for callback in list(self._listeners):
            callback()

    async def start_client(self):
        self._task = self.hass.async_create_background_task(
            self._run(), name="pioneer_vsx528_client"
        )
        self.hass.async_create_background_task(
            self.reload_favorites(force=True), name="pioneer_vsx528_fav_init"
        )

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except OSError:
                pass

    async def _run(self):
        while True:
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), 8
                )
                self.connected = True
                self.notify()
                await self.refresh()
                while line := await self._reader.readline():
                    self._parse(line.decode("utf-8", errors="replace").lstrip("< ").strip())
            except asyncio.CancelledError:
                raise
            except (OSError, asyncio.TimeoutError) as exc:
                _LOGGER.debug("Pioneer connection interrupted: %s", exc)
            finally:
                self.connected = False
                self.notify()
                if self._writer:
                    self._writer.close()
                    self._writer = None
            await asyncio.sleep(5)

    async def send(self, command):
        if not self.connected or self._writer is None:
            raise ConnectionError("Pioneer not connected")
        async with self._lock:
            self._writer.write((command + "\r\n").encode("ascii"))
            await self._writer.drain()

    async def refresh(self):
        for cmd in ("?P", "?F", "?V", "?M", "?MUT"):
            await self.send(cmd)
            await asyncio.sleep(0.08)
        if self.source_code == "38":
            await self.send("?GAP")

    async def _delayed_gap(self, delay):
        await asyncio.sleep(delay)
        if self.connected and self.source_code == "38":
            try:
                await self.send("?GAP")
            except (OSError, ConnectionError):
                pass

    def _parse(self, line):
        before = (self.power, self.volume, self.muted, self.source_code,
                  self.title, self.screen_type, repr(self.playback),
                  repr(self.items), self.start, self.end, self.total, self.selected)
        if line.startswith("PWR") and line[3:] in ("0", "1", "2"):
            self.power = line[3:] == "0"
        elif re.fullmatch(r"FN\d{2}", line):
            old = self.source_code
            self.source_code = line[2:]
            if old != self.source_code:
                self._clear_menu()
            if self.source_code == "38" and (old != self.source_code or self.screen_type is None):
                self.hass.async_create_background_task(
                    self.send("?GAP"), name="pioneer_vsx528_gap_fn"
                )
        elif re.fullmatch(r"VOL\d{3}", line):
            self.volume = min(1.0, max(0.0, int(line[3:]) / 161))
        elif line in ("MUT0", "MUT1"):
            self.muted = line == "MUT0"
        elif line.startswith("GBP") and line[3:].isdigit():
            self._expected = int(line[3:])
            self._got = 0
            self._page_items = {}
        elif line.startswith("GCP"):
            match = re.search(r'"(.*)"', line)
            self.title = match.group(1) if match else ""
            self.screen_type = line[3:5] if len(line) >= 5 else None
            if self.screen_type == "02":
                self.items = []
                self.selected = None
                self.playback = {}
                self.hass.async_create_background_task(
                    self.reload_favorites(force=False), name="pioneer_vsx528_fav_gcp"
                )
            elif self.screen_type == "01":
                self.playback = {}
            elif self.screen_type == "00":
                self.hass.async_create_background_task(
                    self._delayed_gap(1.5), name="pioneer_vsx528_gap_00"
                )
        elif line.startswith("GDP") and re.fullmatch(r"GDP\d{15}", line):
            self.start = int(line[3:8])
            self.end = int(line[8:13])
            self.total = int(line[13:18])
        elif line.startswith("GEP"):
            match = re.search(r'GEP(\d{2})(\d{3})"(.*)"', line)
            if match:
                slot = int(match.group(1))
                flags = match.group(2)
                text = match.group(3)
                absolute = self.start + slot - 1
                if self.screen_type == "02" or flags in ("032", "020", "022", "029"):
                    was_not_02 = self.screen_type != "02"
                    self.screen_type = "02"
                    self.items = []
                    self.selected = None
                    pb = dict(self.playback)
                    if slot == 1:
                        pb["description"] = text
                    elif slot == 2:
                        pb["station"] = text
                    elif slot == 3:
                        pb["genre"] = text
                    elif slot == 6:
                        pb["bitrate"] = text
                    self.playback = pb
                    if was_not_02 or slot == 2:
                        self.hass.async_create_background_task(
                            self.reload_favorites(force=False), name="pioneer_vsx528_fav_gep"
                        )
                elif self.screen_type == "01":
                    if text or flags != "000":
                        self._page_items[slot] = {
                            "index": absolute,
                            "label": text,
                            "flags": flags,
                            "selected": flags[0] == "1",
                        }
                self._got += 1
                if self._expected is not None and self._got >= self._expected and self.screen_type == "01":
                    self.items = [self._page_items[k] for k in sorted(self._page_items)]
                    self.selected = next((item["index"] for item in self.items if item["selected"]), None)
        self.notify()

    def _clear_menu(self):
        self.title = ""
        self.items = []
        self.start = 1
        self.end = 0
        self.total = 0
        self.screen_type = None
        self.playback = {}
        self.selected = None

    async def menu_action(self, action, index=None):
        if self.source_code != "38":
            raise ValueError("Internet Radio is not selected")
        if action in ("select", "next", "previous") and self.screen_type != "01":
            raise ValueError("Current screen is not a menu")
        if action == "refresh":
            await self.reload_favorites(force=True)
            command = "?GAP"
        elif action == "back":
            command = "31PB"
        elif action == "select":
            if index is None or index not in [item["index"] for item in self.items]:
                raise ValueError("Index is not on the visible page")
            command = f"{index:05d}GHP"
        elif action == "next":
            if self.end >= self.total:
                return
            position = self.start + 8
            command = f"{position:05d}GGP"
        elif action == "previous":
            position = max(1, self.start - 8)
            command = f"{position:05d}GGP"
        else:
            raise ValueError("Unknown action")
        await self.send(command)
        if action == "select":
            await asyncio.sleep(0.8)
            await self.send("?GAP")
            self.hass.async_create_background_task(
                self._delayed_gap(2.5), name="pioneer_vsx528_gap_select"
            )
        elif action != "refresh":
            await asyncio.sleep(0.5)
            await self.send("?GAP")



PLATFORMS = ["media_player"]

async def async_setup(hass, config):
    """Register shared services. Config entries own the receiver connection."""
    hass.data.setdefault(DOMAIN, {})

    def get_client():
        clients = hass.data[DOMAIN]
        if len(clients) != 1:
            raise ValueError("Exactly one configured Pioneer VSX-528 is required")
        return next(iter(clients.values()))

    async def handle_menu(call):
        await get_client().menu_action(call.data["action"], call.data.get("index"))

    async def handle_mode(call):
        await get_client().send(MODES[call.data["mode"]])

    async def handle_add_favorite(call):
        await get_client().add_current_to_favorites(call.data.get("genre", ""), call.data.get("url"))

    hass.services.async_register(DOMAIN, "menu", handle_menu, schema=vol.Schema({
        vol.Required("action"): vol.In(["refresh", "back", "select", "next", "previous"]),
        vol.Optional("index"): vol.All(vol.Coerce(int), vol.Range(min=1, max=99999))}))
    hass.services.async_register(DOMAIN, "sound_group", handle_mode,
        schema=vol.Schema({vol.Required("mode"): vol.In(list(MODES))}))
    hass.services.async_register(DOMAIN, "add_favorite", handle_add_favorite,
        schema=vol.Schema({vol.Required("genre"): str, vol.Optional("url"): str}))
    return True

async def async_setup_entry(hass, entry):
    client = PioneerClient(hass, entry.data[CONF_HOST], entry.data.get(CONF_PORT, 8102),
                           entry.data.get("stations_ini", DEFAULT_STATIONS_INI))
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = client
    await client.start_client()
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await client.stop()
        hass.data[DOMAIN].pop(entry.entry_id, None)
        raise

    async def poll(now):
        if client.connected:
            try:
                await client.refresh()
            except (OSError, ConnectionError):
                pass
    entry.async_on_unload(async_track_time_interval(hass, poll, timedelta(seconds=15)))
    return True

async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await hass.data[DOMAIN].pop(entry.entry_id).stop()
    return True
