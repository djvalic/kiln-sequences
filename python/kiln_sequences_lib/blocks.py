# kiln-sequences: the blocks a sequence is made of, their settings and the
# checks on each value, and Kiln's default sequences.
#
# A sequence is a dict:
#   {"kind": "start" | "swap" | "end",
#    "settings": {...},              # sequence-wide values (start only)
#    "blocks": [{"type": "heat", "when": "always", "params": {...}}, ...]}
#
# "when" (start blocks): "always", "change" (only when the file's first
# colour isn't in the nozzle: the IFS changes it at the start) or
# "no_change" (only when it is). Kiln's start has both paths.
#
# Temperatures in "target" / "wait_temp" are a number (C) or a word:
#   print   the file's temperature (PRINT_START BED= / EXTRUDER=)
#   standby the sequence's standby_temp (nozzle; never above the print one)
#   brush   the sequence's brush_temp (nozzle; never above the print one)
#   target  (wait_temp only) the temperature this block sets
#   off     0
#
# "live" (start only): the names in LIVE_VARS whose values follow Kiln's
# PRINT_START variables (print_start.cfg, local.cfg) at run time instead of
# the saved ones: settings, the park_box blocks' Z (box_z) and the soak
# blocks' values (soak_*). The saved values stay as the fallback, and they
# are what the editor and the rules see. The printer's v1.2 start and
# Kiln's default have all of them live; a value changed in the editor
# stops following (the page drops its name). The printer uses the live
# values only while they are the ones Moonraker checked against the rules
# (_KILN_SEQ_FILES live, service.live_gcode), else the saved ones.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import copy

KINDS = ("start", "swap", "end")
WHEN = ("always", "change", "no_change")
TEMP_WORDS = ("print", "standby", "brush", "off")
MAX_BLOCKS = 40
TEXT_MAX = 60
MAX_CUSTOM_LINES = 20
MAX_CUSTOM_LINE = 120

# Printer limits used when Klipper's own config isn't known (the AD5X
# factory config); the backend replaces them with printer.configfile values.
DEFAULT_LIMITS = {
    "nozzle_max": 300.0,       # [extruder] max_temp 350 (thermistor); 300 hotend
    "nozzle_min_extrude": 170.0,
    "bed_max": 130.0,
    "z_max": 30.0,             # highest Z a start block may park at
    "z_speed_max": 25.0,       # max_z_velocity
}

# Sequence-wide settings (Kiln's print_start.cfg variables)
SETTINGS = {
    "standby_temp": {"type": "int", "default": 140, "min": 100, "max": 200,
                     "label": "Standby nozzle (C)",
                     "help": "Nozzle while homing, brushing, soaking and probing: too cold to ooze"},
    "brush_temp": {"type": "int", "default": 180, "min": 120, "max": 260,
                   "label": "Brush at (C)",
                   "help": "After a colour change the nozzle cools to this before it is brushed"},
    "retract": {"type": "float", "default": 3.0, "min": 0.0, "max": 10.0,
                "label": "Retract after a purge (mm)",
                "help": "What a first-colour purge leaves pulled back; the prime line puts it back"},
    "z_speed": {"type": "float", "default": 15.0, "min": 2.0, "max": 25.0,
                "label": "Bed speed (mm/s)",
                "help": "The bed's long moves in the start"},
    "z_lift": {"type": "float", "default": 5.0, "min": 0.0, "max": 20.0,
               "label": "Lift off the bottom switch (mm)",
               "help": "Before homing, when the bed rests on the bottom Z switch"},
}

FAN = ("off", "on", "if_hot", "if_change")

# Kiln's PRINT_START variables a start can follow at run time, in the order
# of the confirmed list (_KILN_SEQ_FILES live). Append only.
LIVE_VARS = ("standby_temp", "brush_temp", "retract", "z_speed", "z_lift",
             "box_z", "soak_per_degree", "soak_max", "soak_mode",
             "soak_points")
# Block parameters that follow a variable: (block type, param) -> variable
LIVE_PARAMS = {("park_box", "z"): "box_z",
               ("soak", "per_degree"): "soak_per_degree",
               ("soak", "max"): "soak_max", ("soak", "mode"): "soak_mode",
               ("soak", "points"): "soak_points"}

# Shared parameter specs
PASSES = {"type": "choice", "choices": ["auto", 1, 2, 3, 4, 5],
          "default": "auto", "label": "Passes",
          "help": "auto: Kiln's (one pass, or _NOZZLE_BRUSH's "
                  "variable_material_passes for the loaded slot's "
                  "material). 1-5: PASSES= (plugin API 1.18, Kiln OS "
                  "v1.2.2); an older Kiln brushes once whatever is set"}
