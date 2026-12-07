#!/usr/bin/env python3
"""The estimator: ad5x_soak's soak rule, heating in the background, mesh
points from the objects, colour change rounds from the colours, and the
slug's start against the printer log of 2026-12-01 (bed 55 / nozzle 220
within a minute, "Bed heat soak: 600 s (calibrated at 60 C)", 9 points x 3
samples, "flush volume 208, 1 rounds of 90 mm").

usage: python3 tests/test_estimate.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, estimate, gcodefile  # noqa: E402
from kiln_sequences_lib import constants as C  # noqa: E402
from kiln_sequences_lib.ifslane import flush_volume  # noqa: E402
from kiln_sequences_lib.service import context, z_mode  # noqa: E402

SLUG = gcodefile.parse(kseq.fixture("slug_curled_up_NOBRIMS.gcode"))
WOLF = gcodefile.parse(kseq.fixture("Square_Wolf.gcode"))
CAL60 = {"60": {"settle": 600, "from": 25}}


class Soak(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(estimate.soak_seconds(55, 52, CAL60, 3, 600)[0], 0)
        s, why = estimate.soak_seconds(60, 25, CAL60, 3, 600)
        self.assertEqual((s, why), (600, "calibrated at 60 C"))
        self.assertAlmostEqual(estimate.soak_seconds(55, 25, CAL60, 3, 900)[0],
                               600 * 30 / 35.)
        self.assertAlmostEqual(estimate.soak_seconds(80, 25, CAL60, 3, 9999)[0],
                               600 * 55 / 35.)
        self.assertEqual(estimate.soak_seconds(80, 25, None, 3, 600)[0], 165)
        self.assertEqual(estimate.soak_seconds(110, 25, None, 3, 200)[0], 200)
        self.assertEqual(estimate.soak_seconds(
            60, 25, {"60": {"settle": "x"}}, 3, 600)[0], 105)


def z_status(saved=None, kiln=True, mesh_every_print=1, apply_drift=0):
    st = {"gcode_macro PRINT_START": {"mesh_every_print": mesh_every_print,
                                      "adaptive_mesh": 1},
          "gcode_macro _CHECK_Z_APPLY": {"apply_drift": apply_drift,
                                         "auto_max": 0.3},
          "save_variables": {"variables": {}}}
    if kiln:
        st["gcode_macro KILN_Z_MODE"] = {"mode": saved or "mesh",
                                         "source": "saved" if saved else
                                         "default"}
    if saved is not None:
        st["save_variables"]["variables"]["kiln_z_mode"] = saved
    return st


class ZModeStatus(unittest.TestCase):
    """The page's and the estimator's Z mode: the rule the generated
    start renders (KILN_Z_MODE's saved mode on plugin API 1.14, else
    mesh_every_print)."""

    def test_modes(self):
        for saved, mode, probe in (("mesh", "mesh", "stock"),
                                   ("auto", "auto", "auto"),
                                   ("stock", "stock", "stock"),
                                   ("AUTO", "auto", "auto")):
            z = z_mode(z_status(saved))
            self.assertEqual((z["mode"], z["probe"], z["saved"]),
                             (mode, probe, True), saved)
            self.assertIn("saved with KILN_Z_MODE", z["text"])

    def test_none_saved_and_old_kiln(self):
        z = z_mode(z_status(None, mesh_every_print=0, apply_drift=1))
        self.assertEqual((z["mode"], z["probe"], z["saved"], z["kiln"]),
                         ("stock", "drift", False, True))
        z = z_mode(z_status("junk"))
        self.assertEqual((z["mode"], z["saved"]), ("mesh", False))
        # No KILN_Z_MODE: a kiln_z_mode left in variables.cfg is not used
        z = z_mode(z_status("auto", kiln=False))
        self.assertEqual((z["mode"], z["saved"], z["kiln"]),
                         ("mesh", False, False))
        self.assertIn("no KILN_Z_MODE", z["text"])
        self.assertEqual(z_mode({})["mode"], "mesh")

    def test_estimate_follows_mode(self):
        """Mode auto or stock: the default's Bed mesh (auto) block is a
        centre probe, far shorter than the mesh; a file's LEVEL= wins."""
        def mesh_row(st, info=SLUG):
            ctx = context(info, st, False)
            e = estimate.estimate_start(blocks.kiln_default("start"), ctx)
            return [r for r in e["blocks"] if r["type"] == "mesh"][0]
        mesh = mesh_row(z_status("mesh"))
        for saved in ("auto", "stock"):
            row = mesh_row(z_status(saved))
            self.assertLess(row["time"], mesh["time"] / 2, saved)
        self.assertEqual(mesh_row(z_status(None))["time"], mesh["time"])
        lvl1 = dict(SLUG, level=1)
        self.assertEqual(mesh_row(z_status("stock"), lvl1)["time"],
                         mesh["time"])


