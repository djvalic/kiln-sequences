#!/usr/bin/env python3
"""The page's rules (web/rules.js) and the backend's (safety.py) agree: the
same (level, rule, block) for Kiln's default and for broken sequences, with
and without a file, and with the IFS slots' materials (a PETG slot for a
PLA file, the nozzle holding PETG before the first-colour change). Needs
node; skipped without it.

usage: python3 tests/test_rules_js.py
"""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, gcodefile, safety  # noqa: E402

NODE = shutil.which("node")
DRIVER = r"""
const R = require(process.argv[1]);
let buf = '';
process.stdin.on('data', d => buf += d);
process.stdin.on('end', () => {
  const j = JSON.parse(buf);
  const out = j.cases.map(c => R.check(c.seq, j.catalog, c.info, j.limits,
                                       j.defaults, c.slots));
  process.stdout.write(JSON.stringify(out));
});
"""


def key(issues):
    return sorted((i["level"], i["rule"], -1 if i["block"] is None
                   else i["block"]) for i in issues)


PETG1 = {"slot": 1, "type": "PETG"}
PLA3 = {"slot": 3, "type": "PLA"}
SLOTS = (None, {"loaded": PETG1, "first": PETG1},
         {"loaded": PETG1, "first": PLA3}, {"loaded": None, "first": PETG1})


def cases():
    slug = gcodefile.parse(kseq.fixture("slug_curled_up_NOBRIMS.gcode"))
    petg = dict(slug, types=["PETG"], nozzle=240.0, bed=80.0)
    notool = dict(slug, start_tool=None)
    cold_pla = dict(slug, nozzle=200.0)
    base = blocks.kiln_default("start")
    out = []
    rnd = random.Random(7)
    for info in (slug, cold_pla):
        for slots in SLOTS:
            out.append((base, info, slots))
            for i in range(len(base["blocks"])):
                s = kseq.deep(base)
                del s["blocks"][i]
                out.append((s, info, slots))
            low = kseq.deep(base)        # the swap's heat waits for 205 C only
            low["blocks"][4]["params"].update(target=205)
            out.append((blocks.normalize(low, "start"), info, slots))
    for info in (None, slug, petg, notool):
        out.append((base, info))
        # Each block left out in turn, and each moved to the front
        for i in range(len(base["blocks"])):
            s = kseq.deep(base)
            del s["blocks"][i]
            out.append((s, info))
            s = kseq.deep(base)
            s["blocks"].insert(0, s["blocks"].pop(i))
            out.append((s, info))
        # Random shuffles and value changes
        for n in range(15):
            s = kseq.deep(base)
            rnd.shuffle(s["blocks"])
            for b in s["blocks"]:
                if b["type"] == "heat" and rnd.random() < .3:
                    b["params"]["wait"] = rnd.choice(
                        ["none", "reach", "settle", "cool"])
                    b["params"]["wait_temp"] = rnd.choice(
                        ["target", "print", "standby", "brush", 150])
                    b["params"]["target"] = rnd.choice(
                        ["print", "standby", "brush", "off", 200, 140])
            out.append((blocks.normalize(s, "start"), info))
        extra = kseq.deep(base)
        extra["blocks"].insert(3, blocks.block("custom", gcode="M117 x"))
        extra["blocks"].insert(4, blocks.block("purge_box", length=20,
                                               speed=300))
        out.append((blocks.normalize(extra, "start"), info))
    end = blocks.normalize({"kind": "end", "blocks": [
        blocks.block("park_end"), blocks.block("heaters_off", which="bed"),
        blocks.block("custom", gcode="M117 bye")]}, "end")
    out.append((end, None))
    for way in ({"lower": "to_bottom"}, {"where": "purge_box"},
                {"lower": "to_bottom", "where": "purge_box"}):
        out.append((blocks.normalize({"kind": "end", "blocks": [
            blocks.block("park_end", **way), blocks.block("fan_off")]},
            "end"), None))
        out.append((blocks.normalize({"kind": "end", "blocks": [
            blocks.block("park_end", **way), blocks.block("heaters_off")]},
            "end"), None))
    return [c if len(c) == 3 else (c[0], c[1], None) for c in out]


@unittest.skipUnless(NODE, "node not installed")
class Parity(unittest.TestCase):
    def test_same_rules(self):
        cs = cases()
        payload = {
            "catalog": blocks.CATALOG, "limits": blocks.DEFAULT_LIMITS,
            "defaults": blocks.default_settings(),
            "cases": [{"seq": s, "info": i, "slots": sl}
                      for s, i, sl in cs]}
        res = subprocess.run(
            [NODE, "-e", DRIVER, os.path.join(kseq.PLUGIN, "web", "rules.js")],
            input=json.dumps(payload), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        js = json.loads(res.stdout)
        self.assertEqual(len(js), len(cs))
        flagged = 0
        slot_flagged = 0
        for (seq, info, slots), j in zip(cs, js):
            py = safety.check(seq, info, slots=slots)
            self.assertEqual(key(j), key(py), (seq["blocks"], info and
                                               info.get("types"), slots))
            flagged += bool(safety.errors(py))
            if slots and safety.errors(py) and not safety.errors(
                    safety.check(seq, info)):
                slot_flagged += 1      # refused only because of a slot
        self.assertGreater(flagged, len(cs) // 2)
        self.assertGreater(slot_flagged, 10)


if __name__ == "__main__":
    unittest.main()
