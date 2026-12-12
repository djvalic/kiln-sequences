#!/usr/bin/env python3
"""The page's script runs without an error: tools/dev_server.py (127.0.0.1,
a free port, a temp folder) and tests/page_smoke.js in node with a stand-in
DOM, through every tab for the default and each fixture file, on plugin API
1.13 (editing: the use switches, "default" / learned labels, the printer's
current sequence) and 1.12 (read-only, with the reason; also as
kiln-host of Kiln OS v1.2.0-rc1/rc2 reports it on a 1.13 system). Needs node;
skipped without it. PAGE_SHOTS=<file> keeps the text of each tab.

usage: python3 tests/test_page.py
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
NODE = shutil.which("node")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(NODE, "node not installed")
class Page(unittest.TestCase):
    def test_smoke(self):
        out = self.smoke()
        self.assertIn("Use my print start", out)
        self.assertIn("The printer's current print start", out)
        self.assertIn("Kiln's own print start runs for your prints", out)
        self.assertIn("Reset learned times", out)
        self.assertIn("default", out)
        # The end park's choices (v0.2.4): summary and hidden fields
        self.assertIn("Bed 10 mm down, head to X107.5 Y215", out)
        self.assertIn("Bed down to the bottom switch, head into the purge "
                      "box", out)
        self.assertIn("park fields before: Lower the bed, Bed down (mm), "
                      "Park at, Park X, Park Y", out)
        self.assertIn("park fields after: Lower the bed, Park at\n", out)
        # v0.3.0: every new block added and its form opened; Nozzle guard
        # off only for a file; the purge box count and its reset; what
        # this Kiln (API 1.13 here) can't do before 1.18
        for title in ("Check the loaded spools", "Purge box full check",
                      "First-layer Z nudge", "Nozzle guard off (this file)",
                      "Shake out the purge box", "Chamber light", "Sound",
                      "Aux / exhaust fan"):
            self.assertIn("+ " + title, out.split(
                "start palette with a file: ")[1].split("\n")[0], title)
        for title in ("Brush the nozzle (hot)", "Unload the filament",
                      "Cool the bed for part removal", "Notify",
                      "Shake out the purge box"):
            self.assertIn("+ " + title, out.split(
                "end palette with a file: ")[1].split("\n")[0], title)
        self.assertNotIn("Nozzle guard off", out.split(
            "start palette without a file: ")[1].split("\n")[0])
        self.assertIn("the nozzle guard isn't armed for this file", out)
        self.assertIn("Kiln's number of passes", out)
        self.assertIn("I emptied the purge box (reset)", out)
        self.assertIn("Not counted: no saved print start has a Purge box "
                      "full check", out)
        self.assertIn("has no motion reset at the print end and no brush "
                      "passes", out)
        self.assertIn("Bed off, wait until at most 35 C", out)

    def test_z_mode(self):
        # The start tab names the saved Z mode (KILN_Z_MODE, plugin API
        # 1.14) and what the default's Bed mesh block does with it; without
        # KILN_Z_MODE it says mesh_every_print decides
        out = self.smoke("1.14", ["--z-mode", "auto"])
        self.assertIn("Kiln's Z mode: auto (saved with KILN_Z_MODE)", out)
        self.assertIn("the drift applied within 0.30 mm, else a mesh of "
                      "the print area", out)
        self.assertIn("KILN_Z_MODE MODE=mesh, auto or stock", out)
        out = self.smoke()
        self.assertIn("This Kiln has no KILN_Z_MODE (before plugin API "
                      "1.14): mesh_every_print 1 decides (mesh)", out)

    def test_read_only(self):
        out = self.smoke("1.12")
        self.assertIn("This Kiln OS has plugin API 1.12", out)
        self.assertIn("Editing needs plugin API 1.13", out)

    def test_read_only_kiln_host(self):
        # kiln-host of Kiln OS v1.2.0-rc1/rc2 reports 1.12 on a 1.13 system:
        # the message says which host reported what
        out = self.smoke("1.12", ["--host", "kiln-host", "--os-api", "1.13"])
        self.assertIn("Klipper runs on kiln-host (Kiln's Rust Klipper host), "
                      "which reports plugin API 1.12", out)
        self.assertIn("This Kiln OS itself has 1.13", out)
        self.assertIn("plugin API 1.12 from kiln-host", out)

    def test_other_printer(self):
        # v0.3.4: on another printer than the AD5X (plugin API 1.22's
        # kiln_plugins device, no ad5x_plugins) the page is read-only and
        # says why; the plugin API is read from kiln_plugins
        out = self.smoke("1.22", ["--device", "creator5"])
        self.assertIn("Read-only: not an AD5X", out)
        self.assertIn("Kiln Sequences is made for the Flashforge AD5X "
                      "only, and this printer is creator5", out)
        self.assertIn("plugin API 1.22", out)
        self.assertNotIn("Apply (restart Klipper)", out)
        self.assertNotIn("Save as default", out)
        out = self.smoke("1.22", ["--device", "ad5x"])
        self.assertNotIn("Read-only: not an AD5X", out)
        self.assertNotIn("made for the Flashforge AD5X only", out)
        self.assertIn("Save as default", out)

    def smoke(self, api=None, extra=()):
        port = free_port()
        work = tempfile.mkdtemp()
        srv = subprocess.Popen(
            [sys.executable, os.path.join(PLUGIN, "tools", "dev_server.py"),
             "--port", str(port), "--dir", work] +
            (["--api", api] if api else []) + list(extra),
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            url = "http://127.0.0.1:%d" % port
            for _ in range(50):
                try:
                    urllib.request.urlopen(url + "/server/kiln_sequences/ui",
                                           timeout=1).read()
                    break
                except OSError:
                    time.sleep(.1)
            res = subprocess.run([NODE, os.path.join(HERE, "page_smoke.js"),
                                  url], capture_output=True, text=True,
                                 timeout=180)
            if os.environ.get("PAGE_SHOTS"):
                with open(os.environ["PAGE_SHOTS"], "w") as f:
                    f.write(res.stdout)
            self.assertEqual(res.returncode, 0, res.stdout[-3000:] +
                             res.stderr[-3000:])
            self.assertIn("PAGE OK", res.stdout)
            self.assertIn("Map T0 to slot 3", res.stdout + self._lane(url))
            return res.stdout
        finally:
            srv.terminate()
            srv.wait(timeout=10)
            shutil.rmtree(work, ignore_errors=True)

    def _lane(self, url):
        with urllib.request.urlopen(
                url + "/server/kiln_sequences/file?filename="
                "slug_curled_up_NOBRIMS.gcode", timeout=10) as r:
            return r.read().decode()


if __name__ == "__main__":
    unittest.main()
