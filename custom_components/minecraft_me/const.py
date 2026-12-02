"""Konstanten für Minecraft ME."""

DOMAIN = "minecraft_me"

CONF_PREFIX = "prefix"          # Präfix der Entity-IDs (sensor.<prefix>_status ...)
CONF_DASHBOARD = "dashboard"    # eigenes Dashboard in der Seitenleiste anlegen

# Einträge ohne gespeichertes Präfix (Version 1.0) behalten ihre alten IDs:
# sensor.me_* und sensor.draconic_core_*
LEGACY_PREFIX = "me"
RESERVED_PREFIXES = ("draconic",)

FAV_SLOTS = 8          # Favoriten-Plätze (text.me_favorit_1 ...)
TOP_N = 8              # Meiste Items (sensor.me_top_01 ...)
FLUID_N = 8            # Meiste Fluids (sensor.me_fluid_01 ...)
OFFLINE_AFTER = 120    # Sekunden ohne Daten -> nicht verbunden

ICON_DIR = ("www", "mc_icons")     # /config/www/mc_icons
ICON_URL = "/local/mc_icons"
ICON_RELOAD = 300                  # index.txt alle 5 Minuten neu lesen

DASHBOARD_ICON = "mdi:minecraft"

CRAFT_MIN_VERSION = (2, 1)     # Lua-Script, das Craft-Aufträge abholt
CRAFT_TIMEOUT = 300            # nicht abgeholte Aufträge verfallen nach 5 Minuten
CRAFT_HISTORY = 25             # so viele Aufträge merkt sich der Status-Sensor

CONF_AREA_DONE = "area_done"   # Ebene/Raum wurden schon einmal angelegt
FLOOR_NAME = "Minecraft"
FLOOR_ICON = "mdi:minecraft"
AREA_ICON = "mdi:server"
