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
    async_add_entities([MeConnected(entry.runtime_data)])


class MeConnected(MeEntity, BinarySensorEntity):
    """An, solange der Computer in den letzten 2 Minuten Daten geschickt hat."""

    _attr_name = "ME Verbunden"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, hub) -> None:
        super().__init__(hub, "me", "verbunden", "binary_sensor.me_verbunden")

    @property
    def is_on(self) -> bool:
        return self.hub.connected
