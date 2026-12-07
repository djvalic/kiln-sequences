#!/usr/bin/env python3
"""The safety rules: Kiln's default passes (any file, both first-colour
paths); each rule has a sequence that breaks it and is refused, with a
plain message; values outside the limits and bad custom G-code are refused
when the sequence is read; the backend won't save a refused sequence.

usage: python3 tests/test_safety.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, gcodefile, safety  # noqa: E402
from kiln_sequences_lib.blocks import SequenceError, block  # noqa: E402
from kiln_sequences_lib.service import Service  # noqa: E402

SLUG = gcodefile.parse(kseq.fixture("slug_curled_up_NOBRIMS.gcode"))


def start(*bl, **settings):
    s = {"kind": "start", "settings": settings, "blocks": list(bl)}
    return blocks.normalize(s, "start")


def rules(seq, info=None, level="error"):
    return set(i["rule"] for i in safety.check(seq, info)
               if i["level"] == level)


def kiln():
    return blocks.kiln_default("start")


def without(seq, pred):
    seq = kseq.deep(seq)
    seq["blocks"] = [b for b in seq["blocks"] if not pred(b)]
    return seq


class Default(unittest.TestCase):
    def test_default_ok(self):
        self.assertEqual(safety.check(kiln()), [])
        self.assertEqual(safety.check(kiln(), SLUG), [])
        self.assertEqual(safety.check(blocks.kiln_default("end")), [])
        self.assertEqual(safety.check(blocks.kiln_default("swap")), [])

    def test_hot_materials(self):
        info = dict(SLUG, nozzle=260.0, bed=100.0, types=["ABS", "PETG"])
        self.assertEqual(safety.check(kiln(), info), [])


class EachRule(unittest.TestCase):
    def test_home_first(self):
        s = kseq.deep(kiln())
        home = s["blocks"].pop(2)
        s["blocks"].insert(5, home)      # park_box before home
        self.assertIn("home_first", rules(s))
        msg = [i["message"] for i in safety.check(s)
               if i["rule"] == "home_first"][0]
        self.assertIn("before the printer is homed", msg)
        no_home = without(kiln(), lambda b: b["type"] == "home")
        self.assertIn("home_first", rules(no_home))

    def test_hot_extrude_purge(self):
        s = start(block("heat", heater="nozzle", target="standby",
                        wait="settle"),
                  block("home"), block("park_box"),
                  block("purge_box", length=30, speed=300),
                  block("zcheck"),
                  block("heat", heater="nozzle", target="print",
                        wait="settle"),
                  block("prime_line"))
        self.assertEqual(rules(s, SLUG), {"hot_extrude"})
        msg = [i for i in safety.check(s, SLUG) if i["rule"] == "hot_extrude"]
        self.assertEqual(msg[0]["block"], 3)
        self.assertIn("PLA's lowest extrusion temperature", msg[0]["message"])

    def test_hot_extrude_swap_unwaited(self):
        s = kseq.deep(kiln())
        s["blocks"][4]["params"]["wait"] = "none"   # heat before the swap
        self.assertIn("hot_extrude", rules(s))

    def test_hot_extrude_material(self):
        # Waiting for 200 C is hot enough for Klipper, not for PETG
        s = start(block("heat", heater="bed", target="print", wait="reach"),
                  block("heat", heater="nozzle", target=140, wait="settle"),
                  block("home"), block("zcheck"),
                  block("heat", heater="nozzle", target=200, wait="settle"),
                  block("purge_box", length=20, speed=300),
                  block("heat", heater="nozzle", target="print",
                        wait="settle"),
                  block("prime_line"))
        info = dict(SLUG, types=["PETG"], nozzle=240.0)
        self.assertEqual(rules(s, info), {"hot_extrude"})
        info = dict(SLUG, types=["PLA"], nozzle=220.0)
        self.assertEqual(rules(s, info), set())

    def test_ends_cold(self):
        s = without(kiln(), lambda b: b["type"] == "heat" and
                    b["params"]["target"] == "print" and
                    b["params"]["heater"] == "nozzle" and b["when"] == "always")
        self.assertIn("hot_extrude", rules(s))

    def test_probe_cold(self):
        s = without(kiln(), lambda b: b["type"] == "heat" and
                    b["params"]["target"] == "standby" and
                    b["params"]["wait"] != "none")
        self.assertIn("probe_cold", rules(s))
        # A mesh at the print temperature
        s = kseq.deep(kiln())
        mesh = [i for i, b in enumerate(s["blocks"]) if b["type"] == "mesh"][0]
        s["blocks"].insert(len(s["blocks"]) - 1, s["blocks"].pop(mesh))
        self.assertIn("probe_cold", rules(s))

    def test_probe_first(self):
        s = without(kiln(), lambda b: b["type"] == "mesh")
        r = rules(s)
        self.assertIn("probe_first", r)
        msgs = [i["message"] for i in safety.check(s)]
        self.assertTrue(any("comes before any Z check" in m for m in msgs))

    def test_bed_soak(self):
        s = kseq.deep(kiln())
        soak = [i for i, b in enumerate(s["blocks"]) if b["type"] == "soak"][0]
        del s["blocks"][soak - 1]        # the bed's wait before the soak
        self.assertIn("bed_soak", rules(s, SLUG))
        # No bed heating at all (BED=0) needs no wait
        self.assertNotIn("bed_soak", rules(s, dict(SLUG, bed=0.0)))

    def test_wait_never(self):
        s = kseq.deep(kiln())
        s["blocks"][10]["params"].update(target=50, wait_temp=60)
        self.assertIn("wait_never", rules(s, SLUG))
        s = kseq.deep(kiln())
        s["blocks"][6]["params"]["wait_temp"] = 120     # cool below standby... 140
        self.assertIn("wait_never", rules(s))

    def test_settle_needs_target(self):
        s = kseq.deep(kiln())
        s["blocks"][7]["params"]["wait_temp"] = "brush"
        self.assertIn("settle", rules(s))

    def test_limits(self):
        s = kseq.deep(kiln())
        s["blocks"][0]["params"]["target"] = 150      # bed
        self.assertIn("limits", rules(blocks.normalize(s, "start")))
        s = kseq.deep(kiln())
        s["blocks"][0]["params"]["target"] = "standby"
        self.assertIn("limits", rules(blocks.normalize(s, "start")))
        s = kseq.deep(kiln())
        s["blocks"][4]["params"]["target"] = 320      # nozzle
        with self.assertRaises(SequenceError):
            blocks.normalize(s, "start")


PETG1 = {"slot": 1, "type": "PETG"}
PLA3 = {"slot": 3, "type": "PLA"}


class SlotMaterial(unittest.TestCase):
    """hot_extrude takes the IFS slot's material (printer.ifs_materials),
    with the file's material as the floor."""

    def test_petg_slot_pla_temperature(self):
        # The slug is PLA; at 200 C PLA flows, but T0 maps to slot 1, PETG
        info = dict(SLUG, nozzle=200.0)
        self.assertEqual(rules(kiln(), info), set())
        slots = {"loaded": PETG1, "first": PETG1}
        r = safety.check(kiln(), info, slots=slots)
        self.assertEqual(set(i["rule"] for i in safety.errors(r)),
                         {"hot_extrude"})
        msgs = [i["message"] for i in safety.errors(r)]
        self.assertTrue(all("PETG's lowest extrusion temperature, slot 1"
                            in m for m in msgs), msgs)
        final = [i for i in safety.errors(r) if i["block"] is None]
        self.assertIn("The print temperature (200 C) is below 210 C",
                      final[0]["message"])
        self.assertIn("Map the tool to a slot", final[0]["message"])

    def test_purge_below_slot_minimum(self):
        # A purge after waiting for 200 C: enough for the file's PLA, not
        # for the PETG in the nozzle
        s = start(block("heat", heater="bed", target="print", wait="reach"),
                  block("heat", heater="nozzle", target=140, wait="settle"),
                  block("home"), block("zcheck"),
                  block("heat", heater="nozzle", target=200, wait="settle"),
                  block("purge_box", length=20, speed=300),
                  block("heat", heater="nozzle", target="print",
                        wait="settle"),
                  block("prime_line"))
        info = dict(SLUG, types=["PLA"], nozzle=220.0)
        self.assertEqual(rules(s, info), set())
        bad = [i for i in safety.check(s, info, slots={
            "loaded": PETG1, "first": PETG1}) if i["level"] == "error"]
        self.assertEqual([(i["rule"], i["block"]) for i in bad],
                         [("hot_extrude", 5)])

    def test_loaded_slot_before_the_change(self):
        """PETG in the nozzle, the file's PLA in slot 3: the swap pushes PLA
        through the PETG, so it needs PETG's temperature; after it the PLA
        temperature is enough."""
        info = dict(SLUG, nozzle=220.0)
        slots = {"loaded": PETG1, "first": PLA3}
        self.assertEqual(safety.check(kiln(), info, slots=slots), [])
        s = kseq.deep(kiln())
        s["blocks"][4]["params"]["target"] = 205      # heat before the swap
        s = blocks.normalize(s, "start")
        self.assertEqual(rules(s, info), set())       # PLA only: fine
        bad = safety.errors(safety.check(s, info, slots=slots))
        self.assertEqual([(i["rule"], i["block"]) for i in bad],
                         [("hot_extrude", 5)])
        self.assertIn("when the first colour changes", bad[0]["message"])

    def test_floor_is_the_file_material(self):
        """A PLA slot doesn't lower a PETG file's minimum."""
        info = dict(SLUG, types=["PETG"], nozzle=205.0)
        pla = {"loaded": PLA3, "first": PLA3}
        self.assertIn("hot_extrude", set(
            i["rule"] for i in safety.errors(safety.check(kiln(), info,
                                                           slots=pla))))

    def test_not_for_the_default(self):
        """The default sequence runs for any file: no slot is known."""
        self.assertEqual(safety.check(kiln(), None, slots={
            "loaded": PETG1, "first": PETG1}), [])

    def test_start_materials(self):
        from kiln_sequences_lib import ifslane
        st = kseq.load_status()
        m = ifslane.start_materials(SLUG, st["ifs"], st["ifs_materials"])
        self.assertEqual(m, {"loaded": PETG1, "first": PETG1})
        st["ifs"]["tool_map"]["0"] = 3
        m = ifslane.start_materials(SLUG, st["ifs"], st["ifs_materials"])
        self.assertEqual(m, {"loaded": PETG1, "first": PLA3})
        self.assertIsNone(ifslane.start_materials(None, st["ifs"], None))
        self.assertIsNone(ifslane.start_materials(SLUG, None, None))


