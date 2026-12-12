# kiln-sequences: the page's API as plain functions. The Moonraker
# component (moonraker/components/kiln_sequences.py) and the laptop dev
# server (tools/dev_server.py) both call these, with the printer's status
# (Klipper objects, as Moonraker's objects/query returns them) passed in.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import copy
import json
import os

from . import VERSION, blocks, current, estimate, gcodefile, generate
from . import ifslane, learn, navi, safety, store
from .blocks import KINDS, SequenceError

STATUS_OBJECTS = {
    "ifs": None, "ifs_materials": None, "ad5x_soak": None,
    "extruder": ["temperature", "target"],
    "heater_bed": ["temperature", "target"],
    "print_stats": ["state", "filename"], "save_variables": None,
    "idle_timeout": ["state"],
    "gcode_macro PRINT_START": None, "gcode_macro _KILN_SEQ_FILES":
    ["generation", "use_start", "use_swap", "use_end", "files", "ok"],
    "ad5x_nozzle": ["size"],
    # The plugin manager: printer.kiln_plugins (plugin API 1.20, the
    # AD5X has both names for one object, other printers only this one),
    # else printer.ad5x_plugins (before 1.20); device: API 1.22
    "kiln_plugins": ["ifs_owner", "api_version", "enabled", "host",
                     "device"],
    "ad5x_plugins": ["ifs_owner", "api_version", "enabled", "host",
                     "device"],
    "gcode_macro KILN_Z_MODE": ["mode", "source"],
    "gcode_macro _CHECK_Z_APPLY": ["apply_drift", "auto_max"],
    # Plugin API 1.19 (Kiln v1.2.2): the pause park's settings, for the
    # pause text (pause_text); not there before
    "gcode_macro _KILN_PAUSE_PARK": ["enable", "retract", "lift",
                                     "standby_temp", "standby_wait",
                                     "prime", "wipe"],
}

Z_MODES = ("mesh", "auto", "stock")
OS_RELEASE_PATH = "/usr/lib/os-release"


def plugins_status(status):
    """printer.kiln_plugins (plugin API 1.20), else printer.ad5x_plugins
    (the name before 1.20, which the AD5X keeps), {} when neither."""
    for name in ("kiln_plugins", "ad5x_plugins"):
        ap = status.get(name)
        if isinstance(ap, dict) and ap:
            return ap
    return {}


# AD5X only (docs/design.md, "Other printers"). The generated macros are
# the AD5X's: on a printer with a Z-min endstop or without stepper_z's
# position_endstop the print end's park fails before its "Heaters off",
# and the start's purge box, brush and IFS blocks are the AD5X's. Where
# Kiln OS says the printer is another one (plugin API 1.20/1.22, Kiln OS
# v1.3), the use switches count as off, sequences.cfg gets no macros and
# the page is read-only; sequences.json isn't touched. Unknown (an older
# Kiln OS, which only runs on the AD5X): the AD5X, as before.
AD5X_ID = "ad5x"
# What GET /machine/kiln_os/info's device.id comes from (kiln_os.py
# read_device): device.json's id, else os-release's VERSION_CODENAME
# (none, or "AD5X": the AD5X)
DEVICE_JSON = "/etc/kiln/device.json"
DEVICE_SOURCES = {"klipper": "as Klipper reports it",
                  "device.json": "as /etc/kiln/device.json says",
                  "os-release": "as /usr/lib/os-release says"}
OTHER_PRINTER_TEXT = (
    "Kiln Sequences is made for the Flashforge AD5X only, and this printer "
    "is %s (%s). Its macros could be unsafe here (its print end expects "
    "the AD5X's Z switch at the bottom), so none are installed: the "
    "printer runs Kiln's own print start, colour change and print end, "
    "and this page is read-only. Sequences saved on an AD5X are kept "
    "unchanged.")
OTHER_PRINTER_CFG = """\
# No macros: Kiln Sequences is made for the Flashforge AD5X only, and this
# printer is %(id)s (%(source)s). The saved sequences (sequences.json) are
# kept and not used; Kiln's own PRINT_START, PRINT_END and T0-T3 run.
"""


def os_device(device_json=DEVICE_JSON, os_release=OS_RELEASE_PATH):
    """(device id, source) the way Kiln's /machine/kiln_os/info finds it:
    device.json (schema 1 with an id and features), else os-release's
    VERSION_CODENAME lowercased, only from Kiln's own os-release (it has
    AD5X_PLUGIN_API: a laptop's Debian codename isn't a printer);
    (None, "") when neither says (a Kiln OS before devices: the AD5X)."""
    try:
        with open(device_json) as f:
            dev = json.load(f)
        if isinstance(dev, dict) and dev.get("schema") == 1 and \
                isinstance(dev.get("id"), str) and dev["id"] and \
                isinstance(dev.get("features"), dict):
            return dev["id"].strip().lower(), "device.json"
    except (OSError, ValueError):
        pass
    try:
        with open(os_release) as f:
            keys = dict(ln.split("=", 1) for ln in f.read().splitlines()
                        if "=" in ln)
    except (OSError, ValueError):
        keys = {}
    code = keys.get("VERSION_CODENAME", "").strip().strip('"\'').strip()
    if code and "AD5X_PLUGIN_API" in keys:
        return code.lower(), "os-release"
    return None, ""


def z_mode(status):
    """What the generated start does about Z before each print now, by the
    rule its prologue renders (generate.START_PROLOGUE, as Kiln's
    PRINT_START in plugin API 1.14): the kiln_z_mode saved with
    KILN_Z_MODE when this Kiln has KILN_Z_MODE, else mesh_every_print.
    probe: what a centre probe does with the drift (_CHECK_Z_APPLY MODE=
    auto or stock; "drift" / "stock" from apply_drift without a mode)."""
    psv = status.get("gcode_macro PRINT_START") or {}
    czs = status.get("gcode_macro _CHECK_Z_APPLY") or {}
    kiln = "gcode_macro KILN_Z_MODE" in status
    sv = ((status.get("save_variables") or {}).get("variables") or {})
    saved = str(sv.get("kiln_z_mode", "")).strip().lower() if kiln else ""
    known = saved in Z_MODES

    def num(v, default, cast):
        try:
            return cast(v)
        except (TypeError, ValueError):
            return default
    old_mesh = num(psv.get("mesh_every_print", 1), 1, int)
    drift = num(czs.get("apply_drift", 0), 0, int)
    auto_max = num(czs.get("auto_max", 0.3), 0.3, float)
    mode = saved if known else ("mesh" if old_mesh else "stock")
    if known:
        probe = "auto" if mode == "auto" else "stock"
        text = "Kiln's Z mode: %s (saved with KILN_Z_MODE)" % mode
    else:
        probe = "drift" if drift else "stock"
        text = ("Kiln's Z mode: %s (no mode saved: mesh_every_print %d%s)"
                % (mode, old_mesh, ", apply_drift 1" if drift else "")
                if kiln else
                "This Kiln has no KILN_Z_MODE (before plugin API 1.14): "
                "mesh_every_print %d%s decides (%s)" % (
                    old_mesh, ", apply_drift 1" if drift else "", mode))
    return {"mode": mode, "saved": known, "kiln": kiln, "probe": probe,
            "auto_max": auto_max,
            "adaptive": num(psv.get("adaptive_mesh", 1), 1, int),
            "text": text}

