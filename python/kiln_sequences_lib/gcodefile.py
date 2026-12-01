# kiln-sequences: what the page needs from a G-code file. The start line
# (PRINT_START / zMod's START_PRINT and their parameters), the slicer's
# header and config block (OrcaSlicer, also PrusaSlicer/Bambu-style
# "; key = value" lines): colours, materials, temperatures, densities,
# prime tower, model time and filament; the objects' area
# (EXCLUDE_OBJECT_DEFINE); and, scanning the whole file, each colour change
# (T<n>) with its layer. Plus a fingerprint that changes when the file is
# sliced again under the same name.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import hashlib
import os
import re

HEAD_MAX = 4 * 1024 * 1024     # the start line is searched this far
TAIL = 128 * 1024              # the config block at the end
FP_PART = 64 * 1024
CHUNK = 1024 * 1024

START_RE = re.compile(r"^\s*(PRINT_START|START_PRINT)\b(.*)$",
                      re.IGNORECASE | re.MULTILINE)
KV_RE = re.compile(r"^;\s*([A-Za-z0-9_ \[\]()/.-]+?)\s*[=:]\s*(.*)$",
                   re.MULTILINE)
POLY_RE = re.compile(r"^EXCLUDE_OBJECT_DEFINE\b.*?POLYGON=(\[\[.*\]\])",
                     re.MULTILINE)
SCAN_RE = re.compile(rb"^(?:T(\d+)|;LAYER_CHANGE)[ \t]*\r?$", re.MULTILINE)


def parse_params(rest):
    """'BED=55 EXTRUDER=220 TOOL=0' -> {'BED': '55', ...} (keys upper)."""
    out = {}
    rest = rest.split(";", 1)[0]
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|\S*)', rest):
        v = m.group(2)
        if v.startswith('"') and v.endswith('"'):
            v = v[1:-1]
        out[m.group(1).upper()] = v
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _list(v):
    if v is None:
        return []
    v = v.strip()
    sep = ";" if ";" in v else ","
    return [x.strip().strip('"') for x in v.split(sep)]


def parse_duration(s):
    """'1h 19m 37s' -> 4777 (seconds), None if unreadable"""
    if not s:
        return None
    total, found = 0, False
    for n, unit in re.findall(r"(\d+)\s*([dhms])", s):
        total += int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        found = True
    return total if found else None


def fingerprint(path):
    size = os.path.getsize(path)
    h = hashlib.sha256(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(FP_PART))
        if size > FP_PART:
            f.seek(max(FP_PART, size - FP_PART))
            h.update(f.read(FP_PART))
    return h.hexdigest()[:24]


def start_line(head_text):
    m = START_RE.search(head_text)
    if not m:
        return None
    return {"command": m.group(1).upper(), "line": m.group(0).strip(),
            "params": parse_params(m.group(2))}


def _bbox(head_text):
    xs, ys = [], []
    for m in POLY_RE.finditer(head_text):
        for x, y in re.findall(r"\[\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\]",
                               m.group(1)):
            xs.append(float(x))
            ys.append(float(y))
    if not xs:
        return None
    return [[min(xs), min(ys)], [max(xs), max(ys)]]


def _read_head(f):
    """The file's start up to the start line (and a little after it, for
    the first T<n>), at most HEAD_MAX."""
    buf = b""
    while len(buf) < HEAD_MAX:
        chunk = f.read(256 * 1024)
        if not chunk:
            break
        buf += chunk
        text = buf.decode("utf-8", "replace")
        if START_RE.search(text):
            break
    return buf.decode("utf-8", "replace")


def scan_changes(path, start_tool):
    """Each colour change in the file: {"from", "to", "layer", "line"}.
    The first T<n> that only loads the start tool is no change."""
    changes = []
    tools = set()
    cur = start_tool if start_tool is not None and start_tool >= 0 else None
    layer = 0
    lines = 0
    rest = b""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                data = rest
            else:
                data = rest + chunk
                cut = data.rfind(b"\n")
                if cut < 0:
                    rest = data
                    continue
                data, rest = data[:cut + 1], data[cut + 1:]
            pos = 0
            for m in SCAN_RE.finditer(data):
                lines += data.count(b"\n", pos, m.start())
                pos = m.start()
                if m.group(1) is None:
                    layer += 1
                    continue
                t = int(m.group(1))
                tools.add(t)
                if cur is None:
                    cur = t
                elif t != cur:
                    changes.append({"from": cur, "to": t, "layer": layer,
                                    "line": lines + 1})
                    cur = t
            lines += data.count(b"\n", pos)
            if not chunk:
                break
    return changes, sorted(tools), layer