MAP_SLOT = {"type": "choice", "choices": ["keep", 1, 2, 3, 4],
            "default": "keep",
            "help": "IFS_MAP_TOOL before the check and before the start "
                    "reads the tool map (keep: the map as it is)"}

# type -> catalog entry. "kinds": where the block may be used. "moves",
# "extrudes", "probes": what the safety rules look at. "status": the line
# on the screen (Kiln's texts, which HelixScreen's print start steps read).
CATALOG = {
    "home": {
        "title": "Home", "kinds": ["start"], "moves": True,
        "status": "Homing",
        "help": "Lift the bed off the bottom switch if it rests there, then G28",
        "params": {},
    },
    "heat": {
        "title": "Heat", "kinds": ["start"], "moves": False,
        "status": "",
        "help": "Set a heater and, if asked, wait for it",
        "params": {
            "heater": {"type": "choice", "choices": ["bed", "nozzle"],
                       "default": "bed", "label": "Heater"},
            "target": {"type": "temp", "default": "print", "label": "Set to",
                       "words": ["print", "standby", "brush", "off"]},
            "wait": {"type": "choice", "default": "none", "label": "Wait",
                     "choices": ["none", "reach", "settle", "cool"],
                     "help": "reach: at least the wait temperature (1 C under); "
                             "settle: within 1 C either way; cool: at most it"},
            "wait_temp": {"type": "temp", "default": "target",
                          "label": "Wait for",
                          "words": ["target", "print", "standby", "brush"]},
            "fan": {"type": "choice", "choices": list(FAN), "default": "off",
                    "label": "Part fan while waiting",
                    "help": "if_hot: when the nozzle starts more than 10 C over standby"},
        },
    },
    "soak": {
        "title": "Bed heat soak", "kinds": ["start"], "moves": False,
        "status": "",
        "help": "Let the plate settle after the bed reached its temperature "
                "(the calibration's time, or seconds per degree)",
        "params": {
            "mode": {"type": "choice", "choices": ["time", "probe"],
                     "default": "time", "label": "Mode",
                     "help": "probe: probe until Z stops moving, at most the time"},
            "seconds": {"type": "int_or_auto", "default": "auto", "min": 0,
                        "max": 3600, "label": "Seconds (auto: calibration)"},
            "per_degree": {"type": "float", "default": 3.0, "min": 0.0,
                           "max": 30.0, "label": "Seconds per degree (no calibration)"},
            "max": {"type": "int", "default": 600, "min": 0, "max": 3600,
                    "label": "At most (s)"},
            "points": {"type": "choice", "choices": [1, 5], "default": 1,
                       "label": "Probe points (probe mode)"},
        },
    },
    "park_box": {
        "title": "Park in the purge box", "kinds": ["start"], "moves": True,
        "status": "",
        "help": "Head to the purge box (bed to Z at the bed speed), then into it",
        "params": {
            "z": {"type": "float", "default": 5.0, "min": 1.0, "max": 30.0,
                  "label": "Z at the box"},
        },
    },
    "purge_box": {
        "title": "Purge at the box", "kinds": ["start"], "moves": True,
        "extrudes": True, "status": "Purging at the box",
        "help": "Push filament through the nozzle into the purge box, then wipe on its edge",
        "params": {
            "length": {"type": "float", "default": 30.0, "min": 1.0,
                       "max": 200.0, "label": "Length (mm)"},
            "speed": {"type": "float", "default": 300.0, "min": 60.0,
                      "max": 900.0, "label": "Speed (mm/min)"},
        },
    },
    "brush": {
        "title": "Brush the nozzle", "kinds": ["start"], "moves": True,
        "status": "", "help": "Across the brush at the purge box",
        "params": {
            "passes": dict(PASSES),
        },
    },
    "swap": {
        "title": "Colour change (first colour)", "kinds": ["start"],
        "moves": True, "extrudes": True, "ifs": True,
        "status": "Purging at the box",
        "help": "Load the file's first colour from the slot the tool map names, "
                "only when that colour isn't in the nozzle (as Kiln's start: "
                "_PRINT_START_TOOL, so a version of yours in local.cfg runs)",
        "params": {
            "flush": {"type": "int_or_auto", "default": "auto", "min": 0,
                      "max": 800, "label": "Flush (mm, auto: tuned or 90)",
                      "help": "A set flush is passed to _PRINT_START_TOOL as "
                              "FLUSH= (plugin API 1.13), which hands it to "
                              "IFS_SWAP; a version of yours in local.cfg gets it "
                              "too and may ignore it"},
        },
    },
    "zcheck": {
        "title": "Z check (bed centre)", "kinds": ["start"], "moves": True,
        "probes": True, "status": "Checking Z",
        "help": "Tare and probe once at the bed centre against the saved mesh",
        "params": {},
    },
    "mesh": {
        "title": "Bed mesh", "kinds": ["start"], "moves": True,
        "probes": True, "status": "",
        "help": "auto: the file's LEVEL=/ADAPTIVE= or Kiln's settings (a Z check when LEVEL=0)",
        "params": {
            "mode": {"type": "choice", "choices": ["auto", "adaptive", "full"],
                     "default": "auto", "label": "Area"},
        },
    },
    "prime_line": {
        "title": "Prime line", "kinds": ["start"], "moves": True,
        "extrudes": True, "status": "",
        "help": "Wipe on the box edge, then a prime line in front of the "
                "objects (Kiln's _PRIME_LINE, set for this print only: "
                "every value is written before the line and put back to "
                "the config's after it)",
        "params": {
            "line": {"type": "choice", "choices": ["on", "off"],
                     "default": "on", "label": "Draw the line",
                     "help": "off: no line in this print (_PRIME_LINE's "
                             "prime_line 0); the retraction a colour change "
                             "left is still put back. The safety rules "
                             "count it as a line either way"},
            "length": {"type": "int_or_auto", "default": "auto", "min": 10,
                       "max": 200, "label": "Length (mm, auto: Kiln's)"},
            "flow": {"type": "float_or_auto", "default": "auto", "min": 0.5,
                     "max": 2.0, "label": "Flow (x, auto: Kiln's)"},
            "speed": {"type": "int_or_auto", "default": "auto", "min": 60,
                      "max": 3000, "label": "Speed (mm/min, auto: Kiln's)"},
        },
    },
    "check_spools": {
        "title": "Check the loaded spools", "kinds": ["start"],
        "moves": False, "check": True, "status": "",
        "help": "Before any heater: each tool of the file must load a slot "
                "with filament of the file's material (family: PLA, PETG, "
                "...) and, if asked, near its colour; else the print stops "
                "with what is wrong. A file's own sequence knows the file's "
                "tools; the default only knows the first tool (TOOL=): its "
                "slot must have filament that can print at the file's "
                "nozzle temperature",
        "params": {
            "colour": {"type": "choice", "choices": ["check", "ignore"],
                       "default": "check", "label": "Colour",
                       "help": "check: the slot's colour within the distance "
                               "below of the file's (a file's own sequence)"},
            "tolerance": {"type": "int", "default": 100, "min": 10,
                          "max": 441, "label": "Colour distance allowed",
                          "help": "RGB distance, 0-441 (red to magenta is "
                                  "255, two reds about 30)"},
            "t0": dict(MAP_SLOT, label="Map T0 to slot first"),
            "t1": dict(MAP_SLOT, label="Map T1 to slot first"),
            "t2": dict(MAP_SLOT, label="Map T2 to slot first"),
            "t3": dict(MAP_SLOT, label="Map T3 to slot first"),
        },
    },
    "purge_full": {
        "title": "Purge box full check", "kinds": ["start"], "moves": False,
        "check": True, "status": "",
        "help": "Stops the print with \"empty the purge box\" when the purge "
                "counted since it was last emptied is over the limit. Each "
                "finished print adds its estimated purge at the box; "
                "KILN_SEQ_PURGE_EMPTIED (or Reset on the page's Settings) "
                "starts the count again",
        "params": {
            "limit": {"type": "int", "default": 2000, "min": 100,
                      "max": 20000, "label": "Limit (mm of filament)"},
        },
    },
    "z_nudge": {
        "title": "First-layer Z nudge", "kinds": ["start"], "moves": True,
        "status": "",
        "help": "After the Z check or mesh: moves the Z offset by this much "
                "for this print only (_SET_GCODE_OFFSET Z_ADJUST=), never "
                "saved; the print end puts the saved offset back. Negative "
                "brings the nozzle closer to the bed",
        "params": {
            "mm": {"type": "float", "default": 0.0, "min": -0.2, "max": 0.2,
                   "label": "Z (mm, -0.20 to 0.20)"},
        },
    },
    "guard_off": {
        "title": "Nozzle guard off (this file)", "kinds": ["start"],
        "moves": False, "status": "", "file_only": True,
        "help": "This file's print starts without arming the nozzle guard "
                "(NOZZLE_GUARD ARM=1 is left out): nothing pauses it when "
                "the nozzle hits the print. Only in a file's own sequence",
        "params": {},
    },
    "shake": {
        "title": "Shake out the purge box", "kinds": ["start", "end"],
        "moves": True, "box": True, "status": "",
        "help": "To the box's X at its front, then into the box and back "
                "as the colour change's wipes do (Y 220 + the box offset at "
                "F12000, into the box at F3000), so the purge falls out",
        "params": {
            "times": {"type": "int", "default": 3, "min": 1, "max": 10,
                      "label": "Times"},
        },
    },
    "light": {
        "title": "Chamber light", "kinds": ["start", "end"], "moves": False,
        "status": "",
        "help": "SET_LED LED=chamber_led WHITE=; nothing on a printer "
                "without the chamber light",
        "params": {
            "brightness": {"type": "int", "default": 100, "min": 0,
                           "max": 100, "label": "Brightness (%)"},
        },
    },
    "sound": {
        "title": "Sound", "kinds": ["start", "end"], "moves": False,
        "status": "",
        "help": "A beep (M300) or one of Kiln's event sounds (PLAY_SOUND "
                "EVENT=); nothing without the speaker module",
        "params": {
            "sound": {"type": "choice", "default": "beep",
                      "choices": ["beep", "start", "complete", "error",
                                  "cancelled", "paused", "refill"],
                      "label": "Sound"},
        },
    },
    "aux_fan": {
        "title": "Aux / exhaust fan", "kinds": ["start", "end"],
        "moves": False, "status": "",
        "help": "M106 P2: the aux fan of the aux-fan plugin (fan_generic "
                "chamber_fan), set and left at this speed; add a Wait for a "
                "time. Nothing without that fan",
        "params": {
            "speed": {"type": "int", "default": 100, "min": 0, "max": 100,
                      "label": "Speed (%)"},
        },
    },
    "dwell": {
        "title": "Wait", "kinds": ["start", "end"], "moves": False,
        "status": "", "help": "Do nothing for a while",
        "params": {
            "seconds": {"type": "int", "default": 10, "min": 1, "max": 900,
                        "label": "Seconds"},
        },
    },
    "custom": {
        "title": "Custom G-code", "kinds": ["start", "end"], "advanced": True,
        "moves": True, "extrudes": True, "status": "",
        "help": "Your own commands, one per line. Not checked beyond the basics: "
                "it counts as a move and an extrusion",
        "params": {
            "gcode": {"type": "gcode", "default": "", "label": "G-code"},
        },
    },
    # Colour change during the print (T0-T3)
    "ifs_swap": {
        "title": "IFS colour change", "kinds": ["swap"], "moves": True,
        "extrudes": True, "ifs": True, "status": "",
        "help": "Cut, unload, load the next slot, purge at the box, back to the print",
        "params": {
            "flush": {"type": "int_or_auto", "default": "auto", "min": 0,
                      "max": 800, "label": "Flush per round (mm, auto: tuned or 90)"},
            "rounds": {"type": "choice", "choices": ["auto", 1, 2, 3],
                       "default": "auto", "label": "Purge rounds",
                       "help": "auto: 2 when the colours are far apart, else 1"},
            "purge": {"type": "choice", "choices": ["auto", "purge", "prime"],
                      "default": "auto", "label": "At the box",
                      "help": "auto: prime only when the slicer purges (prime tower)"},
            "temp": {"type": "int_or_auto", "default": "auto", "min": 170,
                     "max": 300, "label": "Nozzle (C, auto: the IFS's)",
                     "help": "IFS_SWAP TEMP=: the nozzle for the change, "
                             "the print's put back after. Refused below the "
                             "lowest extrusion temperature of the file's "
                             "materials; at a change whose slot's material "
                             "needs more, the change runs at the IFS's own "
                             "temperature, with a console line"},
        },
    },
    # Print end
    "park_end": {
        "title": "Retract, lift and park", "kinds": ["end"], "moves": True,
        "status": "",
        "help": "Retract 2 mm, lower the bed (never past the bottom switch), "
                "then the head to its park spot",
        "params": {
            "lower": {"type": "choice", "choices": ["by_lift", "to_bottom"],
                      "default": "by_lift", "label": "Lower the bed",
                      "help": "to bottom: the bed goes all the way down "
                              "at 20 mm/s, as fast as Z homing, and stops 1 mm short of the "
                              "bottom Z switch (stepper_z position_endstop), "
                              "with room left for your Z offset and the bed "
                              "mesh. It isn't G28 Z: the printer is still "
                              "homed at the end of a print, and homing "
                              "would make moves of its own"},
            "lift": {"type": "float", "default": 10.0, "min": 0.0,
                     "max": 50.0, "label": "Bed down (mm)"},
            "where": {"type": "choice", "choices": ["position", "purge_box"],
                      "default": "position", "label": "Park at",
                      "help": "purge box: into Kiln's purge box at the back "
                              "(the spot TRASH_OFFSET set), as Kiln's "
                              "_PURGE_BOX moves; Park X/Y are used only on a "
                              "system without Kiln's purge box macros"},
            "x": {"type": "float", "default": 107.5, "min": 0.0,
                  "max": 220.0, "label": "Park X"},
            "y": {"type": "float", "default": 215.0, "min": 0.0,
                  "max": 220.0, "label": "Park Y"},
        },
    },
    "heaters_off": {
        "title": "Heaters off", "kinds": ["end"], "moves": False,
        "status": "", "help": "Nozzle and/or bed heater off",
        "params": {
            "which": {"type": "choice", "choices": ["both", "nozzle", "bed"],
                      "default": "both", "label": "Heaters"},
        },
    },
    "fan_off": {
        "title": "Part fan off", "kinds": ["end"], "moves": False,
        "status": "", "help": "M106 S0", "params": {},
    },
    "motors_off": {
        "title": "Motors off", "kinds": ["end"], "moves": False,
        "status": "", "help": "X, Y and the extruder (the bed stays held)",
        "params": {},
    },
    "brush_end": {
        "title": "Brush the nozzle (hot)", "kinds": ["end"], "moves": True,
        "box": True, "hot": True, "status": "",
        "help": "While the nozzle is still hot, after the park has lowered "
                "the bed: Kiln's _NOZZLE_BRUSH, into the box along Y and out "
                "along Y first",
        "params": {
            "passes": dict(PASSES),
        },
    },
    "unload": {
        "title": "Unload the filament", "kinds": ["end"], "moves": True,
        "extrudes": True, "box": True, "hot": True, "status": "",
        "help": "IFS_UNLOAD while the nozzle is hot, after the park has "
                "lowered the bed (the cut goes to the front of the bed). "
                "Skipped when another plugin drives the IFS (Happy Hare, "
                "AFC, bambufy-compat's tool changes). A failed unload "
                "switches the heaters and the part fan off",
        "params": {},
    },
    "cool_bed": {
        "title": "Cool the bed for part removal", "kinds": ["end"],
        "moves": False, "status": "",
        "help": "Bed off, part fan on, wait until the bed is at most the "
                "temperature (a cancel ends the wait), at most the minutes; "
                "then the fan off and a beep",
        "params": {
            "temp": {"type": "int", "default": 35, "min": 20, "max": 60,
                     "label": "Until the bed is at most (C)"},
            "minutes": {"type": "int", "default": 20, "min": 1, "max": 60,
                        "label": "At most (min)"},
            "fan": {"type": "choice", "choices": ["on", "off"],
                    "default": "on", "label": "Part fan"},
            "beep": {"type": "choice", "choices": ["on", "off"],
                     "default": "on", "label": "Beep when done"},
        },
    },
    "notify": {
        "title": "Notify", "kinds": ["end"], "moves": False, "status": "",
        "help": "NOTIFY MSG= of the notify plugin, and a camera picture with "
                "the macro pack's KILN_CAMERA_SNAPSHOT; each only when that "
                "plugin is on",
        "params": {
            "message": {"type": "text", "default": "Print finished",
                        "label": "Message"},
            "file": {"type": "choice", "choices": ["yes", "no"],
                     "default": "yes", "label": "Add the file name"},
            "photo": {"type": "choice", "choices": ["default", "yes", "no"],
                      "default": "default", "label": "Photo with it",
                      "help": "default: the notify plugin's setting"},
            "snapshot": {"type": "choice", "choices": ["no", "yes"],
                         "default": "no",
                         "label": "Save a camera picture (macro pack)"},
        },
    },
}


