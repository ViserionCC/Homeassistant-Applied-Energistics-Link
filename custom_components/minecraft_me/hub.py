"""Datenhaltung für Minecraft ME: nimmt die Webhook-Daten entgegen und verteilt sie."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

from aiohttp import web

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import FAV_SLOTS, ICON_DIR, ICON_RELOAD, ICON_URL, LEGACY_PREFIX, OFFLINE_AFTER

_LOGGER = logging.getLogger(__name__)


def slug(text: str) -> str:
    """minecraft:iron_ingot -> minecraft_iron_ingot (gültige Entity-ID)."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]", "_", text.lower())).strip("_")


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _read_index(path: str) -> set[str] | None:
    """Inhalt von index.txt, oder None, wenn es die Datei nicht gibt."""
    try:
        with open(path, encoding="utf-8") as file:
            return {line.strip() for line in file if line.strip()}
    except OSError:
        return None


def _load_icons(base: str, prefix: str) -> tuple[set[str], str]:
    """Eigener Ordner mc_icons/<präfix>/ hat Vorrang vor dem gemeinsamen mc_icons/.

    Erkannt wird der eigene Ordner an seiner index.txt (Mod-Ordner wie
    mc_icons/minecraft/ haben keine).
    """
    own = _read_index(os.path.join(base, prefix, "index.txt"))
    if own is not None:
        return own, f"{ICON_URL}/{prefix}"
    return _read_index(os.path.join(base, "index.txt")) or set(), ICON_URL


class Hub:
    """Hält den letzten Stand vom ComputerCraft-Computer."""

    def __init__(self, hass: HomeAssistant, entry_id: str, prefix: str = LEGACY_PREFIX,
                 title: str = "Minecraft ME") -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.prefix = prefix
        self.title = title
        self.legacy = prefix == LEGACY_PREFIX
        self.signal = f"minecraft_me_update_{entry_id}"
        self.dashboard_url: str | None = None

        self.version: str | None = None
        self.computer: Any = None
        self.last_seen = None
        self.me: dict[str, Any] = {}
        self.items: list[dict[str, Any]] = []
        self.by_id: dict[str, int] = {}
        self.names: dict[str, str] = {}
        self.known_names: dict[str, str] = {}   # merkt sich Namen auch von leeren Items
        self.fluids: list[dict[str, Any]] = []
        self.core: dict[str, Any] | None = None
        self.has_items = False

        self.favorites: list[str] = [""] * FAV_SLOTS
        self.icon_index: set[str] = set()
        self.icon_base = ICON_URL
        self._icon_loaded = 0.0

        # Item-Sensoren werden dynamisch angelegt (sensor.py setzt diese Felder)
        self.add_item_entities = None
        self.item_entities: dict[str, Any] = {}
        self.item_factory = None

    # ---------- Entity-IDs ----------

    def eid(self, legacy_id: str) -> str:
        """Alte Entity-ID (sensor.me_x / sensor.draconic_core_x) auf das Präfix umschreiben.

        Der erste Eintrag (Präfix "me") behält die IDs unverändert.
        """
        if self.legacy:
            return legacy_id
        domain, obj = legacy_id.split(".", 1)
        if obj.startswith("me_"):
            obj = f"{self.prefix}_{obj[3:]}"
        elif obj.startswith("draconic_core_"):
            obj = f"{self.prefix}_core_{obj[len('draconic_core_'):]}"
        return f"{domain}.{obj}"

    # ---------- Abfragen für die Entitäten ----------

    @property
    def connected(self) -> bool:
        if self.last_seen is None:
            return False
        return (dt_util.utcnow() - self.last_seen).total_seconds() < OFFLINE_AFTER

    @property
    def total(self) -> int:
        return sum(e["amount"] for e in self.items)

    @property
    def craftable(self) -> int:
        return sum(1 for e in self.items if e["craftable"])

    def icon_url(self, item_id: str | None, fluid: bool = False) -> str | None:
        if not item_id:
            return None
        rel = ("_fluids/" if fluid else "") + item_id.replace(":", "/", 1)
        if rel in self.icon_index:
            return f"{self.icon_base}/{rel}.png"
        return None

    def resolve_favorite(self, query: str) -> dict[str, Any] | None:
        """Erst exakter Name/ID, sonst Teiltreffer mit der größten Menge."""
        q = query.strip().lower()
        if not q:
            return None
        for entry in self.items:
            if entry["name"].lower() == q or entry["id"].lower() == q:
                return entry
        for entry in self.items:
            if q in entry["name"].lower() or q in entry["id"].lower():
                return entry
        return None

    # ---------- Webhook ----------

    async def handle_webhook(self, hass: HomeAssistant, webhook_id: str, request: web.Request):
        try:
            payload = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "kein JSON"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "falsches Format"}, status=400)
        await self.async_process(payload)
        return web.json_response({"ok": True, "items": len(self.items)})

    async def async_process(self, payload: dict[str, Any]) -> None:
        self.last_seen = dt_util.utcnow()
        self.version = payload.get("v")
        self.computer = payload.get("computer")
        me = payload.get("me")
        self.me = me if isinstance(me, dict) else {}

        raw_items = payload.get("items")
        if isinstance(raw_items, (list, dict)):
            self.has_items = True
            items, by_id, names = [], {}, {}
            for it in raw_items if isinstance(raw_items, list) else []:
                if not isinstance(it, dict) or not it.get("id"):
                    continue
                item_id = str(it["id"])
                amount = int(_num(it.get("a")))
                name = str(it.get("n") or item_id)
                items.append({"name": name, "id": item_id, "amount": amount,
                              "craftable": bool(it.get("c"))})
                by_id[item_id] = by_id.get(item_id, 0) + amount
                names.setdefault(item_id, name)
            items.sort(key=lambda e: (-e["amount"], e["name"]))
            self.items, self.by_id, self.names = items, by_id, names
            self.known_names.update(names)

        raw_fluids = payload.get("fluids")
        if isinstance(raw_fluids, (list, dict)):
            fluids = []
            for fl in raw_fluids if isinstance(raw_fluids, list) else []:
                if isinstance(fl, dict) and fl.get("id"):
                    fluids.append({"name": str(fl.get("n") or fl["id"]), "id": str(fl["id"]),
                                   "amount": int(_num(fl.get("a")))})
            fluids.sort(key=lambda e: (-e["amount"], e["name"]))
            self.fluids = fluids

        core = payload.get("core")
        self.core = core if isinstance(core, dict) else None

        if time.monotonic() - self._icon_loaded > ICON_RELOAD or self._icon_loaded == 0:
            base = self.hass.config.path(*ICON_DIR)
            self.icon_index, self.icon_base = await self.hass.async_add_executor_job(
                _load_icons, base, self.prefix
            )
            self._icon_loaded = time.monotonic()

        # Bild-URL nur, wenn das Icon wirklich existiert (sonst zeigt das Dashboard ein Symbol)
        for entry in self.items:
            entry["icon"] = self.icon_url(entry["id"])
        for entry in self.fluids:
            entry["icon"] = self.icon_url(entry["id"], fluid=True)

        self._update_items()
        self.async_notify()

    @callback
    def async_notify(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def _update_items(self) -> None:
        """Neue Items als Sensoren anlegen, bestehende aktualisieren."""
        if not self.has_items or self.item_factory is None:
            return
        new = [self.item_factory(item_id) for item_id in self.by_id
               if item_id not in self.item_entities]
        for entity in new:
            self.item_entities[entity.item_id] = entity
        if new and self.add_item_entities is not None:
            self.add_item_entities(new)
        for entity in self.item_entities.values():
            entity.refresh()
