# kiln-sequences: the safety rules. The page runs the same rules
# (web/app.js, checkSequence) while you edit; the backend runs these before
# it saves anything or writes sequences.cfg, and refuses a sequence with an
# error.
#
# Rules (rule ids in brackets):
#   [home_first]    nothing moves before the printer is homed
#   [hot_extrude]   nothing is pushed through the nozzle (purge, colour
#                   change, prime line, the first layer) unless a wait made
#                   sure the nozzle is at least the lowest extrusion
#                   temperature of what is in it: the highest of Klipper's
#                   min_extrude_temp, the file's material (the floor) and,
#                   for a file, the material of the IFS slot in the nozzle
#                   at that point (printer.ifs_materials: the slot loaded
#                   now until the first-colour change, the slot the tool
#                   map names after it). A print temperature below that
#                   (a PETG slot for a PLA file at 205 C) is refused too
#   [probe_cold]    probing (Z check, mesh, a probing soak) only with the
#                   nozzle known to be at or below the standby temperature
#   [probe_first]   a Z check or a mesh before the prime line and the first
#                   layer
#   [bed_soak]      the bed at its print temperature before the soak
#   [wait_never]    a wait the heater can never finish (waiting for more
#                   than it is set to, or to cool below it)
#   [limits]        temperatures within the printer's limits, the bed not
#                   set to a nozzle word
#   [settle]        "settle" waits for the temperature the block sets
#   warnings: [bed_cold_start] the print starts before the bed is at its
#   temperature, [custom] a custom block isn't checked, [heaters_on] the
#   print end leaves a heater on, [no_tool] a colour change without a tool
#
# The sequence is followed block by block along each path it can take
# (the first colour changes / is already in the nozzle) and for the file's
# temperatures, or, for the default sequence, for a range of them.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from .blocks import CATALOG, DEFAULT_LIMITS, SETTINGS
from .constants import AMBIENT, MATERIAL_MIN_EXTRUDE
from .ifslane import family, min_extrude

PATH_TEXT = {True: " (when the first colour changes)",
             False: " (when the first colour is already in the nozzle)"}
# Representative print temperatures for the default sequence
DEFAULT_CONTEXTS = [(170.0, 0.0), (220.0, 60.0), (300.0, 110.0)]


class Issue(dict):
    pass


def _issue(level, rule, msg, block=None):
    return {"level": level, "rule": rule, "message": msg, "block": block}


def _temp(v, heater, ctx, settings):
    nozzle, bed = ctx
    if v == "print":
        return nozzle if heater == "nozzle" else bed
    if v == "standby":
        return min(float(settings["standby_temp"]), nozzle)
    if v == "brush":
        return min(float(settings["brush_temp"]), nozzle)
    if v == "off":
        return 0.0
    return float(v)


def _name(i, b):
    return "Block %d (%s)" % (i + 1, CATALOG[b["type"]]["title"])


def extrude_mins(material, printer_min, slots=None):
    """{"loaded", "first"}: (lowest extrusion temperature, why) for what
    is in the nozzle before and after the first-colour change. The floor
    is min_extrude_temp and the file's material; a slot's material
    (ifslane.start_materials) can only raise it."""
    base = min_extrude(material, printer_min)
    why = (" (%s's lowest extrusion temperature)" % material) if material \
        and base > float(printer_min) else ""
    out = {}
    for k in ("loaded", "first"):
        e = (slots or {}).get(k)
        v, w = base, why
        if e:
            m = float(MATERIAL_MIN_EXTRUDE.get(family(e["type"]), 0))
            if m > v:
                v, w = m, " (%s's lowest extrusion temperature, slot %d)" % (
                    e["type"], e["slot"])
        out[k] = (v, w)
    if not (slots or {}).get("first"):
        out["first"] = out["loaded"]
    return out


