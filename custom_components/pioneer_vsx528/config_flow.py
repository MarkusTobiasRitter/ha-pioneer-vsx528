"""UI setup for the Pioneer VSX-528."""
import asyncio
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from .const import DOMAIN
from . import DEFAULT_STATIONS_INI

class PioneerVSX528ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=5)
                writer.close()
                await writer.wait_closed()
            except (OSError, asyncio.TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input["name"].strip() or "Pioneer VSX-528", data={
                    CONF_HOST: host, CONF_PORT: port,
                    "stations_ini": user_input["stations_ini"].strip()})
        schema = vol.Schema({
            vol.Required("name", default=(user_input or {}).get("name", "Pioneer VSX-528")): str,
            vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, "192.168.1.126")): str,
            vol.Required(CONF_PORT, default=(user_input or {}).get(CONF_PORT, 8102)): vol.All(vol.Coerce(int), vol.Range(min=1,max=65535)),
            vol.Optional("stations_ini", default=(user_input or {}).get("stations_ini", DEFAULT_STATIONS_INI)): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