class SequenceError(ValueError):
    pass


def block(type_, when="always", status=None, **params):
    b = {"type": type_, "when": when, "params": params}
    if status is not None:
        b["status"] = status
    return b


def default_settings():
    return {k: v["default"] for k, v in SETTINGS.items()}


def kiln_default(kind):
    """Kiln's sequence as shipped (start: v1.2's print_start.cfg, in the
    same order; end: ad5x.cfg's PRINT_END; swap: ifs.cfg's T0-T3)."""
    if kind == "start":
        blocks = [
            block("heat", heater="bed", target="print", wait="none"),
            block("heat", heater="nozzle", target="standby", wait="none"),
            block("home"),
            block("park_box", status="Heating bed and nozzle", z=5.0),
            block("heat", "change", heater="nozzle", target="print",
                  wait="settle"),
            block("swap", "change", flush="auto"),
            block("heat", "change", status="Heating bed and nozzle",
                  heater="nozzle", target="standby", wait="cool",
                  wait_temp="brush", fan="on"),
            block("heat", "no_change", heater="nozzle", target="standby",
                  wait="settle", fan="if_hot"),
            block("brush"),
            block("park_box", z=5.0),
            block("heat", heater="bed", target="print", wait="reach"),
            block("soak", mode="time", seconds="auto", per_degree=3.0,
                  max=600, points=1),
            block("heat", heater="nozzle", target="standby", wait="settle",
                  fan="if_change"),
            block("mesh", mode="auto"),
            block("park_box", status="Heating to print temperature", z=5.0),
            block("heat", heater="bed", target="print", wait="none"),
            block("heat", heater="nozzle", target="print", wait="settle"),
            block("heat", heater="bed", target="print", wait="reach"),
            block("prime_line"),
        ]
        return {"kind": "start", "settings": default_settings(),
                "blocks": normalize_blocks(blocks, "start"),
                "live": list(LIVE_VARS)}
    if kind == "end":
        blocks = [block("park_end"), block("heaters_off"), block("fan_off"),
                  block("motors_off")]
        return {"kind": "end", "settings": {},
                "blocks": normalize_blocks(blocks, "end")}
    if kind == "swap":
        return {"kind": "swap", "settings": {},
                "blocks": normalize_blocks([block("ifs_swap")], "swap")}
    raise SequenceError("unknown kind %r" % (kind,))


