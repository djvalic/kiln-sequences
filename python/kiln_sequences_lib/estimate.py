# kiln-sequences: time and filament estimates for each block and for a
# whole print (start, colour changes, end): the "overhead", what the print
# costs outside the model. A small model, its numbers in constants.py:
#
# - heaters move in a straight line toward their target at a fixed rate
#   (heating, cooling, cooling with the part fan), in the background while
#   other blocks run: the bed heats while the printer homes;
# - a wait lasts until its heater gets there;
# - the soak is ad5x_soak's own rule (the calibration's settle time for the
#   nearest temperature, else seconds per degree), less the time since the
#   bed reached its temperature;
# - probing: points x samples x a time per touch, plus moves and a tare;
#   an adaptive mesh's points from the file's objects;
# - moves: distance over speed (the bed's Z speed for long Z moves);
# - purge, prime line: length over speed; filament in mm and grams;
# - an IFS colour change: a fixed part (cut, unload, load) plus per purge
#   round the pauses, wipes and the push + flush at the flush speed; the
#   rounds from the colours, as ifs.py decides them.
#
# Once this printer has learned a block (learn.py: the median of that
# block's times in at least LEARN_MIN_SAMPLES completed prints, for the
# same key, e.g. heating the nozzle from 140 to 220 C), its learned time
# replaces the model's; each row says which ("source": "default" or
# "learned", "samples": n).
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import math

from . import constants as C
from .blocks import CATALOG, SETTINGS
from .ifslane import flush_volume
from .learn import CODES, INSTANT, block_code, key_for, mark_values

WAIT_CODE = {"none": 0, "reach": 1, "settle": 2, "cool": 3}


def learned_for(ctx, code, a=0., z=0., w=0):
    """(learned seconds or None, samples) for one block run."""
    lt = ctx.get("learned")
    if lt is None:
        return None, 0
    return lt.lookup(key_for(code, a, z, w))


def _apply_learned(sim, row, t0, found):
    """Use a learned time for the block that ran from t0 (row updated)."""
    secs, n = found
    row["samples"] = n
    if secs is None:
        row["source"] = "default"
        return
    row["source"] = "learned"
    dt = sim.t - t0
    if secs > dt:
        sim.advance(secs - dt)
    else:
        sim.t -= dt - secs


def soak_seconds(bed, start, calibration, per_degree, max_s):
    """ad5x_soak.py's soak_seconds (same rule, same results)."""
    rise = bed - start
    if rise <= C.SOAK_HOT:
        return 0., "bed already hot"
    near = None
    for key, cal in (calibration or {}).items():
        try:
            t = float(key)
            settle = float(cal.get("settle"))
            frm = float(cal.get("from", 20.))
        except (TypeError, ValueError, AttributeError):
            continue
        if settle < 0:
            continue
        if near is None or abs(t - bed) < abs(near[0] - bed):
            near = (t, settle, frm)
    if near is not None:
        t, settle, frm = near
        cal_rise = max(t - frm, 1.)
        if bed > t:
            s = settle * min(max(rise / cal_rise, 1.), 2.)
        else:
            s = settle * min(rise / cal_rise, 1.)
        return min(s, max_s), "calibrated at %d C" % (t,)
    return min(rise * per_degree, max_s), "%g s per degree" % (per_degree,)


def mesh_points(objects_bbox):
    """Klipper's adaptive mesh point count for the objects' area (at least
    3 per axis, the 5 x 5 grid scaled to the area)."""
    if not objects_bbox:
        return C.MESH_ADAPTIVE_POINTS
    (x0, y0), (x1, y1) = objects_bbox
    per = int(math.sqrt(C.MESH_FULL_POINTS))
    nx = max(C.MESH_ADAPTIVE_MIN_AXIS,
             int(math.ceil(per * (x1 - x0) / C.BED_SIZE)))
    ny = max(C.MESH_ADAPTIVE_MIN_AXIS,
             int(math.ceil(per * (y1 - y0) / C.BED_SIZE)))
    return nx * ny


