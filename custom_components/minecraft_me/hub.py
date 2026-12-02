"""Datenhaltung für Minecraft ME: nimmt die Webhook-Daten entgegen und verteilt sie."""

from __future__ import annotations

import logging
import os
import re
import time
import uuid
from typing import Any

from aiohttp import web

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import (
    CRAFT_HISTORY,
    CRAFT_MIN_VERSION,
    CRAFT_TIMEOUT,
    FAV_SLOTS,
    ICON_DIR,
    ICON_RELOAD,
    ICON_URL,
    LEGACY_PREFIX,
    OFFLINE_AFTER,
)

_LOGGER = logging.getLogger(__name__)


def slug(text: str) -> str:
    """minecraft:iron_ingot -> minecraft_iron_ingot (gültige Entity-ID)."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]", "_", text.lower())).strip("_")


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _version_tuple(text: Any) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(text or "")))


class CraftError(Exception):
    """Craft-Auftrag nicht möglich (Text geht an den Benutzer)."""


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


EXPORTER_URL = ("https://raw.githubusercontent.com/ViserionCC/"
                "Homeassistant-Applied-Energistics-Link/main/tools/mc_icons_export.py")

README_TEXT = """Bilder-Ordner fuer den Eintrag mit dem Praefix "{prefix}"
(diese Datei schreibt die Integration bei jedem Start neu)

1. Neuesten Exporter herunterladen, auf dem PC mit der Minecraft-Instanz:

   wget {url}

   Windows (PowerShell oder CMD):
   curl.exe -L -o mc_icons_export.py {url}

2. Einmalig Pillow installieren:

   pip install pillow

3. Exportieren (Instanz-Ordner und Minecraft-Client-JAR angeben):

   python mc_icons_export.py "PFAD\\ZU\\INSTANZ" "PFAD\\ZU\\versions\\1.21.1\\1.21.1.jar" --prefix {prefix}

4. Den Inhalt von mc_icons\\{prefix}\\ hierher kopieren (in diesen Ordner).