def kiln_default_set():
    return {k: kiln_default(k) for k in KINDS}


def _num(v, what, integer=False):
    if isinstance(v, bool):
        raise SequenceError("%s: a number, not %r" % (what, v))
    if isinstance(v, (int, float)):
        n = v
    elif isinstance(v, str) and v.strip():
        try:
            n = float(v.strip())
        except ValueError:
            raise SequenceError("%s: %r is not a number" % (what, v))
    else:
        raise SequenceError("%s: a number is needed" % (what,))
    if n != n or n in (float("inf"), float("-inf")):
        raise SequenceError("%s: %r is not a number" % (what, v))
    if integer:
        if float(n) != int(n):
            raise SequenceError("%s: a whole number is needed" % (what,))
        return int(n)
    return float(n)


def check_value(spec, v, what, limits=None):
    """One setting's value, checked and in its stored form."""
    t = spec["type"]
    if t == "choice":
        for c in spec["choices"]:
            if v == c or (isinstance(c, int) and not isinstance(v, bool)
                          and str(v) == str(c)):
                return c
        raise SequenceError("%s: %r is not one of %s" % (
            what, v, ", ".join(str(c) for c in spec["choices"])))
    if t in ("int", "float"):
        n = _num(v, what, integer=(t == "int"))
        if n < spec["min"] or n > spec["max"]:
            raise SequenceError("%s: %s is outside %s-%s" % (
                what, n, spec["min"], spec["max"]))
        return n
    if t in ("int_or_auto", "float_or_auto"):
        if v == "auto" or v is None or v == "":
            return "auto"
        n = _num(v, what, integer=(t == "int_or_auto"))
        if n < spec["min"] or n > spec["max"]:
            raise SequenceError("%s: %s is outside %s-%s" % (
                what, n, spec["min"], spec["max"]))
        return n
    if t == "text":
        return check_text(v, what)
    if t == "temp":
        if isinstance(v, str) and v in spec["words"]:
            return v
        n = _num(v, what, integer=True)
        top = (limits or DEFAULT_LIMITS)["nozzle_max"]
        if n < 0 or n > top:
            raise SequenceError("%s: %s C is outside 0-%d" % (what, n, top))
        return n
    if t == "gcode":
        return check_custom_gcode(v, what)
    raise SequenceError("%s: unknown setting type" % (what,))


