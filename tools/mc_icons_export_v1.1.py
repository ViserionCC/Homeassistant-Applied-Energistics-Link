#!/usr/bin/env python3
"""
Minecraft Icon Export v1.1
Zieht die Item-Icons aus der Minecraft-JAR und allen Mod-JARs heraus,
damit das Home-Assistant-Dashboard sie anzeigen kann.

Aufruf:
  python mc_icons_export_v1.1.py <Pfad> [<Pfad> ...]
  (oder Ordner/JARs einfach auf die Datei ziehen, oder ohne Argumente starten)

Pfade:
  - der "mods"-Ordner deiner Instanz
  - die Minecraft-CLIENT-JAR deiner Version (z. B. versions/1.21.1/1.21.1.jar)
  Ordner werden rekursiv nach .jar-Dateien durchsucht.

Ergebnis:
  Ordner "mc_icons" neben diesem Script -> nach /config/www/mc_icons in
  Home Assistant kopieren. Enthaelt auch Fluid-Icons (_fluids) und eine
  index.txt, an der das Lua-Script erkennt, welche Icons es gibt.

Empfohlen: pip install pillow
  (schneidet animierte Texturen zu und skaliert pixelgenau, mit Rand,
   damit die runden HA-Kacheln nichts abschneiden)
"""
import io
import json
import os
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

try:
    from PIL import Image
    NEAREST = getattr(getattr(Image, "Resampling", Image), "NEAREST")
except ImportError:
    Image = None

VERSION = "1.1"
OUT = Path(__file__).resolve().parent / "mc_icons"
CANVAS = 64   # Bildgroesse
INNER = 48    # Platz fuer das Item (Rand fuer runde Kacheln)
RX = re.compile(r"^assets/([^/]+)/(textures|models|items)/(.+)$")

# Bevorzugte Textur-Schluessel (Items zuerst, dann typische Block-Seiten)
PRIO = ["layer0", "all", "side", "front", "top", "end", "particle", "texture",
        "cross", "plant", "pattern", "wool", "torch", "rail", "fan", "bottom"]

files = {}   # (art, namespace, pfad) -> (jar, eintrag)
_zips = {}


def blank_png(w=16, h=16):
    """Transparentes PNG als Platzhalter (kein kaputtes Bild im Dashboard)."""
    raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


BLANK = blank_png()


def collect_jars(paths):
    jars = []
    for p in paths:
        p = Path(p.strip().strip('"')).expanduser()
        if p.is_file() and p.suffix.lower() in (".jar", ".zip"):
            jars.append(p)
        elif p.is_dir():
            jars += sorted(x for x in p.rglob("*")
                           if x.is_file() and x.suffix.lower() in (".jar", ".zip"))
        else:
            print(f"  ! Nicht gefunden: {p}")
    return jars


def index(jars):
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as z:
                for name in z.namelist():
                    m = RX.match(name)
                    if m:
                        files[(m.group(2), m.group(1), m.group(3))] = (jar, name)
        except (zipfile.BadZipFile, OSError):
            continue


def read(art, ns, path):
    ref = files.get((art, ns, path))
    if not ref:
        return None
    jar, member = ref
    z = _zips.get(jar)
    if z is None:
        z = _zips[jar] = zipfile.ZipFile(jar)
    try:
        return z.read(member)
    except (KeyError, OSError, zipfile.BadZipFile):
        return None


def load_json(art, ns, path):
    data = read(art, ns, path)
    if data is None:
        return None
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None


def split(rl):
    if ":" in rl:
        ns, p = rl.split(":", 1)
        return ns, p
    return "minecraft", rl


def model_textures(model_rl, depth=0):
    """Sammelt die Texturen eines Modells inkl. aller Eltern-Modelle."""
    if depth > 20 or not isinstance(model_rl, str):
        return {}
    ns, p = split(model_rl)
    if p.startswith("builtin/"):
        return {}
    j = load_json("models", ns, p + ".json")
    if not isinstance(j, dict):
        return {}
    tex = model_textures(j.get("parent"), depth + 1) if j.get("parent") else {}
    t = j.get("textures")
    if isinstance(t, dict):
        for k, v in t.items():
            if isinstance(v, dict):
                v = v.get("sprite")
            if isinstance(v, str):
                tex[k] = v
    return tex


def pick_texture(tex):
    def resolve(v, n=0):
        while isinstance(v, str) and v.startswith("#") and n < 10:
            v = tex.get(v[1:])
            n += 1
        return v if isinstance(v, str) and not v.startswith("#") else None

    for k in PRIO:
        if k in tex:
            r = resolve(tex[k])
            if r:
                return r
    for v in tex.values():
        r = resolve(v)
        if r:
            return r
    return None


