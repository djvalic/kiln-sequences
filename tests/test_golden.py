"""The generated AD5X macros, byte for byte, against the goldens.

tests/fixtures/golden/*.cfg were written by 0.3.3's generator (before the
0.3.4 changes) from the stores below, with the first line (the header's
version) cut off, and again by 0.3.5 (the end park into the purge box
within _KILN_BOX_MOTION's limits: only _KILN_SEQ_PARK_END changed).
Every later version must give the same text apart from
that first line, unless a change to the macros is meant: then the goldens
are written again (python3 tests/test_golden.py --write) and the
CHANGELOG says what changed in the macros.

The stores: Kiln's defaults (nothing saved), 0.2.5's saved sequences
(fixtures/sequences_v025.json, with a file of its own), and one with
every block of the catalog in the start and the end, each with every
switch combination that changes the text (use on/off, T0-T3 or not).
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

import kseq  # noqa: F401  (the plugin's library on sys.path)

from kiln_sequences_lib import blocks, generate, store
from kiln_sequences_lib import service as svc_mod

GOLDEN = kseq.fixture("golden")
ALL_ON = {"start": True, "swap": True, "end": True}
ALL_OFF = {"start": False, "swap": False, "end": False}


def every_block_store():
    """Kiln's default start, then every start block (Custom G-code
    included); every end block after Kiln's end; a colour change with
    its own settings; a file with its own start."""
    d = store.empty()
    start = blocks.kiln_default("start")
    extra = []
    for t, c in blocks.CATALOG.items():
        if "start" not in c["kinds"] or t in ("heat", "park_box", "swap",
                                               "home", "soak", "mesh",
                                               "prime_line", "brush"):
            continue
        p = {}
        if t == "custom":
            p["gcode"] = "M117 golden"
        extra.append(blocks.block(t, **p))
    start["blocks"][3:3] = extra
    start["blocks"].insert(1, blocks.block("zcheck"))
    store.set_default(d, "start", blocks.normalize(start, "start"))
    end = blocks.kiln_default("end")
    for t, c in blocks.CATALOG.items():
        if "end" not in c["kinds"] or t in ("park_end", "heaters_off",
                                             "fan_off", "motors_off"):
            continue
        p = {}
        if t == "custom":
            p["gcode"] = "M117 golden end"
        end["blocks"].append(blocks.block(t, **p))
    store.set_default(d, "end", blocks.normalize(end, "end"))
    swap = blocks.kiln_default("swap")
    swap["blocks"][0]["params"].update({"rounds": 2, "temp": 240})
    store.set_default(d, "swap", blocks.normalize(swap, "swap"))
    own = blocks.kiln_default("start")
    own["blocks"].insert(0, blocks.block("guard_off"))
    d["files"]["golden dir/part (1).gcode"] = {
        "size": 12345, "fingerprint": "f00d", "filaments": [],
        "sequences": {"start": blocks.normalize(own, "start")}}
    d["generation"] = 7
    return d


def v025_store():
    with open(kseq.fixture("sequences_v025.json")) as f:
        return json.load(f)


def cases():
    """name -> (store, generate's keyword arguments)"""
    out = {}
    stores = {"empty": store.empty(), "v025": v025_store(),
              "every": every_block_store()}
    for sname, data in stores.items():
        for uname, use in (("off", ALL_OFF), ("on", ALL_ON)):
            for tools in (True, False):
                name = "%s_%s_%s" % (sname, uname,
                                     "tools" if tools else "notools")
                out[name] = (data, {"use": use, "with_tools": tools})
    out["v025_saved_use"] = (stores["v025"], {})
    return out


def body(text):
    """The text without its first line (the version header)."""
    return text.split("\n", 1)[1]


def golden_path(name):
    return os.path.join(GOLDEN, name + ".cfg")


def service_cfg(status):
    """sequences.cfg as the service writes it for 0.2.5's store with a
    status (Klipper ready: refresh_cfg)."""
    tmp = tempfile.mkdtemp(prefix="kseq-golden-")
    try:
        cfg = os.path.join(tmp, "config")
        gc = os.path.join(tmp, "gcodes")
        os.makedirs(os.path.join(cfg, "kiln-sequences"))
        os.makedirs(gc)
        shutil.copy(kseq.fixture("sequences_v025.json"),
                    os.path.join(cfg, "kiln-sequences", "sequences.json"))
        svc = svc_mod.Service(cfg, gc, os_release=os.path.join(tmp, "none"),
                              device_json=os.path.join(tmp, "none"))
        svc.refresh_cfg(status)
        with open(svc.cfg_path) as f:
            return f.read()
    finally:
        shutil.rmtree(tmp)


def sample_status():
    with open(kseq.fixture("sample_status.json")) as f:
        return json.load(f)


def write():
    os.makedirs(GOLDEN, exist_ok=True)
    for name, (data, kw) in cases().items():
        with open(golden_path(name), "w") as f:
            f.write(body(generate.generate(copy.deepcopy(data), **kw)))
    with open(golden_path("service_v025"), "w") as f:
        f.write(body(service_cfg(sample_status())))


class Golden(unittest.TestCase):
    def test_generate_same_as_033(self):
        for name, (data, kw) in cases().items():
            with self.subTest(name=name):
                with open(golden_path(name)) as f:
                    want = f.read()
                got = generate.generate(copy.deepcopy(data), **kw)
                self.assertTrue(got.startswith("# kiln-sequences "))
                self.assertEqual(body(got), want)

    def test_service_same_as_033(self):
        """The service's file on the AD5X: with today's status, with the
        API 1.22 names (kiln_plugins next to ad5x_plugins, as the AD5X has
        both) and with the device named."""
        with open(golden_path("service_v025")) as f:
            want = f.read()
        st = sample_status()
        self.assertEqual(body(service_cfg(st)), want)
        st122 = sample_status()
        st122["ad5x_plugins"]["device"] = {"id": "ad5x", "ad5x": True,
                                           "compatible": []}
        st122["kiln_plugins"] = st122["ad5x_plugins"]
        st122["kiln_sound"] = {}
        self.assertEqual(body(service_cfg(st122)), want)

    def test_cases_cover_every_block(self):
        d = every_block_store()
        used = set(b["type"] for k in ("start", "end", "swap")
                   for b in d["default"][k]["blocks"])
        missing = set(blocks.CATALOG) - used
        self.assertEqual(missing, set())


if __name__ == "__main__":
    if "--write" in sys.argv:
        write()
        print("written to", GOLDEN)
    else:
        unittest.main()
