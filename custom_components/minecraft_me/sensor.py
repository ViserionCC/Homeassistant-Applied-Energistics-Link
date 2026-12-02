"""Sensoren für ME-System, Energy Core, Ranglisten, Favoriten und alle Items."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MeConfigEntry
from .const import FAV_SLOTS, FLUID_N, TOP_N
from .entity import MeEntity, short
from .hub import Hub, slug

MEASURE = SensorStateClass.MEASUREMENT


def _pct(part: float, whole: float, digits: int = 1) -> float:
    return round(part / whole * 100, digits) if whole else 0.0


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _core_ok(h: Hub) -> bool:
    return h.core is not None and h.connected


# (key, entity_id, Name, Gerät, Wert, Einheit, state_class, device_class, Icon, Nachkommastellen, Attribute, verfügbar)
SPECS: list[tuple] = [
    ("status", "sensor.me_status", "ME Status", "me",
     lambda h: (h.me.get("status") or "unbekannt") if h.connected else "offline",
     None, None, None, "mdi:server-network", None,
     lambda h: {"grund": h.me.get("grund"), "version": h.version, "computer_id": h.computer}, None),
    ("item_typen", "sensor.me_item_typen", "Item-Typen", "me",
     lambda h: len(h.items) if h.has_items else None,
     "Typen", MEASURE, None, "mdi:shape-outline", 0, None, None),
    ("items_gesamt", "sensor.me_items_gesamt", "Items gesamt", "me",
     lambda h: h.total if h.has_items else None,
     "Stk", MEASURE, None, "mdi:counter", 0, None, None),
    ("speicher", "sensor.me_speicher", "Speicher belegt", "me",
     lambda h: _pct(_num(h.me.get("speicher_belegt")), _num(h.me.get("speicher_gesamt"))) if h.me else None,
     "%", MEASURE, None, "mdi:harddisk", 1,
     lambda h: {"belegt_bytes": h.me.get("speicher_belegt"), "gesamt_bytes": h.me.get("speicher_gesamt")}, None),
    ("energie", "sensor.me_energie", "ME Energie", "me",
     lambda h: round(_num(h.me.get("energie"))) if h.me else None,
     "AE", MEASURE, None, "mdi:battery-charging", 0,
     lambda h: {"kapazitaet": h.me.get("energie_max"),
                "prozent": _pct(_num(h.me.get("energie")), _num(h.me.get("energie_max")))}, None),
    ("energieverbrauch", "sensor.me_energieverbrauch", "ME Energieverbrauch", "me",
     lambda h: round(_num(h.me.get("verbrauch")), 1) if h.me else None,
     "AE/t", MEASURE, None, "mdi:flash", 1, None, None),
    ("letztes_update", "sensor.me_letztes_update", "Letztes Update", "me",
     lambda h: h.last_seen, None, None, SensorDeviceClass.TIMESTAMP, "mdi:clock-check-outline",
     None, None, None),
    ("craft_status", "sensor.me_craft_status", "Craft Status", "me",
     lambda h: h.craft_status, None, None, None, "mdi:hammer-wrench", None,
     lambda h: {"auftraege": [{k: v for k, v in j.items() if not k.startswith("_")} for j in h.craft_jobs],
                "craftbar": len(h.craftables), "moeglich": h.can_craft,
                "treffer": h.craft_matches()}, None),

    ("core_status", "sensor.draconic_core_status", "Core Status", "core",
     lambda h: "online" if _core_ok(h) else "keine Daten",
     None, None, None, "mdi:atom-variant", None,
     lambda h: {"quelle": (h.core or {}).get("q")}, None),
    ("core_fuellstand", "sensor.draconic_core_fuellstand", "Core Füllstand", "core",
     lambda h: _pct(_num(h.core.get("s")), _num(h.core.get("m")), 6),
     "%", MEASURE, None, "mdi:gauge", 4, None, _core_ok),
    ("core_gespeichert", "sensor.draconic_core_gespeichert", "Core Gespeichert", "core",
     lambda h: round(_num(h.core.get("s")) / 1e12, 2),
     "TRF", MEASURE, None, "mdi:battery-high", 2, None, _core_ok),
    ("core_energie", "sensor.draconic_core_energie", "Core Energie", "core",
     lambda h: _num(h.core.get("s")),
     "RF", MEASURE, None, "mdi:battery-high", 0,
     lambda h: {"anzeige": short(_num(h.core.get("s"))) + "RF"} if h.core else {}, _core_ok),
    ("core_kapazitaet", "sensor.draconic_core_kapazitaet", "Core Kapazität", "core",
     lambda h: _num(h.core.get("m")),
     "RF", None, None, "mdi:battery-outline", 0,
     lambda h: {"anzeige": short(_num(h.core.get("m"))) + "RF"} if h.core else {}, _core_ok),
    ("core_transfer", "sensor.draconic_core_transfer", "Core Transfer", "core",
     lambda h: round(_num(h.core.get("t"))),
     "RF/t", MEASURE, None, "mdi:swap-vertical", 0,
     lambda h: {"anzeige": short(_num(h.core.get("t"))) + "RF/t"} if h.core else {},
     lambda h: _core_ok(h) and h.core.get("t") is not None),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: MeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    hub = entry.runtime_data
    entities: list[SensorEntity] = [MeSensor(hub, *spec) for spec in SPECS]
    entities.append(MeListSensor(hub, "items"))
    entities.append(MeListSensor(hub, "fluids"))
    entities.append(CraftableListSensor(hub))
    entities.append(MeJobsSensor(hub))
    entities += [RankSensor(hub, "top", r) for r in range(1, TOP_N + 1)]
    entities += [RankSensor(hub, "fluid", r) for r in range(1, FLUID_N + 1)]
    entities += [FavoriteSensor(hub, i) for i in range(1, FAV_SLOTS + 1)]

    # Item-Sensoren aus früheren Starts sofort wieder anlegen
    prefix = f"{entry.entry_id}_item_"
    for reg in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if reg.domain == "sensor" and reg.unique_id.startswith(prefix):
            item_id = reg.unique_id[len(prefix):]
            # Echte Item-IDs haben immer einen Namespace (minecraft:stone). Ohne diese
            # Prüfung würde der feste Sensor "item_typen" als Item "typen" angelegt.
            if ":" not in item_id:
                continue
            item = ItemSensor(hub, item_id)
            hub.item_entities[item.item_id] = item
            entities.append(item)

    hub.item_factory = lambda item_id: ItemSensor(hub, item_id)
    hub.add_item_entities = async_add_entities
    async_add_entities(entities)


class MeSensor(MeEntity, SensorEntity):
    """Fester Sensor nach Tabelle SPECS."""

    def __init__(self, hub: Hub, key, entity_id, name, kind, value_fn, unit, state_class,
                 device_class, icon, precision, attrs_fn, avail_fn) -> None:
        super().__init__(hub, kind, key, entity_id)
        self._attr_name = name
        self._value_fn: Callable = value_fn
        self._attrs_fn: Callable | None = attrs_fn
        self._avail_fn: Callable | None = avail_fn
        self._attr_native_unit_of_measurement = unit
        self._attr_state_class = state_class
        self._attr_device_class = device_class
        self._attr_icon = icon
        if precision is not None:
            self._attr_suggested_display_precision = precision

    @property
    def available(self) -> bool:
        return self._avail_fn(self.hub) if self._avail_fn else True

    @property
    def native_value(self):
        return self._value_fn(self.hub)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attrs_fn(self.hub) if self._attrs_fn else None


class MeListSensor(MeEntity, SensorEntity):
    """Komplette Item- bzw. Fluid-Liste (für die Liste im Dashboard, nicht in der Datenbank)."""

    _unrecorded_attributes = frozenset({"items", "fluids"})

    def __init__(self, hub: Hub, what: str) -> None:
        super().__init__(hub, "me", what, f"sensor.me_{what}")
        self._what = what
        self._attr_name = "Items" if what == "items" else "Fluids"
        self._attr_icon = "mdi:package-variant-closed" if what == "items" else "mdi:water"
        self._attr_native_unit_of_measurement = "Typen"

    @property
    def native_value(self):
        if not self.hub.has_items:
            return None
        return len(self.hub.items if self._what == "items" else self.hub.fluids)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        h = self.hub
        if self._what == "items":
            return {"gesamt": h.total, "craftbar": h.craftable, "items": h.items}
        return {"gesamt_mb": sum(f["amount"] for f in h.fluids), "fluids": h.fluids}


class CraftableListSensor(MeEntity, SensorEntity):
    """Alle craftbaren Items (für die Crafting-Seite, nicht in der Datenbank)."""

    _unrecorded_attributes = frozenset({"items"})
    _attr_name = "Craftbare Items"
    _attr_icon = "mdi:hammer-wrench"
    _attr_native_unit_of_measurement = "Items"

    def __init__(self, hub: Hub) -> None:
        super().__init__(hub, "me", "craftbar", "sensor.me_craftbar")

    @property
    def native_value(self) -> int:
        return len(self.hub.craftables)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"items": self.hub.craftable_list}


class MeJobsSensor(MeEntity, SensorEntity):
    """Laufende Crafting-Aufträge im ME-System (Lua ab 2.2), auch die aus dem Spiel."""

    _unrecorded_attributes = frozenset({"auftraege"})
    _attr_name = "Crafting-Aufträge"
    _attr_icon = "mdi:progress-wrench"
    _attr_native_unit_of_measurement = "Aufträge"
    _attr_state_class = MEASURE

    def __init__(self, hub: Hub) -> None:
        super().__init__(hub, "me", "craft_auftraege", "sensor.me_craft_auftraege")

    @property
    def available(self) -> bool:
        return self.hub.connected and self.hub.me_jobs is not None

    @property
    def native_value(self) -> int:
        return len(self.hub.me_jobs or [])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"auftraege": self.hub.me_jobs or []}


class RankSensor(MeEntity, SensorEntity):
    """Platz 1..N der meisten Items bzw. Fluids."""

    def __init__(self, hub: Hub, what: str, rank: int) -> None:
        super().__init__(hub, "me", f"{what}_{rank:02d}", f"sensor.me_{what}_{rank:02d}")
        self._what = what
        self._rank = rank
        self._attr_native_unit_of_measurement = "B" if what == "fluid" else "Stk"

    def _entry(self) -> dict[str, Any] | None:
        lst = self.hub.fluids if self._what == "fluid" else self.hub.items
        return lst[self._rank - 1] if len(lst) >= self._rank else None

    @property
    def name(self) -> str:
        e = self._entry()
        return e["name"] if e else "-"

    @property
    def native_value(self):
        e = self._entry()
        if not e:
            return 0
        return round(e["amount"] / 1000, 1) if self._what == "fluid" else e["amount"]

    @property
    def icon(self) -> str:
        e = self._entry()
        if self._what == "fluid":
            return "mdi:fire" if e and "lava" in e["id"] else "mdi:water"
        return f"mdi:numeric-{self._rank}-circle" if self._rank <= 9 else "mdi:cube-outline"

    @property
    def entity_picture(self) -> str | None:
        e = self._entry()
        return self.hub.icon_url(e["id"], self._what == "fluid") if e else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        e = self._entry()
        key = "fluid_id" if self._what == "fluid" else "item_id"
        return {key: e["id"] if e else "", "rang": self._rank}


class FavoriteSensor(MeEntity, SensorEntity):
    """Favorit, festgelegt über text.me_favorit_N."""

    _attr_native_unit_of_measurement = "Stk"

    def __init__(self, hub: Hub, slot: int) -> None:
        super().__init__(hub, "me", f"favorit_{slot}", f"sensor.me_favorit_{slot}")
        self._slot = slot

    def _query(self) -> str:
        return (self.hub.favorites[self._slot - 1] or "").strip()

    def _entry(self) -> dict[str, Any] | None:
        return self.hub.resolve_favorite(self._query())

    @property
    def available(self) -> bool:
        return bool(self._query()) and self.hub.has_items

    @property
    def name(self) -> str:
        e = self._entry()
        if e:
            return e["name"]
        return f"{self._query()} (nicht gefunden)" if self._query() else f"Favorit {self._slot}"

    @property
    def native_value(self):
        e = self._entry()
        return e["amount"] if e else 0

    @property
    def icon(self) -> str:
        return "mdi:star" if self._entry() else "mdi:star-off-outline"

    @property
    def entity_picture(self) -> str | None:
        e = self._entry()
        return self.hub.icon_url(e["id"]) if e else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        e = self._entry()
        return {"item_id": e["id"] if e else None, "suche": self._query(), "platz": self._slot}


class ItemSensor(MeEntity, RestoreSensor):
    """Ein Sensor pro Item, gehört zum Gerät 'Minecraft ME-Items'."""

    _attr_native_unit_of_measurement = "Stk"
    _attr_state_class = MEASURE
    _attr_icon = "mdi:cube-outline"
    _subscribe = False          # wird direkt vom Hub aktualisiert

    def __init__(self, hub: Hub, item_id: str) -> None:
        super().__init__(hub, "items", f"item_{item_id}", f"sensor.me_item_{slug(item_id)}")
        self.item_id = item_id
        self._restored_value = None
        self._restored_name = None
        self._shown: tuple | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None:
            self._restored_value = last.native_value
        state = await self.async_get_last_state()
        if state is not None:
            self._restored_name = state.attributes.get("friendly_name")

    def _current(self) -> tuple:
        h = self.hub
        if h.has_items:
            value = h.by_id.get(self.item_id, 0)
        else:
            value = self._restored_value
        name = h.known_names.get(self.item_id) or self._restored_name or self.item_id
        return value, name, h.icon_url(self.item_id)

    @property
    def native_value(self):
        return self._current()[0]

    @property
    def name(self) -> str:
        return self._current()[1]

    @property
    def entity_picture(self) -> str | None:
        return self._current()[2]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"item_id": self.item_id}

    @callback
    def refresh(self) -> None:
        if self.hass is None:
            return
        current = self._current()
        if current != self._shown:
            self._shown = current
            self.async_write_ha_state()
