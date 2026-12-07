#!/usr/bin/env python3
"""Learned block times (learn.py) and their use in the estimates: the keys,
the durations from a mark log, the rolling median, the bounds (window,
number of keys, sample range, file size), the fallback to the default
model below 3 samples, and the reset.

usage: python3 tests/test_learn.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, estimate, gcodefile, learn  # noqa: E402
from kiln_sequences_lib import constants as C  # noqa: E402
from kiln_sequences_lib.service import context  # noqa: E402

SLUG = gcodefile.parse(kseq.fixture("slug_curled_up_NOBRIMS.gcode"))
H = learn.CODES


class Keys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(learn.key_for(H["heat_nozzle"], 143.2, 218, 2),
                         "heat|nozzle|settle|140|220")
        self.assertEqual(learn.key_for(H["heat_bed"], 24, 55, 1),
                         "heat|bed|reach|20|60")
        self.assertIsNone(learn.key_for(H["heat_bed"], 24, 55, 0))
        self.assertEqual(learn.key_for(H["soak"], 55, 24, 0),
                         "soak|time|60|20")
        self.assertEqual(learn.key_for(H["swap"], 1), "swap|prime")
        self.assertEqual(learn.key_for(H["mesh"], 2), "probe|adaptive")
        self.assertEqual(learn.key_for(H["mesh"], 0), "probe|centre")
        self.assertEqual(learn.key_for(H["zcheck"]), "probe|centre")
        self.assertEqual(learn.key_for(H["home"]), "home")
        self.assertIsNone(learn.key_for(H["dwell"]))
        self.assertIsNone(learn.key_for(H["custom"]))
        self.assertIsNone(learn.key_for(999))
        # v0.3.0
        self.assertEqual(learn.key_for(H["brush"]), "brush")
        self.assertEqual(learn.key_for(H["brush"], 0, 0, 3), "brush|3")
        self.assertEqual(learn.key_for(H["brush_end"], 0, 0, 2),
                         "brush_end|2")
        self.assertEqual(learn.key_for(H["prime_line"]), "prime_line")
        self.assertEqual(learn.key_for(H["prime_line"], 100, 1200, 0),
                         "prime_line|on|100|1200")
        self.assertEqual(learn.key_for(H["prime_line"], 0, 0, 1),
                         "prime_line|off|0|0")
        self.assertEqual(learn.key_for(H["shake"], 0, 0, 3), "shake|3")
        self.assertEqual(learn.key_for(H["cool_bed"], 58, 35), "cool_bed|60|40")
        self.assertEqual(learn.key_for(H["unload"]), "unload")
        for t in ("check_spools", "z_nudge", "light", "sound", "aux_fan",
                  "notify", "guard_off", "purge_full"):
            self.assertIsNone(learn.key_for(H[t]), t)

    def test_codes(self):
        """Codes are append-only and unique; every block has one; a mark
        and the estimate's lookup give the same key."""
        self.assertEqual(len(set(H.values())), len(H))
        self.assertEqual(set(H) - {"heat_bed", "heat_nozzle"},
                         set(blocks.CATALOG) - {"heat", "ifs_swap"})
        for b in (blocks.block("brush", passes=2),
                  blocks.block("prime_line", length=90),
                  blocks.block("prime_line", line="off"),
                  blocks.block("shake", times=5),
                  blocks.block("cool_bed", temp=30)):
            args = dict(x.split("=") for x in learn.mark_args(b).split())
            a, z, w = learn.mark_values(b, 60)
            if "H" in args:
                args["A"] = 60
            self.assertEqual(
                learn.key_for(H[b["type"]], float(args.get("A", 0)),
                              float(args.get("Z", 0)), int(args.get("W", 0))),
                learn.key_for(H[b["type"]], a, z, w), b)


class Durations(unittest.TestCase):
    def test_from_log(self):
        log = [[0, 0.0, H["home"], 0, 0, 0],          # stale, before a start
               [-1, 1.0, 0, 0, 0, 0],
               [0, 1.5, H["heat_bed"], 24, 55, 0],    # no wait: no key
               [2, 1.6, H["home"], 0, 0, 0],
               [3, 27.6, H["heat_nozzle"], 140, 220, 2],
               [4, 87.6, H["dwell"], 0, 0, 0],
               [5, 97.6, H["mesh"], 2, 0, 0],
               [99, 200.0, 0, 0, 0, 0],
               [100, 900.0, H["park_end"], 0, 0, 0],
               [199, 906.0, 0, 0, 0, 0]]
        self.assertEqual(learn.durations(log), [
            ("home", 26.0), ("heat|nozzle|settle|140|220", 60.0),
            ("probe|adaptive", 102.4), ("park_end", 6.0)])

    def test_bad_entries_and_bounds(self):
        log = [[-1, 0, 0, 0, 0, 0], ["x"], [0, 1.0, H["home"], 0, 0, 0],
               [1, 1.0, H["brush"], 0, 0, 0],            # 0 s: no sample
               [2, 1.0 + C.LEARN_MAX_SECONDS + 5, H["home"], 0, 0, 0],
               [99, 1e9, 0, 0, 0, 0]]
        self.assertEqual(learn.durations(log), [])
        self.assertEqual(learn.durations("nope"), [])
        self.assertEqual(learn.durations(None), [])

    def test_start_and_end_not_joined(self):
        """The last start block ends at the start's done mark, not at the
        end sequence's first mark."""
        log = [[-1, 0, 0, 0, 0, 0], [0, 1.0, H["prime_line"], 0, 0, 0],
               [100, 5000.0, H["park_end"], 0, 0, 0],
               [199, 5006.0, 0, 0, 0, 0]]
        self.assertEqual(learn.durations(log), [("park_end", 6.0)])


