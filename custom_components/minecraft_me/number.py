"""Craft-Menge (bleibt nach Neustarts erhalten)."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MeConfigEntry
from .entity import MeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: MeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([CraftAmount(entry.runtime_data)])


class CraftAmount(MeEntity, RestoreNumber):
    _attr_name = "Craft Menge"
    _attr_icon = "mdi:counter"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = 1_000_000
    _attr_native_step = 1
    _subscribe = False

    def __init__(self, hub) -> None:
        super().__init__(hub, "me", "craft_menge", "number.me_craft_menge")
        self._attr_native_value = 1

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self._attr_native_value = last.native_value
        self.hub.craft_amount = int(self._attr_native_value or 1)

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = int(value)
        self.hub.craft_amount = int(value)
        self.async_write_ha_state()
