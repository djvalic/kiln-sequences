# kiln-sequences: block times learned on this printer.
#
# The generated macros mark each block (generate.py, _KILN_SEQ_MARK): when
# a block starts, one entry is added to that macro's variable "log":
#   [block, t, code, a, z, w]
#   block  the block's index in the start (0-98), 99 = the start is done;
#          100 + index in the end, 199 = the end is done; -1 = a start
#          began (code = which sequence: 0 the default, n a file's own)
#   t      print_stats.total_duration when the block started (seconds)
#   code   the block type (CODES)
#   a z w  the values its key needs (heat: the heater's temperature when
#          the block started, the temperature waited for, the wait kind;
#          park_end: w = park_end_way, 0 for the default way, which writes
#          no W=; the start entry -1: a = the macro's run counter)
# A block ends when the next entry starts, so block i lasted
# t[next] - t[i]. Entries are only written while a print runs; the
# backend reads the log when a print ends (completed, cancelled or
# failed) and clears it with CLEAR=<run> only if no new start began since
# (a quick next print keeps its first marks). Only completed prints count.
# A first-colour swap with nothing to change is not marked (generate.py),
# so it can't teach a colour change's time.
#
# Per key (block type and parameters, e.g. "heat|nozzle|settle|140|220",
# "soak|time|60|20") the last LEARN_WINDOW durations are kept; the
# estimate uses their median once there are LEARN_MIN_SAMPLES of them, the
# default model (estimate.py, constants.py) before that. At most
# LEARN_MAX_KEYS keys (the least recently updated is dropped first), so the
# file stays a few kilobytes. Stored as JSON in the plugin's folder in the
# config directory (kiln-sequences/learned.json), next to the sequences.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import json
import time

from . import constants as C
from .store import write_atomic

LEARN_VERSION = 1

# Block type codes in the marks. Append only: a code never changes meaning.
CODES = {
    "home": 1, "heat_bed": 2, "heat_nozzle": 3, "soak": 4, "park_box": 5,
    "purge_box": 6, "brush": 7, "swap": 8, "zcheck": 9, "mesh": 10,
    "prime_line": 11, "dwell": 12, "custom": 13,
    "park_end": 20, "heaters_off": 21, "fan_off": 22, "motors_off": 23,
    # v0.3.0
    "check_spools": 14, "z_nudge": 15, "shake": 16, "light": 17,
    "sound": 18, "aux_fan": 19, "brush_end": 24, "unload": 25,
    "cool_bed": 26, "notify": 27, "guard_off": 28, "purge_full": 29,
}
# Blocks that take no time of their own: marked, never learned
INSTANT = ("dwell", "custom", "check_spools", "z_nudge", "light", "sound",
           "aux_fan", "notify", "guard_off", "purge_full")
NAMES = {v: k for k, v in CODES.items()}
WAITS = ("none", "reach", "settle", "cool")
MESH_KINDS = ("centre", "full", "adaptive")
START_DONE = 99
END_BASE = 100
END_DONE = 199
MAX_LOG = 64


def block_code(b):
    """The mark code of a block (heat: by heater)."""
    t = b["type"]
    if t == "heat":
        return CODES["heat_" + b["params"]["heater"]]
    return CODES[t]


def park_end_way(p):
    """A park_end block's way as its mark's W: 0 bed LIFT mm down and the
    head to X/Y (as before v0.2.4, so those marks and the learned
    "park_end" key stay the same), +1 the bed to the bottom, +2 into the
    purge box. Params from a store saved before v0.2.4 have neither."""
    return ((1 if p.get("lower", "by_lift") == "to_bottom" else 0) +
            (2 if p.get("where", "position") == "purge_box" else 0))


