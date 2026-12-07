"""Shared helpers for the tests: the plugin's library on sys.path, Klipper's
config reader and Jinja set-up (as klippy/configfile.py and
klippy/extras/gcode_macro.py make them), a stand-in printer status, and
the normalizer that turns a rendered start macro into comparable steps.

tests/fixtures/print_start_v12.cfg is Kiln v1.2's macros/print_start.cfg
as in v1.2.0-rc5 (commit c3132557: the saved Z mode, KILN_Z_MODE, plugin
API 1.14), the start the default sequence must reproduce;
print_start_v12_beccd720.cfg is the one before it (API 1.13: the
probe-soak fix, no Z mode), which the default must still match on a Kiln
without KILN_Z_MODE; print_start_v12_51370e1b.cfg is the first v1.2
(before the probe-soak fix).
"""
import configparser
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(PLUGIN, "python"))

import jinja2  # noqa: E402


def fixture(name):
    return os.path.join(FIXTURES, name)


def read_cfg(text):
    """Klipper's reader (configfile.py): every line cut at its first '#',
    then inline ';' / '#' comments after whitespace, duplicate sections
    merged (strict off)."""
    lines = [ln[:ln.find("#")] if "#" in ln else ln
             for ln in text.split("\n")]
    cp = configparser.RawConfigParser(strict=False,
                                      inline_comment_prefixes=(";", "#"))
    cp.read_string("\n".join(lines))
    return cp


class MacroError(Exception):
    pass


def jinja_env():
    return jinja2.Environment("{%", "%}", "{", "}",
                              extensions=["jinja2.ext.do"])


def macro_vars(cp, section):
    """A gcode_macro's variables, as gcode_macro.py reads them."""
    import ast
    out = {}
    for opt in cp.options(section):
        if opt.startswith("variable_"):
            out[opt[len("variable_"):]] = ast.literal_eval(cp.get(section, opt))
    return out


def render(cp, section, printer, params=None, variables=None):
    """A macro's G-code for these params and printer state (list of lines).
    variables: the macro's variables now (after SET_GCODE_VARIABLE),
    else the config's."""
    env = jinja_env()
    tmpl = env.from_string(cp.get(section, "gcode"))
    params = {k.upper(): str(v) for k, v in (params or {}).items()}
    ctx = dict(macro_vars(cp, section))
    ctx.update(variables or {})

    def raise_error(msg):
        raise MacroError(msg)
    ctx.update(params=params, printer=printer,
               rawparams=" ".join("%s=%s" % kv for kv in params.items()),
               action_raise_error=raise_error,
               action_respond_info=lambda m: "",
               action_call_remote_method=lambda *a, **k: "")
    text = tmpl.render(ctx)
    return [ln.strip() for ln in text.split("\n") if ln.strip()]


def printer_state(change=True, slicer_purges=False, hot=False, tool_map=None,
                  channel=1, objects=True, extra=None, z_mode=""):
    """printer.* as the macros read it (dicts: Jinja's attribute access
    falls back to items, as Klipper's status wrapper allows both).
    z_mode: the saved kiln_z_mode ("" none saved) on a Kiln with
    KILN_Z_MODE (plugin API 1.14); None: a Kiln without it."""
    p = {
        "heater_bed": {"target": 0.0, "temperature": 24.0},
        "extruder": {"target": 0.0, "temperature": 200.0 if hot else 26.0,
                     "can_extrude": False},
        "configfile": {"settings": {
            "extruder": {"min_extrude_temp": 170.0, "max_temp": 350.0,
                         "nozzle_diameter": 0.6},
            "heater_bed": {"max_temp": 130.0},
            "ifs": {"purge_mode_variable": "use_trash_on_print"},
            "stepper_z": {"position_endstop": 220.0}}},
        "ifs": {"tool_map": tool_map or {"0": 1, "1": 2, "2": 3, "3": 4},
                "channel": (2 if change else channel), "loaded_source": "kiln"},
        "save_variables": {"variables": {
            "use_trash_on_print": 0 if slicer_purges else 1}},
        "gcode_macro _PURGE_BOX_POS": {"x": 52.5, "y": 229.0, "dx": 0.0,
                                       "dy": 0.0},
        "gcode_macro _PRIME_LINE": {"owed": 0},
        "gcode_macro PRINT_START": {"mesh_every_print": 1, "adaptive_mesh": 1},
        "ad5x_soak": {"cancel": False},
        "print_stats": {"state": "printing", "filename": ""},
        "virtual_sdcard": {"file_size": 0},
        "gcode_macro _KILN_SEQ_FILES": {"files": {}, "ok": [], "live": []},
    }
    if z_mode is not None:
        p["gcode_macro KILN_Z_MODE"] = {
            "mode": z_mode or "mesh", "source": "saved" if z_mode else "default"}
        if z_mode:
            p["save_variables"]["variables"]["kiln_z_mode"] = z_mode
    if extra:
        for k, v in extra.items():
            p[k] = v
    return p