def end(*bl):
    return blocks.normalize({"kind": "end", "blocks": list(bl)}, "end")


def insert(seq, i, b):
    seq = kseq.deep(seq)
    seq["blocks"].insert(i, b)
    return blocks.normalize(seq, seq["kind"])


def at(seq, btype):
    return [i for i, b in enumerate(seq["blocks"]) if b["type"] == btype][0]


class NewRules(unittest.TestCase):
    """v0.3.0's rules: each has a sequence that breaks it (refused) and
    the same block at a good place (allowed)."""

    def test_check_first(self):
        for t in ("check_spools", "purge_full"):
            good = insert(kiln(), 0, block(t))
            self.assertEqual(safety.errors(safety.check(good, SLUG)), [], t)
            # after the first heater (block 1 heats the bed)
            bad = insert(kiln(), 1, block(t))
            self.assertIn("check_first", rules(bad), t)
            self.assertIn("check_first", rules(bad, SLUG), t)
            # an "off" Heat block doesn't count as a heater
            off = insert(kiln(), 0, block("heat", heater="nozzle",
                                          target="off"))
            off = insert(off, 1, block(t))
            self.assertNotIn("check_first", rules(off), t)

    def test_nudge_after_probe(self):
        s = kiln()
        probe = min(i for i, b in enumerate(s["blocks"])
                    if blocks.CATALOG[b["type"]].get("probes"))
        bad = insert(s, probe, block("z_nudge", mm=0.05))
        self.assertIn("nudge_after_probe", rules(bad))
        good = insert(s, at(s, "prime_line"), block("z_nudge", mm=0.05))
        self.assertEqual(safety.errors(safety.check(good, SLUG)), [])
        self.assertEqual(safety.check(good, SLUG), [])

    def test_nudge_down_warns(self):
        s = kiln()
        down = insert(s, at(s, "prime_line"), block("z_nudge", mm=-0.1))
        self.assertEqual(rules(down), set())
        self.assertIn("nudge_down", rules(down, level="warning"))
        with self.assertRaises(SequenceError):
            insert(s, at(s, "prime_line"), block("z_nudge", mm=-0.25))

    def test_guard_file(self):
        bad = insert(kiln(), 0, block("guard_off"))
        self.assertIn("guard_file", rules(bad))
        self.assertNotIn("guard_file", rules(bad, SLUG))
        with self.assertRaises(SequenceError):
            insert(kiln(), 0, dict(block("guard_off"), when="change"))

    def test_prime_line_off_keeps_rules(self):
        """Prime line off still counts as an extruding block after the
        probe: it must come after the Z check and with the nozzle hot."""
        s = kseq.deep(kiln())
        s["blocks"][at(s, "prime_line")]["params"]["line"] = "off"
        s = blocks.normalize(s, "start")
        self.assertEqual(safety.check(s, SLUG), [])
        moved = kseq.deep(s)
        moved["blocks"].insert(0, moved["blocks"].pop(at(s, "prime_line")))
        self.assertTrue({"probe_first", "hot_extrude"} <= rules(moved))

    def test_end_lowered(self):
        e = blocks.kiln_default("end")
        for t in ("brush_end", "unload", "shake"):
            good = insert(e, 1, block(t))
            self.assertEqual(safety.errors(safety.check(good)), [], t)
            bad = insert(e, 0, block(t))
            self.assertIn("end_lowered", rules(bad), t)
            flat = kseq.deep(good)
            flat["blocks"][0]["params"].update(lift=0, lower="by_lift")
            self.assertIn("end_lowered", rules(flat), t)
            low = kseq.deep(good)
            low["blocks"][0]["params"].update(lift=0, lower="to_bottom")
            self.assertNotIn("end_lowered", rules(low), t)

    def test_end_hot(self):
        e = blocks.kiln_default("end")
        heat = at(e, "heaters_off")
        for t in ("brush_end", "unload"):
            bad = insert(e, heat + 1, block(t))
            self.assertIn("end_hot", rules(bad), t)
            # the bed alone off: the nozzle still hot
            bed = kseq.deep(bad)
            bed["blocks"][heat]["params"]["which"] = "bed"
            self.assertNotIn("end_hot", rules(bed), t)
        # shake doesn't need the heat
        self.assertNotIn("end_hot", rules(insert(e, heat + 1,
                                                 block("shake"))))

    def test_end_after_off(self):
        e = blocks.kiln_default("end")
        for t in ("cool_bed", "notify"):
            good = insert(e, at(e, "heaters_off") + 1, block(t))
            self.assertEqual(safety.check(good), [], t)
            early = insert(e, 0, block(t))
            self.assertIn("end_after_off", rules(early, level="warning"), t)

    def test_swap_temp(self):
        sw = blocks.normalize({"kind": "swap", "blocks": [
            block("ifs_swap", temp=200)]}, "swap")
        self.assertEqual(safety.check(sw), [])
        self.assertEqual(safety.check(sw, SLUG), [])        # PLA
        petg = dict(SLUG, types=["PETG"])
        self.assertIn("swap_temp", rules(sw, petg))
        low = dict(blocks.DEFAULT_LIMITS, nozzle_min_extrude=210)
        self.assertIn("swap_temp", set(
            i["rule"] for i in safety.errors(safety.check(sw, None, low))))