# A plugin with its own T0-T3 on Kiln's IFS (bambufy-compat: _NOPOOP lets
# the prime tower take the next change's purge, plugin.cfg's _NOPOOP_T).
# While it is enabled the colour change switch is refused and T0-T3 are
# never generated (maintainer, 2026-12-01).
TOOL_PLUGINS = ("bambufy-compat",)
CLASH_TEXT = (
    "%s is enabled: its own T0-T3 run every colour change (with _NOPOOP the "
    "prime tower takes the purge), so the colour change saved here can't be "
    "used. Disable %s (DISABLE_PLUGIN NAME=%s) to use yours.")
OWNER_TEXT = ("The %s plugin drives the IFS: its own T0-T3 run, not the "
              "colour change saved here.")
UNSURE_TEXT = ("Kiln Sequences couldn't confirm that no other plugin drives "
               "the IFS (Klipper didn't report its plugins), so T0-T3 aren't "
               "replaced yet.")

# Editing needs plugin API 1.13 (Kiln OS v1.2): the generated start calls
# Kiln's print start helpers (_PRINT_START_WAIT with MAXIMUM=, ...), which
# 1.13 makes public (docs/design.md, "Kiln side needed"). Below it the
# page shows the printer's sequences read-only.
EDIT_API = (1, 13)
OS_RELEASE = OS_RELEASE_PATH
READ_ONLY_TEXT = (
    "%s Editing needs plugin API 1.13 (Kiln OS v1.2), where the print start "
    "helpers the plugin calls are public. The page shows the printer's "
    "sequences read-only; nothing is saved or replaced.")
# Who said which version (the first sentence of READ_ONLY_TEXT). Klipper's
# word (printer.kiln_plugins, else printer.ad5x_plugins: plugins_status)
# wins over os-release's; from 1.13 Klipper also says which host runs
# (its host field, docs/kiln-host.md).
HOST_NAMES = {"klippy": "Python klippy",
              "kiln-host": "kiln-host (Kiln's Rust Klipper host)"}
API_FROM_HOST = "Klipper runs on %s, which reports plugin API %s."
API_FROM_KLIPPER = "This Kiln OS has plugin API %s (as Klipper reports it)."
API_FROM_OS = ("This Kiln OS has plugin API %s (/usr/lib/os-release; "
               "Klipper hasn't reported its own yet).")
API_UNKNOWN = ("This Kiln OS's plugin API is unknown: Klipper hasn't "
               "reported it and /usr/lib/os-release doesn't say.")
# kiln-host up to Kiln OS v1.2.0-rc2 reports 1.12 while the system (Python
# klippy, os-release) has 1.13; fixed in rc3.
HOST_BEHIND = (" This Kiln OS itself has %s (/usr/lib/os-release, what "
               "Python klippy reports): kiln-host before Kiln OS v1.2.0-rc3 "
               "reports a lower version by mistake. To edit, switch back to "
               "Python klippy (Kiln's docs/kiln-host.md) or update Kiln OS.")


def parse_api(v):
    try:
        major, minor = str(v).strip().strip('"').split(".")[:2]
        return int(major), int(minor)
    except (TypeError, ValueError):
        return None


def os_release_api(path=OS_RELEASE):
    """AD5X_PLUGIN_API from os-release (docs/plugin-api.md), or None."""
    try:
        with open(path) as f:
            for ln in f:
                if ln.startswith("AD5X_PLUGIN_API="):
                    return parse_api(ln.split("=", 1)[1])
    except OSError:
        pass
    return None


def is_printing(status):
    return (status.get("print_stats") or {}).get("state") in (
        "printing", "paused")


def is_busy(status):
    """Not idle: a print, or Klipper running G-code (idle_timeout)."""
    return is_printing(status) or (status.get("idle_timeout") or {}).get(
        "state") == "Printing"

# What a cancel does at each step of the start (Kiln v1.2: ad5x_soak notes
# the cancel at once; the start ends at the next _PRINT_START_CHECK).
CANCEL_AFTER = (
    "CANCEL_PRINT then switches the heaters and the part fan off, parks the "
    "head at the back with the bed 10 mm lower (never past the bottom), "
    "turns the X, Y and extruder motors off and resets the print's tool map.")
# Pause and resume (the "Cancel & pause" tab). Kiln OS v1.2.2 (plugin API
# 1.19, Discord report #9) parks a pause over the purge box and RESUME
# heats, primes, brushes and goes back (ad5x.cfg _KILN_PAUSE,
# _KILN_PAUSE_PARK, _KILN_RESUME); before, PAUSE was Klipper's and the head
# stayed where the print stopped. pause_text() picks the words by what the
# printer has: _KILN_PAUSE_PARK's variables (its enable is the owner's
# choice in local.cfg), else the plugin API, else words true for both.
PARK_API = (1, 19)
PAUSE_START = (
    "A pause asked for during the start takes effect when the whole start "
    "has run: Klipper pauses between G-code commands, and the start is one "
    "command (PRINT_START).")
PAUSE_SWAP = ("An IFS colour change that is running is finished before a "
              "pause or a cancel takes effect.")
PAUSE_NO_PARK = (
    "During the print, PAUSE stops where the head is: no park, heaters stay "
    "on (Kiln's PAUSE is Klipper's; zmod-compat adds the way back from the "
    "purge box after an M600). RESUME goes on from the same spot.")
PAUSE_PARK_OFF = (
    "During the print, PAUSE stops where the head is: this printer has the "
    "pause park switched off (_KILN_PAUSE_PARK enable: False in local.cfg). "
    "Heaters stay on, and RESUME goes on from the same spot.")
PAUSE_PARK_LATER = ("From Kiln OS v1.2.2 (plugin API 1.19) a pause parks the "
                    "head over the purge box instead.")
PAUSE_EITHER = (
    "During the print, PAUSE on Kiln OS v1.2.2 and later (plugin API 1.19) "
    "parks the head over the purge box, unless the park is switched off, "
    "and RESUME heats, primes and brushes the nozzle there before it goes "
    "back over the print. On older Kiln OS, PAUSE stops where the head is, "
    "with no park, and RESUME goes on from the same spot. Heaters stay on "
    "in both.")