class Start(unittest.TestCase):
    def est(self, change, **extra):
        ctx = context(SLUG, {}, change)
        ctx.update(extra)
        return estimate.estimate_start(blocks.kiln_default("start"), ctx)

    def test_slug_log(self):
        e = self.est(False, calibration=CAL60)
        rows = {r["type"]: r for r in e["blocks"] if r["runs"]}
        mesh = [r for r in e["blocks"] if r["type"] == "mesh"][0]
        self.assertEqual(mesh["note"], "9 points x 3 samples")
        # The log: 55 C bed and the nozzle at temperature within a minute
        bed_wait = [r for r in e["blocks"] if r["type"] == "heat" and
                    r["runs"] and r["note"] == "bed to 55 C"][0]
        self.assertLess(bed_wait["at"], 90)
        soak = rows["soak"]
        self.assertTrue(400 < soak["time"] < 600, soak)
        self.assertTrue(10 * 60 < e["time"] < 20 * 60, e["time"])
        self.assertTrue(0 < e["filament"] < 40)

    def test_change_costs_more(self):
        a, b = self.est(False), self.est(True, loaded_color="#F600EC")
        self.assertGreater(b["time"], a["time"] + 60)
        self.assertGreater(b["filament"], a["filament"] + 90)
        skipped = [r for r in a["blocks"] if not r["runs"]]
        self.assertEqual(len(skipped), 3)

    def test_empty_swap_costs_nothing(self):
        """A swap block that runs "always" with the colour in the nozzle:
        the generated start skips it (generate.py), so does the estimate."""
        seq = blocks.kiln_default("start")
        for b in seq["blocks"]:
            if b["type"] == "swap":
                b["when"] = "always"
        e = estimate.estimate_start(seq, context(SLUG, {}, False))
        row = [r for r in e["blocks"] if r["type"] == "swap"][0]
        self.assertFalse(row["runs"])
        self.assertEqual((row["time"], row["filament"]), (0., 0.))
        self.assertIn("in the nozzle", row["note"])
        e = estimate.estimate_start(seq, context(SLUG, {}, True))
        row = [r for r in e["blocks"] if r["type"] == "swap"][0]
        self.assertTrue(row["runs"])
        self.assertGreater(row["time"], 60)

    def test_heating_overlaps_homing(self):
        e = self.est(False)
        home = [r for r in e["blocks"] if r["type"] == "home"][0]
        self.assertAlmostEqual(home["time"], C.HOME_TIME + C.LIFT_TIME)
        self.assertGreater(home["bed"], 30)    # the bed heated meanwhile

    def test_all_positive(self):
        for ch in (True, False):
            for r in self.est(ch)["blocks"]:
                self.assertGreaterEqual(r["time"], 0)
                self.assertGreaterEqual(r["filament"], 0)

    def test_custom_unknown(self):
        s = blocks.kiln_default("start")
        s["blocks"].insert(5, blocks.block("custom", gcode="M117 x"))
        s = blocks.normalize(s, "start")
        e = estimate.estimate_start(s, context(SLUG, {}, False))
        self.assertFalse(e["blocks"][5]["estimate"])