class Median(unittest.TestCase):
    def test_median(self):
        self.assertEqual(learn.median([3, 1, 2]), 2)
        self.assertEqual(learn.median([4, 1, 3, 2]), 2.5)
        self.assertIsNone(learn.median([]))

    def test_rolling_window_and_min_samples(self):
        lt = learn.Learned()
        self.assertEqual(lt.lookup("home"), (None, 0))
        lt.add("home", 30)
        lt.add("home", 32)
        self.assertEqual(lt.lookup("home"), (None, 2))     # not yet
        lt.add("home", 400)                               # one odd print
        self.assertEqual(lt.lookup("home"), (32, 3))      # median, not mean
        for i in range(40):
            lt.add("home", 50)
        secs, n = lt.lookup("home")
        self.assertEqual((secs, n), (50, C.LEARN_WINDOW))
        self.assertEqual(len(lt.data["keys"]["home"]["s"]), C.LEARN_WINDOW)

    def test_refused_samples(self):
        lt = learn.Learned()
        for bad in (0, -5, C.LEARN_MAX_SECONDS + 1, True):
            self.assertFalse(lt.add("home", bad))
        self.assertFalse(lt.add(None, 10))
        self.assertEqual(lt.data["keys"], {})


class Bounds(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "learned.json")

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_max_keys_oldest_dropped(self):
        lt = learn.Learned(self.path)
        for i in range(C.LEARN_MAX_KEYS + 20):
            lt.add("purge_box|%d|300" % i, 10, now=1000 + i)
        keys = lt.data["keys"]
        self.assertEqual(len(keys), C.LEARN_MAX_KEYS)
        self.assertNotIn("purge_box|0|300", keys)
        self.assertIn("purge_box|%d|300" % (C.LEARN_MAX_KEYS + 19), keys)

    def test_file_small_and_read_back(self):
        lt = learn.Learned(self.path)
        for i in range(C.LEARN_MAX_KEYS):
            for j in range(C.LEARN_WINDOW + 5):
                lt.add("heat|nozzle|settle|%d|%d" % (i, j % 3), 1234.5 + j)
        lt.save()
        self.assertLess(os.path.getsize(self.path), 64 * 1024)
        back = learn.Learned(self.path)
        self.assertEqual(back.data, lt.data)

    def test_broken_or_hand_edited_file(self):
        with open(self.path, "w") as f:
            f.write("{nope")
        self.assertEqual(learn.Learned(self.path).data, learn.empty())
        with open(self.path, "w") as f:
            json.dump({"version": 1, "prints": 2, "keys": {
                "home": {"s": [30, "x", -1, 99999, 31, 29], "u": 1},
                "x" * 500: {"s": [5]}, "bad": [1, 2]}}, f)
        lt = learn.Learned(self.path)
        self.assertEqual(lt.data["keys"]["home"]["s"], [30.0, 31.0, 29.0])
        self.assertEqual(lt.lookup("home"), (30.0, 3))
        self.assertTrue(all(len(k) <= 80 for k in lt.data["keys"]))
        self.assertNotIn("bad", lt.data["keys"])

    def test_add_print_and_reset(self):
        lt = learn.Learned(self.path)
        log = [[-1, 0, 0, 0, 0, 0], [0, 1.0, H["home"], 0, 0, 0],
               [99, 31.0, 0, 0, 0, 0]]
        self.assertEqual(lt.add_print(log), 1)
        self.assertEqual(lt.add_print([]), 0)            # not a print
        self.assertEqual(lt.summary()["prints"], 1)
        lt.reset()
        self.assertEqual(lt.summary(), {"prints": 0, "keys": 0, "learned": 0,
                                        "min_samples": C.LEARN_MIN_SAMPLES})


