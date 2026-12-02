"""Lua-Scripts zum Herunterladen, mit den Werten des Eintrags schon eingetragen.

Die Links im Dashboard sind signiert (gelten 24 Stunden), damit sie auch ohne
Anmeldung funktionieren, z. B. mit `wget` direkt im ComputerCraft-Computer.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import re

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import KEY_HASS

from .const import DOMAIN

LUA_DIR = Path(__file__).parent / "lua"
FILES = {
    "startup.lua": "me_ha_bridge.lua",
    "draconic_core_sender.lua": "draconic_core_sender.lua",
}
LINK_VALID = timedelta(hours=24)


def download_path(entry_id: str, name: str) -> str:
    return f"/api/{DOMAIN}/{entry_id}/{name}"


def fill_bridge(text: str, ha_url: str, webhook_id: str) -> str:
    text = re.sub(r'(\n\s*haUrl\s*=\s*)"[^"\n]*"', lambda m: f'{m.group(1)}"{ha_url}"', text, count=1)
    return re.sub(r'(\n\s*webhookId\s*=\s*)"[^"\n]*"', lambda m: f'{m.group(1)}"{webhook_id}"', text, count=1)


class LuaDownloadView(HomeAssistantView):
    url = "/api/minecraft_me/{entry_id}/{name}"
    name = "api:minecraft_me:lua"
    requires_auth = True

    async def get(self, request: web.Request, entry_id: str, name: str) -> web.Response:
        hass: HomeAssistant = request.app[KEY_HASS]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or name not in FILES:
            return web.Response(status=404)
        text = await hass.async_add_executor_job((LUA_DIR / FILES[name]).read_text, "utf-8")
        if name == "startup.lua":
            from .dashboard import _ha_urls  # noqa: PLC0415 - vermeidet Import-Kreis
            urls = _ha_urls(hass)
            text = fill_bridge(text, urls[0] if urls else "http://homeassistant.local:8123",
                               entry.data[CONF_WEBHOOK_ID])
        return web.Response(
            text=text, content_type="text/plain", charset="utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
        )