# _KILN_PAUSE_PARK's defaults (ad5x.cfg, API 1.19), for a printer that
# reports 1.19 but whose macro variables weren't read
PAUSE_PARK_DEFAULTS = {"enable": True, "retract": 1.0, "lift": 5.0,
                       "standby_temp": 0, "standby_wait": 5, "prime": 1.0,
                       "wipe": True}


def _mm(v):
    """1.0 -> "1", 2.5 -> "2.5"."""
    return ("%.2f" % v).rstrip("0").rstrip(".")


def pause_park(status, api):
    """The pause park's settings when this printer's PAUSE parks
    (_KILN_PAUSE_PARK enable on), {"enable": False} when the owner switched
    it off, None when this Kiln has no park (API below 1.19), "unknown"
    when neither the macro nor the API was reported."""
    v = status.get("gcode_macro _KILN_PAUSE_PARK")
    if isinstance(v, dict) and v:
        out = dict(PAUSE_PARK_DEFAULTS)
        for k, d in PAUSE_PARK_DEFAULTS.items():
            if k not in v:
                continue
            try:
                out[k] = bool(v[k]) if isinstance(d, bool) else float(v[k])
            except (TypeError, ValueError):
                pass
        return out if out["enable"] else {"enable": False}
    if api is None:
        return "unknown"
    return dict(PAUSE_PARK_DEFAULTS) if api >= PARK_API else None


def pause_text(status, api):
    """The pause and resume paragraphs for this printer (state()["pause"])."""
    park = pause_park(status, api)
    if park == "unknown":
        mid = [PAUSE_EITHER]
    elif park is None:
        mid = [PAUSE_NO_PARK + " " + PAUSE_PARK_LATER]
    elif not park["enable"]:
        mid = [PAUSE_PARK_OFF]
    else:
        r, lift = max(0., min(park["retract"], 10.)), max(park["lift"], 0.)
        t, wait = park["standby_temp"], park["standby_wait"]
        p = ("During the print, PAUSE parks the head over the purge box, so "
             "the nozzle oozes into the box and not onto the print: ")
        if r > 0:
            p += "it retracts %s mm, " % _mm(r)
        p += ("the bed goes down %s mm (at least to Z5, never past the "
              "bottom), and the head goes into the box the safe way. "
              % _mm(lift))
        if t > 0 and wait > 0:
            p += ("Heaters stay on; after %s min paused the nozzle goes "
                  "down to %d C when that is below the print's "
                  "temperature. " % (_mm(wait), int(t)))
        else:
            p += "Heaters stay on. "
        p += ("Not homed, or the bed already at the bottom: the head stays "
              "where it is.")
        q = "RESUME heats the nozzle back when needed"
        pr = max(park["prime"], 0.)
        if r + pr > 0:
            q += ", primes %s mm at the box" % _mm(min(r + pr, 20.))
            if r > 0 and pr > 0:
                q += " (the retract back plus %s mm)" % _mm(pr)
        if park["wipe"]:
            q += ", brushes the nozzle"
        q += (" and travels back over the print still lifted, then lowers "
              "onto it and goes on from the same spot. zmod-compat's M600 "
              "pauses this way too. The settings are _KILN_PAUSE_PARK's "
              "variables (local.cfg).")
        mid = [p, q]
    return [PAUSE_START] + mid + [PAUSE_SWAP]


def limits_from(status):
    cfg = ((status.get("configfile") or {}).get("settings") or {})
    ext = cfg.get("extruder") or {}
    bed = cfg.get("heater_bed") or {}
    lim = dict(blocks.DEFAULT_LIMITS)
    if ext.get("max_temp") is not None:
        lim["nozzle_max"] = min(300.0, float(ext["max_temp"]))
    if ext.get("min_extrude_temp") is not None:
        lim["nozzle_min_extrude"] = float(ext["min_extrude_temp"])
    if bed.get("max_temp") is not None:
        lim["bed_max"] = float(bed["max_temp"])
    return lim


def first_change(file_info, status):
    """Would Kiln's start change the first colour for this file now?
    (print_start.cfg's rule.) None when it can't be known."""
    ifs = status.get("ifs")
    if not ifs or not file_info:
        return None
    tool = file_info.get("start_tool")
    if tool is None or tool < 0:
        return False
    chan = ifslane.tool_map(ifs).get(tool, tool + 1)
    have = int(ifs.get("channel") or 0)
    return have != chan or ifs.get("loaded_source") == "adopted"


def context(file_info, status, change=None):
    """The estimator's context for a file (or none: Kiln's usual values)."""
    fi = file_info or {}
    ifs = status.get("ifs") or {}
    sv = ((status.get("save_variables") or {}).get("variables") or {})
    psv = status.get("gcode_macro PRINT_START") or {}
    lane = ifslane.slots_from_status(ifs, status.get("ifs_materials"))
    tool = fi.get("start_tool")
    colors = fi.get("colors") or []
    dens = fi.get("densities") or []
    nozzle_ch = int(ifs.get("channel") or 0)
    if change is None:
        change = first_change(fi, status)
        if change is None:
            change = True
    pt = fi.get("prime_tower")
    if pt is None:
        mode = sv.get("use_trash_on_print", 1)
        slicer_purges = str(mode) in ("0", "2")
    else:
        slicer_purges = bool(pt)
    flush = sv.get("ifs_flush")
    try:
        flush = float(flush) if flush not in (None, "") else None
    except (TypeError, ValueError):
        flush = None
    size = (status.get("ad5x_nozzle") or {}).get("size")
    return {
        "nozzle": float(fi.get("nozzle") or 220.0),
        "bed": float(fi.get("bed") if fi.get("bed") is not None else 60.0),
        "change": bool(change),
        "slicer_purges": slicer_purges,
        "level": fi.get("level") if fi.get("level") is not None else
        (1 if z_mode(status)["mode"] == "mesh" else 0),
        "adaptive": fi.get("adaptive") if fi.get("adaptive") is not None
        else int(psv.get("adaptive_mesh", 1)),
        "calibration": (status.get("ad5x_soak") or {}).get("calibration"),
        "objects_bbox": fi.get("objects_bbox"),
        "first_color": colors[tool] if tool is not None and
        0 <= tool < len(colors) else None,
        "loaded_color": lane[nozzle_ch - 1]["color"]
        if 0 < nozzle_ch <= len(lane) else None,
        "tuned_flush": flush,
        "nozzle_size": size,
        "density": dens[tool] if tool is not None and
        0 <= tool < len(dens) else None,
        "nozzle_now": float((status.get("extruder") or {}).get(
            "temperature") or 25.0),
        "bed_now": float((status.get("heater_bed") or {}).get(
            "temperature") or 25.0),
    }


