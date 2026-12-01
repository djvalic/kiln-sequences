#!/usr/bin/env python3
"""The printer's current sequences (current.py), read from its live macros:
Kiln v1.2's start (tests/fixtures/print_start_v12.cfg, with the probe-soak
fix; print_start_v12_51370e1b.cfg, the first v1.2 without it) with the
printer's variables, all of them live, Kiln v1.1's (KILN_V11=<v1.1 tree>, or the built-in excerpt),
the plugin's own (a use switch on), something else (local.cfg), and
Klipper not reporting; PRINT_END and T0-T3.

usage: python3 tests/test_current.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, current, gcodefile, safety  # noqa: E402

SLUG = gcodefile.parse(kseq.fixture("slug_curled_up_NOBRIMS.gcode"))
with open(kseq.fixture("print_start_v12.cfg")) as f:
    V12 = kseq.read_cfg(f.read()).get("gcode_macro PRINT_START", "gcode")
with open(kseq.fixture("print_start_v12_51370e1b.cfg")) as f:
    V12_OLD = kseq.read_cfg(f.read()).get("gcode_macro PRINT_START", "gcode")
# Kiln v1.1's PRINT_START, the lines current.py goes by (the whole file is
# used when KILN_V11 names a v1.1 tree)
V11 = """
  _PRINT_STATUS MSG="Homing"
  G28
  _PURGE_BOX
  _CHECK_Z MESH={level} ADAPTIVE={adaptive}
  _PRINT_START_TOOL CHANNEL={chan} LINE={1 if slicer_purges else 0}