# Commands a custom block may not use: they restart Klipper, change the
# config or the print, or would leave the print start in a state the rules
# can't follow.
CUSTOM_REFUSED = {
    "RESTART", "FIRMWARE_RESTART", "SAVE_CONFIG", "SHUTDOWN", "M112",
    "PRINT_START", "START_PRINT", "PRINT_END", "CANCEL_PRINT", "SDCARD_PRINT_FILE",
    "SDCARD_RESET_FILE", "ENABLE_PLUGIN", "DISABLE_PLUGIN", "INSTALL_PLUGIN",
    "REMOVE_PLUGIN", "UPDATE_PLUGIN", "SAVE_VARIABLE", "SET_KINEMATIC_POSITION",
    "G92", "M84", "M18", "SET_STEPPER_ENABLE", "PAUSE", "RESUME",
}


def check_custom_gcode(v, what):
    if not isinstance(v, str):
        raise SequenceError("%s: text is needed" % (what,))
    lines = [ln.strip() for ln in v.replace("\r", "").split("\n")]
    lines = [ln for ln in lines if ln]
    if not lines:
        raise SequenceError("%s: no commands" % (what,))
    if len(lines) > MAX_CUSTOM_LINES:
        raise SequenceError("%s: at most %d lines" % (what, MAX_CUSTOM_LINES))
    for ln in lines:
        if len(ln) > MAX_CUSTOM_LINE:
            raise SequenceError("%s: a line is longer than %d characters" % (
                what, MAX_CUSTOM_LINE))
        # Plain G-code only: no templates, comments or config syntax, which
        # would change the generated macro around it
        for bad in ("{", "}", "%", "#", ";", "[", "]", "\\", '"'):
            if bad in ln:
                raise SequenceError(
                    "%s: %r: %r isn't allowed here (plain commands only)" % (
                        what, ln, bad))
        word = ln.split()[0]
        if not all(c.isalnum() or c in "_." for c in word) or \
                not (word[0].isalpha() or word[0] == "_"):
            raise SequenceError("%s: %r is not a command" % (what, ln))
        if word.upper() in CUSTOM_REFUSED:
            raise SequenceError("%s: %s isn't allowed in a custom block" % (
                what, word.upper()))
        if any(ord(c) < 32 or ord(c) > 126 for c in ln):
            raise SequenceError("%s: %r: plain ASCII only" % (what, ln))
    return "\n".join(lines)


