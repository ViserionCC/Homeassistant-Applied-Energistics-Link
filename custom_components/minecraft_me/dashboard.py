"""Automatisches Dashboard pro Eintrag (in der Seitenleiste, nur lesbar).

Das Dashboard wird bei jedem Öffnen aus den aktuellen Entity-IDs des Eintrags
erzeugt. Wer es anpassen will, kopiert es über "Raw-Konfigurationseditor" in
ein eigenes Dashboard und schaltet dieses hier in den Optionen ab.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from homeassistant.components import frontend
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .download import LINK_VALID, download_path
from homeassistant.helpers.json import json_bytes, json_fragment

from .const import DASHBOARD_ICON, DOMAIN, FAV_SLOTS, FLUID_N, TOP_N

if TYPE_CHECKING:
    from .hub import Hub

_LOGGER = logging.getLogger(__name__)

LOVELACE = "lovelace"

# Ab HA 2025.11 kann eine Karte nur den Entity-Teil des Namens zeigen (ohne Gerätenamen davor)
try:
    from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
    ITEM_NAME: dict[str, Any] = (
        {"name": {"type": "entity"}} if (MAJOR_VERSION, MINOR_VERSION) >= (2025, 11) else {})
except ImportError:  # pragma: no cover
    ITEM_NAME = {}
TOP_COLORS = ["amber", "grey", "deep-orange"]


def url_path_for(prefix: str) -> str:
    """Muss einen Bindestrich enthalten (Vorgabe von HA)."""
    return "minecraft-" + prefix.replace("_", "-")


# ---------- Einrichtungshilfe ----------

def _ha_urls(hass: HomeAssistant) -> list[str]:
    """Externe Adresse zuerst (falls eingerichtet), dann die interne."""
    urls: list[str] = []
    for kw in ({"allow_internal": False}, {"allow_external": False}):
        try:
            url = get_url(hass, allow_cloud=False, prefer_external=False, **kw)
        except NoURLAvailableError:
            continue
        if url not in urls:
            urls.append(url)
    return urls


def _is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host.endswith(".local") or host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


async def async_setup_info(hass: HomeAssistant, hub: Hub) -> dict[str, Any] | None:
    """Werte für die Einrichtungs-Karte, nur für Admins sichtbar."""
    entry = hass.config_entries.async_get_entry(hub.entry_id)
    if entry is None:
        return None
    users = await hass.auth.async_get_users()
    return {
        "webhook_id": entry.data[CONF_WEBHOOK_ID],
        "urls": _ha_urls(hass),
        "admins": [u.id for u in users if u.is_admin and not u.system_generated],
        "downloads": _signed_downloads(hass, hub.entry_id),
    }


def _signed_downloads(hass: HomeAssistant, entry_id: str) -> dict[str, str]:
    """Signierte Pfade für den angemeldeten Benutzer (leer, wenn keiner bekannt ist)."""
    try:
        from homeassistant.components.http.auth import async_sign_path  # noqa: PLC0415
        return {name: async_sign_path(hass, download_path(entry_id, name), LINK_VALID)
                for name in ("startup.lua", "draconic_core_sender.lua")}
    except Exception:  # noqa: BLE001 - ohne Links geht die Karte trotzdem
        _LOGGER.debug("Download-Links nicht signiert", exc_info=True)
        return {}


def _link(path: str, text: str) -> str:
    """Neuer Tab, damit das Frontend den Link nicht als Seitenwechsel abfängt."""
    return f'<a href="{path}" target="_blank" rel="noopener">{text}</a>'


def setup_markdown(hub: Hub, info: dict[str, Any]) -> str:
    urls = info["urls"] or ["http://DEINE-HA-ADRESSE:8123"]
    lines = [
        "## Noch keine Daten vom ComputerCraft-Computer",
    ]
    dl = info.get("downloads") or {}
    if "startup.lua" in dl:
        start = urls[0] + dl["startup.lua"]
        lines += [
            "**Am einfachsten:** im ComputerCraft-Computer eingeben (Strg+V fügt ein) und danach `reboot`:",
            "",
            "```",
            f"wget {start} startup.lua",
            "```",
            "",
            f"Oder {_link(dl['startup.lua'], 'startup.lua herunterladen')} und per Drag & Drop auf den "
            "Computer ziehen. Die Werte unten sind darin schon eingetragen. Die Links gelten 24 Stunden.",
        ]
        if "draconic_core_sender.lua" in dl:
            lines += ["", "Für den Computer am Energy Core: "
                          + _link(dl["draconic_core_sender.lua"], "draconic_core_sender.lua")]
        lines += ["", "**Von Hand** oben im Lua-Script im Block `CONFIG` eintragen:"]
    else:
        lines += ["Trag diese Werte oben im Lua-Script `me_ha_bridge.lua` im Block `CONFIG` ein "
                  "und starte den Computer neu:"]
    lines += [
        "",
        "```lua",
        f'  haUrl     = "{urls[0]}",',
        f'  webhookId = "{info["webhook_id"]}",',
    ]
    lines.append("```")
    if len(urls) > 1:
        alt = f"Läuft der Minecraft-Server in deinem Netz, geht für `haUrl` auch `{urls[1]}`."
        if _is_local(urls[1]):
            alt += (f" Dafür muss `{urlparse(urls[1]).hostname}` aber in `computercraft-server.toml` "
                    "erlaubt sein (siehe README).")
        lines += ["", alt]
    if _is_local(urls[0]):
        host = urlparse(urls[0]).hostname
        lines += [
            "",
            "Weil das eine lokale Adresse ist, muss sie in `computercraft-server.toml` erlaubt sein, "
            "**über** dem `$private`-Block:",
            "",
            "```toml",
            "[[http.rules]]",
            f'    host = "{host}"',
            '    action = "allow"',
            "```",
        ]
    lines += ["", "Diese Karte verschwindet, sobald Daten ankommen. Die Webhook-ID ist wie ein Passwort, "
                  "nur Administratoren sehen sie hier."]
    return "\n".join(lines)


# ---------- Dashboard-Inhalt ----------

def build_config(hass: HomeAssistant, hub: Hub, setup: dict[str, Any] | None = None) -> dict[str, Any]:
    reg = er.async_get(hass)

    def e(legacy_id: str, key: str) -> str:
        """Tatsächliche Entity-ID aus der Registry, sonst die erwartete."""
        domain = legacy_id.split(".", 1)[0]
        return reg.async_get_entity_id(domain, DOMAIN, f"{hub.entry_id}_{key}") or hub.eid(legacy_id)

    status = e("sensor.me_status", "status")
    core_status = e("sensor.draconic_core_status", "core_status")
    items = e("sensor.me_items", "items")
    fluids = e("sensor.me_fluids", "fluids")
    suche = e("text.me_suche", "suche")
    core_online = [{"condition": "state", "entity": core_status, "state": "online"}]
    verbunden = e("binary_sensor.me_verbunden", "verbunden")

    def tile(entity: str, **kw: Any) -> dict[str, Any]:
        return {"type": "tile", "entity": entity, **kw}

    def heading(text: str, icon: str, **kw: Any) -> dict[str, Any]:
        return {"type": "heading", "heading": text, "icon": icon, **kw}

    def ranked(what: str, n: int, color_fn) -> list[dict[str, Any]]:
        cards = []
        for r in range(1, n + 1):
            ent = e(f"sensor.me_{what}_{r:02d}", f"{what}_{r:02d}")
            cards.append(tile(ent, show_entity_picture=True, color=color_fn(r), **ITEM_NAME,
                              visibility=[{"condition": "numeric_state", "entity": ent, "above": 0}]))
        return cards

    favs = [e(f"sensor.me_favorit_{i}", f"favorit_{i}") for i in range(1, FAV_SLOTS + 1)]
    fav_texts = [e(f"text.me_favorit_{i}", f"favorit_{i}") for i in range(1, FAV_SLOTS + 1)]

    lager = {"type": "grid", "cards": [
        heading("Lager", "mdi:package-variant-closed"),
        {"type": "gauge", "entity": e("sensor.me_speicher", "speicher"), "name": "Speicher belegt",
         "min": 0, "max": 100, "needle": True,
         "segments": [{"from": 0, "color": "#43a047"}, {"from": 75, "color": "#ffa600"},
                      {"from": 90, "color": "#db4437"}],
         "grid_options": {"columns": 6, "rows": 4}},
        tile(e("sensor.me_item_typen", "item_typen"), name="Item-Typen", color="blue"),
        tile(e("sensor.me_items_gesamt", "items_gesamt"), name="Items gesamt", color="indigo"),
        tile(items, name="Craftbar", icon="mdi:hammer-wrench", color="purple", state_content="craftbar"),
        tile(fluids, name="Fluid-Typen", color="cyan"),
    ]}

    energie = {"type": "grid", "cards": [
        heading("Energy Core", "mdi:atom-variant"),
        {"type": "markdown", "content": "Noch keine Daten vom Energy Core.",
         "visibility": [{"condition": "state", "entity": core_status, "state_not": "online"}]},
        tile(e("sensor.draconic_core_fuellstand", "core_fuellstand"), name="Füllstand", color="purple",
             visibility=core_online),
        tile(e("sensor.draconic_core_transfer", "core_transfer"), name="Transfer", color="amber",
             state_content="anzeige", visibility=core_online),
        tile(e("sensor.draconic_core_energie", "core_energie"), name="Gespeichert", color="deep-purple",
             state_content="anzeige", visibility=core_online),
        tile(e("sensor.draconic_core_kapazitaet", "core_kapazitaet"), name="Kapazität", color="indigo",
             state_content="anzeige", visibility=core_online),
        heading("ME-Netzwerk", "mdi:lightning-bolt", heading_style="subtitle"),
        tile(e("sensor.me_energie", "energie"), name="Gespeichert", color="amber"),
        tile(e("sensor.me_energieverbrauch", "energieverbrauch"), name="Verbrauch", color="orange"),
    ]}

    craft_status = e("sensor.me_craft_status", "craft_status")
    craft_item = e("text.me_craft_item", "craft_item")
    craftbar = e("sensor.me_craftbar", "craftbar")
    craft_ok = e("binary_sensor.me_craft_moeglich", "craft_moeglich")
    craft_on = [{"condition": "state", "entity": craft_ok, "state": "on"}]
    craft_off = [{"condition": "state", "entity": craft_ok, "state_not": "on"}]
    me_jobs_known = [{"condition": "state", "entity": e("sensor.me_craft_auftraege", "craft_auftraege"),
                      "state_not": s} for s in ("unavailable", "unknown")]
    ha_jobs_exist = [{"condition": "state", "entity": craft_status, "state_not": "bereit"}]

    craft_jobs = "\n".join([
        f"{{%- set jobs = state_attr('{craft_status}', 'auftraege') or [] %}}",
        "{%- if jobs %}",
        "| Auftrag | Status |",
        "|:--|:--|",
        "{%- for j in jobs %}",
        "| {{ j.amount }}× {{ j.name }} | {{ j.status }}{% if j.message %}: {{ j.message }}{% endif %} |",
        "{%- endfor %}",
        "{%- else %}",
        "Noch keine Aufträge.",
        "{%- endif %}",
    ])
    me_jobs_sensor = e("sensor.me_craft_auftraege", "craft_auftraege")
    me_jobs = "\n".join([
        f"{{%- set s = '{me_jobs_sensor}' %}}",
        "{%- if states(s) in ['unknown', 'unavailable'] %}",
        "Die laufenden Aufträge meldet das Lua-Script ab Version 2.2.",
        "{%- else %}",
        "{%- set jobs = state_attr(s, 'auftraege') or [] %}",
        "{%- if jobs %}",
        "| Item | Menge | Fortschritt | CPU |",
        "|:--|--:|--:|:--|",
        "{%- for j in jobs %}",
        "| {% if j.icon %}<img src=\"{{ j.icon }}\" width=\"24\" height=\"24\">"
        "{% else %}<ha-icon icon=\"mdi:cube-outline\"></ha-icon>{% endif %} {{ j.name }} "
        "| {{ '{:,}'.format(j.amount | int) | replace(',', '.') }} "
        "| {{ (j.progress ~ ' %') if j.progress is not none else '–' }} | {{ j.cpu or '' }} |",
        "{%- endfor %}",
        "{%- else %}",
        "Gerade läuft kein Crafting-Auftrag.",
        "{%- endif %}",
        "{%- endif %}",
    ])
    craft_list = "\n".join([
        f"{{%- set items = state_attr('{craftbar}', 'items') or [] %}}",
        f"{{%- set q = states('{craft_item}') | lower | trim %}}",
        "{%- set q = '' if q in ['unknown', 'unavailable'] else q %}",
        "{%- set ns = namespace(n=0) %}",
        "| Item | Im Lager |",
        "|:--|--:|",
        "{%- for i in items if q == '' or q in (i.name | lower) or q in (i.id | lower) %}",
        "{%- set ns.n = ns.n + 1 %}",
        "| {% if i.icon %}<img src=\"{{ i.icon }}\" width=\"24\" height=\"24\">"
        "{% else %}<ha-icon icon=\"mdi:cube-outline\"></ha-icon>{% endif %} "
        "{{ i.name }} | {{ '{:,}'.format(i.amount | int) | replace(',', '.') }} |",
        "{%- endfor %}",
        "",
        "{{ ns.n }} von {{ items | count }} craftbaren Items",
    ])
    craft_unavailable = "\n".join([
        "## Crafting gerade nicht möglich",
        f"{{%- set v = state_attr('{craft_ok}', 'lua_version') %}}",
        f"{{%- if not is_state('{verbunden}', 'on') %}}",
        "Der ComputerCraft-Computer ist nicht verbunden.",
        "{%- else %}",
        "Auf dem Computer läuft das Lua-Script {{ v or '(unbekannte Version)' }}. "
        "Autocrafting braucht Version 2.1 oder neuer: das neue Script über die Einrichtung "
        "herunterladen oder aus dem Repository kopieren und den Computer neu starten.",
        "{%- endif %}",
    ])

    crafting = {
        "title": "Crafting", "path": "crafting", "icon": "mdi:hammer-wrench",
        "type": "sections", "max_columns": 3,
        "sections": [
            {"type": "grid", "column_span": 3, "visibility": craft_off, "cards": [
                {"type": "markdown", "content": craft_unavailable},
            ]},
            # Nur wenn das Script laufende Aufträge meldet (ab 2.2): ganz oben, volle Breite
            {"type": "grid", "column_span": 3, "visibility": [*craft_on, *me_jobs_known], "cards": [
                heading("Laufende Aufträge im ME-System", "mdi:progress-wrench"),
                {"type": "markdown", "content": me_jobs},
            ]},
            {"type": "grid", "visibility": craft_on, "cards": [
                heading("Auftrag", "mdi:hammer-wrench"),
                {"type": "entities", "entities": [
                    {"entity": craft_item, "name": "Item (filtert auch die Liste)"},
                    {"entity": e("number.me_craft_menge", "craft_menge"), "name": "Menge"},
                    {"entity": e("button.me_craften", "craften"), "name": "Auftrag starten"},
                ]},
                {"type": "markdown",
                 "content": ("Name oder Teil davon eintragen. Passen mehrere Items, gewinnt ein exakter "
                             "Treffer, sonst der kürzeste Name.")},
                heading("Aufträge aus Home Assistant", "mdi:history", heading_style="subtitle",
                        visibility=ha_jobs_exist),
                {"type": "markdown", "content": craft_jobs, "visibility": ha_jobs_exist},
            ]},
            {"type": "grid", "column_span": 2, "visibility": craft_on, "cards": [
                heading("Craftbare Items", "mdi:format-list-bulleted"),
                {"type": "markdown", "content": craft_list},
            ]},
        ],
    }

    top = {"type": "grid", "cards": [
        heading("Meiste Items", "mdi:podium"),
        *ranked("top", TOP_N, lambda r: TOP_COLORS[r - 1] if r <= 3 else "blue-grey"),
    ]}

    favoriten = {"type": "grid", "cards": [
        heading("Favoriten", "mdi:star-outline"),
        {"type": "markdown",
         "content": "Noch keine Favoriten festgelegt. Trag sie im Tab **Alle Items** ein.",
         "visibility": [{"condition": "state", "entity": f, "state": "unavailable"} for f in favs]},
        *[tile(f, show_entity_picture=True, color="amber", **ITEM_NAME,
               visibility=[{"condition": "state", "entity": f, "state_not": "unavailable"}]) for f in favs],
    ]}

    top_fluids = {"type": "grid", "cards": [
        heading("Meiste Fluids", "mdi:water"),
        *ranked("fluid", FLUID_N, lambda r: "cyan"),
    ]}

    verlauf = {"type": "grid", "cards": [
        heading("Items, 7 Tage", "mdi:chart-line"),
        {"type": "statistics-graph",
         "entities": [{"entity": e("sensor.me_items_gesamt", "items_gesamt"), "name": "Items gesamt"}],
         "days_to_show": 7, "period": "hour", "chart_type": "line", "stat_types": ["mean"]},
    ]}

    def history(title: str, icon: str, entity: str, name: str) -> dict[str, Any]:
        return {"type": "grid", "cards": [
            heading(title, icon),
            {"type": "history-graph", "hours_to_show": 24, "entities": [{"entity": entity, "name": name}]},
        ]}

    einrichtung = None
    if setup:
        offline = {"condition": "state", "entity": verbunden, "state_not": "on"}
        online = {"condition": "state", "entity": verbunden, "state": "on"}
        admins = {"condition": "user", "users": setup["admins"]}
        # Im View-Header, damit sie mittig steht.
        einrichtung = {"type": "vertical-stack", "visibility": [offline], "cards": [
            {"type": "markdown", "content": setup_markdown(hub, setup), "visibility": [admins]},
            {"type": "markdown",
             "content": ("## Noch keine Daten vom ComputerCraft-Computer\n"
                         "Ein Administrator sieht hier, was im Lua-Script einzutragen ist."),
             "visibility": [{"condition": "not", "conditions": [admins]}]},
        ]}

    uebersicht = {
        "title": "Übersicht", "path": "uebersicht", "icon": "mdi:cube-outline",
        "type": "sections", "max_columns": 3,
        "badges": [
            {"type": "entity", "entity": status, "name": "ME", "icon": "mdi:server-network",
             "show_name": True, "show_state": True, "show_icon": True},
            {"type": "entity", "entity": core_status, "name": "Energy Core", "icon": "mdi:atom-variant",
             "show_name": True, "show_state": True, "show_icon": True},
            {"type": "entity", "entity": e("sensor.me_letztes_update", "letztes_update"),
             "name": "Aktualisiert", "show_name": True, "show_state": True, "show_icon": True},
        ],
        "sections": [
            lager, energie, top,
            favoriten, top_fluids, verlauf,
            history("Energy Core, 24 Stunden", "mdi:chart-areaspline",
                    e("sensor.draconic_core_gespeichert", "core_gespeichert"), "Gespeichert"),
            history("Core-Transfer, 24 Stunden", "mdi:swap-vertical",
                    e("sensor.draconic_core_transfer", "core_transfer"), "Transfer"),
            history("ME-Verbrauch, 24 Stunden", "mdi:flash",
                    e("sensor.me_energieverbrauch", "energieverbrauch"), "Verbrauch"),
        ],
    }
    if einrichtung:
        # Solange die Einrichtungs-Karte da ist, nur sie zeigen.
        for part in (*uebersicht["badges"], *uebersicht["sections"]):
            part["visibility"] = [*part.get("visibility", []), online]
        uebersicht["header"] = {"layout": "center", "card": einrichtung}

    item_list = (
        "{%- set icons = true %}\n"
        f"{{%- set items = state_attr('{items}', 'items') or [] %}}\n"
        f"{{%- set q = states('{suche}') | lower | trim %}}\n"
        "{%- set q = '' if q in ['unknown', 'unavailable'] else q %}\n"
        "{%- set ns = namespace(n=0) %}\n"
        "| Item | Menge |\n"
        "|:--|--:|\n"
        "{%- for i in items if q == '' or q in (i.name | lower) or q in (i.id | lower) %}\n"
        "{%- set ns.n = ns.n + 1 %}\n"
        "| {% if icons %}{% if i.icon %}<img src=\"{{ i.icon }}\" width=\"24\" height=\"24\">"
        "{% else %}<ha-icon icon=\"mdi:cube-outline\"></ha-icon>{% endif %} {% endif %}"
        "{{ i.name }} | {{ '{:,}'.format(i.amount | int) | replace(',', '.') }} |\n"
        "{%- endfor %}\n"
        "\n"
        "{{ ns.n }} {{ 'Item' if ns.n == 1 else 'Items' }}\n"
    )

    alle_items = {
        "title": "Alle Items", "path": "alle-items", "icon": "mdi:format-list-bulleted",
        "type": "sections", "max_columns": 2,
        "sections": [
            {"type": "grid", "cards": [
                heading("Suchen", "mdi:magnify"),
                {"type": "entities", "entities": [{"entity": suche, "name": "Item suchen"}]},
                heading("Favoriten festlegen", "mdi:star-outline"),
                {"type": "entities",
                 "entities": [{"entity": t, "name": f"Platz {i}"} for i, t in enumerate(fav_texts, 1)]},
                {"type": "markdown",
                 "content": ("Item-Namen so eintragen, wie sie in der Liste stehen. Ein Teil reicht auch, "
                             "„iron“ findet zum Beispiel das häufigste Item mit „iron“ im Namen. "
                             "Feld leeren entfernt den Favoriten. Änderungen wirken sofort.")},
            ]},
            {"type": "grid", "cards": [
                heading("Alle Items", "mdi:format-list-bulleted"),
                {"type": "markdown", "content": item_list},
            ]},
        ],
    }

    return {"title": hub.title, "views": [uebersicht, alle_items, crafting]}


# ---------- Einbindung in Lovelace ----------

class MeDashboard(LovelaceConfig):
    """Nur lesbares Dashboard, das HA wie ein YAML-Dashboard behandelt."""

    def __init__(self, hass: HomeAssistant, hub: Hub, url_path: str) -> None:
        super().__init__(hass, url_path, {
            "id": f"{DOMAIN}_{hub.prefix}",
            "title": hub.title,
            "icon": DASHBOARD_ICON,
            "show_in_sidebar": True,
            "require_admin": False,
            "mode": "yaml",
        })
        self.hub = hub

    @property
    def mode(self) -> str:
        return "yaml"

    async def async_get_info(self) -> dict[str, Any]:
        return {"mode": "yaml", "views": 3}

    async def _build(self) -> dict[str, Any]:
        try:
            setup = await async_setup_info(self.hass, self.hub)
        except Exception:  # noqa: BLE001 - Dashboard soll trotzdem laden
            _LOGGER.exception("Einrichtungs-Karte für %s nicht erzeugt", self.hub.title)
            setup = None
        return build_config(self.hass, self.hub, setup)

    async def async_load(self, force: bool) -> dict[str, Any]:
        return await self._build()

    async def async_json(self, force: bool) -> json_fragment:
        return json_fragment(json_bytes(await self._build()))


def _dashboards(hass: HomeAssistant) -> dict | None:
    data = hass.data.get(LOVELACE)
    dashboards = getattr(data, "dashboards", None)
    if dashboards is None and isinstance(data, dict):
        dashboards = data.get("dashboards")
    return dashboards if isinstance(dashboards, dict) else None


@callback
def async_register_dashboard(hass: HomeAssistant, hub: Hub) -> None:
    dashboards = _dashboards(hass)
    if dashboards is None:
        _LOGGER.warning("Lovelace nicht gefunden, kein Dashboard für %s angelegt", hub.title)
        return
    url_path = url_path_for(hub.prefix)
    if url_path in dashboards:
        _LOGGER.warning("Dashboard-Pfad /%s ist schon belegt, kein Dashboard für %s angelegt",
                        url_path, hub.title)
        return
    try:
        frontend.async_register_built_in_panel(
            hass, LOVELACE,
            sidebar_title=hub.title,
            sidebar_icon=DASHBOARD_ICON,
            frontend_url_path=url_path,
            config={"mode": "yaml"},
            require_admin=False,
        )
    except ValueError:
        _LOGGER.warning("Panel /%s ist schon belegt, kein Dashboard für %s angelegt", url_path, hub.title)
        return
    dashboards[url_path] = MeDashboard(hass, hub, url_path)
    hub.dashboard_url = url_path


@callback
def async_remove_dashboard(hass: HomeAssistant, hub: Hub) -> None:
    url_path = hub.dashboard_url
    if not url_path:
        return
    hub.dashboard_url = None
    try:
        frontend.async_remove_panel(hass, url_path, warn_if_unknown=False)
    except TypeError:   # ältere HA-Versionen ohne warn_if_unknown
        frontend.async_remove_panel(hass, url_path)
    dashboards = _dashboards(hass)
    if dashboards is not None and isinstance(dashboards.get(url_path), MeDashboard):
        dashboards.pop(url_path)