class Values(unittest.TestCase):
    def bad(self, b, kind="start", advanced=True):
        with self.assertRaises(SequenceError):
            blocks.normalize({"kind": kind, "blocks": [b]}, kind,
                             advanced=advanced)

    def test_values(self):
        self.bad(block("park_box", z=80))
        self.bad(block("park_box", z="nan"))
        self.bad(block("park_box", z=True))
        self.bad(block("purge_box", length=0))
        self.bad(block("soak", seconds=-1))
        self.bad(block("dwell", seconds=5000))
        self.bad(block("heat", heater="chamber"))
        self.bad({"type": "rm -rf", "params": {}})
        self.bad(block("home", extra=1))
        self.bad(block("ifs_swap"))                         # not a start block
        self.bad(block("home"), kind="end")
        self.bad({"type": "home", "when": "sometimes", "params": {}})
        self.bad(block("custom", gcode="G28"), advanced=False)
        b = block("home")
        b["status"] = 'say "hi"'
        self.bad(b)
        b["status"] = "Print start"
        self.bad(b)

    def test_custom_gcode(self):
        for g in ("G1 X{1+1}", "M104 S200 ; hot", "RESTART", "SAVE_CONFIG",
                  "[gcode_macro X]", "G1 X1 # c", "", "PRINT_END",
                  "SET_KINEMATIC_POSITION Z=0", "M112", "1G"):
            self.bad(block("custom", gcode=g))
        ok = blocks.normalize({"kind": "start", "blocks": [
            block("custom", gcode="M117 hello\n\n  G4 P100 ")]}, "start")
        self.assertEqual(ok["blocks"][0]["params"]["gcode"],
                         "M117 hello\nG4 P100")

    def test_custom_warns(self):
        # Counts as a move and an extrusion: fine before the prime line
        # (homed, nozzle hot), refused right after homing (nozzle at 140)
        s = kseq.deep(kiln())
        s["blocks"].insert(len(s["blocks"]) - 1,
                           block("custom", gcode="M117 hi"))
        s = blocks.normalize(s, "start")
        self.assertIn("custom", rules(s, level="warning"))
        self.assertEqual(rules(s), set())
        s = kseq.deep(kiln())
        s["blocks"].insert(3, block("custom", gcode="M117 hi"))
        self.assertEqual(rules(blocks.normalize(s, "start")), {"hot_extrude"})

    def test_swap_kind(self):
        with self.assertRaises(SequenceError):
            blocks.normalize({"kind": "swap", "blocks": [
                block("ifs_swap"), block("ifs_swap")]}, "swap")

    def test_park_end_ways(self):
        """The park's two choices (v0.2.4): only their own words, and they
        change nothing the end's rules look at (heaters on is still
        warned, a full end passes); lift and X/Y keep their limits."""
        for bad in ({"lower": "g28"}, {"lower": True}, {"where": "box"},
                    {"where": "purge box"}, {"lower": "to_bottom", "lift": 80},
                    {"where": "purge_box", "x": 300}):
            self.bad(block("park_end", **bad), kind="end")
        for way in ({"lower": "to_bottom"}, {"where": "purge_box"},
                    {"lower": "to_bottom", "where": "purge_box"}):
            full = blocks.normalize({"kind": "end", "blocks": [
                block("park_end", **way), block("heaters_off"),
                block("fan_off"), block("motors_off")]}, "end")
            self.assertEqual(safety.check(full), [], way)
            e = blocks.normalize({"kind": "end", "blocks": [
                block("park_end", **way)]}, "end")
            self.assertEqual(rules(e, level="warning"), {"heaters_on"}, way)
            self.assertEqual(rules(e), set())
        # A park block saved before v0.2.4 reads with the defaults
        old = blocks.normalize({"kind": "end", "blocks": [{
            "type": "park_end", "params": {"lift": 15, "x": 100, "y": 200}}]},
            "end")
        self.assertEqual(old["blocks"][0]["params"], {
            "lower": "by_lift", "lift": 15.0, "where": "position",
            "x": 100.0, "y": 200.0})

    def test_end_heaters_on(self):
        e = blocks.normalize({"kind": "end", "blocks": [
            block("park_end"), block("heaters_off", which="bed")]}, "end")
        r = rules(e, level="warning")
        self.assertEqual(r, {"heaters_on"})