STATUS_MAX = 60


def check_text(v, what):
    """A short text that goes into a G-code line in double quotes (a
    notification): printable ASCII, nothing that ends the quotes, starts a
    comment or a template."""
    if not isinstance(v, str):
        raise SequenceError("%s: text is needed" % (what,))
    v = v.strip()
    if not v:
        raise SequenceError("%s: no text" % (what,))
    if len(v) > TEXT_MAX:
        raise SequenceError("%s: at most %d characters" % (what, TEXT_MAX))
    for bad in ('"', "'", "{", "}", "%", "#", ";", "\\"):
        if bad in v:
            raise SequenceError("%s: %r isn't allowed" % (what, bad))
    if any(ord(c) < 32 or ord(c) > 126 for c in v):
        raise SequenceError("%s: plain ASCII only" % (what,))
    return v


def check_status(v, what):
    if not isinstance(v, str):
        raise SequenceError("%s: text is needed" % (what,))
    v = v.strip()
    if len(v) > STATUS_MAX:
        raise SequenceError("%s: at most %d characters" % (what, STATUS_MAX))
    for bad in ('"', "{", "}", "%", "#", ";", "\\", "\n"):
        if bad in v:
            raise SequenceError("%s: %r isn't allowed" % (what, bad))
    if "print start" in v.lower():
        # HelixScreen takes that for the print starting
        raise SequenceError("%s: \"Print start\" can't be a step text" % (what,))
    return v


