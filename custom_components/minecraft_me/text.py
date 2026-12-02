"""Eingabefelder: Suche, Favoriten und Craft-Item (gehören zum Gerät, bleiben nach Neustarts erhalten)."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import MeConfigEntry
from .const import FAV_SLOTS
from .entity import MeEntity
from .hub import Hub


async def async_setup_entry(
    hass: HomeAssistant, entry: MeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub = entry.runtime_data
    entities = [MeText(hub, "suche", "text.me_suche", "ME Suche", "mdi:magnify")]
    entities += [
        MeText(hub, f"favorit_{i}", f"text.me_favorit_{i}", f"Favorit {i}", "mdi:star", slot=i)
        for i in range(1, FAV_SLOTS + 1)
    ]
    entities.append(MeText(hub, "craft_item", "text.me_craft_item", "Craft Item", "mdi:hammer-wrench",
                           craft=True))
    async_add_entities(entities)


class MeText(MeEntity, TextEntity, RestoreEntity):
    """Freitextfeld, das seinen Wert über Neustarts behält."""

    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = 60
    _subscribe = False

    def __init__(self, hub: Hub, key: str, entity_id: str, name: str, icon: str,
                 slot: int | None = None, craft: bool = False) -> None:
        super().__init__(hub, "me", key, entity_id)
        self._attr_name = name
        self._attr_icon = icon
        self._slot = slot
        self._craft = craft
        self._attr_native_value = ""
        if slot is not None:
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in ("unknown", "unavailable"):
            self._attr_native_value = last.state
        self._sync_hub()

    async def async_set_value(self, value: str) -> None:
        self._attr_native_value = value.strip()
        self.async_write_ha_state()
        self._sync_hub()

    def _sync_hub(self) -> None:
        if self._craft:
            self.hub.craft_item = self._attr_native_value or ""
            self.hub.async_notify()
        if self._slot is not None:
            self.hub.favorites[self._slot - 1] = self._attr_native_value or ""
            self.hub.async_notify()
