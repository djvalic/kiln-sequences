# kiln-sequences: the sequences the printer runs now, read from its live
# macros, so the editor opens on what the printer does, not on a copy.
#
# Read from Klipper's status (Moonraker's objects/query):
#   configfile.settings["gcode_macro print_start"].gcode   which layout
#   printer["gcode_macro PRINT_START"]                      its variables now
#   configfile.settings["gcode_macro print_end"].gcode, ["gcode_macro t0"]
#
# Layouts recognised:
#   start  v1.2   Kiln v1.2's print_start.cfg (_PRINT_START_TO_BOX,
#                 _PRINT_START_MESH): Kiln's default sequence with the
#                 live variables (standby_temp, brush_temp, retract,
#                 z_speed, z_lift, box_z, soak_*), all of them following
#                 PRINT_START's variables at run time ("live", blocks.py).
#                 With the probe-soak fix (Kiln commit beccd720: in probe
#                 mode the nozzle settles at standby between BED_SOAK_START
#                 and BED_SOAK_WAIT) and soak_mode "probe", a standby settle
#                 comes before the soak; without it (the first v1.2) the
#                 soak probes while the nozzle may still be at brush_temp,
#                 which probe_cold refuses
#          v1.1   Kiln v1.1's (ad5x.cfg _CHECK_Z with MESH=, the first tool
#                 loaded at the end): the nearest block sequence; its
#                 front-edge probe and scrub has no block (a note says so)
#          plugin the plugin's own (a use switch on): the saved default
#          other  something else (local.cfg, another plugin): Kiln's
#                 default is shown, with a note
#          unknown Klipper didn't report its macros (not running)
#   end    kiln (ad5x.cfg PRINT_END, the same in v1.1 and v1.2), plugin,
#          other, unknown
#   swap   kiln (ifs.cfg T0-T3: IFS_SWAP with the tool map), plugin,
#          other (another plugin's T0-T3), unknown
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import ast
import copy

import re

from .blocks import LIVE_VARS, SequenceError, block, default_settings
from .blocks import kiln_default, normalize

SETTING_VARS = ("standby_temp", "brush_temp", "retract", "z_speed", "z_lift")
SOAK_VARS = {"per_degree": "soak_per_degree", "max": "soak_max",
             "mode": "soak_mode", "points": "soak_points"}

NOTES = {
    "other": "The printer's %s isn't Kiln's (changed in local.cfg, or "
             "another plugin's): the editor shows Kiln's default instead.",
    "unknown": "Klipper didn't report its macros (not running?): the "
               "editor shows Kiln's default.",
}


def _macro(status, name):
    cfg = ((status.get("configfile") or {}).get("settings") or {})
    return cfg.get("gcode_macro " + name.lower()) or {}


def _vars(status, name):
    """A macro's variables now (Klipper's live values), else the config's
    variable_* (text, read as Python literals as gcode_macro does)."""
    out = {}
    for k, v in _macro(status, name).items():
        if k.startswith("variable_"):
            try:
                out[k[9:]] = ast.literal_eval(v) if isinstance(v, str) else v
            except (ValueError, SyntaxError):
                pass
    live = status.get("gcode_macro " + name) or {}
    if isinstance(live, dict):
        out.update(live)
    return out


def start_layout(gcode):
    if not gcode:
        return "unknown"
    if "KILN_SEQ_PRINT_START" in gcode:
        return "plugin"
    if "_PRINT_START_TO_BOX" in gcode and "_PRINT_START_MESH" in gcode:
        return "v1.2"
    if "_CHECK_Z MESH=" in gcode and "_PRINT_START_TOOL" in gcode:
        return "v1.1"
    return "other"


# The probe-soak fix: an extruder wait between BED_SOAK_START and
# BED_SOAK_WAIT (Kiln commit beccd720)
PROBE_SETTLE = re.compile(r"BED_SOAK_START[^\n]*\n(?:(?!BED_SOAK_WAIT).)*?"
                          r"_PRINT_START_WAIT HEATER=extruder\s*\n"
                          r"(?:(?!BED_SOAK_START).)*?BED_SOAK_WAIT", re.S)


def probe_settles(gcode):
    """The v1.2 start has the probe-soak fix."""
    return bool(PROBE_SETTLE.search(gcode or ""))