class NewBlocks(unittest.TestCase):
    """v0.3.0: the prime line's length, speed, flow and off; the brush's
    passes; the new start and end blocks (constants.py, not measured)."""

    def est(self, edit, **extra):
        seq = blocks.kiln_default("start")
        for b in seq["blocks"]:
            edit(b)
        ctx = context(SLUG, {}, False)
        ctx.update(extra)
        return estimate.estimate_start(blocks.normalize(seq, "start"), ctx)

    def row(self, e, t):
        return [r for r in e["blocks"] if r["type"] == t][0]

    def test_prime_line(self):
        def pl(**p):
            def edit(b):
                if b["type"] == "prime_line":
                    b["params"].update(p)
            return self.row(self.est(edit), "prime_line")
        base, long_, off = pl(), pl(length=120), pl(line="off")
        self.assertAlmostEqual(long_["time"] - base["time"],
                               60 / (C.PRIME_LINE_SPEED / 60.))
        self.assertAlmostEqual(long_["filament"] - base["filament"],
                               base["filament"] - C.PRIME_LINE_PRIME)
        self.assertEqual(off["filament"], 0)
        self.assertLess(off["time"], 1)
        fast = pl(speed=1200)
        self.assertLess(fast["time"], base["time"])
        more = pl(flow=1.5)
        self.assertGreater(more["filament"], base["filament"])
        self.assertEqual(more["time"], base["time"])

    def test_brush_passes(self):
        def br(n):
            def edit(b):
                if b["type"] == "brush":
                    b["params"]["passes"] = n
            return self.row(self.est(edit), "brush")["time"]
        self.assertEqual(br("auto"), C.BRUSH_TIME)
        self.assertEqual(br(3), 3 * C.BRUSH_TIME)

    def test_end_blocks(self):
        seq = blocks.kiln_default("end")
        seq["blocks"][1:1] = [blocks.block("brush_end", passes=2),
                              blocks.block("unload"),
                              blocks.block("shake", times=4)]
        seq["blocks"].append(blocks.block("cool_bed", temp=35, minutes=60))
        seq["blocks"].append(blocks.block("notify"))
        e = estimate.estimate_end(blocks.normalize(seq, "end"), {"bed": 60})
        t = dict((r["type"], r["time"]) for r in e["blocks"])
        self.assertEqual(t["brush_end"], 2 * C.BRUSH_TIME)
        self.assertEqual(t["unload"], C.END_UNLOAD_TIME)
        self.assertEqual(t["shake"], C.SHAKE_APPROACH_TIME +
                         4 * C.SHAKE_ROUND_TIME)
        self.assertAlmostEqual(t["cool_bed"], 25 / C.BED_COOL_RATE)
        self.assertEqual(t["notify"], 0)
        # at most the block's minutes
        short = blocks.normalize({"kind": "end", "blocks": [
            blocks.block("cool_bed", temp=35, minutes=5)]}, "end")
        self.assertEqual(estimate.estimate_end(short, {"bed": 100})["time"],
                         300)


class Swap(unittest.TestCase):
    def test_rounds(self):
        t1, mm1, n1 = estimate.swap_cost("#FA0000", "#F600EC")
        self.assertEqual(n1, "1 round of 90 mm")
        self.assertEqual(mm1, C.SWAP_PUSH + 90)
        t2, mm2, n2 = estimate.swap_cost("#000000", "#FFFFFF")
        self.assertEqual(n2, "2 rounds of 90 mm")
        self.assertGreater(t2, t1)
        t3, mm3, n3 = estimate.swap_cost("#000000", "#FFFFFF",
                                         slicer_purges=True)
        self.assertEqual(mm3, C.SWAP_PRIME)
        t4, mm4, n4 = estimate.swap_cost(None, "#FFFFFF", flush=150,
                                         rounds=3)
        self.assertEqual(mm4, 3 * (C.SWAP_PUSH + 150))

    def test_flush_volume_formula(self):
        self.assertEqual(flush_volume("#FFFFFF", "#FFFFFF"), 60)
        self.assertEqual(flush_volume("#000000", "#FFFFFF"), 559)
        self.assertIsNone(flush_volume("", "#FFFFFF"))

    def test_same_as_kiln(self):
        """The same numbers as Kiln's ifs.py (KILN_OS=<kiln-os checkout>)"""
        kiln = os.environ.get("KILN_OS")
        if not kiln:
            self.skipTest("KILN_OS not set")
        import ast
        src = open(os.path.join(kiln, "klipper/extras/ifs.py")).read()
        tree = ast.parse(src)
        fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and
              n.name == "flush_volume"][0]
        ns = {}
        exec("import colorsys, math\n" + ast.get_source_segment(src, fn), ns)
        cols = ["#FA0000", "#F600EC", "#290F40", "#FFFFFF", "#000000",
                "#00FF00", "#808080", "#FFD700"]
        from kiln_sequences_lib.ifslane import parse_color
        for a in cols:
            for b in cols:
                self.assertEqual(flush_volume(a, b), ns["flush_volume"](
                    parse_color(a), parse_color(b)), (a, b))


class WholePrint(unittest.TestCase):
    def test_wolf(self):
        seqs = blocks.kiln_default_set()
        p = estimate.estimate_print(seqs, WOLF, context(WOLF, {}, False))
        self.assertEqual(len(p["changes"]), 30)
        o = p["overhead"]
        self.assertAlmostEqual(o["time"], p["start"]["time"] +
                               p["end"]["time"] +
                               sum(c["time"] for c in p["changes"]))
        self.assertGreater(o["filament"], 30 * (C.SWAP_PUSH + 90) - 1)
        self.assertEqual(p["model_time"], 4777)
        # grams from the filament's density
        self.assertAlmostEqual(estimate.filament_grams(1000, 1.24),
                               2.982, 2)

    def test_mesh_points(self):
        self.assertEqual(estimate.mesh_points(SLUG["objects_bbox"]), 9)
        self.assertEqual(estimate.mesh_points([[0, 0], [215, 215]]), 25)
        self.assertEqual(estimate.mesh_points(None), C.MESH_ADAPTIVE_POINTS)


if __name__ == "__main__":
    unittest.main()