def normalize_blocks(blocks, kind, limits=None, advanced=True):
    if not isinstance(blocks, list):
        raise SequenceError("blocks: a list is needed")
    if len(blocks) > MAX_BLOCKS:
        raise SequenceError("at most %d blocks" % (MAX_BLOCKS,))
    out = []
    for i, b in enumerate(blocks):
        where = "block %d" % (i + 1,)
        if not isinstance(b, dict):
            raise SequenceError("%s: not a block" % (where,))
        t = b.get("type")
        cat = CATALOG.get(t)
        if cat is None:
            raise SequenceError("%s: unknown block %r" % (where, t))
        where = "block %d (%s)" % (i + 1, cat["title"])
        if kind not in cat["kinds"]:
            raise SequenceError("%s: not available in the %s sequence" % (
                where, kind))
        if cat.get("advanced") and not advanced:
            raise SequenceError("%s: needs the advanced switch" % (where,))
        when = b.get("when", "always")
        if when not in WHEN or (kind != "start" and when != "always"):
            raise SequenceError("%s: when=%r" % (where, when))
        if cat.get("file_only") and when != "always":
            raise SequenceError("%s: runs always (it is for the whole "
                                "print)" % (where,))
        params = b.get("params") or {}
        if not isinstance(params, dict):
            raise SequenceError("%s: params" % (where,))
        unknown = set(params) - set(cat["params"])
        if unknown:
            raise SequenceError("%s: unknown setting %s" % (
                where, ", ".join(sorted(unknown))))
        clean = {}
        for name, spec in cat["params"].items():
            v = params.get(name, spec["default"])
            clean[name] = check_value(spec, v, "%s %s" % (
                where, spec.get("label", name)), limits)
        nb = {"type": t, "when": when, "params": clean}
        if "status" in b and b["status"] is not None:
            nb["status"] = check_status(b["status"], where + " step text")
        out.append(nb)
    return out