Genutzt wird dieser Ordner, sobald hier eine index.txt liegt. Bis dahin nimmt
die Integration den gemeinsamen Ordner www/mc_icons/ (falls vorhanden).
Neue Bilder erkennt sie innerhalb von 5 Minuten.
"""


def ensure_icon_dirs(base: str, prefix: str) -> bool:
    """www/mc_icons/<präfix>/ anlegen, LIESMICH.txt aktuell halten. True, wenn www neu ist."""
    www_new = not os.path.isdir(os.path.dirname(base))
    own = os.path.join(base, prefix)
    os.makedirs(own, exist_ok=True)
    text = README_TEXT.format(prefix=prefix, url=EXPORTER_URL)
    readme = os.path.join(own, "LIESMICH.txt")
    try:
        with open(readme, encoding="utf-8") as file:
            current = file.read()
    except OSError:
        current = None
    if current != text:
        with open(readme, "w", encoding="utf-8") as file:
            file.write(text)
    return www_new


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

        # Autocrafting: Aufträge warten hier, bis der Computer sie abholt
        self.craftables: dict[str, str] = {}      # Item-ID -> Name
        self.craft_queue: list[dict[str, Any]] = []
        self.craft_jobs: list[dict[str, Any]] = []  # Verlauf, neueste zuerst
        self.craft_item = ""                       # Eingabefeld im Dashboard
        self.craft_amount = 1
        self.me_jobs: list[dict[str, Any]] | None = None   # laufende Aufträge im ME (ab Lua 2.2)

        # Raum für Geräte, die erst später entstehen (setzt area.py beim ersten Start)
        self.pending_area: str | None = None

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

    # ---------- Autocrafting ----------

    @property
    def can_craft(self) -> bool:
        """Lua-Script ab Version 2.1 holt Aufträge ab."""
        return _version_tuple(self.version) >= CRAFT_MIN_VERSION

    def resolve_craftable(self, query: str) -> tuple[str, str] | None:
        """Erst exakte ID/Name, sonst Teiltreffer (kürzester Name gewinnt)."""
        q = query.strip().lower()
        if not q:
            return None
        for item_id, name in self.craftables.items():
            if item_id.lower() == q or name.lower() == q:
                return item_id, name
        hits = [(item_id, name) for item_id, name in self.craftables.items()
                if q in name.lower() or q in item_id.lower()]
        return min(hits, key=lambda h: (len(h[1]), h[1])) if hits else None

    def _apply_me_jobs(self, raw: Any) -> None:
        """Laufende Crafting-Aufträge des ME-Systems übernehmen (Lua ab 2.2)."""
        if not isinstance(raw, (list, dict)):
            return
        jobs = []
        for it in raw if isinstance(raw, list) else []:
            if not isinstance(it, dict):
                continue
            item_id = str(it.get("id") or "?")
            progress = it.get("p")
            try:
                progress = None if progress is None else max(0.0, min(1.0, float(progress)))
            except (TypeError, ValueError):
                progress = None
            jobs.append({"name": str(it.get("n") or item_id), "id": item_id,
                         "amount": int(_num(it.get("a"))),
                         "progress": None if progress is None else round(progress * 100),
                         "cpu": str(it["cpu"]) if it.get("cpu") else None,
                         "icon": self.icon_url(item_id) if item_id != "?" else None})
        self.me_jobs = jobs
        # Aufträge aus HA weiterverfolgen: läuft, solange das Item im ME gecraftet wird
        running = {j["id"] for j in jobs}
        for job in self.craft_jobs:
            if job["status"] in ("gestartet", "läuft"):
                if job["id"] in running:
                    job["status"], job["_seen"] = "läuft", True
                elif job.get("_seen"):
                    job["status"] = "fertig"

    @property
    def craftable_list(self) -> list[dict[str, Any]]:
        """Alle craftbaren Items mit Bestand und Bild, nach Name sortiert."""
        return sorted(
            ({"name": name, "id": item_id, "amount": self.by_id.get(item_id, 0),
              "icon": self.icon_url(item_id)} for item_id, name in self.craftables.items()),
            key=lambda e: e["name"].lower())

    def craft_matches(self, limit: int = 8) -> list[str]:
        """Namen craftbarer Items, die zum Eingabefeld passen (Vorschläge im Dashboard)."""
        q = self.craft_item.strip().lower()
        if not q:
            return []
        hits = sorted({name for item_id, name in self.craftables.items()
                       if q in name.lower() or q in item_id.lower()}, key=lambda n: (len(n), n))
        return hits[:limit]

    @callback
    def async_request_craft(self, query: str, amount: int) -> dict[str, Any]:
        if amount < 1:
            raise CraftError("Menge muss mindestens 1 sein")
        if not self.connected:
            raise CraftError("Der ComputerCraft-Computer ist nicht verbunden")
        if not self.can_craft:
            raise CraftError(f"Das Lua-Script auf dem Computer ist Version {self.version or '?'}, "
                             "Autocrafting braucht 2.1 oder neuer")
        hit = self.resolve_craftable(query)
        if hit is None:
            raise CraftError(f"Kein craftbares Item gefunden für „{query.strip()}“")
        job = {"job": uuid.uuid4().hex[:8], "id": hit[0], "name": hit[1], "amount": int(amount),
               "status": "wartet", "message": "", "created": dt_util.utcnow().isoformat(),
               "_t": time.monotonic()}
        self.craft_queue.append(job)
        self.craft_jobs.insert(0, job)
        del self.craft_jobs[CRAFT_HISTORY:]
        self.async_notify()
        return job

    def _take_craft_jobs(self) -> list[dict[str, Any]]:
        """Wartende Aufträge an den Computer geben (je einmal)."""
        now = time.monotonic()
        out = []
        for job in self.craft_queue:
            if now - job["_t"] > CRAFT_TIMEOUT:
                job["status"], job["message"] = "abgelaufen", "Computer hat den Auftrag nicht abgeholt"
                continue
            job["status"] = "gesendet"
            out.append({"j": job["job"], "id": job["id"], "n": job["amount"]})
        self.craft_queue = []
        return out

    def _apply_craft_results(self, results: Any) -> None:
        if not isinstance(results, list):
            return
        jobs = {job["job"]: job for job in self.craft_jobs}
        for res in results:
            if not isinstance(res, dict) or res.get("j") not in jobs:
                continue
            job = jobs[res["j"]]
            job["status"] = "gestartet" if res.get("ok") else "fehlgeschlagen"
            job["message"] = str(res.get("e") or "")[:200]

    @property
    def craft_status(self) -> str:
        if not self.craft_jobs:
            return "bereit"
        job = self.craft_jobs[0]
        return f"{job['amount']}× {job['name']}: {job['status']}"

    # ---------- Webhook ----------

    async def handle_webhook(self, hass: HomeAssistant, webhook_id: str, request: web.Request):
        try:
            payload = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "kein JSON"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"ok": False, "error": "falsches Format"}, status=400)
        if payload.get("poll"):
            # Kurze Abfrage zwischen den Datenpaketen: nur Crafting
            self.last_seen = dt_util.utcnow()
            self.version = payload.get("v") or self.version
            self._apply_craft_results(payload.get("craft"))
            self._apply_me_jobs(payload.get("jobs"))
            answer = {"ok": True, "craft": self._take_craft_jobs()}
            self.async_notify()
            return web.json_response(answer)
        await self.async_process(payload)
        answer: dict[str, Any] = {"ok": True, "items": len(self.items)}
        if self.can_craft:
            answer["craft"] = self._take_craft_jobs()
        return web.json_response(answer)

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

        craftables = {e["id"]: e["name"] for e in self.items if e["craftable"]}
        raw_cr = payload.get("cr")
        if isinstance(raw_cr, list):
            for it in raw_cr:
                if isinstance(it, dict) and it.get("id"):
                    craftables.setdefault(str(it["id"]), str(it.get("n") or it["id"]))
        if craftables or isinstance(raw_cr, list) or self.has_items:
            self.craftables = craftables
        self._apply_craft_results(payload.get("craft"))
        self._apply_me_jobs(payload.get("jobs"))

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
            if self.pending_area:
                from .area import assign_devices  # noqa: PLC0415 - vermeidet Import-Kreis
                assign_devices(self.hass, self.entry_id, self.pending_area)
        for entity in self.item_entities.values():
            entity.refresh()