def filament_grams(mm, density=C.DEFAULT_DENSITY):
    area = math.pi * (C.FILAMENT_DIAMETER / 2.) ** 2
    return mm * area / 1000. * density


class Sim:
    def __init__(self, ctx):
        self.ctx = ctx
        self.t = 0.
        self.noz = float(ctx.get("nozzle_now", C.AMBIENT))
        self.bed = float(ctx.get("bed_now", C.AMBIENT))
        self.noz_target = 0.
        self.bed_target = 0.
        self.fan = False
        self.z = float(ctx.get("z_now", C.HOME_Z))
        self.bed_reached = None
        self.bed_from = self.bed

    def advance(self, dt):
        if dt <= 0:
            return
        self.t += dt
        self.noz = self._step(self.noz, self.noz_target, C.NOZZLE_HEAT_RATE,
                              C.NOZZLE_COOL_RATE_FAN if self.fan
                              else C.NOZZLE_COOL_RATE, dt)
        self.bed = self._step(self.bed, self.bed_target, C.BED_HEAT_RATE,
                              C.BED_COOL_RATE, dt)
        if self.bed_reached is None and self.bed_target > 0 and \
                self.bed >= self.bed_target - 1:
            self.bed_reached = self.t

    @staticmethod
    def _step(temp, target, up, down, dt):
        floor = C.AMBIENT
        goal = max(target, floor)
        if temp < goal:
            return min(goal, temp + up * dt)
        return max(goal, temp - down * dt)

    def wait(self, cond, limit=3600.):
        start = self.t
        while not cond() and self.t - start < limit:
            self.advance(1.)
        return self.t - start


def _temp(v, heater, ctx, settings):
    if v == "print":
        return ctx["nozzle"] if heater == "nozzle" else ctx["bed"]
    if v == "standby":
        return min(float(settings["standby_temp"]), ctx["nozzle"])
    if v == "brush":
        return min(float(settings["brush_temp"]), ctx["nozzle"])
    if v == "off":
        return 0.
    return float(v)


def swap_cost(old_color, new_color, flush="auto", rounds="auto",
              purge="auto", slicer_purges=False, tuned_flush=None,
              loaded=True):
    """(seconds, filament mm, note) of one IFS colour change."""
    prime_only = purge == "prime" or (purge == "auto" and slicer_purges)
    if prime_only:
        t = C.SWAP_FIXED_TIME + C.SWAP_PRIME / (C.SWAP_FLUSH_SPEED / 60.)
        return t, C.SWAP_PRIME, "prime only (the slicer purges)"
    f = flush if flush != "auto" else (tuned_flush or C.SWAP_FLUSH)
    if rounds == "auto":
        vol = flush_volume(old_color, new_color) if loaded else None
        if not loaded:
            r = 1
        elif vol is None:
            r = 2
        else:
            r = 2 if vol > C.SWAP_ROUNDS_THRESHOLD else 1
        if tuned_flush and flush == "auto":
            r = 1
    else:
        r = int(rounds)
    per = C.SWAP_ROUND_PAUSES + C.SWAP_ROUND_WIPES + \
        (C.SWAP_PUSH + f) / (C.SWAP_FLUSH_SPEED / 60.)
    return C.SWAP_FIXED_TIME + r * per, r * (C.SWAP_PUSH + f), \
        "%d round%s of %d mm" % (r, "" if r == 1 else "s", f)