def normalize_settings(settings, kind):
    if kind != "start":
        return {}
    settings = settings or {}
    if not isinstance(settings, dict):
        raise SequenceError("settings: not a dict")
    unknown = set(settings) - set(SETTINGS)
    if unknown:
        raise SequenceError("unknown setting %s" % ", ".join(sorted(unknown)))
    out = {}
    for k, spec in SETTINGS.items():
        out[k] = check_value(spec, settings.get(k, spec["default"]),
                             spec["label"])
    return out


def normalize(seq, kind=None, limits=None, advanced=True):
    """A sequence from the page or the store, checked value by value (the
    safety rules are in safety.py). Raises SequenceError."""
    if not isinstance(seq, dict):
        raise SequenceError("not a sequence")
    kind = kind or seq.get("kind")
    if kind not in KINDS:
        raise SequenceError("unknown sequence kind %r" % (kind,))
    out = {"kind": kind,
           "settings": normalize_settings(seq.get("settings"), kind),
           "blocks": normalize_blocks(seq.get("blocks"), kind, limits,
                                      advanced)}
    if kind == "start":
        out["live"] = normalize_live(seq.get("live"))
    if kind == "swap":
        n = sum(1 for b in out["blocks"] if b["type"] == "ifs_swap")
        if n != 1 or len(out["blocks"]) != 1:
            raise SequenceError("the colour change is one IFS colour change block")
    return out


def normalize_live(live):
    """The live names of a start, in LIVE_VARS order (none: all frozen,
    as a start saved before v0.2 has them)."""
    if live is None:
        return []
    if not isinstance(live, list) or not all(
            isinstance(x, str) for x in live):
        raise SequenceError("live: a list of variable names")
    unknown = set(live) - set(LIVE_VARS)
    if unknown:
        raise SequenceError("live: unknown %s" % ", ".join(sorted(unknown)))
    return [v for v in LIVE_VARS if v in live]


def live_spec(name):
    """The value spec of a live variable (a setting's or a block param's)."""
    if name in SETTINGS:
        return SETTINGS[name]
    for (t, p), v in LIVE_PARAMS.items():
        if v == name:
            return CATALOG[t]["params"][p]
    raise KeyError(name)


def live_values(variables):
    """Kiln's PRINT_START variables as the live values ({name: value},
    each checked against its range), or None when one is missing or out
    of range: then nothing follows them."""
    if not isinstance(variables, dict):
        return None
    out = {}
    for name in LIVE_VARS:
        if name not in variables:
            return None
        v = variables[name]
        if name == "soak_mode" and isinstance(v, str):
            v = v.strip().lower()
        try:
            out[name] = check_value(live_spec(name), v, name)
        except SequenceError:
            return None
    return out


def apply_live(seq, values):
    """A start with its live names set to these values (what the printer
    runs once they are confirmed)."""
    seq = copy.deepcopy(seq)
    live = set(seq.get("live") or [])
    if not values or not live:
        return seq
    for name in live:
        if name in seq.get("settings", {}):
            seq["settings"][name] = values[name]
    for b in seq["blocks"]:
        for p in b["params"]:
            name = LIVE_PARAMS.get((b["type"], p))
            if name in live:
                b["params"][p] = values[name]
    return seq


def catalog_for_ui():
    """The catalog and settings as the page needs them (JSON-safe)."""
    return {"blocks": copy.deepcopy(CATALOG), "settings": copy.deepcopy(SETTINGS),
            "when": list(WHEN), "kinds": list(KINDS),
            "live_params": {"%s.%s" % k: v for k, v in LIVE_PARAMS.items()}}