def cancel_points(seq):
    """Per start block: what a cancel there does (read-only on the page)."""
    out = []
    checks = []
    for i, b in enumerate(seq["blocks"]):
        t, p = b["type"], b["params"]
        has_check = t in ("home", "swap", "soak", "zcheck", "mesh",
                          "dwell") or (t == "heat" and p["wait"] != "none")
        checks.append(has_check)
    for i, b in enumerate(seq["blocks"]):
        t, p = b["type"], b["params"]
        if (t == "heat" and p["wait"] != "none") or t == "soak":
            txt = "The wait ends within a second."
        elif t in ("zcheck", "mesh"):
            txt = "The probing in progress is finished first, then the start ends."
        elif t == "swap":
            txt = "The colour change in progress is finished first, then the start ends."
        elif t == "home":
            txt = "Homing is finished first, then the start ends."
        else:
            nxt = next((j for j in range(i, len(checks)) if checks[j]), None)
            if nxt is None:
                txt = "The rest of the start runs (no later check), then the print is cancelled."
            elif nxt == i:
                txt = "This step finishes, then the start ends."
            else:
                txt = "The start goes on up to block %d (%s), then ends." % (
                    nxt + 1, blocks.CATALOG[seq["blocks"][nxt]["type"]]["title"])
        out.append(txt)
    return out