def estimate_start(seq, ctx):
    """Per-block estimates for a start sequence along one path.

    ctx: nozzle, bed (the print's temperatures), change (the first colour
    changes), slicer_purges, level, adaptive, calibration (ad5x_soak's),
    objects_bbox, first_color / loaded_color, tuned_flush, nozzle_size,
    density, nozzle_now / bed_now (the heaters now)."""
    settings = dict((k, v["default"]) for k, v in SETTINGS.items())
    settings.update(seq.get("settings") or {})
    sim = Sim(ctx)
    change = bool(ctx.get("change"))
    owed = 0.
    rows = []
    for i, b in enumerate(seq["blocks"]):
        p, t = b["params"], b["type"]
        runs = b["when"] == "always" or (b["when"] == "change") == change
        row = {"block": i, "type": t, "runs": runs, "time": 0.,
               "filament": 0., "note": "", "estimate": True}
        if not runs:
            row["note"] = "skipped on this path"
            rows.append(row)
            continue
        if t == "swap" and not change:
            # The generated start loads the first colour only when it
            # changes (generate.py): nothing to do with it in the nozzle
            row["runs"] = False
            row["note"] = "nothing to change: the first colour is in the nozzle"
            rows.append(row)
            continue
        t0 = sim.t
        found = (None, 0)
        if t == "heat" and p["wait"] != "none":
            hh = p["heater"]
            tg = _temp(p["target"], hh, ctx, settings)
            wt0 = tg if p["wait"] == "settle" or p["wait_temp"] == "target" \
                else _temp(p["wait_temp"], hh, ctx, settings)
            found = learned_for(ctx, block_code(b), sim.noz if hh == "nozzle"
                                else sim.bed, wt0, WAIT_CODE[p["wait"]])
        elif t == "soak":
            found = learned_for(ctx, CODES["soak"], ctx["bed"],
                                ctx.get("bed_now", C.AMBIENT),
                                1 if p["mode"] == "probe" else 0)
        elif t == "swap":
            found = learned_for(ctx, CODES["swap"],
                                1 if ctx.get("slicer_purges") else 0)
        elif t == "mesh":
            kind = {"adaptive": 2, "full": 1}.get(p["mode"])
            if kind is None:
                kind = 0 if not ctx.get("level", 1) else (
                    2 if ctx.get("adaptive", 1) else 1)
            found = learned_for(ctx, CODES["mesh"], kind)
        elif t == "purge_box":
            found = learned_for(ctx, CODES["purge_box"], p["length"],
                                p["speed"])
        elif t not in ("heat",) + INSTANT:
            found = learned_for(ctx, block_code(b), *mark_values(b))
        if t == "home":
            sim.advance(C.LIFT_TIME + C.HOME_TIME)
            sim.z = C.HOME_Z
        elif t == "heat":
            heater = p["heater"]
            tgt = _temp(p["target"], heater, ctx, settings)
            if heater == "nozzle":
                sim.noz_target = tgt
            else:
                sim.bed_target = tgt
                sim.bed_reached = None
                sim.bed_from = sim.bed
            if p["wait"] != "none":
                wt = tgt if p["wait_temp"] == "target" else _temp(
                    p["wait_temp"], heater, ctx, settings)
                fan = p["fan"] == "on" or (p["fan"] == "if_change" and change) \
                    or (p["fan"] == "if_hot" and sim.noz >
                        min(settings["standby_temp"], ctx["nozzle"]) + 10)
                sim.fan = fan
                get = (lambda: sim.noz) if heater == "nozzle" else (
                    lambda: sim.bed)
                if p["wait"] == "reach":
                    sim.wait(lambda: get() >= wt - 1)
                elif p["wait"] == "cool":
                    sim.wait(lambda: get() <= wt)
                else:
                    sim.wait(lambda: abs(get() - tgt) <= 1)
                    if sim.t > t0:
                        sim.advance(C.SETTLE_EXTRA)
                sim.fan = False
                row["note"] = "%s to %d C" % (heater, wt)
            else:
                row["note"] = "%s set to %d C" % (heater, tgt)
        elif t == "soak":
            if p["seconds"] != "auto":
                secs, why = float(p["seconds"]), "set"
            else:
                secs, why = soak_seconds(
                    ctx["bed"], ctx.get("bed_now", C.AMBIENT),
                    ctx.get("calibration"), p["per_degree"], p["max"])
            since = sim.t - sim.bed_reached if sim.bed_reached is not None \
                else 0.
            left = max(0., secs - since)
            sim.advance(left)
            row["note"] = "%d s (%s), %d s of it already passed" % (
                secs, why, min(secs, since)) if since > 1 else \
                "%d s (%s)" % (secs, why)
        elif t == "park_box":
            dz = abs(sim.z - p["z"])
            xy = 250.
            sim.advance(max(dz / settings["z_speed"], xy / C.XY_SPEED) +
                        (C.BOX_Y - C.BOX_OUT_Y) / C.BOX_IN_SPEED)
            sim.z = p["z"]
        elif t == "purge_box":
            sim.advance(p["length"] / (p["speed"] / 60.) + C.WIPE_TIME + 1.)
            row["filament"] = p["length"]
        elif t == "brush":
            n = 1 if p.get("passes", "auto") == "auto" else int(p["passes"])
            sim.advance(C.BRUSH_TIME * n)
        elif t == "shake":
            sim.advance(shake_time(p))
        elif t == "swap":
            secs, mm, note = swap_cost(
                ctx.get("loaded_color"), ctx.get("first_color"),
                flush=p["flush"], slicer_purges=ctx.get("slicer_purges"),
                tuned_flush=ctx.get("tuned_flush"),
                loaded=bool(ctx.get("loaded_color")))
            sim.advance(secs)
            row["filament"] = mm
            row["note"] = note
            if not ctx.get("slicer_purges"):
                owed = settings["retract"]
        elif t in ("zcheck", "mesh"):
            mesh = t == "mesh" and (p["mode"] != "auto" or
                                    ctx.get("level", 1))
            if mesh:
                adaptive = p["mode"] == "adaptive" or (
                    p["mode"] == "auto" and ctx.get("adaptive", 1))
                n = mesh_points(ctx.get("objects_bbox")) if adaptive \
                    else C.MESH_FULL_POINTS
                sim.advance(C.TARE_TIME + n * (
                    C.PROBE_MOVE_TIME + C.PROBE_SAMPLES * C.PROBE_SAMPLE_TIME))
                row["note"] = "%d points x %d samples" % (n, C.PROBE_SAMPLES)
            else:
                sim.advance(C.TARE_TIME + 3. +
                            C.PROBE_SAMPLES * C.PROBE_SAMPLE_TIME)
                row["note"] = "centre, %d samples" % C.PROBE_SAMPLES
            sim.z = 5.
        elif t == "prime_line" and p.get("line", "on") == "off":
            # No line: the retraction is pushed back at the start's end
            sim.advance(owed / 30. if owed else 0.)
            row["note"] = "off"
            owed = 0.
        elif t == "prime_line":
            nd = float(ctx.get("nozzle_size") or C.NOZZLE_SIZE)
            w = C.PRIME_LINE_WIDTH_FACTOR * nd
            area = math.pi * (C.FILAMENT_DIAMETER / 2.) ** 2
            length = C.PRIME_LINE_LENGTH if p.get("length", "auto") == \
                "auto" else float(p["length"])
            speed = C.PRIME_LINE_SPEED if p.get("speed", "auto") == \
                "auto" else float(p["speed"])
            flow = 1. if p.get("flow", "auto") == "auto" else float(p["flow"])
            line = length * w * C.PRIME_LINE_HEIGHT * flow / area
            sim.advance((owed + C.PRIME_LINE_PRIME) /
                        (C.PRIME_LINE_PRIME_SPEED / 60.) +
                        length / (speed / 60.) +
                        C.PRIME_LINE_WIPE_TIME + 1.)
            row["filament"] = C.PRIME_LINE_PRIME + line
            if length != C.PRIME_LINE_LENGTH:
                row["note"] = "%d mm" % length
            owed = 0.
        elif t == "dwell":
            sim.advance(p["seconds"])
        elif t == "custom":
            row["estimate"] = False
            row["note"] = "not estimated"
        if t not in INSTANT and not (
                t == "heat" and p["wait"] == "none"):
            _apply_learned(sim, row, t0, found)
        row["time"] = sim.t - t0
        row["at"] = sim.t
        row["nozzle"] = round(sim.noz)
        row["bed"] = round(sim.bed)
        rows.append(row)
    total_f = sum(r["filament"] for r in rows)
    return {"blocks": rows, "time": sim.t, "filament": total_f,
            "grams": filament_grams(total_f, ctx.get("density") or
                                    C.DEFAULT_DENSITY)}