"""
if os.environ.get("KILN_V11"):
    with open(os.path.join(os.environ["KILN_V11"],
                           "klipper/macros/print_start.cfg")) as f:
        V11 = kseq.read_cfg(f.read()).get("gcode_macro PRINT_START", "gcode")
END = "\nM400\n_PARK_END\nM104 S0\nM140 S0\nM106 S0\nM84 X Y E\n"
T0 = "\n{% if 'ifs' in printer %}\nIFS_SWAP CHANNEL={printer.ifs.tool_map[\"0\"]}\n{% endif %}"


def status(start=V12, end=END, t0=T0, live=None, config_vars=None):
    m = {"gcode": start}
    m.update(config_vars or {})
    return {"configfile": {"settings": {
        "gcode_macro print_start": m, "gcode_macro print_end": {"gcode": end},
        "gcode_macro t0": {"gcode": t0}}},
        "gcode_macro PRINT_START": live or {}}


class Start(unittest.TestCase):
    def test_v12_is_kilns_default(self):
        c = current.read(status())
        self.assertEqual(c["start"]["layout"], "v1.2")
        self.assertEqual(c["start"]["note"], "")
        self.assertEqual(c["start"]["sequence"], blocks.kiln_default("start"))

    def test_v12_live_variables(self):
        c = current.read(status(live={
            "standby_temp": 150, "brush_temp": 175, "z_speed": 12,
            "box_z": 6, "soak_max": 300, "soak_points": 5,
            "mesh_every_print": 0}))
        seq = c["start"]["sequence"]
        self.assertEqual(seq["settings"]["standby_temp"], 150)
        self.assertEqual(seq["settings"]["brush_temp"], 175)
        self.assertEqual(seq["settings"]["z_speed"], 12.0)
        self.assertEqual({b["params"]["z"] for b in seq["blocks"]
                          if b["type"] == "park_box"}, {6.0})
        soak = [b for b in seq["blocks"] if b["type"] == "soak"][0]
        self.assertEqual((soak["params"]["max"], soak["params"]["mode"],
                          soak["params"]["points"]), (300, "time", 5))
        self.assertEqual(safety.errors(safety.check(seq, SLUG)), [])

    def test_v12_probe_soak_flagged(self):
        """The first v1.2 (51370e1b) with soak_mode "probe": after a
        first-colour change the soak probes while the nozzle is still
        cooling from brush_temp (the standby settle comes after the soak).
        probe_cold says so; the editor shows it, and the start switch
        can't take it as the default. Kiln's fix (beccd720) settles the
        nozzle at standby between BED_SOAK_START and BED_SOAK_WAIT in
        probe mode: read as a standby settle before the soak, it passes."""
        self.assertFalse(current.probe_settles(V12_OLD))
        c = current.read(status(start=V12_OLD, live={"soak_mode": "probe"}))
        seq = c["start"]["sequence"]
        errs = safety.errors(safety.check(seq))
        self.assertEqual([(e["rule"], e["block"]) for e in errs],
                         [("probe_cold", 11)])
        self.assertIn("when the first colour changes", errs[0]["message"])
        self.assertEqual(safety.errors(safety.check(seq, SLUG))[0]["rule"],
                         "probe_cold")

        self.assertTrue(current.probe_settles(V12))
        c = current.read(status(live={"soak_mode": "probe"}))
        seq = c["start"]["sequence"]
        self.assertEqual(c["start"]["layout"], "v1.2")
        self.assertEqual(safety.errors(safety.check(seq)), [])
        self.assertEqual(safety.errors(safety.check(seq, SLUG)), [])
        types = [(b["type"], b["params"].get("target"),
                  b["params"].get("wait")) for b in seq["blocks"]]
        i = types.index(("soak", None, None))
        self.assertEqual(types[i - 1], ("heat", "standby", "settle"))
        self.assertEqual(seq["blocks"][i - 1]["params"]["fan"], "if_change")
        self.assertEqual(seq["blocks"][i]["params"]["mode"], "probe")
        # Time mode: the fix changes nothing, Kiln's default as before
        c = current.read(status(live={"soak_mode": "time"}))
        self.assertEqual(c["start"]["sequence"], blocks.kiln_default("start"))

    def test_v12_settle_renders_before_probe(self):
        """The generated start of that sequence settles the nozzle at
        standby before BED_SOAK_START (Kiln's: right after it); in both
        the extruder wait comes before BED_SOAK_WAIT and the mesh."""
        from kiln_sequences_lib import generate, store
        d = store.empty()
        seq = current.read(status(live={"soak_mode": "probe"}))["start"][
            "sequence"]
        store.set_default(d, "start", seq)
        cp = kseq.read_cfg(generate.generate(d))
        pr = kseq.printer_state(change=True)
        ours = kseq.render(cp, "gcode_macro _KILN_SEQ_START_DEFAULT", pr,
                           {"BED": 55, "EXTRUDER": 220, "TOOL": 0})
        k = kseq.read_cfg(open(kseq.fixture("print_start_v12.cfg")).read())
        theirs = kseq.render(k, "gcode_macro PRINT_START", pr,
                             {"BED": 55, "EXTRUDER": 220, "TOOL": 0},
                             variables={"soak_mode": "probe"})
        for lines in (ours, theirs):
            w = [i for i, x in enumerate(lines)
                 if x == "_PRINT_START_WAIT HEATER=extruder"]
            soak = lines.index("BED_SOAK_WAIT")
            self.assertTrue([i for i in w if i < soak and i > lines.index(
                "_NOZZLE_BRUSH")], lines)
        self.assertIn("MODE=probe", [x for x in ours
                                     if x.startswith("BED_SOAK_START")][0])

    def test_v12_all_live(self):
        """The printer's v1.2 start follows every PRINT_START variable at
        run time, like Kiln's own: switching the start on doesn't freeze
        them (blocks.LIVE_VARS)."""
        c = current.read(status(live={"standby_temp": 150}))
        self.assertEqual(c["start"]["sequence"]["live"],
                         list(blocks.LIVE_VARS))
        self.assertEqual(c["start"]["sequence"]["settings"]["standby_temp"],
                         150)

    def test_config_variables_when_not_live(self):
        c = current.read(status(config_vars={"variable_standby_temp": "130"}))
        self.assertEqual(c["start"]["sequence"]["settings"]["standby_temp"],
                         130)

    def test_v12_value_out_of_range(self):
        c = current.read(status(live={"standby_temp": 400}))
        self.assertEqual(c["start"]["layout"], "other")
        self.assertIn("can't take", c["start"]["note"])
        self.assertEqual(c["start"]["sequence"], blocks.kiln_default("start"))

    def test_v11(self):
        c = current.read(status(start=V11, live={"retract": 4}))
        self.assertEqual(c["start"]["layout"], "v1.1")
        self.assertIn("v1.1", c["start"]["note"])
        seq = c["start"]["sequence"]
        types = [b["type"] for b in seq["blocks"]]
        self.assertEqual(types[:2], ["home", "park_box"])
        self.assertEqual(types[-2:], ["swap", "prime_line"])
        self.assertEqual(types.count("brush"), 2)
        self.assertLess(types.index("purge_box"), types.index("mesh"))
        self.assertEqual(seq["settings"]["retract"], 4.0)
        self.assertEqual(safety.errors(safety.check(seq)), [])
        self.assertEqual(safety.errors(safety.check(seq, SLUG)), [])

    def test_plugin_other_unknown(self):
        c = current.read(status(start="\nKILN_SEQ_PRINT_START {rawparams}"))
        self.assertEqual(c["start"]["layout"], "plugin")
        self.assertIsNone(c["start"]["sequence"])
        c = current.read(status(start="\nG28\nM190 S60\n"))
        self.assertEqual(c["start"]["layout"], "other")
        self.assertIn("isn't Kiln's", c["start"]["note"])
        self.assertEqual(c["start"]["sequence"], blocks.kiln_default("start"))
        c = current.read({})
        for k in ("start", "end", "swap"):
            self.assertEqual(c[k]["layout"], "unknown")
            self.assertEqual(c[k]["sequence"], blocks.kiln_default(k))


class EndAndSwap(unittest.TestCase):
    def test_kiln(self):
        c = current.read(status())
        self.assertEqual((c["end"]["layout"], c["swap"]["layout"]),
                         ("kiln", "kiln"))
        self.assertEqual(c["end"]["sequence"], blocks.kiln_default("end"))

    def test_plugin_and_other(self):
        c = current.read(status(end="\nKILN_SEQ_PRINT_END",
                                t0="\n_KILN_SEQ_SWAP TOOL=0"))
        self.assertEqual((c["end"]["layout"], c["swap"]["layout"]),
                         ("plugin", "plugin"))
        c = current.read(status(end="\nM104 S0", t0="\nAFC_CHANGE TOOL=0"))
        self.assertEqual((c["end"]["layout"], c["swap"]["layout"]),
                         ("other", "other"))
        self.assertIn("T0-T3", c["swap"]["note"])


if __name__ == "__main__":
    unittest.main()
