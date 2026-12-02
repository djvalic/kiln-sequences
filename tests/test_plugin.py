#!/usr/bin/env python3
"""The plugin as Kiln OS loads it: plugin.json, plugin.cfg read as Klipper
reads it, moonraker.conf; with Kiln OS's tools (KILN_TOOLS=<kiln-os>/tools;
tools/check_plugin.py sets it) the plugin manager enabling and loading it
on a stand-in printer as Kiln's own catalog plugin, with the default
plugins (zmod-compat, nopoop), without a warning.

usage: KILN_TOOLS=~/kiln-os/tools python3 tests/test_plugin.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import VERSION  # noqa: E402

NAME = "sequences"


def meta():
    with open(os.path.join(kseq.PLUGIN, "plugin.json")) as f:
        return json.load(f)


def plugin_cfg():
    with open(os.path.join(kseq.PLUGIN, "plugin.cfg")) as f:
        return kseq.read_cfg(f.read())


class Files(unittest.TestCase):
    def test_plugin_json(self):
        m = meta()
        self.assertEqual(m["name"], NAME)
        self.assertEqual(m["version"], VERSION)
        # It loads from 1.12 (read-only there); editing needs 1.13, which
        # the backend checks (service.EDIT_API). requires_os 1.13 would make
        # Kiln skip the plugin on 1.12, read-only page and all.
        self.assertEqual(m["requires_os"], "1.12")
        from kiln_sequences_lib import service
        self.assertEqual(service.EDIT_API, (1, 13))
        self.assertIn("1.13", m["description"])
        self.assertEqual(set(m), {"name", "description", "version", "author",
                                  "url", "requires_os", "requires",
                                  "conflicts"})

    def test_plugin_cfg(self):
        cp = plugin_cfg()
        self.assertIn("gcode_macro KILN_SEQUENCES", cp.sections())
        self.assertTrue(cp.has_option("gcode_macro KILN_SEQUENCES",
                                      "description"))
        inc = [s for s in cp.sections() if s.startswith("include ")]
        self.assertEqual(inc, ["include /home/klipper/printer_data/config/"
                               "kiln-sequences/sequence[s].cfg"])

    def test_moonraker_conf(self):
        with open(os.path.join(kseq.PLUGIN, "moonraker.conf")) as f:
            text = f.read()
        self.assertIn("[kiln_sequences]", text)
        self.assertIn("path: /data/ad5x/plugins/%s\n" % NAME, text)

    def test_no_home_addresses(self):
        bad = []
        for root, dirs, files in os.walk(kseq.PLUGIN):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for fn in files:
                p = os.path.join(root, fn)
                try:
                    with open(p, encoding="utf-8") as f:
                        if ("192." + "168.") in f.read():
                            bad.append(p)
                except (UnicodeDecodeError, OSError):
                    pass
        self.assertEqual(bad, [])

    def test_page_offline(self):
        """Nothing from the internet: no http(s) URLs in the page's files
        (links in comments excepted)."""
        for fn in ("index.html", "app.js", "rules.js", "style.css"):
            with open(os.path.join(kseq.PLUGIN, "web", fn)) as f:
                for ln in f:
                    s = ln.strip()
                    if s.startswith(("//", "/*", "*")):
                        continue
                    self.assertNotIn("http://", s, fn)
                    self.assertNotIn("https://", s, fn)


class RootScript(unittest.TestCase):
    """root/navi_remove.py: only our entry goes, the file keeps the rest."""
    def run_on(self, entries):
        import importlib.util
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, ".theme", "navi.json")
            os.makedirs(os.path.dirname(path))
            if entries is not None:
                with open(path, "w") as f:
                    f.write(entries if isinstance(entries, str) else json.dumps(entries))
            spec = importlib.util.spec_from_file_location(
                "navi_remove", os.path.join(kseq.PLUGIN, "root", "navi_remove.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.PATH = path
            res = mod.main()
            left = None
            if os.path.exists(path):
                with open(path) as f:
                    left = f.read()
            return res, left
        finally:
            shutil.rmtree(tmp)

    def test_only_ours(self):
        other = {"title": "Mine", "href": "/x"}
        res, left = self.run_on([other, {"title": "Sequences", "href": "/server/kiln_sequences/ui"}])
        self.assertEqual(res, "removed")
        self.assertEqual(json.loads(left), [other])

    def test_only_entry_removes_file(self):
        res, left = self.run_on([{"title": "Sequences", "href": "/server/kiln_sequences/ui/"}])
        self.assertTrue(res.startswith("removed"))
        self.assertIsNone(left)

    def test_broken_file_left_alone(self):
        res, left = self.run_on("{not json")
        self.assertTrue(res.startswith("left alone"))
        self.assertEqual(left, "{not json")

    def test_uninstall_runs_root_copy(self):
        with open(os.path.join(kseq.PLUGIN, "root", "uninstall.sh")) as f:
            text = f.read()
        self.assertIn("./navi_remove.py", text)
        self.assertNotIn("PLUGIN_DIR", text.split("\n", 6)[-1])


@unittest.skipUnless(os.environ.get("KILN_TOOLS"), "KILN_TOOLS not set")
class KilnPluginManager(unittest.TestCase):
    def test_enable(self):
        tools = os.environ["KILN_TOOLS"]
        sys.path.insert(0, tools)
        import plugin_harness as kiln
        tmp = tempfile.mkdtemp()
        try:
            cp = plugin_cfg()
            sections = {s: dict(cp.items(s)) for s in cp.sections()
                        if not s.startswith("include ")}
            rig = kiln.Rig(tmp, sections=sections)
            shutil.copytree(kseq.PLUGIN, os.path.join(rig.user, NAME),
                            ignore=shutil.ignore_patterns("__pycache__",
                                                          ".git"))
            m = meta()
            with open(os.path.join(tmp, "catalog.json"), "w") as f:
                json.dump({"plugins": [{
                    "name": NAME, "title": "Sequences",
                    "description": m["description"],
                    "url": "https://github.com/djvalic/kiln-sequences.git",
                    "requires_os": m["requires_os"],
                    "components": ["kiln_sequences"]}]}, f)
            shipped = os.path.join(os.path.dirname(os.path.abspath(tools)),
                                   "klipper", "plugins")
            for other in ("zmod-compat", "nopoop"):
                shutil.copytree(os.path.join(shipped, other),
                                os.path.join(rig.shipped, other),
                                ignore=shutil.ignore_patterns("__pycache__"))
            rig.start()
            # 0.2.2: one root script (root/uninstall.sh, the Mainsail
            # entry), so Kiln asks for ROOT=1 first
            res = rig.gc("ENABLE_PLUGIN", NAME=NAME, RESTART="0")
            self.assertIn("runs code as root", res)
            self.assertNotIn(NAME, rig.enabled())
            res = rig.gc("ENABLE_PLUGIN", NAME=NAME, ROOT="1", RESTART="0")
            self.assertEqual(res, "ok")
            self.assertTrue(rig.root_answer("ok"))
            self.assertIn(NAME, rig.enabled())
            rig.start()
            self.assertIn(NAME, rig.mod.active)
            self.assertEqual(rig.mod.warnings, [])
            for other in ("zmod-compat", "nopoop"):
                self.assertEqual(rig.gc("ENABLE_PLUGIN", NAME=other,
                                        RESTART="0"), "ok")
            rig.start()
            self.assertEqual(rig.mod.warnings, [])
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
