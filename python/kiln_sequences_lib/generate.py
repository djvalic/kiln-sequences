# kiln-sequences: the Klipper config the plugin writes (sequences.cfg).
#
# Only gcode_macro sections: they run unchanged on Python klippy and on
# kiln-host, Kiln's Rust klippy. Shape:
#
#   [gcode_macro _KILN_SEQ_FILES]       generation, the use switches, the
#                                       per-file map, ok (files Moonraker
#                                       found unchanged since their save)
#   [gcode_macro _KILN_SEQ_START_DEFAULT]   one macro per start sequence
#   [gcode_macro _KILN_SEQ_START_FBKCDEAHG] (per file: F + 8 letters from its name)
#   [gcode_macro _KILN_SEQ_END_DEFAULT] ... one per end sequence
#   [gcode_macro KILN_SEQ_PRINT_START]  picks the print's sequence and runs it
#   [gcode_macro KILN_SEQ_PRINT_END]
#   [gcode_macro _KILN_SEQ_SWAP]        the colour change with its settings
#   helpers: _KILN_SEQ_LIFT, _KILN_SEQ_TO_BOX, _KILN_SEQ_MESH,
#            _KILN_SEQ_START_END, _KILN_SEQ_PARK_END, _KILN_SEQ_MARK
#   with a use switch on (one per sequence, all off after install):
#   [gcode_macro PRINT_START] (start), [gcode_macro PRINT_END] (end), T0-T3
#   (colour change) call the ones above (Klipper merges the sections: the
#   variables of print_start.cfg's PRINT_START stay, its gcode is ours).
#   With every switch off nothing of Kiln's is replaced.
#
# The per-file choice at print start: print_stats.filename is looked up in
# _KILN_SEQ_FILES.files. The file's own sequence runs only when the
# entry's saved size matches virtual_sdcard.file_size and its number is in
# _KILN_SEQ_FILES.ok: Moonraker compares each file's fingerprint (hash of
# its size, start and end) with the one saved and sets ok when Klipper is
# ready and whenever a G-code file changes. Otherwise the file changed
# since the sequence was saved (or Moonraker couldn't confirm it) and the
# default runs, with a console line; Moonraker warns as well when the
# print starts.
#
# Each block is marked when it starts (_KILN_SEQ_MARK, learn.py): the
# backend learns this printer's block times from completed prints.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import hashlib

from . import VERSION
from .blocks import CATALOG, KINDS, LIVE_PARAMS, LIVE_VARS, SETTINGS
from .blocks import kiln_default
from .learn import END_BASE, END_DONE, START_DONE, block_code, park_end_way

HEADER = """\
# kiln-sequences %(version)s: generated, do not edit. Edit the sequences on
# the Kiln Sequences page (Mainsail's menu, or KILN_SEQUENCES in the
# console for the link); it rewrites this file. Generation %(gen)d.
"""

# Klipper's config reader cuts every line at its first '#' (configfile.py
# "Strip trailing comment"), and ';' starts a comment too: neither may
# appear in the generated text outside comment lines. File names can have
# both, so the per-file map writes them as \x23 / \x3b escapes inside its
# Python literal (gcode_macro reads variables with ast.literal_eval, which
# gives the plain name back).
def py_literal(v):
    if isinstance(v, str):
        return repr(v).replace("#", "\\x23").replace(";", "\\x3b")
    if isinstance(v, dict):
        return "{" + ", ".join("%s: %s" % (py_literal(k), py_literal(x))
                               for k, x in v.items()) + "}"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v)
    raise TypeError("not for the map: %r" % (v,))


JINJA_KEY = "{% set key = printer.print_stats.filename|string %}"


def file_id(name):
    """F + 8 letters from the name's SHA-1. Letters only: Klipper's G-code
    parser ends a command name at a digit that follows a letter
    ("_KILN_SEQ_START_F8A3" would run "_KILN_SEQ_START_F8")."""
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return "F" + "".join("ABCDEFGHIJKLMNOP"[int(c, 16)] for c in h)