def mark_args(b):
    """The extra values in a block's mark (_KILN_SEQ_MARK A= Z= W=) for
    the blocks whose time depends on their settings (key_for); "" for the
    rest and for a block at its default, so the marks of a sequence
    saved before v0.3.0 stay the same. heat, soak, swap, mesh, purge_box
    and park_end write theirs in generate.py."""
    t, p = b["type"], b["params"]
    if t in ("brush", "brush_end"):
        v = p.get("passes", "auto")
        return "" if v == "auto" else " W=%d" % int(v)
    if t == "prime_line":
        length = p.get("length", "auto")
        speed = p.get("speed", "auto")
        off = p.get("line", "on") == "off"
        if length == "auto" and speed == "auto" and not off:
            return ""
        return " A=%d Z=%d W=%d" % (0 if length == "auto" else length,
                                    0 if speed == "auto" else speed,
                                    1 if off else 0)
    if t == "shake":
        return " W=%d" % p["times"]
    if t == "cool_bed":
        return " H=heater_bed Z=%d" % p["temp"]
    return ""


def mark_values(b, bed=None):
    """(A, Z, W) as mark_args writes them for a block, for looking up its
    learned time before it runs (bed: the bed's temperature when a Cool
    the bed block starts, the print's bed temperature)."""
    t, p = b["type"], b["params"]
    if t in ("brush", "brush_end"):
        v = p.get("passes", "auto")
        return 0., 0., 0 if v == "auto" else int(v)
    if t == "prime_line":
        length, speed = p.get("length", "auto"), p.get("speed", "auto")
        return (0. if length == "auto" else float(length),
                0. if speed == "auto" else float(speed),
                1 if p.get("line", "on") == "off" else 0)
    if t == "shake":
        return 0., 0., int(p["times"])
    if t == "cool_bed":
        return float(bed or 0.), float(p["temp"]), 0
    if t == "park_end":
        return 0., 0., park_end_way(p)
    return 0., 0., 0


def step(v):
    s = C.LEARN_TEMP_STEP
    return int(round(float(v) / s) * s)


def key_for(code, a=0., z=0., w=0):
    """The learning key of one block run, or None for blocks whose time is
    exact (a wait of N seconds) or not ours (custom G-code)."""
    name = NAMES.get(int(code))
    if name is None or name in INSTANT:
        return None
    w = int(w)
    if name in ("heat_bed", "heat_nozzle"):
        if not 0 < w < len(WAITS):
            return None      # no wait: it takes no time of its own
        return "heat|%s|%s|%d|%d" % (name[5:], WAITS[w], step(a), step(z))
    if name == "soak":
        return "soak|%s|%d|%d" % ("probe" if w else "time", step(a), step(z))
    if name == "swap":
        return "swap|%s" % ("prime" if a else "purge")
    if name == "zcheck":
        return "probe|centre"
    if name == "mesh":
        k = int(a)
        return "probe|%s" % (MESH_KINDS[k] if 0 <= k < 3 else "full")
    if name == "purge_box":
        return "purge_box|%d|%d" % (round(float(a)), round(float(z)))
    if name in ("brush", "brush_end"):
        # Kiln's own number of passes (auto): the key as before v0.3.0
        return name if w <= 0 else "%s|%d" % (name, w)
    if name == "prime_line":
        if not (a or z or w):
            return name
        return "prime_line|%s|%d|%d" % ("off" if w else "on",
                                        round(float(a)), round(float(z)))
    if name == "shake":
        return "shake|%d" % w
    if name == "cool_bed":
        return "cool_bed|%d|%d" % (step(a), step(z))
    if name == "park_end" and 0 < w < 4:
        # Bed to the bottom takes far longer than 10 mm down: its own key
        return "park_end|%s|%s" % ("bottom" if w & 1 else "lift",
                                   "box" if w & 2 else "xy")
    return name