def check_start(seq, file_info=None, limits=None, change_paths=None,
                slots=None):
    """Issues for a start sequence (normalized by blocks.normalize).
    slots: ifslane.start_materials() for a file (None: the file's material
    only)."""
    limits = dict(DEFAULT_LIMITS, **(limits or {}))
    settings = dict((k, v["default"]) for k, v in SETTINGS.items())
    settings.update(seq.get("settings") or {})
    issues = []
    material = ""
    if file_info:
        types = file_info.get("types") or []
        tool = file_info.get("start_tool")
        if tool is not None and 0 <= tool < len(types):
            material = types[tool]
        contexts = [(float(file_info.get("nozzle") or 220.0),
                     float(file_info.get("bed") or 0.0))]
        has_tool = file_info.get("start_tool") is not None and \
            file_info.get("start_tool", -1) >= 0
        paths = change_paths or ([True, False] if has_tool else [False])
    else:
        contexts = DEFAULT_CONTEXTS
        paths = change_paths or [True, False]
    mins = extrude_mins(material, limits["nozzle_min_extrude"],
                        slots if file_info else None)
    # Static checks, once per block
    for i, b in enumerate(seq["blocks"]):
        p = b["params"]
        if b["type"] == "heat":
            heater = p["heater"]
            if heater == "bed":
                for key in ("target", "wait_temp"):
                    if p[key] in ("standby", "brush"):
                        issues.append(_issue(
                            "error", "limits", "%s: the bed has no %s "
                            "temperature (that is the nozzle's)" % (
                                _name(i, b), p[key]), i))
                if isinstance(p["target"], (int, float)) and \
                        p["target"] > limits["bed_max"]:
                    issues.append(_issue(
                        "error", "limits", "%s: %d C is above the bed's "
                        "%d C" % (_name(i, b), p["target"], limits["bed_max"]),
                        i))
            elif isinstance(p["target"], (int, float)) and \
                    p["target"] > limits["nozzle_max"]:
                issues.append(_issue(
                    "error", "limits", "%s: %d C is above the nozzle's %d C"
                    % (_name(i, b), p["target"], limits["nozzle_max"]), i))
            if p["wait"] == "settle" and p["wait_temp"] not in (
                    "target", p["target"]):
                issues.append(_issue(
                    "error", "settle", "%s: \"settle\" waits for the "
                    "temperature the block sets; set Wait for to target" % (
                        _name(i, b),), i))
        if b["type"] == "custom":
            issues.append(_issue(
                "warning", "custom", "%s: not checked; make sure it suits "
                "where it is in the sequence" % (_name(i, b),), i))
        if b["type"] == "swap" and file_info and not (
                file_info.get("start_tool") is not None and
                file_info.get("start_tool") >= 0):
            issues.append(_issue(
                "warning", "no_tool", "%s: the file names no first tool "
                "(TOOL=), so nothing is changed" % (_name(i, b),), i))
    for ctx in contexts:
        for change in paths:
            issues += _walk(seq, ctx, change, settings, mins, limits,
                            paths)
    # One message per rule and block
    seen, out = set(), []
    for it in issues:
        key = (it["rule"], it["block"], it["message"])
        if key not in seen:
            seen.add(key)
            out.append(it)
    # Same text for several paths: drop the path suffix duplicates
    return _merge_paths(out)


def _merge_paths(issues):
    by = {}
    for it in issues:
        base = it["message"]
        for t in PATH_TEXT.values():
            base = base.replace(t, "")
        by.setdefault((it["rule"], it["block"], base), []).append(it)
    out = []
    for (rule, blk, base), items in by.items():
        if len(items) > 1:
            it = dict(items[0])
            it["message"] = base
            out.append(it)
        else:
            out.append(items[0])
    out.sort(key=lambda x: (x["block"] is None, x["block"] or 0,
                            x["level"] != "error"))
    return out


