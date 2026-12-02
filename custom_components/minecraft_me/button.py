"""Knopf: Craft-Auftrag aus den Feldern Craft Item / Craft Menge starten."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MeConfigEntry
from .entity import MeEntity
from .hub import CraftError


async def async_setup_entry(
    hass: HomeAssistant, entry: MeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([CraftButton(entry.runtime_data)])


class CraftButton(MeEntity, ButtonEntity):
    _attr_name = "Craften"
    _attr_icon = "mdi:hammer-wrench"
    _subscribe = False

    def __init__(self, hub) -> None:
        super().__init__(hub, "me", "craften", "button.me_craften")

    async def async_press(self) -> None:
        try:
            self.hub.async_request_craft(self.hub.craft_item, self.hub.craft_amount)
        except CraftError as err:
            raise HomeAssistantError(str(err)) from err