def find_model_ref(obj):
    """Findet das Modell in einer 1.21.4+ items/*.json Definition."""
    if isinstance(obj, dict):
        if obj.get("type") in ("minecraft:model", "model") and isinstance(obj.get("model"), str):
            return obj["model"]
        for v in obj.values():
            r = find_model_ref(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_model_ref(v)
            if r:
                return r
    return None


def texture_png(tex_rl):
    ns, p = split(tex_rl)
    return read("textures", ns, p + ".png")


def icon_for(ns, name):
    model_rl = find_model_ref(load_json("items", ns, name + ".json")) or f"{ns}:item/{name}"
    t = pick_texture(model_textures(model_rl))
    data = texture_png(t) if t else None
    if data is None:
        for cand in (f"{ns}:item/{name}", f"{ns}:block/{name}",
                     f"{ns}:block/{name}_side", f"{ns}:block/{name}_front"):
            data = texture_png(cand)
            if data:
                break
    return data


def process(data):
    if Image is None:
        return data
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        w, h = im.size
        if h > w:                       # animierte Textur -> erstes Bild
            im = im.crop((0, 0, w, w))
        elif w > h:
            im = im.crop((0, 0, h, h))
        w = im.size[0]
        f = INNER // w
        size = w * f if f >= 1 else INNER
        im = im.resize((size, size), NEAREST)
        canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        off = (CANVAS - size) // 2
        canvas.paste(im, (off, off), im)
        out = io.BytesIO()
        canvas.save(out, "PNG", optimize=True)
        return out.getvalue()
    except Exception:
        return data


FLUID_TEX = re.compile(r"^(?:block|fluid|fluids|block/fluid|block/fluids)/([a-z0-9_.-]+)_still\.png$")


def main():
    print(f"Minecraft Icon Export v{VERSION}\n")
    paths = sys.argv[1:]
    if not paths:
        print("Pfade eingeben (mods-Ordner, Minecraft-JAR ...), leere Zeile = Start:")
        while True:
            line = input("> ").strip()
            if not line:
                break
            paths.append(line)
    if not paths:
        print("Keine Pfade angegeben.")
        return

    jars = collect_jars(paths)
    print(f"Durchsuche {len(jars)} JAR-Dateien ...")
    index(jars)

    items = set()
    for (art, ns, path) in files:
        if art == "models" and path.startswith("item/") and path.count("/") == 1 and path.endswith(".json"):
            items.add((ns, path[5:-5]))
        elif art == "items" and "/" not in path and path.endswith(".json"):
            items.add((ns, path[:-5]))

    if not items:
        print("Keine Item-Modelle gefunden. Stimmen die Pfade?")
        return

    ok = miss = 0
    icon_list = []
    item_png = {}
    for ns, name in sorted(items):
        data = icon_for(ns, name)
        target = OUT / ns / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        if data:
            png = process(data)
            target.write_bytes(png)
            item_png[(ns, name)] = png
            icon_list.append(f"{ns}/{name}")
            ok += 1
        else:
            target.write_bytes(BLANK)   # Platzhalter, damit die Liste kein kaputtes Bild zeigt
            miss += 1

    # Fluid-Icons: bevorzugt der Eimer (water -> water_bucket), sonst die *_still-Textur
    fluids = {}
    for (ns, name), png in item_png.items():
        if name.endswith("_bucket") and len(name) > 7:
            fluids[(ns, name[:-7])] = png
    for (art, ns, path) in files:
        if art == "textures":
            m = FLUID_TEX.match(path)
            if m and (ns, m.group(1)) not in fluids:
                data = read(art, ns, path)
                if data:
                    fluids[(ns, m.group(1))] = process(data)
    for (ns, name), png in fluids.items():
        target = OUT / "_fluids" / ns / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png)
        icon_list.append(f"_fluids/{ns}/{name}")

    (OUT / "index.txt").write_text("\n".join(sorted(icon_list)) + "\n", encoding="utf-8")

    spaces = sorted({ns for ns, _ in items})
    print(f"\nFertig: {ok} Item-Icons, {len(fluids)} Fluid-Icons, {miss} ohne Textur")
    print(f"Mods/Namespaces: {len(spaces)}")
    print(f"Ausgabe: {OUT}")
    if "minecraft" not in spaces:
        print("\n! Keine Vanilla-Items gefunden: die Minecraft-CLIENT-JAR fehlt.")
    if Image is None:
        print("\nTipp: 'pip install pillow' fuer scharfe Icons mit Rand.")
    print("\nJetzt den Ordner 'mc_icons' nach /config/www/mc_icons kopieren.")


if __name__ == "__main__":
    try:
        main()
    finally:
        for z in _zips.values():
            z.close()
        if os.name == "nt":
            input("\nEnter zum Beenden ...")
