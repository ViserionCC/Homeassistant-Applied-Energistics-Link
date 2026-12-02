"""Minecraft ME: ME-System und Draconic Energy Core als Geräte in Home Assistant."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_WEBHOOK_ID, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .area import async_setup_area
from .const import CONF_DASHBOARD, CONF_PREFIX, DOMAIN, ICON_DIR, LEGACY_PREFIX
from .dashboard import async_register_dashboard, async_remove_dashboard
from .hub import Hub, ensure_icon_dirs
from .download import LuaDownloadView
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.TEXT, Platform.NUMBER, Platform.BUTTON]

type MeConfigEntry = ConfigEntry[Hub]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    hass.http.register_view(LuaDownloadView())
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MeConfigEntry) -> bool:
    # Einträge aus Version 1.0 haben kein Präfix gespeichert -> alte IDs behalten
    hub = Hub(hass, entry.entry_id, entry.data.get(CONF_PREFIX, LEGACY_PREFIX), entry.title)
    entry.runtime_data = hub
    try:
        www_new = await hass.async_add_executor_job(
            ensure_icon_dirs, hass.config.path(*ICON_DIR), hub.prefix)
    except OSError as err:
        _LOGGER.warning("Bilder-Ordner für %s nicht angelegt: %s", entry.title, err)
    else:
        if www_new:
            # /local wird nur beim Start bereitgestellt, wenn www schon existiert
            _LOGGER.warning("Ordner %s neu angelegt: Bilder erscheinen erst nach einem Neustart von HA",
                            hass.config.path("www"))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        entry.data[CONF_WEBHOOK_ID],
        hub.handle_webhook,
        local_only=False,
        allowed_methods=["POST"],
    )

    async_setup_area(hass, entry, hub)

    @callback
    def _tick(_now) -> None:
        hub.async_notify()   # Verbindung/Status regelmäßig neu bewerten

    entry.async_on_unload(async_track_time_interval(hass, _tick, timedelta(seconds=30)))

    if entry.options.get(CONF_DASHBOARD, True):
        async_register_dashboard(hass, hub)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: MeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: MeConfigEntry) -> bool:
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    async_remove_dashboard(hass, entry.runtime_data)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