def durations(log):
    """[(key, seconds)] from a mark log (see the header). Entries before
    the last start (-1) are dropped; a block's end is the next entry of
    the same sequence (start or end)."""
    if not isinstance(log, list):
        return []
    rows = []
    for e in log[:MAX_LOG]:
        try:
            b, t, code, a, z, w = (float(x) for x in e[:6])
        except (TypeError, ValueError):
            continue
        rows.append((int(b), t, int(code), a, z, int(w)))
    last = max((i for i, r in enumerate(rows) if r[0] == -1), default=None)
    if last is not None:
        rows = rows[last + 1:]
    out = []
    for cur, nxt in zip(rows, rows[1:]):
        b = cur[0]
        same = (b < START_DONE and nxt[0] <= START_DONE) or (
            END_BASE <= b < END_DONE and END_BASE <= nxt[0] <= END_DONE)
        if not same:
            continue
        k = key_for(cur[2], cur[3], cur[4], cur[5])
        d = nxt[1] - cur[1]
        if k is None or not 0 < d <= C.LEARN_MAX_SECONDS:
            continue
        out.append((k, round(d, 1)))
    return out


def median(xs):
    s = sorted(xs)
    n = len(s)
    if not n:
        return None
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.


def empty():
    return {"version": LEARN_VERSION, "prints": 0, "keys": {}}


class Learned:
    """learned.json: {"version", "prints", "keys": {key: {"s": [seconds],
    "u": last update}}}."""

    def __init__(self, path=None):
        self.path = path
        self.data = empty()
        if path:
            self.load()

    def load(self):
        try:
            with open(self.path) as f:
                d = json.load(f)
            if not isinstance(d, dict) or d.get("version") != LEARN_VERSION \
                    or not isinstance(d.get("keys"), dict):
                raise ValueError("not a learned-times file")
        except (OSError, ValueError):
            self.data = empty()
            return
        keys = {}
        for k, v in d["keys"].items():
            s = v.get("s") if isinstance(v, dict) else None
            if not isinstance(k, str) or not isinstance(s, list):
                continue
            s = [float(x) for x in s if isinstance(x, (int, float)) and
                 not isinstance(x, bool) and 0 < x <= C.LEARN_MAX_SECONDS]
            if s:
                keys[k[:80]] = {"s": s[-C.LEARN_WINDOW:],
                                "u": float(v.get("u") or 0)}
        self.data = {"version": LEARN_VERSION,
                     "prints": int(d.get("prints") or 0), "keys": keys}
        self._bound()

    def save(self):
        if self.path:
            write_atomic(self.path, json.dumps(self.data, sort_keys=True) +
                         "\n")

    def _bound(self):
        keys = self.data["keys"]
        while len(keys) > C.LEARN_MAX_KEYS:
            del keys[min(keys, key=lambda k: keys[k]["u"])]

    def add(self, key, seconds, now=None):
        if key is None or isinstance(seconds, bool) or \
                not 0 < float(seconds) <= C.LEARN_MAX_SECONDS:
            return False
        now = time.time() if now is None else now
        e = self.data["keys"].setdefault(key, {"s": [], "u": now})
        e["s"] = (e["s"] + [round(float(seconds), 1)])[-C.LEARN_WINDOW:]
        e["u"] = now
        self._bound()
        return True

    def add_print(self, log, now=None):
        """One completed print's marks; the number of samples taken."""
        n = 0
        for k, d in durations(log):
            n += bool(self.add(k, d, now))
        if n:
            self.data["prints"] = int(self.data.get("prints", 0)) + 1
        return n

    def lookup(self, key):
        """(median seconds, samples) when learned enough, else (None, n)."""
        e = self.data["keys"].get(key) if key else None
        n = len(e["s"]) if e else 0
        if n >= C.LEARN_MIN_SAMPLES:
            return median(e["s"]), n
        return None, n

    def reset(self):
        self.data = empty()

    def summary(self):
        keys = self.data["keys"]
        return {"prints": int(self.data.get("prints", 0)),
                "keys": len(keys),
                "learned": sum(1 for e in keys.values()
                               if len(e["s"]) >= C.LEARN_MIN_SAMPLES),
                "min_samples": C.LEARN_MIN_SAMPLES}