def parse(path, scan=True):
    """Everything the page shows about one file (see the header)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = _read_head(f)
        f.seek(max(0, size - TAIL))
        tail = f.read().decode("utf-8", "replace")
    kv = {}
    # The header block's "; key: value" first, then the config block's
    # "; key = value" (the later wins)
    for text in (head[:200000], tail):
        for m in KV_RE.finditer(text):
            kv[m.group(1).strip().lower()] = m.group(2).strip()
    sl = start_line(head)
    info = {"size": size, "fingerprint": fingerprint(path),
            "start": sl, "slicer": "", "nozzle": None, "bed": None,
            "start_tool": None, "colors": [], "types": [], "densities": [],
            "temps": [], "tools_used": [], "changes": [], "layers": None,
            "model_time": None, "model_grams": None, "filament_mm": [],
            "prime_tower": None, "objects_bbox": _bbox(head),
            "level": None, "adaptive": None, "soak": None}
    m = re.search(r"generated by (.+?)(?: on \d|$)", head[:2000], re.MULTILINE)
    if m:
        info["slicer"] = m.group(1).strip()
    if sl:
        p = sl["params"]
        if sl["command"] == "PRINT_START":
            info["nozzle"] = _num(p.get("EXTRUDER"))
            info["bed"] = _num(p.get("BED"))
        else:   # zMod's START_PRINT
            info["nozzle"] = _num(p.get("EXTRUDER_TEMP") or p.get("EXTRUDER"))
            info["bed"] = _num(p.get("BED_TEMP") or p.get("BED"))
        tool = p.get("TOOL")
        if tool is not None and re.fullmatch(r"-?\d+", tool):
            info["start_tool"] = int(tool)
        for key, name in (("LEVEL", "level"), ("ADAPTIVE", "adaptive"),
                          ("SOAK", "soak")):
            if p.get(key) is not None and re.fullmatch(r"\d+", p[key]):
                info[name] = int(p[key])
        if sl["command"] == "START_PRINT" and p.get("FORCE_LEVELING"):
            info["level"] = 1 if p["FORCE_LEVELING"].lower() in (
                "1", "true") else 0
    info["colors"] = _list(kv.get("filament_colour"))
    info["types"] = _list(kv.get("filament_type"))
    info["densities"] = [d for d in (_num(x) for x in _list(
        kv.get("filament_density"))) if d is not None]
    info["temps"] = [t for t in (_num(x) for x in _list(
        kv.get("nozzle_temperature_initial_layer"))) if t is not None]
    used = set()
    for x in _list(kv.get("filament")):
        if x.isdigit() and int(x) > 0:
            used.add(int(x) - 1)
    info["model_time"] = parse_duration(
        kv.get("estimated printing time (normal mode)") or
        kv.get("estimated printing time"))
    info["model_grams"] = _num(kv.get("total filament used [g]"))
    info["filament_mm"] = [v for v in (_num(x) for x in _list(
        kv.get("filament used [mm]"))) if v is not None]
    if kv.get("enable_prime_tower") is not None:
        info["prime_tower"] = kv["enable_prime_tower"] in ("1", "true")
    if info["start_tool"] is not None and info["start_tool"] >= 0:
        used.add(info["start_tool"])
    if scan:
        changes, tools, layers = scan_changes(path, info["start_tool"])
        info["changes"] = changes
        used.update(tools)
        info["layers"] = layers
    info["tools_used"] = sorted(t for t in used if 0 <= t < 16)
    return info


def summary(info):
    """One line for the file list."""
    sl = info.get("start")
    return sl["line"] if sl else "no PRINT_START line"