class InTheEstimate(unittest.TestCase):
    def est(self, lt):
        ctx = context(SLUG, {}, False)
        ctx["learned"] = lt
        return estimate.estimate_start(blocks.kiln_default("start"), ctx)

    def test_fallback_then_learned(self):
        base = self.est(None)
        home = [r for r in base["blocks"] if r["type"] == "home"][0]
        self.assertEqual((home["source"], home["samples"]), ("default", 0))
        lt = learn.Learned()
        lt.add("home", 60)
        lt.add("home", 62)
        e = self.est(lt)
        home = [r for r in e["blocks"] if r["type"] == "home"][0]
        self.assertEqual((home["source"], home["samples"]), ("default", 2))
        self.assertAlmostEqual(home["time"], C.HOME_TIME + C.LIFT_TIME)
        lt.add("home", 61)
        e = self.est(lt)
        home = [r for r in e["blocks"] if r["type"] == "home"][0]
        self.assertEqual((home["source"], home["samples"]), ("learned", 3))
        self.assertAlmostEqual(home["time"], 61)
        # Longer homing: the start takes longer, though not by all of it
        # (the bed heats meanwhile, so its wait gets shorter)
        self.assertGreater(e["time"], base["time"])
        self.assertLessEqual(e["time"], base["time"] + 61 -
                             (C.HOME_TIME + C.LIFT_TIME) + 1)

    def test_heat_key_from_the_model(self):
        """The nozzle's standby wait after the soak: the estimator builds
        the key from its own heater model, as the marks do on the printer."""
        e = self.est(None)
        lt = learn.Learned()
        rows = [r for r in e["blocks"] if r["type"] == "heat" and r["runs"]
                and r["note"] == "nozzle to 140 C"]
        self.assertTrue(rows)
        for _ in range(3):
            lt.add("heat|nozzle|settle|140|140", 77)
        e2 = self.est(lt)
        learned = [r for r in e2["blocks"] if r.get("source") == "learned"]
        self.assertTrue(learned)
        self.assertTrue(all(r["time"] == 77 for r in learned))

    def test_end(self):
        lt = learn.Learned()
        for _ in range(3):
            lt.add("park_end", 11)
        e = estimate.estimate_end(blocks.kiln_default("end"),
                                  {"learned": lt})
        self.assertEqual(e["blocks"][0]["source"], "learned")
        self.assertEqual(e["time"], 11)
        e = estimate.estimate_end(blocks.kiln_default("end"))
        self.assertEqual(e["blocks"][0]["source"], "default")
        self.assertEqual(e["time"], C.PARK_END_TIME)

    def test_end_park_ways(self):
        """The park's ways (v0.2.4) have their own default times and learn
        under their own keys; the default way keeps "park_end"."""
        def end(**way):
            seq = blocks.kiln_default("end")
            seq["blocks"][0]["params"].update(way)
            return blocks.normalize(seq, "end")
        t = {}
        for name, way in (("lift", {}), ("bottom", {"lower": "to_bottom"}),
                          ("box", {"where": "purge_box"}),
                          ("both", {"lower": "to_bottom",
                                    "where": "purge_box"})):
            t[name] = estimate.estimate_end(end(**way))["time"]
        self.assertEqual(t["lift"], C.PARK_END_TIME)
        self.assertAlmostEqual(t["bottom"], C.PARK_END_TIME + (
            C.HOME_Z - 1 - C.PARK_END_PRINT_TOP - C.PARK_END_LIFT) /
            C.PARK_END_Z_SPEED)
        self.assertGreater(t["bottom"], t["lift"] + 8)
        self.assertEqual(t["box"], C.PARK_END_TIME + C.PARK_END_BOX_EXTRA)
        self.assertAlmostEqual(t["both"], t["bottom"] + C.PARK_END_BOX_EXTRA)
        # 30 mm down instead of 10: 1 s more at 20 mm/s (F1200, v0.2.5)
        self.assertAlmostEqual(estimate.estimate_end(end(lift=30))["time"],
                               C.PARK_END_TIME + 1)
        self.assertEqual(C.PARK_END_Z_SPEED, 20.0)
        # To the bottom: about 189 mm at 20 mm/s, some 9.5 s
        self.assertAlmostEqual(t["bottom"] - t["lift"], 179 / 20.)
        # A park saved before v0.2.4 (no lower/where): the default way
        old = {"kind": "end", "blocks": [{"type": "park_end", "when": "always",
               "params": {"lift": 10.0, "x": 107.5, "y": 215.0}}]}
        self.assertEqual(estimate.estimate_end(old)["time"], C.PARK_END_TIME)
        lt = learn.Learned()
        for _ in range(3):
            lt.add("park_end", 11)
            lt.add("park_end|bottom|box", 31)
        self.assertEqual(estimate.estimate_end(end(), {"learned": lt})["time"],
                         11)
        self.assertEqual(estimate.estimate_end(
            end(lower="to_bottom", where="purge_box"),
            {"learned": lt})["time"], 31)
        e = estimate.estimate_end(end(lower="to_bottom"), {"learned": lt})
        self.assertEqual(e["blocks"][0]["source"], "default")
        # A mark log of the both-ways park teaches its key
        log = [[-1, 0, 0, 1, 0, 0], [100, 100.0, 20, 0, 0, 3],
               [101, 131.0, 21, 0, 0, 0], [199, 131.5, 0, 0, 0, 0]]
        self.assertIn(("park_end|bottom|box", 31.0), learn.durations(log))


if __name__ == "__main__":
    unittest.main()
