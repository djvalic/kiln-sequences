# kiln-sequences: the IFS lane. What is in the nozzle, which slot each of
# the file's tools loads (the print's tool map), and whether that slot holds
# what the file expects (material family and colour).
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import colorsys
import math

from .constants import MATERIAL_MIN_EXTRUDE

# Material families: the first word that names one. "PLA Silk", "PLA+",
# "Matte PLA" are PLA; "PETG-CF" is PETG.
FAMILIES = ("PETG", "PLA", "ABS", "ASA", "TPU", "PET", "PA", "PC", "PVA",
            "HIPS")


def family(t):
    """Material family of a type string, or "" when unknown."""
    if not t:
        return ""
    s = str(t).upper().replace("+", " ").replace("-", " ").replace("_", " ")
    words = s.split()
    for w in words:
        for f in FAMILIES:
            if w == f:
                return f
    for w in words:
        for f in FAMILIES:      # PETG before PET, PLA before PA
            if w.startswith(f):
                return f
    return ""


def min_extrude(t, printer_min=170.0):
    return max(float(printer_min), float(MATERIAL_MIN_EXTRUDE.get(family(t), 0)))


def parse_color(c):
    """'#FA0000', 'FA0000', 'fa0000ff' -> (r, g, b) or None"""
    if not isinstance(c, str):
        return None
    s = c.strip().lstrip("#")
    if len(s) == 8:
        s = s[:6]
    if len(s) != 6:
        return None
    try:
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _lab(rgb):
    def lin(c):
        c = c / 255.
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    x = (r * .4124 + g * .3576 + b * .1805) / .95047
    y = (r * .2126 + g * .7152 + b * .0722)
    z = (r * .0193 + g * .1192 + b * .9505) / 1.08883
    def f(t):
        return t ** (1. / 3) if t > 0.008856 else 7.787 * t + 16. / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def color_distance(a, b):
    """CIE76 delta E between two colours (None when one is unknown).
    Below about 20: the same colour to the eye at a glance."""
    ca, cb = parse_color(a), parse_color(b)
    if ca is None or cb is None:
        return None
    la, lb = _lab(ca), _lab(cb)
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(la, lb)))


COLOR_CLOSE = 25.0


def flush_volume(old, new):
    """ifs.py's flush_volume (the slicers' published formula), on colour
    strings; None when one is unknown."""
    a, b = parse_color(old), parse_color(new)
    if a is None or b is None:
        return None
    def hsv_xy(rgb):
        h, s, v = colorsys.rgb_to_hsv(*rgb)
        ang = h * 2. * math.pi
        return v, v * s * math.cos(ang), v * s * math.sin(ang)
    def lum(rgb):
        return rgb[0] * .3 + rgb[1] * .59 + rgb[2] * .11
    src = [c / 255. for c in a]
    dst = [c / 255. for c in b]
    v1, x1, y1 = hsv_xy(src)
    v2, x2, y2 = hsv_xy(dst)
    hs_dist = math.hypot(x1 - x2, y1 - y2)
    l1, l2 = lum(src), lum(dst)
    if l2 >= l1:
        lumi = (l2 - l1) ** .7 * 560.
    else:
        lumi = (l1 - l2) * 80.
        hs_dist = min(.67 * v2 + .33 * v1, hs_dist)
    hs = 230. * hs_dist
    vol = math.sqrt(hs ** 2 + lumi ** 2 + hs * lumi)
    return 60 if vol < 60. else min(int(vol), 800)


def slots_from_status(ifs, materials):
    """The IFS's slots from printer.ifs and printer.ifs_materials."""
    ifs = ifs or {}
    mats = ((materials or {}).get("slots") or {})
    count = int(ifs.get("channel_count") or 4)
    colors = ifs.get("colors") or []
    inserted = ifs.get("inserted") or []
    loaded = ifs.get("loaded_channels") or []
    out = []
    for n in range(1, count + 1):
        m = mats.get(str(n)) or {}
        col = m.get("color") or (colors[n - 1] if n - 1 < len(colors) else "")
        has = None
        if n - 1 < len(inserted):
            has = bool(inserted[n - 1])
        if loaded and isinstance(loaded, list):
            has = (n in loaded) or bool(has)
        out.append({"slot": n, "color": _hex(col), "type": m.get("type") or "",
                    "name": m.get("name") or "", "filament": has})
    return out


def _hex(c):
    rgb = parse_color(c)
    return "#%02X%02X%02X" % rgb if rgb else ""


