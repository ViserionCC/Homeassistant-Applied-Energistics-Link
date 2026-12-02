"""Verbindungsstatus zum ComputerCraft-Computer."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MeConfigEntry
from .entity import MeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: MeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([MeConnected(entry.runtime_data), CraftPossible(entry.runtime_data)])


class MeConnected(MeEntity, BinarySensorEntity):
    """An, solange der Computer in den letzten 2 Minuten Daten geschickt hat."""

    _attr_name = "ME Verbunden"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, hub) -> None:
        super().__init__(hub, "me", "verbunden", "binary_sensor.me_verbunden")

    @property
    def is_on(self) -> bool:
        return self.hub.connected


class CraftPossible(MeEntity, BinarySensorEntity):
    """An, wenn der verbundene Computer ein Lua-Script mit Autocrafting (ab 2.1) hat."""

    _attr_name = "Crafting möglich"
    _attr_icon = "mdi:hammer-wrench"

    def __init__(self, hub) -> None:
        super().__init__(hub, "me", "craft_moeglich", "binary_sensor.me_craft_moeglich")

    @property
    def is_on(self) -> bool:
        return self.hub.connected and self.hub.can_craft

    @property
    def extra_state_attributes(self) -> dict:
        return {"lua_version": self.hub.version}
