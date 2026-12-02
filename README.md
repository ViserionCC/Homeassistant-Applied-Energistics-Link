# Minecraft ME – Home Assistant Applied Energistics Link

Bringt dein **Applied-Energistics-2-ME-System** und einen **Draconic Evolution Energy Core** als Geräte in Home Assistant.
Ein ComputerCraft-Computer (CC:Tweaked + Advanced Peripherals ME Bridge) schickt alle 30 Sekunden ein Datenpaket an einen Webhook dieser Integration.

## Was du bekommst

Drei Geräte:

| Gerät | Inhalt |
|---|---|
| **Minecraft ME-System** | Status, Verbindung, Item-Typen, Items gesamt, Speicher belegt, Energie, Verbrauch, Top 8 Items, Top 8 Fluids, 8 Favoriten, Suchfeld, Autocrafting |
| **Draconic Energy Core** | Status, Füllstand, Gespeichert, Kapazität, Transfer |
| **Minecraft ME-Items** | ein Sensor pro Item (`sensor.me_item_<id>`), wird automatisch angelegt |

Favoriten legst du direkt in HA über die Textfelder `text.me_favorit_1` … `_8` fest (Name oder Teil des Namens).

## Autocrafting

Ab Lua-Script **2.1** kannst du aus Home Assistant Crafting-Aufträge ins ME-System schicken:

- im Dashboard auf der Seite **Crafting**: Item (Name oder Teil davon) eintragen, Menge wählen, **Auftrag starten**. Das Item-Feld filtert gleichzeitig die Liste aller craftbaren Items (mit Bild und Lagerbestand), daneben stehen die letzten Aufträge mit Status. Die Seite zeigt die Bedienung nur, wenn der verbundene Computer ein Script ab 2.1 hat (`binary_sensor.me_craft_moeglich`).
- in Automationen mit dem Service `minecraft_me.craft` (`item`, `amount`, bei mehreren ME-Systemen `config_entry_id`).

Ab Lua-Script **2.2** zeigt die Seite außerdem alle laufenden Crafting-Aufträge des ME-Systems, auch die im Spiel gestarteten, mit Menge, Fortschritt und CPU (`sensor.me_craft_auftraege`). Aufträge aus HA wechseln dann von „gestartet“ zu „läuft“ und „fertig“.

Der Computer fragt alle 5 Sekunden (`craftPoll`) nach neuen Aufträgen, das normale Datenpaket kommt weiter alle 30 Sekunden. Ältere Scripts (2.0) laufen unverändert weiter, nur ohne Crafting. `craftPoll = 0` schaltet das Crafting im Script ab.

**Reihenfolge beim Update:** erst die Integration auf 1.3.0 aktualisieren und HA neu starten, dann das Lua-Script.

## Mehrere ME-Systeme

Du kannst die Integration beliebig oft hinzufügen, einmal pro ME-System bzw. CC-Computer. Jeder Eintrag bekommt:

- einen eigenen **Namen** und ein eigenes **Präfix** für die Entity-IDs (`me`, `me2`, `me3` … werden vorgeschlagen),
- eine eigene **Webhook-ID** (in das jeweilige Lua-Script eintragen),
- ein eigenes **Dashboard** in der Seitenleiste unter `/minecraft-<präfix>`.

Der erste Eintrag mit Präfix `me` (und jeder Eintrag aus Version 1.0) behält die alten IDs `sensor.me_*` und `sensor.draconic_core_*`. Weitere Einträge heißen z. B. `sensor.me2_status`, `sensor.me2_core_fuellstand`, `text.me2_favorit_1`.

Beim ersten Start legt jeder Eintrag die Ebene **Minecraft** und darin einen Raum mit seinem Namen an (z. B. „ATM10“) und legt seine Geräte hinein, soweit sie noch keinen Raum haben. Das passiert nur einmal: Umbenennen, Verschieben oder Löschen bleibt danach so, wie du es machst.

Das automatische Dashboard wird bei jedem Öffnen neu aus den Entitäten erzeugt und ist nur lesbar. Solange der Computer noch keine Daten geschickt hat, zeigt es nur eine mittige Karte mit den Werten für `haUrl` und `webhookId`. Als `haUrl` nimmt sie die externe Adresse aus den HA-Netzwerkeinstellungen, sonst die interne (dann mit der passenden `computercraft-server.toml`-Regel). Die Webhook-ID sehen dort nur Administratoren. Du kannst es in den Optionen der Integration (**Konfigurieren**) abschalten.

Mehrere Energy Cores über Ender Modems: Gib jedem Paar aus Core-Sender und ME-Computer ein eigenes `protocol` bzw. `coreProtocol`, sonst empfängt jeder ME-Computer alle Cores.

## Voraussetzungen

- Minecraft mit **CC:Tweaked**, **Advanced Peripherals** (ME Bridge) und **Applied Energistics 2**
- optional **Draconic Evolution** (Energy Core) mit einem Ender Modem
- Home Assistant 2024.12 oder neuer, vom Minecraft-Server aus erreichbar

## Installation

### Über HACS