def tool_map(ifs):
    tm = (ifs or {}).get("tool_map") or {}
    out = {}
    for t in range(4):
        try:
            out[t] = int(tm.get(str(t), t + 1))
        except (TypeError, ValueError):
            out[t] = t + 1
    return out


def start_materials(file_info, ifs, materials):
    """The IFS slots a file's start extrudes from, for the safety rules
    (hot_extrude): {"loaded": the slot in the nozzle now, "first": the slot
    the tool map sends the file's first tool to}, each {"slot", "type"} or
    None. None without a file or without the IFS."""
    if not file_info or not ifs:
        return None
    slots = slots_from_status(ifs, materials)

    def at(n):
        if 0 < n <= len(slots) and slots[n - 1]["type"]:
            return {"slot": n, "type": slots[n - 1]["type"]}
        return None
    tool = file_info.get("start_tool")
    first = None
    if tool is not None and tool >= 0:
        first = at(tool_map(ifs).get(tool, tool + 1))
    return {"loaded": at(int(ifs.get("channel") or 0)), "first": first}


def lane(file_info, ifs, materials):
    """The page's IFS lane: the slots, what's in the nozzle, each of the
    file's tools with its slot and the warnings, and fixes ("map T0 to slot
    3"). file_info: gcodefile.parse()'s result or None."""
    slots = slots_from_status(ifs, materials)
    tmap = tool_map(ifs)
    nozzle = int((ifs or {}).get("channel") or 0)
    source = (ifs or {}).get("loaded_source") or ""
    tools = []
    warnings = []
    fixes = []
    if file_info:
        colours = file_info.get("colors") or []
        types = file_info.get("types") or []
        for t in file_info.get("tools_used") or []:
            want_c = colours[t] if t < len(colours) else ""
            want_t = types[t] if t < len(types) else ""
            slot = tmap.get(t, t + 1)
            s = slots[slot - 1] if 0 < slot <= len(slots) else None
            item = {"tool": t, "color": _hex(want_c), "type": want_t,
                    "slot": slot, "problems": []}
            if s is None:
                item["problems"].append("slot %d doesn't exist" % slot)
            else:
                if s["filament"] is False:
                    item["problems"].append("slot %d is empty" % slot)
                ft, st = family(want_t), family(s["type"])
                if ft and st and ft != st:
                    item["problems"].append(
                        "the file wants %s, slot %d has %s" % (
                            want_t, slot, s["type"]))
                d = color_distance(want_c, s["color"])
                if d is not None and d > COLOR_CLOSE:
                    item["problems"].append(
                        "the file's colour %s, slot %d has %s" % (
                            _hex(want_c), slot, s["color"]))
            if item["problems"]:
                best = best_slot(want_c, want_t, slots,
                                 exclude=None)
                if best and best != slot:
                    item["suggest"] = best
                    fixes.append({"tool": t, "slot": best,
                                  "gcode": "IFS_MAP_TOOL TOOL=%d SLOT=%d" % (
                                      t, best)})
                warnings.append("T%d (%s %s) loads slot %d: %s%s" % (
                    t, want_t or "?", _hex(want_c) or "?", slot,
                    "; ".join(item["problems"]),
                    ". Map T%d to slot %d?" % (t, best)
                    if best and best != slot else ""))
            tools.append(item)
        used = {}
        for item in tools:
            used.setdefault(item["slot"], []).append(item["tool"])
        for slot, ts in sorted(used.items()):
            if len(ts) > 1:
                warnings.append("T%s all load slot %d: the print uses that "
                                "slot's filament for each" % (
                                    ", T".join(str(t) for t in ts), slot))
    return {"slots": slots, "nozzle": nozzle, "nozzle_source": source,
            "map": {str(k): v for k, v in tmap.items()},
            "tools": tools, "warnings": warnings, "fixes": fixes}


def best_slot(color, type_, slots, exclude=None):
    """The slot with filament of the same family whose colour is closest
    (within COLOR_CLOSE), else None."""
    fam = family(type_)
    best, best_d = None, None
    for s in slots:
        if s["filament"] is False or s["slot"] == exclude:
            continue
        if fam and family(s["type"]) and family(s["type"]) != fam:
            continue
        d = color_distance(color, s["color"])
        if d is None or d > COLOR_CLOSE:
            continue
        if best_d is None or d < best_d:
            best, best_d = s["slot"], d
    return best