class Service:
    def __init__(self, config_dir, gcodes_dir, os_release=OS_RELEASE,
                 device_json=DEVICE_JSON):
        self.config_dir = config_dir
        self.gcodes_dir = gcodes_dir
        self.dir = os.path.join(config_dir, "kiln-sequences")
        self.store_path = os.path.join(self.dir, "sequences.json")
        self.cfg_path = os.path.join(self.dir, "sequences.cfg")
        self.learned_path = os.path.join(self.dir, "learned.json")
        self.data = store.load(self.store_path)
        self.learned = learn.Learned(self.learned_path)
        self._purge_start = None
        self.os_api = os_release_api(os_release)
        self.os_device = os_device(device_json, os_release)
        self._cache = {}
        self._seen_plugins = None
        self._seen_device = None

    # --- which printer ---------------------------------------------------
    def device(self, status):
        """{"id", "ad5x", "source"}: the printer as Klipper reports it
        (plugins_status device, API 1.22) and as Kiln OS's device files
        say (os_device: /machine/kiln_os/info's device.id). Any of them
        naming another printer than the AD5X decides (the safe side);
        nothing known: the AD5X (id None), as before Kiln OS knew
        devices."""
        dev = plugins_status(status).get("device")
        if isinstance(dev, dict):
            self._seen_device = dict(dev)
        else:
            # A write without Klipper's status (a file rename): its last
            # word
            dev = self._seen_device
        found = []
        if isinstance(dev, dict):
            did = str(dev.get("id") or "").strip().lower()
            if did:
                found.append((did, "klipper"))
            elif dev.get("ad5x") is False:
                found.append(("another printer", "klipper"))
        if self.os_device[0]:
            found.append(self.os_device)
        for did, src in found:
            if did != AD5X_ID:
                return {"id": did, "ad5x": False, "source": src}
        if found:
            return {"id": AD5X_ID, "ad5x": True, "source": found[0][1]}
        return {"id": None, "ad5x": True, "source": ""}

    def is_ad5x(self, status):
        return self.device(status)["ad5x"]

    def device_text(self, status):
        """Why the plugin does nothing here, "" on the AD5X."""
        d = self.device(status)
        if d["ad5x"]:
            return ""
        return OTHER_PRINTER_TEXT % (d["id"], DEVICE_SOURCES.get(
            d["source"], d["source"]))

    # --- plugin API ----------------------------------------------------
    def api(self, status):
        """The system's plugin API (printer.kiln_plugins, else
        printer.ad5x_plugins, else os-release) as (major, minor), or None
        when unknown."""
        v = parse_api(plugins_status(status).get("api_version"))
        return v or self.os_api

    def api_source(self, status):
        """Who reported api(): "klippy" / "kiln-host" (Klipper, with its
        host, 1.13 on), "klipper" (Klipper, no host field: before 1.13),
        "os-release", or "" when unknown."""
        ap = plugins_status(status)
        if parse_api(ap.get("api_version")):
            host = ap.get("host")
            return host if host in HOST_NAMES else "klipper"
        return "os-release" if self.os_api else ""

    def api_text(self, status):
        """One or two sentences: which version, and who reported it."""
        a, src = self.api(status), self.api_source(status)
        if not a:
            return API_UNKNOWN
        v = "%d.%d" % a
        if src in HOST_NAMES:
            t = API_FROM_HOST % (HOST_NAMES[src], v)
            if src == "kiln-host" and self.os_api and self.os_api > a:
                t += HOST_BEHIND % ("%d.%d" % self.os_api)
            return t
        if src == "klipper":
            return API_FROM_KLIPPER % v
        return API_FROM_OS % v

    def read_only(self, status):
        if not self.is_ad5x(status):
            return True
        a = self.api(status)
        return a is None or a < EDIT_API

    def read_only_reason(self, status):
        if not self.read_only(status):
            return ""
        return self.device_text(status) or \
            READ_ONLY_TEXT % self.api_text(status)

    def _use_for_cfg(self, status):
        """The use switches written into sequences.cfg: the store's, all
        off on a system known to be below API 1.13 or on another printer
        than the AD5X."""
        a = self.api(status)
        if (a is not None and a < EDIT_API) or not self.is_ad5x(status):
            return {k: False for k in KINDS}
        return store.uses(self.data)

    def uses(self, status):
        """The use switches as they work on this printer: the store's,
        all off on another printer than the AD5X (the store unchanged)."""
        if not self.is_ad5x(status):
            return {k: False for k in KINDS}
        return store.uses(self.data)

    # --- T0-T3: only when nothing else drives the tool changes -----------
    def _plugins(self, status):
        """printer.kiln_plugins (else printer.ad5x_plugins) as last
        reported (status, else the last one seen), or None when Klipper
        never reported it."""
        ap = plugins_status(status)
        if "ifs_owner" in ap:
            en = ap.get("enabled")
            self._seen_plugins = {
                "ifs_owner": ap.get("ifs_owner") or "",
                "enabled": list(en) if isinstance(en, list) else None}
        return self._seen_plugins

    def _cfg_enabled(self, name):
        """plugins.cfg enables it (for Klipper's next start); None when
        plugins.cfg can't be read."""
        try:
            return navi.plugin_enabled(self.config_dir, name)
        except OSError:
            return None

    def tool_clash(self, status):
        """The plugin with its own T0-T3 that is enabled (now in Klipper,
        or in plugins.cfg for the next start), or ""."""
        ap = self._plugins(status) or {}
        for n in TOOL_PLUGINS:
            if n in (ap.get("enabled") or []) or self._cfg_enabled(n):
                return n
        return ""

    def tools_blocked(self, status):
        """Why sequences.cfg leaves T0-T3 out, or "" when it may define
        them: only once Klipper has confirmed that no plugin drives the IFS
        and no plugin with its own T0-T3 is enabled (unsure: left out)."""
        clash = self.tool_clash(status)
        if clash:
            return CLASH_TEXT % (clash, clash, clash)
        ap = self._plugins(status)
        if ap is None:
            return UNSURE_TEXT
        if ap["enabled"] is None and any(
                self._cfg_enabled(n) is None for n in TOOL_PLUGINS):
            return UNSURE_TEXT      # neither Klipper nor plugins.cfg says
        if ap["ifs_owner"]:
            return OWNER_TEXT % ap["ifs_owner"]
        return ""

    def _generate(self, status):
        """sequences.cfg's text: the generated macros on the AD5X; on
        another printer the header and a note only (no macros)."""
        if not self.is_ad5x(status):
            d = self.device(status)
            head = generate.HEADER % {
                "version": VERSION, "gen": int(self.data.get("generation", 0))}
            return head + OTHER_PRINTER_CFG % {
                "id": d["id"],
                "source": DEVICE_SOURCES.get(d["source"], d["source"])}
        return generate.generate(self.data, use=self._use_for_cfg(status),
                                 with_tools=not self.tools_blocked(status))

    def _require_edit(self, status):
        if self.read_only(status):
            raise SequenceError(self.read_only_reason(status))

    # --- what the printer runs now --------------------------------------
    def current(self, status):
        cur = current.read(status, limits_from(status))
        for k in KINDS:
            if cur[k]["layout"] == "plugin":
                cur[k]["sequence"] = copy.deepcopy(
                    (self.data.get("default") or {}).get(k) or
                    blocks.kiln_default(k))
                cur[k]["note"] = ("The plugin's sequence is in use (its "
                                  "switch is on).")
        return cur

    # --- files -------------------------------------------------------
    def file_path(self, name):
        if not isinstance(name, str) or not name or name.startswith("/") \
                or ".." in name.split("/") or "\0" in name:
            raise SequenceError("not a file in gcodes: %r" % (name,))
        path = os.path.join(self.gcodes_dir, name)
        real = os.path.realpath(path)
        base = os.path.realpath(self.gcodes_dir)
        if not real.startswith(base + os.sep) or not os.path.isfile(real):
            raise SequenceError("no such file: %s" % (name,))
        return real

    def file_info(self, name, scan=True):
        path = self.file_path(name)
        st = os.stat(path)
        key = (name, st.st_size, st.st_mtime, scan)
        if key not in self._cache:
            if len(self._cache) > 20:
                self._cache.clear()
            self._cache[key] = gcodefile.parse(path, scan=scan)
        return copy.deepcopy(self._cache[key])

    def list_files(self, files):
        """files: [{"path", "size", "modified"}] (Moonraker's list)"""
        out = []
        for f in files:
            name = f.get("path") or f.get("filename")
            if not name or not name.lower().endswith((".gcode", ".gco", ".g")):
                continue
            st = "none"
            if name in (self.data.get("files") or {}):
                try:
                    st = store.file_status(self.data, name,
                                           self.file_info(name, scan=False))
                except (SequenceError, OSError):
                    st = "missing"
            out.append({"path": name, "size": f.get("size"),
                        "modified": f.get("modified"), "sequence": st})
        out.sort(key=lambda x: -(x.get("modified") or 0))
        saved = set(self.data.get("files") or {})
        listed = set(x["path"] for x in out)
        for name in sorted(saved - listed):
            out.append({"path": name, "size": None, "modified": None,
                        "sequence": "missing"})
        return out

    # --- state -------------------------------------------------------
    def state(self, status):
        cur = self.current(status)
        defaults, source = store.effective(self.data, None, cur)
        loaded = (status.get("gcode_macro _KILN_SEQ_FILES") or {}).get(
            "generation")
        ps = (status.get("print_stats") or {}).get("state", "")
        api = self.api(status)
        return {
            "version": VERSION,
            "catalog": blocks.catalog_for_ui(),
            "kiln_defaults": blocks.kiln_default_set(),
            "defaults": defaults, "default_source": source,
            "current": cur,
            "saved": {k: copy.deepcopy((self.data.get("default") or {}).get(
                k)) for k in KINDS},
            "use": self.uses(status),
            "saved_use": store.uses(self.data),
            "device": self.device(status),
            "read_only": self.read_only(status),
            "read_only_reason": self.read_only_reason(status),
            "api_version": "%d.%d" % api if api else None,
            "api_source": self.api_source(status),
            "edit_api": "%d.%d" % EDIT_API,
            "learned": self.learned.summary(),
            "busy": is_busy(status),
            "advanced": bool(self.data.get("advanced")),
            "generation": int(self.data.get("generation", 0)),
            "loaded_generation": loaded,
            "restart_needed": loaded is None or
            int(loaded) != int(self.data.get("generation", 0)),
            "printing": ps in ("printing", "paused"),
            "print_state": ps,
            "lane": ifslane.lane(None, status.get("ifs"),
                                 status.get("ifs_materials")),
            "has_ifs": bool(status.get("ifs")),
            "ifs_owner": plugins_status(status).get("ifs_owner") or "",
            "tool_clash": self.tool_clash(status),
            "tools_blocked": self.tools_blocked(status),
            "limits": limits_from(status),
            "z_mode": z_mode(status),
            "purge": {"mm": self.purge_count(status),
                      "limit": self.purge_limit()},
            # Plugin API 1.18 (Kiln v1.2.2): the brush's PASSES= and the
            # print end's motion reset; older: ignored (the page says so)
            "api_118": bool(api and api >= (1, 18)),
            "pause": pause_text(status, api),
            "cancel_after": CANCEL_AFTER,
            "notes": [self.data["broken"]] if self.data.get("broken") else [],
            "estimates_note": "Times and filament are estimates: the "
            "defaults were measured on one AD5X (constants.py); a block "
            "this printer has run in 3 or more completed prints uses its "
            "learned time",
        }

    def slots(self, info, status):
        return ifslane.start_materials(info, status.get("ifs"),
                                       status.get("ifs_materials"))

    def ctx(self, info, status, change=None):
        c = context(info, status, change)
        c["learned"] = self.learned
        return c

    def file(self, name, status):
        info = self.file_info(name)
        seqs, source = store.effective(self.data, name, self.current(status))
        change = first_change(info, status)
        ctx = self.ctx(info, status)
        return {
            "name": name, "info": info,
            "status": store.file_status(self.data, name, info),
            "sequences": seqs, "source": source,
            "runs": store.runs(self.data, name),
            "change": change,
            "slots": self.slots(info, status),
            "lane": ifslane.lane(info, status.get("ifs"),
                                 status.get("ifs_materials")),
            "print": estimate.estimate_print(seqs, info, ctx),
        }

    # --- checking ----------------------------------------------------
    def check(self, payload, status):
        """{kind, sequence, filename?, change?} -> issues + estimate."""
        kind = payload.get("kind")
        limits = limits_from(status)
        info = None
        if payload.get("filename"):
            info = self.file_info(payload["filename"])
        try:
            seq = blocks.normalize(payload.get("sequence"), kind, limits,
                                   advanced=bool(self.data.get("advanced")))
        except SequenceError as e:
            return {"ok": False, "issues": [{
                "level": "error", "rule": "value", "message": str(e),
                "block": None}], "sequence": None}
        issues = safety.check(seq, info, limits, self.slots(info, status))
        out = {"ok": not safety.errors(issues), "issues": issues,
               "sequence": seq}
        if kind == "start":
            ch = payload.get("change")
            ctx = self.ctx(info, status, None if ch is None else bool(ch))
            out["estimate"] = estimate.estimate_start(seq, ctx)
            out["change"] = ctx["change"]
            out["cancel"] = cancel_points(seq)
        elif kind == "end":
            out["estimate"] = estimate.estimate_end(seq, self.ctx(None,
                                                                  status))
        if info is not None:
            seqs, _ = store.effective(self.data, payload["filename"],
                                      self.current(status))
            seqs[kind] = seq
            out["print"] = estimate.estimate_print(
                seqs, info, self.ctx(info, status))
        return out

    def _require_ok(self, seq, kind, info, status):
        """The sequence normalized, or SequenceError with every error. A
        file's start is checked against the IFS slots now (the material in
        the nozzle sets the lowest extrusion temperature)."""
        limits = limits_from(status)
        seq = blocks.normalize(seq, kind, limits,
                               advanced=bool(self.data.get("advanced")))
        issues = safety.check(seq, info, limits, self.slots(info, status))
        errs = safety.errors(issues)
        if errs:
            raise SequenceError("Not saved: " + " ".join(
                e["message"] for e in errs))
        return seq

    # --- changes -----------------------------------------------------
    def save(self, payload, status):
        self._require_edit(status)
        kind = payload.get("kind")
        if kind not in KINDS:
            raise SequenceError("unknown kind")
        target = payload.get("target")
        if target == "default":
            # The default runs for any file: checked for a range of
            # temperatures and both first-colour paths
            seq = self._require_ok(payload.get("sequence"), kind, None,
                                   status)
            store.set_default(self.data, kind, seq, limits_from(status))
        elif target == "file":
            name = payload.get("filename")
            info = self.file_info(name)
            seq = self._require_ok(payload.get("sequence"), kind, info,
                                   status)
            store.set_file(self.data, name, info, kind, seq,
                           limits_from(status))
        else:
            raise SequenceError("target: default or file")
        return self.commit(status)

    def reset(self, payload, status):
        """Back to Kiln's default. Works in read-only mode too (it only
        takes saved sequences away)."""
        kind = payload.get("kind")
        target = payload.get("target")
        if target == "default":
            kinds = KINDS if kind in (None, "all") else [kind]
            for k in kinds:
                store.set_default(self.data, k, None)
        elif target == "file":
            name = payload.get("filename")
            if kind in (None, "all"):
                store.drop_file(self.data, name)
            else:
                store.set_file(self.data, name, None, kind, None)
        else:
            raise SequenceError("target: default or file")
        return self.commit(status)

    def settings(self, payload, status):
        """{"use": {kind: bool}, "advanced": bool}. A use switch turned on
        with no saved default saves the printer's current sequence as the
        default first (what runs stays what ran), which must pass the
        safety rules like any saved sequence. Turning on needs API 1.13;
        turning off always works."""
        if payload.get("use") is not None and not self.is_ad5x(status):
            # The switches count as off here; the saved ones stay as they
            # are for the AD5X
            raise SequenceError(self.device_text(status))
        if "advanced" in payload:
            if not isinstance(payload["advanced"], bool):
                raise SequenceError("advanced: true or false")
            self.data["advanced"] = payload["advanced"]
        use = payload.get("use")
        if use is not None:
            if not isinstance(use, dict) or set(use) - set(KINDS) or \
                    not all(isinstance(v, bool) for v in use.values()):
                raise SequenceError("use: {start|swap|end: true or false}")
            now = store.uses(self.data)
            if any(v and not now[k] for k, v in use.items()):
                self._require_edit(status)
            clash = self.tool_clash(status)
            if use.get("swap") and not now["swap"] and clash:
                raise SequenceError(CLASH_TEXT % (clash, clash, clash))
            cur = None
            for k, v in use.items():
                if v and not now[k] and not self.data["default"].get(k):
                    cur = cur or self.current(status)
                    c = cur[k]
                    seq = c["sequence"] if c["layout"] not in (
                        "other", "unknown", "plugin") else None
                    seq = seq or blocks.kiln_default(k)
                    try:
                        seq = self._require_ok(seq, k, None, status)
                    except SequenceError as e:
                        raise SequenceError(
                            "Can't use the printer's current %s as the "
                            "default: %s Save a sequence as the default "
                            "first." % (k, e))
                    store.set_default(self.data, k, seq, limits_from(status))
            self.data["use"] = dict(now, **use)
            if self.data["use"] != now:
                self.data["generation"] = int(
                    self.data.get("generation", 0)) + 1
        return self.commit(status)

    def commit(self, status):
        """Every saved sequence checked again, then the store and
        sequences.cfg written (the cfg first: a failure leaves both old).
        On another printer than the AD5X the cfg has no macros (_generate),
        so nothing is checked against its limits: a reset always works."""
        if self.is_ad5x(status):
            self.verify_all(status)
        store.write_atomic(self.cfg_path, self._generate(status))
        store.save(self.store_path, self.data)
        return {"generation": self.data["generation"],
                "restart_needed": True, "cfg": self.cfg_path}

    def verify_all(self, status):
        """The backend's own check of everything that goes into the cfg,
        so a hand-edited sequences.json can't bring in a sequence the page
        would have refused. A file's sequence is checked with the file's
        material as the floor, not the IFS slots: they change with every
        spool, and one file mapped to another slot today must not block
        saving others or a reset (rule 7). The slots are checked when that
        sequence is saved and when its print starts (print_start_check)."""
        limits = limits_from(status)
        for kind in KINDS:
            seq = self.data["default"].get(kind)
            if seq:
                seq = blocks.normalize(seq, kind, limits, advanced=True)
                errs = safety.errors(safety.check(seq, None, limits))
                if errs:
                    raise SequenceError("Default %s sequence: %s" % (
                        kind, errs[0]["message"]))
        for name, entry in (self.data.get("files") or {}).items():
            for kind, seq in (entry.get("sequences") or {}).items():
                seq = blocks.normalize(seq, kind, limits, advanced=True)
                try:
                    fi = self.file_info(name, scan=False)
                except (SequenceError, OSError):
                    # Gone from gcodes: kept, checked again when it is back
                    continue
                errs = safety.errors(safety.check(seq, fi, limits))
                if errs:
                    raise SequenceError("%s, %s sequence: %s" % (
                        name, kind, errs[0]["message"]))

    def ensure_cfg(self, status):
        """At start: write sequences.cfg when it is missing (Klipper then
        has KILN_SEQ_PRINT_START after its next restart). T0-T3 only when
        Klipper confirmed nothing else drives them (tools_blocked): at
        Moonraker's start it hasn't, so they are left out. The plugin's
        files that an older version wrote 0600 get 0644 first
        (store.make_readable)."""
        # Files an older version wrote 0600 (mkstemp) become readable
        store.make_readable(self.cfg_path, dir_too=True)
        store.make_readable(self.store_path)
        store.make_readable(self.learned_path)
        if not os.path.exists(self.cfg_path):
            store.write_atomic(self.cfg_path, self._generate(status))
            return True
        return False

    def refresh_cfg(self, status):
        """When Klipper is ready (and after a print that deferred it):
        sequences.cfg brought up to date with this version's generator,
        from the saved sequences (sequences.json) and Klipper's real
        status. Rewritten only when the text differs: an update of the
        plugin (its header names the version that wrote it), T0-T3 that no
        longer fit (bambufy-compat enabled since, the IFS owner changed,
        or now confirmed), or the use switches the plugin API allows. A
        new generation: the page asks for the restart that loads it.
        Nothing the user saved changes; every saved sequence is checked
        again (commit), a failure leaves both files as they were. Not from
        a store that couldn't be read (store.load's "broken").

        Never during a print, nor when the status doesn't say (the query
        failed): {"deferred": True}, the caller tries again later.
        Else {"written": bool, "tools": T0-T3 changed, "old": the version
        that wrote the file (None when not ours or missing), "version"}."""
        out = {"written": False, "tools": False, "deferred": False,
               "old": None, "version": VERSION}
        if "print_stats" not in status or is_printing(status):
            out["deferred"] = True
            return out
        if not self.is_ad5x(status):
            # Another printer: the macros come out of sequences.cfg (a
            # copied config, or Klipper's word came after Moonraker's
            # start). sequences.json and its generation are left alone.
            out["device"] = self.device(status)["id"]
            try:
                with open(self.cfg_path) as f:
                    have = f.read()
            except FileNotFoundError:
                have = None
            out["old"] = generate.header_version(have)
            want = self._generate(status)
            if have != want:
                store.write_atomic(self.cfg_path, want)
                out["written"] = True
            return out
        if self.data.get("broken"):
            # sequences.json couldn't be read (kept aside, Moonraker warns):
            # the last good sequences.cfg isn't replaced from an empty store
            return out
        try:
            with open(self.cfg_path) as f:
                have = f.read()
        except FileNotFoundError:
            have = None
        out["old"] = generate.header_version(have)
        want = self._generate(status)
        if have == want:
            return out
        tool = "\n[gcode_macro T0]\n"
        out["tools"] = have is not None and (tool in have) != (tool in want)
        gen = int(self.data.get("generation", 0))
        self.data["generation"] = gen + 1
        try:
            self.commit(status)
        except BaseException:
            self.data["generation"] = gen
            raise
        out["written"] = True
        return out

    def cfg_loaded(self, status):
        """Klipper runs the sequences.cfg last written: on the AD5X its
        _KILN_SEQ_FILES generation is the saved one; on another printer
        Klipper (its status read) has no _KILN_SEQ_FILES."""
        if not self.is_ad5x(status):
            return "print_stats" in status and \
                "gcode_macro _KILN_SEQ_FILES" not in status
        loaded = (status.get("gcode_macro _KILN_SEQ_FILES") or {}).get(
            "generation")
        try:
            return loaded is not None and int(loaded) == int(
                self.data.get("generation", 0))
        except (TypeError, ValueError):
            return False

    def refresh_tools(self, status):
        """refresh_cfg, True when sequences.cfg was rewritten."""
        return self.refresh_cfg(status)["written"]

    def map_tool_gcode(self, payload, status):
        ps = (status.get("print_stats") or {}).get("state", "")
        if ps in ("printing", "paused"):
            raise SequenceError("Not during a print: the tool map is for the next print")
        try:
            tool, slot = int(payload.get("tool")), int(payload.get("slot"))
        except (TypeError, ValueError):
            raise SequenceError("tool and slot: numbers")
        count = int((status.get("ifs") or {}).get("channel_count") or 4)
        if not 0 <= tool <= 3 or not 1 <= slot <= count:
            raise SequenceError("tool 0-3, slot 1-%d" % count)
        return "IFS_MAP_TOOL TOOL=%d SLOT=%d" % (tool, slot)

    def on_file_moved(self, old, new):
        if store.rename_file(self.data, old, new):
            self.commit({})
            return True
        return False

    # --- live start values ---------------------------------------------
    def _live_starts(self):
        """(name or None, start sequence) of every saved start that follows
        PRINT_START's variables (the default: Kiln's when none is saved)."""
        out = []
        d = self.data["default"].get("start") or blocks.kiln_default("start")
        if d.get("live"):
            out.append((None, d))
        for name, entry in sorted((self.data.get("files") or {}).items()):
            seq = (entry.get("sequences") or {}).get("start")
            if seq and seq.get("live"):
                out.append((name, seq))
        return out

    def live_check(self, status):
        """(values or None, problem text or ""): Kiln's PRINT_START
        variables now, when every start that follows them passes the rules
        with them (the default for a range of temperatures, a file's for
        its own material). Otherwise None: the starts use their saved
        values, which passed when they were saved."""
        values = blocks.live_values(status.get("gcode_macro PRINT_START"))
        if values is None:
            return None, ""
        limits = limits_from(status)
        for name, seq in self._live_starts():
            try:
                seq = blocks.apply_live(blocks.normalize(
                    seq, "start", limits, advanced=True), values)
                fi = self.file_info(name, scan=False) if name else None
            except (SequenceError, OSError):
                continue
            errs = safety.errors(safety.check(seq, fi, limits))
            if errs:
                return None, (
                    "Kiln Sequences: with PRINT_START's variables as they are "
                    "now, %s would break a safety rule (%s), so it runs with "
                    "the values it was saved with. Change the variables "
                    "back, or open it on the Kiln Sequences page and save "
                    "it again." % ("your default start" if name is None else
                                   "the start of " + name, errs[0]["message"]))
        return values, ""

    def live_gcode(self, status):
        """(command, problem): the confirmed live values for Klipper
        (_KILN_SEQ_FILES live, numbers only: soak_mode as 1 probe / 0
        time), [] when there are none to confirm; None when Klipper hasn't
        loaded the plugin's macros."""
        if not isinstance((status.get("gcode_macro _KILN_SEQ_FILES") or {})
                          .get("files"), dict) or not self.is_ad5x(status):
            return None, ""
        values, problem = self.live_check(status)
        nums = []
        if values:
            for name in blocks.LIVE_VARS:
                v = values[name]
                if name == "soak_mode":
                    v = 1 if v == "probe" else 0
                nums.append(generate._num(v))
        return ("SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=live "
                "VALUE=[%s]" % ",".join(nums)), problem

    # --- is a file what its sequence was saved for? ---------------------
    def _loaded_map(self, status):
        """The per-file map Klipper has loaded (_KILN_SEQ_FILES.files),
        else the store's (n numbered as generate.py does)."""
        reg = status.get("gcode_macro _KILN_SEQ_FILES") or {}
        files = reg.get("files")
        if isinstance(files, dict):
            return files
        out = {}
        for n, name in enumerate(sorted(self.data.get("files") or {}), 1):
            e = self.data["files"][name]
            out[name] = {"n": n, "fp": e.get("fingerprint", ""),
                         "size": e.get("size")}
        return out

    def file_check(self, name, rec):
        """"unchanged", "changed" or "missing" for one map entry."""
        try:
            path = self.file_path(name)
        except SequenceError:
            return "missing"
        try:
            fp = gcodefile.fingerprint(path)
        except OSError:
            return "missing"
        return "unchanged" if rec.get("fp") and fp == rec.get("fp") \
            else "changed"

    def verified(self, status):
        """The numbers of the loaded map's files that are unchanged since
        their sequences were saved (the dispatcher's ok)."""
        out = []
        for name, rec in self._loaded_map(status).items():
            if isinstance(rec, dict) and isinstance(rec.get("n"), int) and \
                    self.file_check(name, rec) == "unchanged":
                out.append(rec["n"])
        return sorted(out)

    def ok_gcode(self, status):
        """The command that tells Klipper which files are unchanged, or
        None when Klipper hasn't loaded the plugin's macros. Numbers only:
        nothing in it needs quoting."""
        if not isinstance((status.get("gcode_macro _KILN_SEQ_FILES") or {})
                          .get("files"), dict) or not self.is_ad5x(status):
            return None
        return "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok " \
            "VALUE=[%s]" % ",".join(str(n) for n in self.verified(status))

    def print_start_check(self, name, status):
        """At print start: {"status": "none" (no own sequence, or none in
        use) | "unchanged" | "changed" | "missing", "own": bool (its own
        sequence runs), "message": warning text or None}. A changed or
        missing file runs the default sequence; the message says so."""
        reg = status.get("gcode_macro _KILN_SEQ_FILES") or {}
        if isinstance(reg.get("files"), dict):
            in_use = any(reg.get("use_" + k) for k in KINDS)
        else:
            in_use = any(store.uses(self.data).values())
        rec = self._loaded_map(status).get(name or "")
        if not in_use or not isinstance(rec, dict):
            return {"status": "none", "own": False, "message": None}
        st = self.file_check(name, rec)
        if st == "unchanged":
            return {"status": st, "own": True, "message": None}
        why = "was changed (re-sliced or replaced)" if st == "changed" \
            else "can't be found in the G-code files"
        return {"status": st, "own": False, "message": (
            "Kiln Sequences: %s %s since its own sequence was saved: this "
            "print uses the default sequence. Open the file on the Kiln "
            "Sequences page and save its sequence again." % (name, why))}

    # --- learned times -------------------------------------------------
    @staticmethod
    def clear_gcode(mark):
        """The command that clears the mark log Moonraker just read
        (_KILN_SEQ_MARK log, run): only if no new start began since (run
        unchanged), so a quick next print keeps its first marks. A macro
        from before run existed gets the plain clear."""
        run = (mark or {}).get("run")
        if isinstance(run, int) and not isinstance(run, bool):
            return "_KILN_SEQ_MARK CLEAR=%d" % run
        return "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_MARK VARIABLE=log VALUE=[]"

    def on_print_done(self, log, completed):
        """A print ended: learn its block times when it completed."""
        n = self.learned.add_print(log) if completed else 0
        if n:
            self.learned.save()
        return n

    # --- the purge box's count (Purge box full check) -----------------
    PURGE_VAR = "kiln_seq_purge_mm"

    def purge_limit(self):
        """The lowest limit of any saved start's Purge box full check
        (the default's and every file's), None when none has one: then
        nothing is counted (no save variable written)."""
        seqs = [(self.data.get("default") or {}).get("start")]
        for e in (self.data.get("files") or {}).values():
            seqs.append((e.get("sequences") or {}).get("start"))
        lim = [b["params"]["limit"] for s in seqs if s
               for b in s.get("blocks") or [] if b["type"] == "purge_full"]
        return min(lim) if lim else None

    @classmethod
    def purge_count(cls, status):
        sv = (status.get("save_variables") or {}).get("variables") or {}
        try:
            return max(0., float(sv.get(cls.PURGE_VAR) or 0.))
        except (TypeError, ValueError):
            return 0.

    def purge_print_started(self, filename, status):
        """Note at the start whether the first colour changes (the nozzle's
        slot now), for the count at the end (it has changed by then)."""
        info = self.file_info(filename) if filename else None
        self._purge_start = (filename, first_change(info, status))

    def purge_count_gcode(self, filename, status, completed):
        """At a print's end: SAVE_VARIABLE with the count plus this print's
        estimated purge at the box (the start's Purge at the box blocks and
        first-colour load; a completed print's colour changes too). The
        prime line goes on the bed: not counted. None when no saved start
        has a Purge box full check. An estimate (estimate.py): with the
        first colour not known it counts a change, so it errs high."""
        if self.purge_limit() is None or not self.is_ad5x(status):
            self._purge_start = None
            return None
        info = self.file_info(filename) if filename else None
        change = None
        noted = self._purge_start
        if noted and noted[0] == filename:
            change = noted[1]
        self._purge_start = None
        seqs, _ = store.effective(self.data, filename, self.current(status))
        ctx = self.ctx(info, status, True if change is None else change)
        est = estimate.estimate_print(seqs, info, ctx)
        mm = sum(r["filament"] for r in est["start"]["blocks"]
                 if r["runs"] and r["type"] in ("purge_box", "swap"))
        if completed:
            mm += sum(c["filament"] for c in est["changes"])
        if mm <= 0:
            return None
        return "SAVE_VARIABLE VARIABLE=%s VALUE=%d" % (
            self.PURGE_VAR, round(self.purge_count(status) + mm))

    @classmethod
    def purge_reset_gcode(cls):
        return "SAVE_VARIABLE VARIABLE=%s VALUE=0" % cls.PURGE_VAR

    def reset_learned(self):
        self.learned.reset()
        self.learned.save()
        return self.learned.summary()
