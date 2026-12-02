"""Gemeinsame Basis für alle Entitäten."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .hub import Hub

DEVICES = {
    "me": ("Minecraft ME-System", "Applied Energistics 2", "ME Bridge (Advanced Peripherals)"),
    "core": ("Draconic Energy Core", "Draconic Evolution", "Energy Core"),
    "items": ("Minecraft ME-Items", "Applied Energistics 2", "Item-Bestand"),
}


def device_info(hub: Hub, kind: str) -> DeviceInfo:
    name, manufacturer, model = DEVICES[kind]
    if not hub.legacy:
        name = f"{hub.title}: {name}"
    return DeviceInfo(
        identifiers={(DOMAIN, f"{hub.entry_id}_{kind}")},
        name=name,
        manufacturer=manufacturer,
        model=model,
    )


def short(value: float) -> str:
    """52300000000000 -> '52,30 T'"""
    units = ["", " K", " M", " G", " T", " P", " E"]
    amount, i = abs(value), 0
    while amount >= 1000 and i < len(units) - 1:
        amount /= 1000
        i += 1
    text = f"{amount:.0f}" if i == 0 else f"{amount:.2f}".replace(".", ",")
    return ("-" if value < 0 else "") + text + units[i]


class MeEntity(Entity):
    """Basis: feste Entity-ID (wie in den Vorgängerversionen) und Gerät."""

    _attr_should_poll = False
    _attr_has_entity_name = False
    _subscribe = True

    def __init__(self, hub: Hub, kind: str, key: str, entity_id: str) -> None:
        self.hub = hub
        self._attr_unique_id = f"{hub.entry_id}_{key}"
        self._attr_device_info = device_info(hub, kind)
        # Gewünschte ID; für bereits registrierte Entitäten gilt die ID aus der Registry
        self.entity_id = hub.eid(entity_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._subscribe:
            self.async_on_remove(
                async_dispatcher_connect(self.hass, self.hub.signal, self._handle_update)
            )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