SKIP = ("RESPOND", "_PRINT_START_CHECK", "_PRINT_STATUS", "CLEAR_PAUSE",
        "BED_MESH_CLEAR", "_SET_GCODE_OFFSET", "_KILN_START_DONE", "M82",
        "QUERY_ENDSTOPS", "_KILN_SEQ_MARK")
# The prime line's values the generated start writes for this print (and
# puts back after it): with every option at auto they are _PRIME_LINE's
# own (test_generate.PrimeLine checks that), so they don't count as a step
PRIME_LINE_VALUES = re.compile(
    r"SET_GCODE_VARIABLE MACRO=_PRIME_LINE VARIABLE=(prime_line|length|flow|"
    r"speed) ")
RENAME = {"_PRINT_START_LIFT": "LIFT", "_KILN_SEQ_LIFT": "LIFT",
          "_PRINT_START_MESH": "MESH", "_KILN_SEQ_MESH": "MESH",
          "_PRINT_START_END": "END", "_KILN_SEQ_START_END": "END"}


def steps(lines):
    """Rendered start lines -> the steps that matter, so Kiln's start and
    the generated one compare: moves collapse to MOVE, the first colour's
    load is SWAP <slot> either way, a heater set to the temperature it is
    already set to is dropped, status and check lines are left out."""
    out = []
    target = {"M104": None, "M140": None}
    for ln in lines:
        w = ln.split()
        cmd = w[0]
        if cmd.startswith(SKIP) or ln.startswith(
                "SET_GCODE_VARIABLE MACRO=_CHECK_Z_APPLY") or \
                PRIME_LINE_VALUES.match(ln):
            continue
        if cmd in ("G90",):
            continue
        if cmd in ("G1", "_PRINT_START_TO_BOX", "_KILN_SEQ_TO_BOX"):
            if out and out[-1] == "MOVE":
                continue
            out.append("MOVE")
            continue
        if cmd in ("M104", "M140"):
            if target[cmd] == w[1]:
                continue
            target[cmd] = w[1]
            out.append(ln)
            continue
        if cmd == "_PRINT_START_TOOL" or cmd == "IFS_SWAP":
            # either way the first colour's load (v1.2 and the plugin call
            # _PRINT_START_TOOL, the plugin with FLUSH= for a set flush)
            ch = re.search(r"CHANNEL=(\d+)", ln).group(1)
            out.append("SWAP %s" % ch)
            continue
        if cmd in RENAME:
            out.append(" ".join([RENAME[cmd]] + w[1:]))
            continue
        out.append(ln)
    return out


def statuses(lines):
    return [ln for ln in lines if ln.startswith("_PRINT_STATUS")]


def load_status():
    with open(fixture("sample_status.json")) as f:
        return json.load(f)


def deep(o):
    return copy.deepcopy(o)
