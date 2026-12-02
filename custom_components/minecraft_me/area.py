"""Beim ersten Start: Ebene "Minecraft" und ein Raum pro Eintrag (Server).

Läuft pro Eintrag nur einmal (Merker in entry.data). Danach gehören Ebene,
Raum und Zuordnung dem Benutzer: Umbenennen, Verschieben oder Löschen wird
nicht wieder rückgängig gemacht.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import floor_registry as fr

from .const import AREA_ICON, CONF_AREA_DONE, FLOOR_ICON, FLOOR_NAME

if TYPE_CHECKING:
    from .hub import Hub

_LOGGER = logging.getLogger(__name__)


@callback
def assign_devices(hass: HomeAssistant, entry_id: str, area_id: str) -> None:
    """Geräte des Eintrags ohne Raum in den Raum legen."""
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry_id):
        if device.area_id is None:
            devices.async_update_device(device.id, area_id=area_id)


@callback
def async_setup_area(hass: HomeAssistant, entry: ConfigEntry, hub: Hub) -> None:
    if entry.data.get(CONF_AREA_DONE):
        return
    try:
        floors = fr.async_get(hass)
        floor = floors.async_get_floor_by_name(FLOOR_NAME) or floors.async_create(
            FLOOR_NAME, icon=FLOOR_ICON)
        areas = ar.async_get(hass)
        area = areas.async_get_area_by_name(entry.title)
        if area is None:
            area = areas.async_create(entry.title, floor_id=floor.floor_id, icon=AREA_ICON)
        elif area.floor_id is None:
            area = areas.async_update(area.id, floor_id=floor.floor_id)
    except Exception:  # noqa: BLE001 - Raum ist nur Komfort, Integration läuft trotzdem
        _LOGGER.warning("Ebene/Raum für %s nicht angelegt", entry.title, exc_info=True)
        return
    assign_devices(hass, entry.entry_id, area.id)
    # Geräte, die erst mit den ersten Daten entstehen (Item-Gerät), kommen auch noch hinein
    hub.pending_area = area.id
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_AREA_DONE: True})