def _walk(seq, ctx, change, settings, mins, limits, paths):
    nozzle_print, bed_print = ctx
    st = {"homed": False, "noz_lo": AMBIENT, "noz_hi": None,
          "noz_target": 0.0, "bed_lo": AMBIENT, "bed_target": 0.0,
          "probed": False}
    out = []
    suffix = PATH_TEXT[change] if len(paths) > 1 else ""
    # What is in the nozzle: the loaded slot until the first-colour change
    cur = mins["loaded"] if change else mins["first"]
    standby = min(float(settings["standby_temp"]), nozzle_print)

    def err(rule, i, b, msg, level="error"):
        out.append(_issue(level, rule, "%s: %s%s" % (_name(i, b), msg, suffix),
                          i))

    for i, b in enumerate(seq["blocks"]):
        when = b["when"]
        if when == "change" and not change:
            continue
        if when == "no_change" and change:
            continue
        cat = CATALOG[b["type"]]
        p = b["params"]
        t = b["type"]
        if t == "home":
            st["homed"] = True
            continue
        if cat.get("moves") and not st["homed"]:
            err("home_first", i, b, "moves before the printer is homed; put "
                "a Home block before it")
        if t == "heat":
            heater = p["heater"]
            if p["target"] in ("standby", "brush") and heater == "bed":
                continue
            tgt = _temp(p["target"], heater, ctx, settings)
            if heater == "nozzle":
                st["noz_target"] = tgt
                st["noz_lo"] = min(st["noz_lo"], tgt)
                if st["noz_hi"] is not None:
                    st["noz_hi"] = max(st["noz_hi"], tgt)
            else:
                st["bed_target"] = tgt
                st["bed_lo"] = min(st["bed_lo"], tgt)
            if p["wait"] == "none":
                continue
            wt = tgt if p["wait_temp"] == "target" else _temp(
                p["wait_temp"], heater, ctx, settings)
            if p["wait"] == "reach":
                if wt - 1 > tgt:
                    err("wait_never", i, b, "waits for %d C but the heater "
                        "is set to %d C: it never gets there" % (wt, tgt))
                if heater == "nozzle":
                    st["noz_lo"] = max(st["noz_lo"], wt - 1)
                else:
                    st["bed_lo"] = max(st["bed_lo"], wt - 1)
            elif p["wait"] == "cool":
                if wt < tgt:
                    err("wait_never", i, b, "waits to cool to %d C but the "
                        "heater holds %d C: it never gets there" % (wt, tgt))
                if heater == "nozzle":
                    st["noz_hi"] = wt if st["noz_hi"] is None else min(
                        st["noz_hi"], wt)
            else:   # settle
                if heater == "nozzle":
                    st["noz_lo"], st["noz_hi"] = tgt - 1, tgt + 1
                else:
                    st["bed_lo"] = tgt - 1
            continue
        if t == "soak":
            if bed_print > 0 and (st["bed_target"] != bed_print or
                                  st["bed_lo"] < bed_print - 1):
                err("bed_soak", i, b, "the bed isn't at its print temperature "
                    "yet; put a Heat block for the bed that waits (reach) "
                    "before the soak")
            if p["mode"] == "probe":
                _probe_check(st, standby, err, i, b)
            continue
        if cat.get("extrudes"):
            # A settled wait leaves the nozzle within 1 C of its target.
            # The colour change pushes the new slot's filament through the
            # old: both must flow.
            need = mins["first"] if t == "swap" and \
                mins["first"][0] > cur[0] else cur
            if st["noz_lo"] < need[0] - 1:
                err("hot_extrude", i, b, "the nozzle may be below %d C here%s; "
                    "put a Heat block for the nozzle that waits before it"
                    % (need[0], need[1]))
        if cat.get("probes"):
            _probe_check(st, standby, err, i, b)
            st["probed"] = True
        if t == "prime_line" and not st["probed"]:
            err("probe_first", i, b, "comes before any Z check or bed mesh; "
                "the nozzle height isn't known yet")
        if t == "swap":
            # The swap heats on its own when needed and leaves the nozzle hot
            st["noz_hi"] = None if st["noz_hi"] is None else max(
                st["noz_hi"], nozzle_print)
            cur = mins["first"]
    # The first layer
    if not st["probed"]:
        out.append(_issue("error", "probe_first",
                          "The print starts without a Z check or bed mesh "
                          "in the sequence%s" % suffix))
    if nozzle_print < cur[0] - 1:
        out.append(_issue("error", "hot_extrude",
                          "The print temperature (%d C) is below %d C%s: "
                          "the first layer would push it through too cold. "
                          "Map the tool to a slot with the file's material "
                          "(IFS lane) or print hotter%s" % (
                              nozzle_print, cur[0], cur[1], suffix)))
    elif st["noz_lo"] < max(cur[0], nozzle_print) - 1:
        out.append(_issue("error", "hot_extrude",
                          "The print would start before the nozzle is at its "
                          "print temperature: end with a Heat block for the "
                          "nozzle that waits%s" % suffix))
    if bed_print > 0 and st["bed_lo"] < bed_print - 1:
        out.append(_issue("warning", "bed_cold_start",
                          "The print would start before the bed is at its "
                          "temperature%s" % suffix))
    if not st["homed"]:
        out.append(_issue("error", "home_first",
                          "The sequence never homes the printer%s" % suffix))
    return out


def _probe_check(st, standby, err, i, b):
    hi = st["noz_hi"]
    if hi is None or hi > standby + 1:
        err("probe_cold", i, b, "probes with the nozzle possibly above "
            "standby (%d C): it would ooze onto the bed. Put a Heat block "
            "for the nozzle at standby that waits (settle or cool) before it"
            % standby)


def check_end(seq, limits=None):
    issues = []
    off = {"nozzle": False, "bed": False}
    for i, b in enumerate(seq["blocks"]):
        if b["type"] == "heaters_off":
            w = b["params"]["which"]
            if w in ("both", "nozzle"):
                off["nozzle"] = True
            if w in ("both", "bed"):
                off["bed"] = True
        if b["type"] == "custom":
            issues.append(_issue("warning", "custom", "%s: not checked" % (
                _name(i, b),), i))
    for h, done in off.items():
        if not done:
            issues.append(_issue(
                "warning", "heaters_on", "The %s heater stays on after the "
                "print (the idle timeout switches it off later)" % h))
    return issues


def check(seq, file_info=None, limits=None, slots=None):
    """slots: ifslane.start_materials() (a file's start only)."""
    if seq["kind"] == "start":
        return check_start(seq, file_info, limits, slots=slots)
    if seq["kind"] == "end":
        return check_end(seq, limits)
    return []


def errors(issues):
    return [i for i in issues if i["level"] == "error"]