def _num(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# --- Start sequence -------------------------------------------------------

START_PROLOGUE = """\
  # Parameters as Kiln's print_start.cfg reads and checks them
  {%% set raw_bed = params.BED|default(printer.heater_bed.target if printer.heater_bed.target > 0 else 60)|string %%}
  {%% set raw_nozzle = params.EXTRUDER|default(printer.extruder.target if printer.extruder.target > 0 else 220)|string %%}
  {%% if not raw_bed.replace('.', '', 1).isdigit() %%}
    { action_raise_error("PRINT_START: BED=" ~ raw_bed ~ " is not a temperature. Use the slicer's expanded value.") }
  {%% endif %%}
  {%% if not raw_nozzle.replace('.', '', 1).isdigit() %%}
    { action_raise_error("PRINT_START: EXTRUDER=" ~ raw_nozzle ~ " is not a temperature. Use the slicer's expanded value.") }
  {%% endif %%}
  {%% set bed = raw_bed|float %%}
  {%% set nozzle = raw_nozzle|float %%}
  {%% set cfg = printer.configfile.settings %%}
  {%% set ext_cfg = cfg.extruder|default({}) %%}
  {%% set nozzle_min = [ext_cfg.min_extrude_temp|default(170)|float, 150.0]|max %%}
  {%% set nozzle_max = ext_cfg.max_temp|default(350)|float %%}
  {%% set bed_max = (cfg.heater_bed|default({})).max_temp|default(130)|float %%}
  {%% if nozzle < nozzle_min or nozzle > nozzle_max %%}
    { action_raise_error("PRINT_START: EXTRUDER=" ~ raw_nozzle ~ " is outside " ~ nozzle_min|int ~ "-" ~ nozzle_max|int ~ " C, print not started.") }
  {%% endif %%}
  {%% if bed > bed_max %%}
    { action_raise_error("PRINT_START: BED=" ~ raw_bed ~ " is above " ~ bed_max|int ~ " C, print not started.") }
  {%% endif %%}
  {%% set raw_tool = params.TOOL|default('-1')|string %%}
  {%% set tool_ok = raw_tool == '-1' or raw_tool.isdigit() %%}
  {%% set tool = raw_tool|int if tool_ok else -1 %%}
  {%% if not tool_ok %%}
    RESPOND TYPE=error MSG="PRINT_START: TOOL={raw_tool} is not a tool number, no tool loaded. Use the value from the slicer (issue 12)."
  {%% endif %%}
  {%% set ps_vars = printer['gcode_macro PRINT_START'] if 'gcode_macro PRINT_START' in printer else {} %%}
%(live_ok)s  # Z before the print, as Kiln's PRINT_START (plugin API 1.14): the mode
  # saved with KILN_Z_MODE (mesh, auto, stock); none saved, or a Kiln
  # without KILN_Z_MODE: mesh_every_print as before (and _CHECK_Z_APPLY's
  # apply_drift, no MODE=). The file's LEVEL= wins for this print: 1
  # meshes, 0 probes the centre (auto in mode auto, else stock). Only the
  # blocks that leave it to Kiln follow it (docs/design.md, "Z mode").
  {%% set zhave = 'gcode_macro KILN_Z_MODE' in printer and 'save_variables' in printer %%}
  {%% set zsaved = printer.save_variables.variables.kiln_z_mode|default('')|string|lower if zhave else '' %%}
  {%% set zknown = zsaved in ['mesh', 'auto', 'stock'] %%}
  {%% set zmode = zsaved if zknown else ('mesh' if ps_vars.mesh_every_print|default(1)|int else 'stock') %%}
  {%% set zlevel = 1 if zmode == 'mesh' else 0 %%}
  {%% set level = params.LEVEL|default(zlevel)|int %%}
  {%% set zcheck = 'auto' if zmode == 'auto' else ('stock' if zknown else '') %%}
  {%% set zfile = zhave and 'LEVEL' in params and level != zlevel %%}
  {%% set adaptive = params.ADAPTIVE|default(ps_vars.adaptive_mesh|default(1))|int %%}
  {%% set bed_from = printer.heater_bed.temperature %%}
  {%% set box = printer['gcode_macro _PURGE_BOX_POS'] %%}
  {%% set box_out = 220 + box.dy %%}
  # This sequence's settings (live: Kiln's PRINT_START variables while
  # they are the ones Moonraker checked, else the saved value)
  {%% set standby_temp = %(standby_temp)s %%}
  {%% set brush_temp = %(brush_temp)s %%}
  {%% set retract = %(retract)s %%}
  {%% set z_speed = %(z_speed)s %%}
  {%% set z_lift = %(z_lift)s %%}
  {%% set standby = [standby_temp|float, nozzle]|min %%}
  {%% set brush = [brush_temp|float, nozzle]|min %%}
  {%% set hot = printer.extruder.temperature > standby + 10 %%}
  # The first colour: changed only when it isn't in the nozzle (Kiln's rule)
  {%% set ifs_load = tool >= 0 and 'ifs' in printer %%}
  {%% set chan = printer.ifs.tool_map[tool|string]|default(tool + 1) if ifs_load else 0 %%}
  {%% set have = printer.ifs.channel|default(0) if ifs_load else 0 %%}
  {%% set source = printer.ifs.loaded_source|default('') if ifs_load else '' %%}
  {%% set change = ifs_load and (have != chan or source == 'adopted') %%}
  {%% set mode_var = printer.configfile.settings.ifs.purge_mode_variable|default('') if 'ifs' in printer.configfile.settings else '' %%}
  {%% set mode = printer.save_variables.variables[mode_var]|default(1) if mode_var != '' else 1 %%}
  {%% set slicer_purges = (mode is number or (mode is string and mode.isdigit())) and mode|int in [0, 2] %%}
  {%% set owed = retract if %(swap_runs)s and not slicer_purges else 0 %%}
  RESPOND MSG="Kiln Sequences: %(label)s"
  CLEAR_PAUSE
  G90
  M82
  M106 S0
  BED_MESH_CLEAR
  _SET_GCODE_OFFSET Z=0
  SET_GCODE_VARIABLE MACRO=_CHECK_Z_APPLY VARIABLE=drift VALUE=0
  _KILN_START_DONE RESET=1
  _KILN_SEQ_MARK RESET=%(seq_n)s
"""

START_EPILOGUE = ("  _KILN_SEQ_MARK B=%d C=0\n" % START_DONE) + """\
  _KILN_SEQ_START_END MM={owed}
  _PRINT_STATUS
  {% if 'ad5x_nozzle_guard' in printer %}
    NOZZLE_GUARD ARM=1
  {% endif %}
"""

WHEN_JINJA = {"always": None, "change": "change", "no_change": "not change"}
# Whether a swap block leaves the purge's retraction (owed). The swap block
# runs only when the first colour changes (as v1.2 calls _PRINT_START_TOOL
# only then; IFS_SWAP would do nothing anyway when its slot is in the
# nozzle and wasn't only adopted, ifs.py _tool_change): an "always" block
# retracts only when the first colour changes, a "no_change" block never.
SWAP_RUNS = {"always": "change", "change": "change", "no_change": "False"}

# Live values (blocks.LIVE_VARS): the list Moonraker confirmed
# (_KILN_SEQ_FILES live, service.live_gcode) and PRINT_START's variables now
# must be the same, value by value; soak_mode as 1 (probe) / 0 (time).
LIVE_OK = """\
  {%% set lv = printer['gcode_macro _KILN_SEQ_FILES'].live|default([]) if 'gcode_macro _KILN_SEQ_FILES' in printer else [] %%}
  {%% set ps_mode = ps_vars.soak_mode|default('')|string|lower %%}
  {%% set ps_mode_n = 1 if ps_mode == 'probe' else (0 if ps_mode == 'time' else -1) %%}
  {%% set live_ok = lv|length == %(n)d and %(cmp)s %%}
  {%% if not live_ok %%}
    RESPOND MSG="Kiln Sequences: the saved start values are used (PRINT_START's variables now aren't the ones Moonraker checked)"
  {%% endif %%}
"""


def live_ok_lines(live):
    """The prologue lines that set live_ok (False: nothing live)."""
    if not live:
        return "  {% set live_ok = False %}\n"
    cmp = []
    for i, name in enumerate(LIVE_VARS):
        if name == "soak_mode":
            cmp.append("ps_mode_n == lv[%d]" % i)
        else:
            cmp.append("ps_vars.%s|default(-1)|float == lv[%d]" % (name, i))
    return LIVE_OK % {"n": len(LIVE_VARS), "cmp": " and ".join(cmp)}


def live_expr(name, saved, live):
    """Jinja expression: the live value of name when confirmed, else the
    saved one (a number, or for soak_mode a word)."""
    if name == "soak_mode":
        saved_s = "'%s'" % saved
        if name not in live:
            return saved_s
        return "('probe' if lv[%d] == 1 else 'time') if live_ok else %s" % (
            LIVE_VARS.index(name), saved_s)
    if name not in live:
        return _num(saved)
    cast = "|int" if isinstance(saved, int) and not isinstance(
        saved, bool) else ""
    return "lv[%d]%s if live_ok else %s" % (LIVE_VARS.index(name), cast,
                                             _num(saved))


def _temp_expr(v, heater):
    """Jinja expression for a temperature setting."""
    if v == "print":
        return "nozzle" if heater == "nozzle" else "bed"
    if v == "standby":
        return "standby"
    if v == "brush":
        return "brush"
    if v == "off":
        return "0"
    return _num(v)


def _fan(fan, on):
    if fan == "off":
        return []
    cmd = "M106 S255" if on else "M106 S0"
    if fan == "on":
        return [cmd]
    cond = "hot" if fan == "if_hot" else "change"
    return ["{%% if %s %%}" % cond, "  " + cmd, "{% endif %}"]


WAIT_CODE = {"none": 0, "reach": 1, "settle": 2, "cool": 3}


def mark_line(i, b, extra=""):
    """The block's start mark (learn.py: block index, type code, and the
    values its learning key needs)."""
    return "_KILN_SEQ_MARK B=%d C=%d%s" % (i, block_code(b), extra)


def _param(b, p, live):
    """A block parameter as a Jinja expression (live or saved)."""
    name = LIVE_PARAMS.get((b["type"], p))
    v = b["params"][p]
    if name is None:
        return "'%s'" % v if isinstance(v, str) else _num(v)
    return live_expr(name, v, live)


# _CHECK_Z_APPLY's MODE= (through _KILN_SEQ_MESH) when a Z mode is saved,
# FILE=1 when the file's LEVEL= overrode it (the prologue's zcheck, zfile)
Z_MODE_ARG = "{(' MODE=' ~ zcheck) if zcheck else ''}"
Z_FILE_ARG = "{' FILE=1' if zfile else ''}"


def start_block_lines(b, settings, i=0, live=()):
    t, p = b["type"], b["params"]
    cat = CATALOG[t]
    out = []
    pre = []
    mark = ""
    if t == "heat":
        name = "extruder" if p["heater"] == "nozzle" else "heater_bed"
        tgt = _temp_expr(p["target"], p["heater"])
        wt = p.get("wait_temp", "target")
        wexpr = tgt if p["wait"] == "settle" or wt == "target" else \
            _temp_expr(wt, p["heater"])
        mark = " H=%s Z={%s} W=%d" % (name, wexpr if p["wait"] != "none"
                                       else "0", WAIT_CODE[p["wait"]])
    elif t == "soak":
        pre = ["{%% set soak_mode = %s %%}" % _param(b, "mode", live)]
        mark = " A={bed} Z={bed_from} W={1 if soak_mode == 'probe' else 0}"
    elif t == "swap":
        mark = " A={1 if slicer_purges else 0}"
    elif t == "mesh":
        mark = {"auto": " A={0 if not level else (2 if adaptive else 1)}",
                "adaptive": " A=2", "full": " A=1"}[p["mode"]]
    elif t == "purge_box":
        mark = " A=%s Z=%s" % (_num(p["length"]), _num(p["speed"]))
    out += pre
    out.append(mark_line(i, b, mark))
    status = b.get("status", cat.get("status", ""))
    if status:
        out.append('_PRINT_STATUS MSG="%s"' % status)
    if t == "home":
        out += ["QUERY_ENDSTOPS",
                "_KILN_SEQ_LIFT MM={z_lift} SPEED={z_speed}",
                "G28", "_PRINT_START_CHECK"]
    elif t == "heat":
        heater = p["heater"]
        setcmd = "M104" if heater == "nozzle" else "M140"
        name = "extruder" if heater == "nozzle" else "heater_bed"
        target = _temp_expr(p["target"], heater)
        out.append("%s S{%s}" % (setcmd, target))
        if p["wait"] != "none":
            wt = p["wait_temp"]
            wexpr = target if wt == "target" else _temp_expr(wt, heater)
            out += _fan(p["fan"], True)
            if p["wait"] == "reach":
                out.append("_PRINT_START_WAIT HEATER=%s MINIMUM={%s - 1}"
                           % (name, wexpr))
            elif p["wait"] == "cool":
                out.append("_PRINT_START_WAIT HEATER=%s MAXIMUM={%s}"
                           % (name, wexpr))
            else:
                out.append("_PRINT_START_WAIT HEATER=%s" % (name,))
            out += _fan(p["fan"], False)
            out.append("_PRINT_START_CHECK")
    elif t == "soak":
        secs = "''" if p["seconds"] == "auto" else str(p["seconds"])
        out += ["{% if 'ad5x_soak' in printer %}",
                "  BED_SOAK_START BED={bed} FROM={bed_from} "
                "SECONDS={params.SOAK|default(%s)} PER_DEGREE={%s} MAX={%s} "
                "MODE={soak_mode} POINTS={%s}" % (
                    secs, _param(b, "per_degree", live),
                    _param(b, "max", live), _param(b, "points", live)),
                "  BED_SOAK_WAIT", "{% endif %}", "_PRINT_START_CHECK"]
    elif t == "park_box":
        out += ["_KILN_SEQ_TO_BOX Z={%s} SPEED={z_speed}" % _param(b, "z", live),
                "G1 Y{box.y} F3000"]
    elif t == "purge_box":
        out += ["G90", "G1 X{box.x} F12000", "G1 Y{box.y} F3000", "M83",
                "G1 E%s F%s" % (_num(p["length"]), _num(p["speed"])),
                "M82", "G92 E0", "_PURGE_WIPE"]
    elif t == "brush":
        out.append("_NOZZLE_BRUSH")
    elif t == "swap":
        # Only when the first colour changes (change implies ifs_load), so
        # a swap with nothing to do leaves no mark (learn.py would take its
        # instant for a colour change's time) and a _PRINT_START_TOOL of
        # the user's never runs for nothing. Always through
        # _PRINT_START_TOOL as v1.2's start, so a local.cfg version of it
        # still applies; a set flush as its FLUSH=, which plugin API 1.13
        # passes on to IFS_SWAP (docs/plugin-api.md, "Print start helpers").
        # No direct IFS_SWAP path is kept: this start only runs from 1.13
        # (service._use_for_cfg turns the switches off below it, and it
        # calls the other 1.13 helpers anyway).
        load = "_PRINT_START_TOOL CHANNEL={chan}"
        if p["flush"] != "auto":
            load += " FLUSH=%d" % p["flush"]
        out = ["{% if change %}"] + ["  " + x for x in out] + [
            "  " + load, "  _PRINT_START_CHECK", "{% endif %}"]
    elif t == "zcheck":
        # The centre probe as a file's LEVEL=0 gets it: the saved mode
        # says what is done with the drift (auto: applied within 0.30 mm,
        # else a mesh of the print area; mesh or stock: as stock); no mode
        # saved or no KILN_Z_MODE: apply_drift, as before
        out += ["_KILN_SEQ_MESH MESH=0 ADAPTIVE=0" + Z_MODE_ARG,
                "_PRINT_START_CHECK"]
    elif t == "mesh":
        if p["mode"] == "auto":
            # Kiln's choice: the file's LEVEL=, else the saved Z mode, as
            # Kiln's PRINT_START calls _PRINT_START_MESH
            out.append("_KILN_SEQ_MESH MESH={level} ADAPTIVE={adaptive}"
                       + Z_MODE_ARG + Z_FILE_ARG)
        else:
            # The area the user picked: a mesh whatever the mode
            out.append("_KILN_SEQ_MESH MESH=1 ADAPTIVE=%d BLOCK=1"
                       % (1 if p["mode"] == "adaptive" else 0))
        out.append("_PRINT_START_CHECK")
    elif t == "prime_line":
        out += ["G90", "G1 Y{box_out} F12000", "G92 E0",
                "{% if 'gcode_macro _PRIME_LINE' in printer %}",
                "  SET_GCODE_VARIABLE MACRO=_PRIME_LINE VARIABLE=owed VALUE={owed}",
                "  _PRIME_LINE", "{% endif %}"]
    elif t == "dwell":
        # A cancel point after it, as after every other wait
        out += ["M400", "G4 P%d" % (p["seconds"] * 1000),
                "_PRINT_START_CHECK"]
    elif t == "custom":
        out += p["gcode"].split("\n")
    else:
        raise ValueError("not a start block: %s" % t)
    cond = WHEN_JINJA[b["when"]]
    if t == "swap" and b["when"] == "change":
        cond = None         # already inside {% if change %}
    if cond:
        out = ["{%% if %s %%}" % cond] + ["  " + x for x in out] + [
            "{% endif %}"]
    return out


FIRST_COLOUR_NOTES = """\
  {% if slicer_purges %}
    RESPOND MSG="Slicer purges ({mode_var} {mode}): {'the first colour change only primes at the box' if change else 'no purge at the box'}"
  {% endif %}
  {% if change %}
    RESPOND MSG="First colour: T{tool} is slot {chan}, {'nothing known in the nozzle' if have == 0 else ('slot ' ~ have ~ ' only guessed at startup' if source == 'adopted' else 'slot ' ~ have ~ ' in the nozzle')}: changing at the box"
  {% elif ifs_load %}
    RESPOND MSG="First colour: T{tool} is slot {chan}, already in the nozzle"
  {% endif %}
"""


def start_macro(name, seq, label, seq_n=0):
    s = dict((k, v["default"]) for k, v in SETTINGS.items())
    s.update(seq.get("settings") or {})
    swaps = [b for b in seq["blocks"] if b["type"] == "swap"]
    if swaps:
        runs = " or ".join("(%s)" % SWAP_RUNS[b["when"]] for b in swaps)
    else:
        runs = "False"
    live = list(seq.get("live") or [])
    vals = dict((k, live_expr(k, v, live)) for k, v in s.items())
    vals.update(swap_runs=runs, label=label, seq_n=seq_n,
                live_ok=live_ok_lines(live))
    body = START_PROLOGUE % vals
    if swaps:
        body += FIRST_COLOUR_NOTES
    for i, b in enumerate(seq["blocks"]):
        body += "".join("  %s\n" % ln for ln in start_block_lines(
            b, s, i, live))
    body += START_EPILOGUE
    return "[gcode_macro %s]\ngcode:\n%s" % (name, body)


# --- End sequence ---------------------------------------------------------

def end_block_lines(b):
    t, p = b["type"], b["params"]
    if t == "park_end":
        # The default way writes the line it wrote before v0.2.4 (a store
        # saved before has no lower/where): the same macro text
        line = "_KILN_SEQ_PARK_END LIFT=%s X=%s Y=%s" % (
            _num(p["lift"]), _num(p["x"]), _num(p["y"]))
        if p.get("lower", "by_lift") == "to_bottom":
            line += " BOTTOM=1"
        if p.get("where", "position") == "purge_box":
            line += " BOX=1"
        return [line]
    if t == "heaters_off":
        return {"both": ["M104 S0", "M140 S0"], "nozzle": ["M104 S0"],
                "bed": ["M140 S0"]}[p["which"]]
    if t == "fan_off":
        return ["M106 S0"]
    if t == "motors_off":
        return ["M84 X Y E"]
    if t == "dwell":
        return ["G4 P%d" % (p["seconds"] * 1000)]
    if t == "custom":
        return p["gcode"].split("\n")
    raise ValueError("not an end block: %s" % t)


def end_macro(name, seq):
    lines = ["M400"]
    for i, b in enumerate(seq["blocks"]):
        way = park_end_way(b["params"]) if b["type"] == "park_end" else 0
        lines.append(mark_line(END_BASE + i, b, " W=%d" % way if way else ""))
        lines += end_block_lines(b)
    lines.append("_KILN_SEQ_MARK B=%d C=0" % END_DONE)
    lines.append("_KILN_START_DONE RESET=1")
    return "[gcode_macro %s]\ngcode:\n%s" % (
        name, "".join("  %s\n" % ln for ln in lines))


# --- Colour change --------------------------------------------------------

def swap_args(seq):
    """IFS_SWAP's extra parameters for a colour change sequence."""
    p = seq["blocks"][0]["params"]
    args = []
    if p["flush"] != "auto":
        args.append("FLUSH=%d" % p["flush"])
    if p["rounds"] != "auto":
        args.append("ROUNDS=%d" % p["rounds"])
    if p["purge"] != "auto":
        args.append("PURGE=%d" % (1 if p["purge"] == "purge" else 0))
    return " ".join(args)


# --- Static helpers (Kiln v1.2's print_start.cfg and ad5x.cfg, renamed so
# the plugin works the same whichever print_start.cfg the printer has) ----

HELPERS = """\
# Before homing: the bed resting on the bottom Z switch is lifted MM at
# SPEED mm/s first (print_start.cfg's _PRINT_START_LIFT). Reads the
# QUERY_ENDSTOPS the start ran just before.
[gcode_macro _KILN_SEQ_LIFT]
gcode:
  {% set q = printer['query_endstops'].last_query if 'query_endstops' in printer else {} %}
  {% if q.stepper_z|default(0) %}
    {% set bottom = printer.configfile.settings.stepper_z.position_endstop|float %}
    {% set mm = params.MM|default(5)|float %}
    {% if mm > 0 %}
      RESPOND MSG="Bed on the bottom Z switch: lifted {mm} mm before homing"
      SET_KINEMATIC_POSITION Z={bottom} SET_HOMED=z
      G90
      G1 Z{bottom - mm} F{(params.SPEED|default(15)|float * 60)|round|int}
    {% endif %}
  {% endif %}

# Head to the front of the purge box while the bed goes to Z=, in one move
# whose feed rate keeps the bed at SPEED mm/s (_PRINT_START_TO_BOX).
[gcode_macro _KILN_SEQ_TO_BOX]
gcode:
  {% set box = printer['gcode_macro _PURGE_BOX_POS'] %}
  {% set pos = printer.toolhead.position %}
  {% set x = box.x %}
  {% set y = 220 + box.dy %}
  {% set z = params.Z|default(5)|float %}
  {% set dz = (pos.z - z)|abs %}
  {% set d = ((x - pos.x) ** 2 + (y - pos.y) ** 2 + dz ** 2) ** 0.5 %}
  {% set zf = params.SPEED|default(15)|float * 60 %}
  {% set f = [zf * d / dz, 12000]|min if dz > 0 else 12000 %}
  G90
  G1 X{x} Y{y} Z{z} F{f|round|int}

# The Z measurement (_PRINT_START_MESH, plugin API 1.14): MESH=1 a new
# mesh (ADAPTIVE=1 the print area), noted as done for this print (issue
# #73); MESH=0 one tare and probe at the bed centre, then _CHECK_Z_APPLY
# with MODE= (auto or stock, KILN_Z_MODE) when given, else its
# apply_drift. FILE=1: the file's LEVEL= chose it over the saved mode;
# BLOCK=1: a Bed mesh block with its own area, whatever the mode. Both
# are said in the "Z before print:" line.
[gcode_macro _KILN_SEQ_MESH]
gcode:
  {% set mesh = params.MESH|default(1)|int %}
  {% set adaptive = params.ADAPTIVE|default(1)|int %}
  {% set file = params.FILE|default(0)|int %}
  {% set note = (' (LEVEL=' ~ mesh ~ ' from the file)') if file else (' (the Bed mesh block of this sequence)' if params.BLOCK|default(0)|int else '') %}
  G90
  {% if mesh %}
    RESPOND MSG="Z before print: mesh of the {'print area' if adaptive else 'whole bed'}{note}"
  {% endif %}
  {% if mesh and adaptive %}
    _PRINT_STATUS MSG="Bed mesh: print area"
    BED_MESH_CALIBRATE ADAPTIVE=1
    _KILN_START_DONE STEP=mesh
    _APPLY_Z_OFFSET
  {% elif mesh %}
    _PRINT_STATUS MSG="Bed mesh: whole bed"
    BED_MESH_CALIBRATE
    _KILN_START_DONE STEP=mesh
    _APPLY_Z_OFFSET
  {% else %}
    _PRINT_STATUS MSG="Checking Z"
    G1 Z5 F800
    G1 X107.5 Y107.5 F30000
    WEIGHT_TARE
    PROBE
    _CHECK_Z_APPLY{(' MODE=' ~ params.MODE|string|lower) if 'MODE' in params else ''}{' FILE=1' if file else ''}
  {% endif %}

# The retraction the start left, when the prime line didn't put it back
# (_PRINT_START_END).
[gcode_macro _KILN_SEQ_START_END]
gcode:
  {% set owed = printer['gcode_macro _PRIME_LINE'].owed|float if 'gcode_macro _PRIME_LINE' in printer else params.MM|default(0)|float %}
  {% if owed > 0 %}
    M83
    G1 E{owed} F1800
    M82
    G92 E0
  {% endif %}
  {% if 'gcode_macro _PRIME_LINE' in printer %}
    SET_GCODE_VARIABLE MACRO=_PRIME_LINE VARIABLE=owed VALUE=0
  {% endif %}

# Print end park (ad5x.cfg's _PARK_END with LIFT=, X=, Y=): retract 2 mm,
# the bed LIFT mm down but never past the bottom switch, head to X, Y.
# BOTTOM=1: the bed down to the bottom switch instead (not G28 Z: still
# homed, and homing makes moves of its own). 1 mm short of it in the
# toolhead's position, which is what Klipper checks against position_max:
# the gcode Z is converted with the offset now (Z offset and the mesh's
# correction here), and the mesh's correction at the park spot can't
# take the next move past the switch. Never up. The bed goes down at
# 20 mm/s (F1200), Z homing's speed, both ways: it moves away from the
# nozzle (Discord idea #8; Kiln's _PARK_END from v1.2.2).
# A head in the purge box (Y past 220 + dy: a cancel during the print
# start) leaves it straight along Y first, as Kiln's _PARK_END and
# KILN_PARK do: an X move inside the box sweeps it sideways into the
# waste chute lever (Discord report #7).
# BOX=1: then into the purge box as _PURGE_BOX moves (X, Y 220 + dy,
# slowly to Y 229 + dy: the TRASH_OFFSET spot, _PURGE_BOX_POS); without
# _PURGE_BOX_POS (not Kiln's macros) X, Y as before, with a line.
[gcode_macro _KILN_SEQ_PARK_END]
gcode:
  {% set th = printer.toolhead %}
  {% if 'xyz' in th.homed_axes %}
    {% set zbottom = printer.configfile.settings.stepper_z.position_endstop|float %}
    {% set lift_z = [th.position.z + params.LIFT|default(10)|float, zbottom]|min %}
    {% set gz = printer.gcode_move.gcode_position.z %}
    {% set ztop = [zbottom, th.axis_maximum.z]|min - 1 %}
    {% set bottom_z = [ztop - (th.position.z - gz), gz]|max %}
    {% set z = bottom_z if params.BOTTOM|default(0)|int else lift_z %}
    G91
    {% if printer.extruder.can_extrude %}
      G1 E-2 F1800
    {% endif %}
    G90
    G1 Z{z} F1200
    {% if 'gcode_macro _PURGE_BOX_POS' in printer and th.position.y > 220 + printer['gcode_macro _PURGE_BOX_POS'].dy %}
      G1 Y{220 + printer['gcode_macro _PURGE_BOX_POS'].dy} F3000
    {% endif %}
    {% if params.BOX|default(0)|int and 'gcode_macro _PURGE_BOX_POS' in printer %}
      {% set box = printer['gcode_macro _PURGE_BOX_POS'] %}
      G1 X{box.x} F12000
      G1 Y{220 + box.dy} F12000
      G1 Y{box.y} F3000
      M400
    {% else %}
      {% if params.BOX|default(0)|int %}
        RESPOND MSG="Kiln Sequences: no purge box position (_PURGE_BOX_POS) on this system: parked at Park X/Y"
      {% endif %}
      G1 X{params.X|default(107.5)|float} Y{params.Y|default(215)|float} F9000
    {% endif %}
  {% endif %}

# A block starts (learn.py): one entry [B, t, C, A, Z, W] in log, t the
# print's time (print_stats total_duration) when this runs. Only while a
# print runs; RESET=<sequence> starts a new log (run counts them, the
# start entry carries it as A); at most 64 entries. H= reads that heater's
# temperature now as A. Moonraker reads log and run when a print ends and
# then sends CLEAR=<run it read>: the log is cleared only when no new
# start has begun since, so a quick next print keeps its first marks.
[gcode_macro _KILN_SEQ_MARK]
variable_log: []
variable_run: 0
gcode:
  {% set ps = printer.print_stats %}
  {% if params.CLEAR is defined %}
    {% if params.CLEAR|int == run %}
      SET_GCODE_VARIABLE MACRO=_KILN_SEQ_MARK VARIABLE=log VALUE=[]
    {% endif %}
  {% elif ps.state == 'printing' %}
    {% set t = ps.total_duration|float|round(1) %}
    {% if params.RESET is defined %}
      SET_GCODE_VARIABLE MACRO=_KILN_SEQ_MARK VARIABLE=run VALUE={run + 1}
      SET_GCODE_VARIABLE MACRO=_KILN_SEQ_MARK VARIABLE=log VALUE="{[[-1, t, params.RESET|int, run + 1, 0, 0]]}"
    {% elif log|length < 64 %}
      {% set h = params.H|default('') %}
      {% set a = printer[h].temperature|float|round(1) if h in ['extruder', 'heater_bed'] else params.A|default(0)|float %}
      SET_GCODE_VARIABLE MACRO=_KILN_SEQ_MARK VARIABLE=log VALUE="{log + [[params.B|int, t, params.C|int, a, params.Z|default(0)|float|round(1), params.W|default(0)|int]]}"
    {% endif %}
  {% endif %}
"""

# The file name in a RESPOND line: Klipper cuts a G-code line at ';' before
# it reads the quotes (gcode.py), and '"' or a trailing '\' would leave the
# quote open. Any of them made the warning a malformed command, which ended
# the print start instead of falling back to the default. '\x3b' is ';'
# (see py_literal).
SAFE_KEY = "key|replace('\"', '')|replace('\\x3b', '')|replace('\\\\', '')"

PICK = """\
  {%% set reg = printer['gcode_macro _KILN_SEQ_FILES'] %%}
  %(key)s
  {%% set f = reg.files[key] if printer.print_stats.state in ['printing', 'paused'] and key in reg.files else none %%}
  {%% if f and f.size != printer.virtual_sdcard.file_size|int %%}
    {%% if %(warn)s %%}
      RESPOND TYPE=error MSG="Kiln Sequences: {%(safe)s} changed since its sequence was saved (re-sliced?): the default sequence is used. Save the sequence for it again."
    {%% endif %%}
    {%% set f = none %%}
  {%% elif f and f.n not in reg.ok %%}
    {%% if %(warn)s %%}
      RESPOND TYPE=error MSG="Kiln Sequences: {%(safe)s} is not confirmed unchanged since its sequence was saved (re-sliced, or Moonraker didn't check it): the default sequence is used."
    {%% endif %%}
    {%% set f = none %%}
  {%% endif %%}
"""


def _pick(warn):
    return PICK % {"key": JINJA_KEY, "warn": "True" if warn else "False",
                   "safe": SAFE_KEY}


def dispatchers(use, with_tools):
    """The dispatchers, and for each use switch that is on the Kiln macro
    it replaces (use: {kind: bool})."""
    out = []
    out.append(
        "# The print's start sequence: the file's own, else the default.\n"
        "[gcode_macro KILN_SEQ_PRINT_START]\n"
        "description: Kiln Sequences: the print start (BED= EXTRUDER= TOOL= "
        "[LEVEL=] [ADAPTIVE=] [SOAK=]), the file's own sequence or the default\n"
        "gcode:\n" + _pick(True) +
        "  {f.start if f else '_KILN_SEQ_START_DEFAULT'} {rawparams}\n")
    out.append(
        "[gcode_macro KILN_SEQ_PRINT_END]\n"
        "description: Kiln Sequences: the print end, the file's own or the default\n"
        "gcode:\n" + _pick(False) +
        "  {f.end if f else '_KILN_SEQ_END_DEFAULT'}\n")
    out.append(
        "# A colour change with the print's settings (flush, rounds, purge)\n"
        "[gcode_macro _KILN_SEQ_SWAP]\n"
        "gcode:\n" + _pick(False) +
        "  {% set tool = params.TOOL|int %}\n"
        "  IFS_SWAP CHANNEL={printer.ifs.tool_map[tool|string]} "
        "{f.swap if f else reg.swap_default}\n")
    if use.get("start"):
        out.append(
            "# Use switch on for the start: the slicer's PRINT_START (and\n"
            "# zMod's START_PRINT, which calls PRINT_START) runs the sequences.\n"
            "[gcode_macro PRINT_START]\n"
            "description: Kiln Sequences: the print start (BED= EXTRUDER= TOOL=)\n"
            "gcode:\n  KILN_SEQ_PRINT_START {rawparams}\n")
    if use.get("end"):
        out.append(
            "# Use switch on for the end\n"
            "[gcode_macro PRINT_END]\n"
            "description: Kiln Sequences: the print end\n"
            "gcode:\n  KILN_SEQ_PRINT_END\n")
    if use.get("swap") and with_tools:
        # bambufy-compat enabled after this file was written (the backend
        # leaves T0-T3 out once it sees it, at Klipper's next start): its
        # tool change runs, whichever plugin's T0-T3 Klipper kept
        for t in range(4):
            out.append(
                "[gcode_macro T%d]\n"
                "gcode:\n"
                "  {%% if 'gcode_macro _NOPOOP_T' in printer %%}\n"
                "    _NOPOOP_T TOOL=%d\n"
                "  {%% elif 'ifs' in printer %%}\n"
                "    _KILN_SEQ_SWAP TOOL=%d\n"
                "  {%% else %%}\n"
                "    { action_raise_error(\"T%d: Kiln's IFS module is off "
                "([ifs] enable: False): the plugin that drives the IFS must "
                "define T0-T3\") }\n"
                "  {%% endif %%}\n" % (t, t, t, t))
    return "\n".join(out)


def generate(store, use=None, with_tools=True):
    """sequences.cfg's text for a store (store.py's shape). use: {kind:
    bool} to override the store's switches (read-only mode: all off)."""
    from .store import uses
    gen = int(store.get("generation", 0))
    use = uses(store) if use is None else dict(
        (k, bool(use.get(k))) for k in KINDS)
    default = store.get("default") or {}
    parts = [HEADER % {"version": VERSION, "gen": gen}]
    files_map = {}
    macros = []
    d_start = default.get("start") or kiln_default("start")
    d_end = default.get("end") or kiln_default("end")
    d_swap = default.get("swap") or kiln_default("swap")
    macros.append(start_macro("_KILN_SEQ_START_DEFAULT", d_start,
                              "default start", 0))
    macros.append(end_macro("_KILN_SEQ_END_DEFAULT", d_end))
    for n, name in enumerate(sorted(store.get("files") or {}), 1):
        entry = store["files"][name]
        fid = file_id(name)
        seqs = entry.get("sequences") or {}
        rec = {"n": n, "size": int(entry.get("size") or 0),
               "fp": str(entry.get("fingerprint") or ""),
               "start": "_KILN_SEQ_START_DEFAULT",
               "end": "_KILN_SEQ_END_DEFAULT",
               "swap": swap_args(d_swap)}
        if seqs.get("start"):
            rec["start"] = "_KILN_SEQ_START_" + fid
            label = "start for " + "".join(
                c for c in name if c.isalnum() or c in " ._-()/")[:60]
            macros.append(start_macro(rec["start"], seqs["start"], label, n))
        if seqs.get("end"):
            rec["end"] = "_KILN_SEQ_END_" + fid
            macros.append(end_macro(rec["end"], seqs["end"]))
        if seqs.get("swap"):
            rec["swap"] = swap_args(seqs["swap"])
        files_map[name] = rec
    parts.append(
        "[gcode_macro _KILN_SEQ_FILES]\n"
        "variable_generation: %d\n"
        "variable_use_start: %d\n"
        "variable_use_swap: %d\n"
        "variable_use_end: %d\n"
        "variable_swap_default: %s\n"
        "variable_files: %s\n"
        "variable_ok: []\n"
        "variable_live: []\n"
        "gcode:\n"
        "  RESPOND MSG=\"Kiln Sequences: generation {generation}, in use: "
        "start {'on' if use_start else 'off'}, colour change "
        "{'on' if use_swap else 'off'}, end {'on' if use_end else 'off'}, "
        "{files|length} file(s) with their own sequences, {ok|length} "
        "confirmed unchanged\"\n" % (
            gen, use["start"], use["swap"], use["end"],
            py_literal(swap_args(d_swap)), py_literal(files_map)))
    parts.extend(macros)
    parts.append(HELPERS)
    parts.append(dispatchers(use, with_tools))
    return "\n".join(parts)