def shake_time(p):
    return C.SHAKE_APPROACH_TIME + C.SHAKE_ROUND_TIME * int(p["times"])


def cool_bed_time(p, bed_from=None):
    """Bed off until it is at most p temp (BED_COOL_RATE), at most the
    block's minutes."""
    start = float(bed_from if bed_from else C.COOL_BED_FROM)
    secs = max(0., start - float(p["temp"])) / C.BED_COOL_RATE
    return min(secs, 60. * float(p["minutes"]))


def end_block_time(b, ctx):
    """An end block's default time (constants.py): 0 for the instant
    ones."""
    t, p = b["type"], b["params"]
    if t == "park_end":
        return park_end_time(p)
    if t == "dwell":
        return float(p["seconds"])
    if t == "brush_end":
        n = 1 if p.get("passes", "auto") == "auto" else int(p["passes"])
        return C.BRUSH_TIME * n
    if t == "shake":
        return shake_time(p)
    if t == "unload":
        return C.END_UNLOAD_TIME
    if t == "cool_bed":
        return cool_bed_time(p, (ctx or {}).get("bed"))
    return 0.


def park_end_time(p):
    """Retract, lower the bed, park (constants.py PARK_END_*): the bed's
    travel at the park's 20 mm/s over the 10 mm PARK_END_TIME has in it."""
    if p.get("lower", "by_lift") == "to_bottom":
        down = C.HOME_Z - 1. - C.PARK_END_PRINT_TOP
    else:
        down = float(p.get("lift", C.PARK_END_LIFT))
    t = C.PARK_END_TIME + (down - C.PARK_END_LIFT) / C.PARK_END_Z_SPEED
    if p.get("where", "position") == "purge_box":
        t += C.PARK_END_BOX_EXTRA
    return t