class BackendRefuses(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "config"))
        os.makedirs(os.path.join(self.d, "gcodes"))
        shutil.copy(kseq.fixture("slug_curled_up_NOBRIMS.gcode"),
                    os.path.join(self.d, "gcodes", "slug.gcode"))
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))
        self.st = kseq.load_status()

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_refused_not_written(self):
        s = without(kiln(), lambda b: b["type"] == "mesh")
        for target in ("default", "file"):
            with self.assertRaises(SequenceError) as e:
                self.svc.save({"target": target, "kind": "start",
                               "sequence": s, "filename": "slug.gcode"},
                              self.st)
            self.assertIn("Not saved", str(e.exception))
        self.assertFalse(os.path.exists(self.svc.cfg_path))
        self.assertFalse(os.path.exists(self.svc.store_path))

    def test_hand_edited_store_refused(self):
        import json
        bad = without(kiln(), lambda b: b["type"] == "home")
        os.makedirs(self.svc.dir, exist_ok=True)
        with open(self.svc.store_path, "w") as f:
            json.dump({"version": 1, "generation": 1, "takeover": True,
                       "advanced": False, "default": {"start": bad},
                       "files": {}}, f)
        svc = Service(self.svc.config_dir, self.svc.gcodes_dir)
        with self.assertRaises(SequenceError):
            svc.settings({"advanced": True}, self.st)
        self.assertFalse(os.path.exists(svc.cfg_path))

    def test_slot_material_refused_on_save(self):
        """The backend checks a file's sequence against the IFS slots:
        the slug (PLA) at 200 C with T0 mapped to slot 1 (PETG)."""
        import json
        path = os.path.join(self.d, "gcodes", "slug.gcode")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("EXTRUDER=220", "EXTRUDER=200", 1))
        with self.assertRaises(SequenceError) as e:
            self.svc.save({"target": "file", "kind": "start",
                           "sequence": kiln(), "filename": "slug.gcode"},
                          self.st)
        self.assertIn("PETG", str(e.exception))
        chk = self.svc.check({"kind": "start", "sequence": kiln(),
                              "filename": "slug.gcode"}, self.st)
        self.assertFalse(chk["ok"])
        # Mapped to the PLA slot, PETG still in the nozzle: the first-colour
        # change pushes PLA through PETG at 200 C, still refused
        st = json.loads(json.dumps(self.st))
        st["ifs"]["tool_map"]["0"] = 3
        with self.assertRaises(SequenceError) as e:
            self.svc.save({"target": "file", "kind": "start",
                           "sequence": kiln(), "filename": "slug.gcode"}, st)
        self.assertIn("Colour change", str(e.exception))
        # The PLA slot loaded: saved
        st["ifs"]["channel"] = 3
        self.svc.save({"target": "file", "kind": "start",
                       "sequence": kiln(), "filename": "slug.gcode"}, st)

    def test_advanced_needed(self):
        s = kseq.deep(kiln())
        s["blocks"].insert(len(s["blocks"]) - 1,
                           block("custom", gcode="M117 hi"))
        with self.assertRaises(SequenceError):
            self.svc.save({"target": "default", "kind": "start",
                           "sequence": s}, self.st)
        self.svc.settings({"advanced": True}, self.st)
        self.svc.save({"target": "default", "kind": "start", "sequence": s},
                      self.st)
        self.assertTrue(os.path.exists(self.svc.cfg_path))


if __name__ == "__main__":
    unittest.main()