def v12_start(v, probe_settle=False):
    """Kiln v1.2's start with the printer's variables. probe_settle: the
    start has the probe-soak fix, so a probing soak gets the standby settle
    before it (the block sequence's nearest place for it: the time it takes
    counts as soak either way, ad5x_soak counts from the bed reaching its
    temperature)."""
    seq = kiln_default("start")
    seq["live"] = list(LIVE_VARS)
    for k in SETTING_VARS:
        if k in v:
            seq["settings"][k] = v[k]
    for b in seq["blocks"]:
        if b["type"] == "park_box" and "box_z" in v:
            b["params"]["z"] = v["box_z"]
        if b["type"] == "soak":
            for p, k in SOAK_VARS.items():
                if k in v:
                    b["params"][p] = v[k]
    mode = str(v.get("soak_mode", "time")).strip().lower()
    if probe_settle and mode == "probe":
        i = next(i for i, b in enumerate(seq["blocks"])
                 if b["type"] == "soak")
        seq["blocks"].insert(i, block(
            "heat", heater="nozzle", target="standby", wait="settle",
            fan="if_change"))
    return seq


def v11_start(v):
    """Kiln v1.1's start as blocks, as near as the catalog allows: home,
    the purge box, bed and nozzle to the print temperature, purge, brush
    at 180 (twice in v1.1), the soak's wait, the front-edge probe and
    scrub (no block: shown as the cool-down to 140 with the fan before the
    mesh), the mesh or Z check, back to the print temperature, then the
    first colour (only when it isn't loaded) and the prime line."""
    s = default_settings()
    s["brush_temp"] = 180
    s["standby_temp"] = 140
    if "retract" in v:
        s["retract"] = v["retract"]
    soak = {p: v[k] for p, k in SOAK_VARS.items() if k in v}
    blocks = [
        block("home"),
        block("park_box", status="Heating bed and nozzle", z=5.0),
        block("heat", heater="bed", target="print", wait="none"),
        block("heat", heater="nozzle", target="print", wait="none"),
        block("heat", heater="bed", target="print", wait="reach"),
        block("heat", heater="nozzle", target="print", wait="settle"),
        block("purge_box", length=90.0, speed=300.0),
        block("heat", heater="nozzle", target="brush", wait="settle"),
        block("brush"),
        block("brush"),
        block("soak", **dict({"mode": "time", "seconds": "auto",
                              "per_degree": 3.0, "max": 600, "points": 1},
                             **soak)),
        block("heat", heater="nozzle", target="standby", wait="settle",
              fan="on"),
        block("mesh", mode="auto"),
        block("heat", heater="bed", target="print", wait="none",
              status="Heating to print temperature"),
        block("heat", heater="nozzle", target="print", wait="settle"),
        block("heat", heater="bed", target="print", wait="reach"),
        block("swap", "change", status="Loading first colour"),
        block("prime_line"),
    ]
    return {"kind": "start", "settings": s, "blocks": blocks}


def read(status, limits=None):
    """{kind: {"sequence": normalized sequence or None (plugin: the
    saved default), "layout", "note"}} for what the printer runs now."""
    out = {}
    gcode = _macro(status, "PRINT_START").get("gcode") or ""
    layout = start_layout(gcode)
    note = ""
    seq = None
    if layout in ("v1.2", "v1.1"):
        v = _vars(status, "PRINT_START")
        raw = v12_start(v, probe_settles(gcode)) if layout == "v1.2" \
            else v11_start(v)
        try:
            seq = normalize(raw, "start", limits, advanced=True)
        except SequenceError as e:
            note = ("The printer's PRINT_START has a value the editor "
                    "can't take (%s): the editor shows Kiln's default." % e)
            layout, seq = "other", None
        if layout == "v1.1":
            note = ("Kiln v1.1's print start, as near as the blocks allow: "
                    "its front-edge probe and scrub before the mesh has no "
                    "block (shown as the cool-down to 140 C), and after a "
                    "first-colour change it draws no prime line.")
    else:
        note = _note(layout, "PRINT_START")
    if seq is None and layout != "plugin":
        seq = kiln_default("start")
    out["start"] = {"sequence": seq, "layout": layout, "note": note}

    gcode = _macro(status, "PRINT_END").get("gcode") or ""
    if not gcode:
        layout = "unknown"
    elif "KILN_SEQ_PRINT_END" in gcode:
        layout = "plugin"
    elif "_PARK_END" in gcode:
        layout = "kiln"
    else:
        layout = "other"
    out["end"] = {"sequence": None if layout == "plugin" else
                  kiln_default("end"), "layout": layout,
                  "note": _note(layout, "PRINT_END")}

    gcode = _macro(status, "T0").get("gcode") or ""
    if not gcode:
        layout = "unknown"
    elif "_KILN_SEQ_SWAP" in gcode:
        layout = "plugin"
    elif "IFS_SWAP" in gcode:
        layout = "kiln"
    else:
        layout = "other"
    out["swap"] = {"sequence": None if layout == "plugin" else
                   kiln_default("swap"), "layout": layout,
                   "note": _note(layout, "T0-T3")}
    return copy.deepcopy(out)


def _note(layout, name):
    n = NOTES.get(layout, "")
    return n % (name,) if "%s" in n else n