def estimate_end(seq, ctx=None):
    rows = []
    total = 0.
    for i, b in enumerate(seq["blocks"]):
        t = end_block_time(b, ctx)
        a, z, way = mark_values(b, (ctx or {}).get("bed"))
        row = {"block": i, "type": b["type"], "runs": True,
               "time": t, "filament": 0., "note": "",
               "estimate": b["type"] != "custom"}
        if b["type"] not in INSTANT:
            secs, n = learned_for(ctx or {}, block_code(b), a, z, way)
            row["samples"] = n
            row["source"] = "default" if secs is None else "learned"
            if secs is not None:
                row["time"] = t = secs
        rows.append(row)
        total += t
    return {"blocks": rows, "time": total, "filament": 0., "grams": 0.}


def estimate_print(seqs, file_info, ctx):
    """The whole print: start, each colour change, end, and the total
    overhead (time and filament outside the model)."""
    start = estimate_start(seqs["start"], ctx)
    end = estimate_end(seqs["end"], ctx)
    sw = seqs["swap"]["blocks"][0]["params"]
    colors = (file_info or {}).get("colors") or []
    dens = (file_info or {}).get("densities") or []
    changes = []
    for ch in (file_info or {}).get("changes") or []:
        old = colors[ch["from"]] if 0 <= ch["from"] < len(colors) else None
        new = colors[ch["to"]] if 0 <= ch["to"] < len(colors) else None
        secs, mm, note = swap_cost(
            old, new, sw["flush"], sw["rounds"], sw["purge"],
            ctx.get("slicer_purges"), ctx.get("tuned_flush"))
        d = dens[ch["to"]] if 0 <= ch["to"] < len(dens) else C.DEFAULT_DENSITY
        changes.append(dict(ch, time=secs, filament=mm,
                            grams=filament_grams(mm, d), note=note))
    t = start["time"] + end["time"] + sum(c["time"] for c in changes)
    mm = start["filament"] + sum(c["filament"] for c in changes)
    g = start["grams"] + sum(c["grams"] for c in changes)
    return {"start": start, "end": end, "changes": changes,
            "overhead": {"time": t, "filament": mm, "grams": g},
            "model_time": (file_info or {}).get("model_time"),
            "model_grams": (file_info or {}).get("model_grams")}


def block_title(t):
    return CATALOG[t]["title"]