1. HACS → ⋮ → **Benutzerdefinierte Repositories**
2. URL `https://github.com/ViserionCC/Homeassistant-Applied-Energistics-Link`, Typ **Integration**
3. „Minecraft ME“ installieren und Home Assistant neu starten

### Manuell

Kopiere `custom_components/minecraft_me` nach `/config/custom_components/minecraft_me` und starte Home Assistant neu.

## Einrichtung

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen → „Minecraft ME“**.
   Es wird eine zufällige Webhook-ID vorgeschlagen. **Kopiere sie**, bevor du auf Absenden klickst.
2. Das Dashboard des Eintrags zeigt, solange der Computer noch keine Daten schickt, eine Karte mit einem `wget`-Befehl. Den im ComputerCraft-Computer eingeben (Strg+V fügt ein), danach `reboot`, fertig: `haUrl` und `webhookId` sind schon eingetragen. Dort gibt es das Script auch zum Herunterladen.

   Von Hand: in [`me_ha_bridge.lua`](custom_components/minecraft_me/lua/me_ha_bridge.lua) oben eintragen:
   ```lua
   haUrl     = "https://dein-home-assistant.example",
   webhookId = "minecraft_me_...",
   ```
3. Datei per Drag & Drop auf den CC-Computer mit dem ME Bridge ziehen und als Startprogramm speichern:
   ```
   mv me_ha_bridge.lua startup.lua
   reboot
   ```
4. Optional, Energy Core: [`draconic_core_sender.lua`](custom_components/minecraft_me/lua/draconic_core_sender.lua) auf einen zweiten Computer direkt am Energy Pylon, mit Ender Modem an beiden Computern. Der Chunk muss geladen bleiben.
   Steht der Core nah genug, reicht auch ein Wired Modem am Pylon, verbunden mit dem ME-Computer.

### Lokale IP-Adressen

CC:Tweaked blockiert standardmäßig private Adressen (192.168.x.x usw.). Liegt dein HA im lokalen Netz, trage in `computercraft-server.toml` **über** dem `$private`-Block ein:

```toml
[[http.rules]]
    host = "192.168.1.50"
    action = "allow"
```

## Dashboard

Jeder Eintrag legt automatisch ein Dashboard an (siehe oben). Willst du es selbst anpassen, gibt es die Vorlage
[`dashboard/me_dashboard_v1.5.yaml`](dashboard/me_dashboard_v1.5.yaml) (IDs für Präfix `me`): neues Dashboard anlegen → Bearbeiten → ⋮ → **Raw-Konfigurationseditor** → Inhalt ersetzen. Nutzt nur eingebaute Karten, kein HACS-Frontend nötig.

## Item-Icons (optional)

[`tools/mc_icons_export.py`](tools/mc_icons_export.py) zieht die Icons aus den Mod-JARs, aus **KubeJS** (`kubejs/assets`) und aus **Resourcepacks**. Am einfachsten gibst du den ganzen Instanz-Ordner an, dazu die Minecraft-Client-JAR für die Vanilla-Items:

Neueste Version herunterladen (Windows: `curl.exe -L -o mc_icons_export.py URL`):

```
wget https://raw.githubusercontent.com/ViserionCC/Homeassistant-Applied-Energistics-Link/main/tools/mc_icons_export.py
pip install pillow
python mc_icons_export.py "PFAD\ZU\DEINER\INSTANZ" "PFAD\ZU\versions\1.21.1\1.21.1.jar"
```

Den erzeugten Ordner `mc_icons` nach `/config/www/mc_icons` kopieren. Die Integration erkennt ihn innerhalb von 5 Minuten.

Items ohne Icon zeigt das Dashboard mit einem normalen Würfel-Symbol. Welche Items keine Textur haben, steht nach dem Export in `mc_icons/fehlend.txt`. Das sind meist Items, die eine Mod erst im Spiel zeichnet.

### Eigene Icons pro Eintrag

Laufen deine ME-Systeme in unterschiedlichen Modpacks, bekommt jeder Eintrag seinen eigenen Bilder-Ordner. Gib dazu beim Export das Präfix des Eintrags an:

```
python mc_icons_export.py "PFAD\ZU\MODPACK2" "PFAD\ZU\1.21.1.jar" --prefix me2
```

Die Bilder landen in `mc_icons/me2/`, nach dem Kopieren also in `/config/www/mc_icons/me2/`. Diesen Ordner legt die Integration für jeden Eintrag selbst an, mit einer `LIESMICH.txt` und dem passenden Export-Befehl. Ein Eintrag nutzt seinen eigenen Ordner, sobald dort eine `index.txt` liegt, sonst den gemeinsamen Ordner `/config/www/mc_icons/`. Startest du das Script ohne Argumente, fragt es nach dem Präfix (leer = gemeinsam).

## Sicherheit

Die Webhook-ID ist das einzige „Passwort“: Wer sie kennt, kann Daten an diese Integration schicken (aber sonst nichts in HA steuern). Behandle sie wie ein Passwort und veröffentliche dein Lua-Script nicht mit eingetragener ID.
