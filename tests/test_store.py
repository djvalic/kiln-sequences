#!/usr/bin/env python3
"""Per-file keying, the IFS lane's tool-map warning, and the Mainsail menu
file.

- A file's sequence is keyed by its name and keeps the slicer fingerprint
  and size: the same file is "current", a re-slice under the same name
  "stale" ("saved for an older version of this file"); a rename moves it;
  a broken store is kept aside, never lost.
- The lane: the mistake of 2026-12-01 (file T0 red PLA, map T0 -> slot 1
  magenta PETG) is a warning with "map T0 to slot 3"; a matching map has
  none.
- navi.json: our entry added once, yours kept, removed on switch-off.
- At print start (decision 5): an unchanged file runs its own sequence; a
  changed or missing one the default, with a warning.
- Use switches (decision 1): all off in a new store, nothing of Kiln's
  replaced; turning one on saves the printer's current sequence as the
  default when there is none; v0.1's "takeover" reads as all on.
- Below plugin API 1.13 (decision 2): read-only, with the reason; saving
  and turning a switch on are refused, a reset and turning off work.
- bambufy-compat (maintainer, 2026-12-01): while it is enabled the colour change
  switch is refused with the reason, and T0-T3 are never generated, also
  when it is enabled later with the switch on (sequences.cfg is rewritten
  when Klipper is ready, the page says why). T0-T3 only when Klipper
  confirmed that no other plugin drives the IFS (ensure_cfg at
  Moonraker's start: left out).
- Live start values: Kiln's PRINT_START variables are confirmed to Klipper
  only when every start that follows them passes the rules with them.
- File modes (Kiln issue #31: config files readable by klipper and
  www-data): sequences.cfg, sequences.json, learned.json and navi.json are
  written 0644 and a new folder 0755, whatever the umask; files an older
  version wrote 0600 become 0644 at the next start; other bits are kept.
- Plugin updates (v0.3.1): when Klipper is ready, a sequences.cfg an
  older version wrote (fixtures/sequences_v025.*) is regenerated from the
  store with the new generator, the saved sequences and T0-T3 kept; an
  unchanged file isn't written; never during a print or without a status;
  a store that fails a rule leaves both files.
- Pause text (v0.3.2): Kiln OS v1.2.2 (plugin API 1.19) parks a pause over
  the purge box; the "Cancel & pause" tab says so from _KILN_PAUSE_PARK's
  variables, says "no park" below 1.19 or with the park switched off, and
  names both ways when nothing tells which Kiln it is.

usage: python3 tests/test_store.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, gcodefile, ifslane, navi  # noqa: E402
from kiln_sequences_lib import VERSION, generate, service, store  # noqa: E402
from kiln_sequences_lib.service import Service  # noqa: E402

SLUG_SRC = kseq.fixture("slug_curled_up_NOBRIMS.gcode")


class Keying(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg = os.path.join(self.d, "config")
        self.gc = os.path.join(self.d, "gcodes")
        os.makedirs(self.cfg)
        os.makedirs(os.path.join(self.gc, "sub"))
        self.slug = os.path.join(self.gc, "sub", "slug.gcode")
        shutil.copy(SLUG_SRC, self.slug)
        self.st = kseq.load_status()
        self.svc = Service(self.cfg, self.gc)
        seq = blocks.kiln_default("start")
        seq["blocks"].insert(3, blocks.block("dwell", seconds=3))
        self.svc.save({"target": "file", "filename": "sub/slug.gcode",
                       "kind": "start", "sequence": seq}, self.st)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_current_then_stale(self):
        svc = Service(self.cfg, self.gc)      # read back from disk
        f = svc.file("sub/slug.gcode", self.st)
        self.assertEqual(f["status"], "current")
        self.assertEqual(f["source"], {"start": "file", "swap": "kiln",
                                       "end": "kiln"})
        self.assertEqual(f["sequences"]["start"]["blocks"][3]["type"],
                         "dwell")
        # Sliced again under the same name (same size even)
        with open(self.slug) as fh:
            text = fh.read()
        with open(self.slug, "w") as fh:
            fh.write(text.replace("at 07:56:49", "at 09:00:00", 1))
        self.assertEqual(svc.file("sub/slug.gcode", self.st)["status"],
                         "stale")
        listing = svc.list_files([{"path": "sub/slug.gcode", "size": 1,
                                   "modified": 2}])
        self.assertEqual(listing[0]["sequence"], "stale")
        # Saving again brings it up to date
        svc.save({"target": "file", "filename": "sub/slug.gcode",
                  "kind": "start",
                  "sequence": f["sequences"]["start"]}, self.st)
        self.assertEqual(svc.file("sub/slug.gcode", self.st)["status"],
                         "current")

    def test_generated_map(self):
        with open(self.svc.cfg_path) as f:
            cfg = kseq.read_cfg(f.read())
        files = kseq.macro_vars(cfg, "gcode_macro _KILN_SEQ_FILES")["files"]
        self.assertEqual(list(files), ["sub/slug.gcode"])
        self.assertEqual(files["sub/slug.gcode"]["size"],
                         os.path.getsize(self.slug))

    def test_file_filaments_kept(self):
        """The file's tools (material family, colour) are kept with its
        sequences, for its Check the loaded spools block."""
        e = self.svc.data["files"]["sub/slug.gcode"]
        self.assertEqual(e["filaments"], [[0, "PLA", e["filaments"][0][2]]])
        self.assertTrue(e["filaments"][0][2].startswith("#"))
        self.assertEqual(store.filaments({
            "tools_used": [0, 2, 5, "x"], "types": ["PETG-CF", "", "PLA"],
            "colors": ["#00FF00"]}),
            [[0, "PETG", "#00FF00"], [2, "PLA", ""]])
        self.assertEqual(store.filaments({}), [])

    def test_other_file_has_default(self):
        shutil.copy(SLUG_SRC, os.path.join(self.gc, "slug2.gcode"))
        f = self.svc.file("slug2.gcode", self.st)
        self.assertEqual(f["status"], "none")
        self.assertEqual(f["source"]["start"], "kiln")

    def test_rename_and_missing(self):
        self.assertTrue(self.svc.on_file_moved("sub/slug.gcode",
                                               "renamed.gcode"))
        self.assertIn("renamed.gcode", self.svc.data["files"])
        listing = self.svc.list_files([])
        self.assertEqual(listing, [{"path": "renamed.gcode", "size": None,
                                    "modified": None,
                                    "sequence": "missing"}])

    def test_reset(self):
        self.svc.reset({"target": "file", "filename": "sub/slug.gcode",
                        "kind": "start"}, self.st)
        self.assertEqual(self.svc.data["files"], {})

    def test_paths_refused(self):
        for bad in ("../x.gcode", "/etc/passwd", "sub/../../x", ""):
            with self.assertRaises(blocks.SequenceError):
                self.svc.file_path(bad)

    def test_broken_store_kept(self):
        with open(self.svc.store_path, "w") as f:
            f.write("{not json")
        data = store.load(self.svc.store_path)
        self.assertIn("broken", data)
        kept = [n for n in os.listdir(self.svc.dir) if ".broken-" in n]
        self.assertEqual(len(kept), 1)


class PrintStart(unittest.TestCase):
    """Service.print_start_check and the ok list Klipper gets."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg = os.path.join(self.d, "config")
        self.gc = os.path.join(self.d, "gcodes")
        os.makedirs(self.cfg)
        os.makedirs(self.gc)
        self.slug = os.path.join(self.gc, "slug.gcode")
        shutil.copy(SLUG_SRC, self.slug)
        self.st = kseq.load_status()
        self.svc = Service(self.cfg, self.gc)
        self.svc.save({"target": "file", "filename": "slug.gcode",
                       "kind": "start",
                       "sequence": blocks.kiln_default("start")}, self.st)
        self.svc.settings({"use": {"start": True}}, self.st)
        with open(self.svc.cfg_path) as f:
            cp = kseq.read_cfg(f.read())
        self.st["gcode_macro _KILN_SEQ_FILES"] = kseq.macro_vars(
            cp, "gcode_macro _KILN_SEQ_FILES")

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_unchanged(self):
        r = self.svc.print_start_check("slug.gcode", self.st)
        self.assertEqual(r, {"status": "unchanged", "own": True,
                             "message": None})
        self.assertEqual(self.svc.verified(self.st), [1])
        self.assertTrue(self.svc.ok_gcode(self.st).endswith("VALUE=[1]"))

    def test_changed(self):
        with open(self.slug) as f:
            text = f.read()
        with open(self.slug, "w") as f:
            f.write(text.replace("at 07:56:49", "at 09:00:00", 1))
        r = self.svc.print_start_check("slug.gcode", self.st)
        self.assertEqual((r["status"], r["own"]), ("changed", False))
        self.assertIn("uses the default sequence", r["message"])
        self.assertEqual(self.svc.verified(self.st), [])

    def test_missing(self):
        os.unlink(self.slug)
        r = self.svc.print_start_check("slug.gcode", self.st)
        self.assertEqual((r["status"], r["own"]), ("missing", False))
        self.assertIn("can't be found", r["message"])
        self.assertTrue(self.svc.ok_gcode(self.st).endswith("VALUE=[]"))

    def test_no_own_sequence_or_not_in_use(self):
        r = self.svc.print_start_check("other.gcode", self.st)
        self.assertEqual(r["status"], "none")
        self.st["gcode_macro _KILN_SEQ_FILES"]["use_start"] = 0
        os.unlink(self.slug)
        r = self.svc.print_start_check("slug.gcode", self.st)
        self.assertEqual((r["status"], r["message"]), ("none", None))

    def test_no_loaded_map(self):
        del self.st["gcode_macro _KILN_SEQ_FILES"]
        self.assertIsNone(self.svc.ok_gcode(self.st))
        # The store's map stands in for the check itself
        r = self.svc.print_start_check("slug.gcode", self.st)
        self.assertEqual(r["status"], "unchanged")


class UseSwitches(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = kseq.load_status()
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))
        os.makedirs(self.svc.gcodes_dir)

    def tearDown(self):
        shutil.rmtree(self.d)

    def names(self):
        with open(self.svc.cfg_path) as f:
            return [x.split(" ", 1)[1] for x in kseq.read_cfg(
                f.read()).sections()]

    def test_new_store_replaces_nothing(self):
        self.assertEqual(store.uses(self.svc.data),
                         {"start": False, "swap": False, "end": False})
        self.svc.ensure_cfg(self.st)
        for n in ("PRINT_START", "PRINT_END", "T0"):
            self.assertNotIn(n, self.names())
        st = self.svc.state(self.st)
        self.assertEqual(st["use"], {"start": False, "swap": False,
                                     "end": False})
        self.assertNotIn("takeover", st)

    def test_on_saves_current_as_default(self):
        """The printer's v1.2 start with standby_temp 150 (local.cfg):
        switching the start on keeps exactly that running."""
        st = kseq.deep(self.st)
        with open(kseq.fixture("print_start_v12.cfg")) as f:
            cp = kseq.read_cfg(f.read())
        st["configfile"]["settings"]["gcode_macro print_start"] = {
            "gcode": cp.get("gcode_macro PRINT_START", "gcode")}
        st["gcode_macro PRINT_START"]["standby_temp"] = 150
        cur = self.svc.state(st)
        self.assertEqual(cur["current"]["start"]["layout"], "v1.2")
        self.assertEqual(cur["defaults"]["start"]["settings"][
            "standby_temp"], 150)
        self.assertEqual(cur["default_source"]["start"], "printer")
        self.svc.settings({"use": {"start": True}}, st)
        self.assertEqual(self.svc.data["default"]["start"]["settings"][
            "standby_temp"], 150)
        self.assertIn("PRINT_START", self.names())
        self.assertNotIn("PRINT_END", self.names())
        self.assertEqual(self.svc.state(st)["default_source"]["start"],
                         "default")
        # Off again: nothing replaced, the saved default kept
        self.svc.settings({"use": {"start": False}}, st)
        self.assertNotIn("PRINT_START", self.names())
        self.assertIsNotNone(self.svc.data["default"]["start"])

    def test_bad_use_payload(self):
        for bad in ({"start": 1}, {"chamber": True}, ["start"]):
            with self.assertRaises(blocks.SequenceError):
                self.svc.settings({"use": bad}, self.st)

    def test_takeover_store_reads_as_all_on(self):
        os.makedirs(self.svc.dir)
        with open(self.svc.store_path, "w") as f:
            json.dump({"version": 1, "generation": 2, "takeover": True,
                       "advanced": False, "default": {}, "files": {}}, f)
        d = store.load(self.svc.store_path)
        self.assertEqual(store.uses(d), {"start": True, "swap": True,
                                         "end": True})
        self.assertNotIn("takeover", d)


BAMBUFY_LINE = "[include /usr/share/ad5x/plugins/bambufy-compat/plugi[n].cfg]\n"


class ToolChanges(unittest.TestCase):
    """T0-T3: bambufy-compat, another IFS driver, or nothing confirmed."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = kseq.load_status()
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))
        os.makedirs(self.svc.gcodes_dir)

    def tearDown(self):
        shutil.rmtree(self.d)

    def names(self):
        with open(self.svc.cfg_path) as f:
            return [x.split(" ", 1)[1] for x in kseq.read_cfg(
                f.read()).sections()]

    def bambufy(self, how):
        st = kseq.deep(self.st)
        if how == "klipper":
            st["ad5x_plugins"]["enabled"] = ["zmod-compat", "bambufy-compat",
                                             "sequences"]
        else:       # enabled in plugins.cfg, Klipper not restarted yet
            os.makedirs(self.svc.config_dir, exist_ok=True)
            with open(os.path.join(self.svc.config_dir, "plugins.cfg"),
                      "w") as f:
                f.write(BAMBUFY_LINE)
        return st

    def test_switch_refused_with_bambufy(self):
        for how in ("klipper", "plugins.cfg"):
            st = self.bambufy(how)
            with self.assertRaises(blocks.SequenceError) as e:
                self.svc.settings({"use": {"swap": True}}, st)
            self.assertIn("bambufy-compat is enabled", str(e.exception))
            self.assertIn("DISABLE_PLUGIN NAME=bambufy-compat",
                          str(e.exception))
            self.assertFalse(store.uses(self.svc.data)["swap"])
            state = self.svc.state(st)
            self.assertEqual(state["tool_clash"], "bambufy-compat")
            self.assertIn("bambufy-compat", state["tools_blocked"])
            # The other switches still work
            self.svc.settings({"use": {"end": True}}, st)
            self.assertIn("PRINT_END", self.names())
            self.assertNotIn("T0", self.names())
            self.svc.settings({"use": {"end": False}}, st)
            os.path.exists(os.path.join(self.svc.config_dir, "plugins.cfg")) \
                and os.unlink(os.path.join(self.svc.config_dir, "plugins.cfg"))

    def test_enabled_later_leaves_tools_out(self):
        self.svc.settings({"use": {"swap": True}}, self.st)
        self.assertIn("T0", self.names())
        gen = self.svc.data["generation"]
        self.assertFalse(self.svc.refresh_tools(self.st))
        st = self.bambufy("plugins.cfg")
        self.assertTrue(self.svc.refresh_tools(st))     # Klipper ready
        self.assertNotIn("T0", self.names())
        self.assertIn("_KILN_SEQ_SWAP", self.names())
        self.assertTrue(store.uses(self.svc.data)["swap"])   # still on
        self.assertEqual(self.svc.data["generation"], gen + 1)
        self.assertTrue(self.svc.state(st)["restart_needed"])
        self.assertIn("bambufy-compat", self.svc.state(st)["tools_blocked"])
        # Any later save keeps them out; turning the switch off works
        self.svc.save({"target": "default", "kind": "end",
                       "sequence": blocks.kiln_default("end")}, st)
        self.assertNotIn("T0", self.names())
        self.svc.settings({"use": {"swap": False}}, st)
        # Disabled again: back in after the next ready, switch on again
        os.unlink(os.path.join(self.svc.config_dir, "plugins.cfg"))
        self.svc.settings({"use": {"swap": True}}, self.st)
        self.assertIn("T0", self.names())

    def test_ensure_cfg_unconfirmed_leaves_tools_out(self):
        """At Moonraker's start Klipper hasn't said which plugin drives
        the IFS: sequences.cfg is written without T0-T3."""
        self.svc.data["use"] = {"start": True, "swap": True, "end": True}
        self.assertTrue(self.svc.ensure_cfg({}))
        n = self.names()
        self.assertIn("PRINT_START", n)
        self.assertNotIn("T0", n)
        self.assertIn("couldn't confirm",
                      self.svc.tools_blocked({}))
        # Klipper ready: confirmed, T0-T3 written (a restart loads them)
        self.assertTrue(self.svc.refresh_tools(self.st))
        self.assertIn("T0", self.names())
        # A commit without status afterwards keeps what Klipper said
        self.svc.commit({})
        self.assertIn("T0", self.names())

    def test_commit_unconfirmed_or_owner(self):
        self.svc.data["use"] = {"start": False, "swap": True, "end": False}
        self.svc.commit({})
        self.assertNotIn("T0", self.names())
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["ifs_owner"] = "afc-ifs"
        self.svc.commit(st)
        self.assertNotIn("T0", self.names())
        self.assertIn("afc-ifs", self.svc.tools_blocked(st))
        # Klipper doesn't list the plugins and plugins.cfg can't be read
        st = kseq.deep(self.st)
        del st["ad5x_plugins"]["enabled"]
        svc = Service(os.path.join(self.d, "other"), self.svc.gcodes_dir)
        self.assertIn("couldn't confirm", svc.tools_blocked(st))


V12_VARS = {"mesh_every_print": 1, "adaptive_mesh": 1, "retract": 3,
            "standby_temp": 140, "brush_temp": 180, "z_speed": 15,
            "z_lift": 5, "box_z": 5, "soak_per_degree": 3, "soak_max": 600,
            "soak_mode": "time", "soak_points": 1}


class LiveValues(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = kseq.load_status()
        self.st["gcode_macro PRINT_START"] = dict(V12_VARS)
        self.st["gcode_macro _KILN_SEQ_FILES"] = {"files": {}, "ok": []}
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))
        os.makedirs(self.svc.gcodes_dir)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_confirmed(self):
        self.st["gcode_macro PRINT_START"].update(standby_temp=150,
                                                  soak_max=300)
        g, problem = self.svc.live_gcode(self.st)
        self.assertEqual(problem, "")
        self.assertEqual(g, "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES "
                         "VARIABLE=live VALUE=[150,180,3,15,5,5,3,300,0,1]")

    def test_breaking_values_not_confirmed(self):
        """soak_mode "probe" with a saved start that has no standby
        settle before its soak would probe hot: not confirmed, the saved
        values run, and Moonraker says why."""
        self.svc.save({"target": "default", "kind": "start",
                       "sequence": blocks.kiln_default("start")}, self.st)
        self.st["gcode_macro PRINT_START"]["soak_mode"] = "probe"
        g, problem = self.svc.live_gcode(self.st)
        self.assertTrue(g.endswith("VALUE=[]"))
        self.assertIn("your default start", problem)
        self.assertIn("standby", problem)
        # Its soak frozen (mode no longer live): nothing breaks
        seq = blocks.kiln_default("start")
        seq["live"].remove("soak_mode")
        self.svc.save({"target": "default", "kind": "start",
                       "sequence": seq}, self.st)
        g, problem = self.svc.live_gcode(self.st)
        self.assertEqual(problem, "")
        self.assertTrue(g.endswith(",1,1]"))

    def test_missing_or_out_of_range(self):
        for k, v in (("standby_temp", None), ("standby_temp", 400),
                     ("soak_mode", "sometimes")):
            st = kseq.deep(self.st)
            if v is None:
                del st["gcode_macro PRINT_START"][k]
            else:
                st["gcode_macro PRINT_START"][k] = v
            g, problem = self.svc.live_gcode(st)
            self.assertTrue(g.endswith("VALUE=[]"), (k, v))
        st = kseq.deep(self.st)
        del st["gcode_macro _KILN_SEQ_FILES"]       # not loaded: nothing sent
        self.assertEqual(self.svc.live_gcode(st), (None, ""))

    def test_live_names_checked(self):
        seq = blocks.kiln_default("start")
        seq["live"] = ["standby_temp", "chamber_temp"]
        with self.assertRaises(blocks.SequenceError):
            blocks.normalize(seq, "start")
        seq["live"] = "standby_temp"
        with self.assertRaises(blocks.SequenceError):
            blocks.normalize(seq, "start")
        seq["live"] = ["soak_max", "standby_temp"]
        self.assertEqual(blocks.normalize(seq, "start")["live"],
                         ["standby_temp", "soak_max"])


class ReadOnly(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = kseq.load_status()
        self.st["ad5x_plugins"]["api_version"] = "1.12"
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))
        os.makedirs(self.svc.gcodes_dir)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_read_only_below_113(self):
        st = self.svc.state(self.st)
        self.assertTrue(st["read_only"])
        self.assertIn("plugin API 1.12", st["read_only_reason"])
        self.assertIn("1.13", st["read_only_reason"])
        self.assertEqual(st["edit_api"], "1.13")
        with self.assertRaises(blocks.SequenceError) as e:
            self.svc.save({"target": "default", "kind": "start",
                           "sequence": blocks.kiln_default("start")},
                          self.st)
        self.assertIn("read-only", str(e.exception))
        with self.assertRaises(blocks.SequenceError):
            self.svc.settings({"use": {"start": True}}, self.st)
        # Turning off and resetting always work
        self.svc.settings({"use": {"start": False}}, self.st)
        self.svc.reset({"target": "default", "kind": "all"}, self.st)

    def test_switches_off_in_cfg_below_113(self):
        self.svc.data["use"] = {"start": True, "swap": True, "end": True}
        self.svc.commit(self.st)
        with open(self.svc.cfg_path) as f:
            names = [x.split(" ", 1)[1] for x in kseq.read_cfg(
                f.read()).sections()]
        self.assertNotIn("PRINT_START", names)
        self.assertNotIn("T0", names)

    def test_os_release(self):
        p = os.path.join(self.d, "os-release")
        with open(p, "w") as f:
            f.write('NAME="Kiln OS"\nAD5X_PLUGIN_API="1.13"\n')
        svc = Service(self.svc.config_dir, self.svc.gcodes_dir, os_release=p)
        self.assertFalse(svc.read_only({}))
        self.assertTrue(svc.read_only(self.st))     # the printer's word wins
        svc = Service(self.svc.config_dir, self.svc.gcodes_dir,
                      os_release=os.path.join(self.d, "none"))
        self.assertTrue(svc.read_only({}))          # unknown: read-only

    def test_reason_names_who_reported(self):
        """The read-only message says which host (or os-release) reported
        which version: kiln-host of Kiln OS v1.2.0-rc1/rc2 says 1.12 on a
        1.13 system, and testers see why."""
        p = os.path.join(self.d, "os-release")
        with open(p, "w") as f:
            f.write('AD5X_PLUGIN_API="1.13"\n')
        svc = Service(self.svc.config_dir, self.svc.gcodes_dir, os_release=p)
        st = dict(self.st, ad5x_plugins=dict(self.st["ad5x_plugins"],
                                             host="kiln-host"))
        r = svc.state(st)
        self.assertTrue(r["read_only"])
        self.assertEqual(r["api_source"], "kiln-host")
        self.assertIn("Klipper runs on kiln-host (Kiln's Rust Klipper host), "
                      "which reports plugin API 1.12.", r["read_only_reason"])
        self.assertIn("This Kiln OS itself has 1.13 (/usr/lib/os-release",
                      r["read_only_reason"])
        self.assertIn("Editing needs plugin API 1.13", r["read_only_reason"])
        # Python klippy reporting 1.12: named, no kiln-host note
        st["ad5x_plugins"]["host"] = "klippy"
        r = svc.read_only_reason(st)
        self.assertIn("Klipper runs on Python klippy, which reports plugin "
                      "API 1.12.", r)
        self.assertNotIn("kiln-host", r)
        # kiln-host on a system that is 1.12 too: no "by mistake"
        st["ad5x_plugins"]["host"] = "kiln-host"
        with open(p, "w") as f:
            f.write('AD5X_PLUGIN_API="1.12"\n')
        r = Service(self.svc.config_dir, self.svc.gcodes_dir,
                    os_release=p).read_only_reason(st)
        self.assertIn("kiln-host", r)
        self.assertNotIn("by mistake", r)
        # Before 1.13 Klipper has no host field
        r = self.svc.read_only_reason(self.st)
        self.assertIn("This Kiln OS has plugin API 1.12 (as Klipper "
                      "reports it).", r)
        self.assertEqual(self.svc.api_source(self.st), "klipper")
        # Only os-release
        st = {"ad5x_plugins": {"ifs_owner": "", "enabled": []}}
        with open(p, "w") as f:
            f.write('AD5X_PLUGIN_API="1.12"\n')
        svc = Service(self.svc.config_dir, self.svc.gcodes_dir, os_release=p)
        self.assertEqual(svc.api_source(st), "os-release")
        self.assertIn("1.12 (/usr/lib/os-release; Klipper hasn't reported",
                      svc.read_only_reason(st))
        # Nothing known
        svc0 = Service(self.svc.config_dir, self.svc.gcodes_dir,
                       os_release=os.path.join(self.d, "none"))
        self.assertEqual(svc0.api_source(st), "")
        self.assertIn("unknown", svc0.read_only_reason(st))
        # 1.13 from kiln-host (rc3 on): editable, no message
        st = dict(self.st, ad5x_plugins=dict(self.st["ad5x_plugins"],
                                             api_version="1.13",
                                             host="kiln-host"))
        self.assertFalse(svc.read_only(st))
        self.assertEqual(svc.read_only_reason(st), "")


class Lane(unittest.TestCase):
    def setUp(self):
        self.st = kseq.load_status()
        self.info = gcodefile.parse(SLUG_SRC)

    def test_todays_mistake(self):
        lane = ifslane.lane(self.info, self.st["ifs"],
                            self.st["ifs_materials"])
        t0 = lane["tools"][0]
        self.assertEqual((t0["tool"], t0["slot"]), (0, 1))
        self.assertEqual(len(t0["problems"]), 2)
        self.assertIn("the file wants PLA, slot 1 has PETG", t0["problems"])
        self.assertEqual(t0["suggest"], 3)
        self.assertEqual(lane["fixes"], [{"tool": 0, "slot": 3,
                                          "gcode": "IFS_MAP_TOOL TOOL=0 SLOT=3"}])
        self.assertIn("Map T0 to slot 3?", lane["warnings"][0])
        self.assertEqual(lane["nozzle"], 1)

    def test_matching_map(self):
        st = kseq.deep(self.st)
        st["ifs"]["tool_map"]["0"] = 3
        lane = ifslane.lane(self.info, st["ifs"], st["ifs_materials"])
        self.assertEqual(lane["warnings"], [])
        self.assertEqual(lane["tools"][0]["problems"], [])

    def test_empty_slot_and_colour_only(self):
        st = kseq.deep(self.st)
        st["ifs"]["tool_map"]["0"] = 4
        lane = ifslane.lane(self.info, st["ifs"], st["ifs_materials"])
        self.assertIn("slot 4 is empty", lane["tools"][0]["problems"])
        st["ifs"]["tool_map"]["0"] = 2      # white PLA: colour only
        lane = ifslane.lane(self.info, st["ifs"], st["ifs_materials"])
        self.assertEqual(len(lane["tools"][0]["problems"]), 1)
        self.assertIn("colour", lane["tools"][0]["problems"][0])

    def test_two_tools_one_slot(self):
        info = dict(self.info, tools_used=[0, 1])
        st = kseq.deep(self.st)
        st["ifs"]["tool_map"].update({"0": 3, "1": 3})
        lane = ifslane.lane(info, st["ifs"], st["ifs_materials"])
        self.assertTrue(any("T0, T1 all load slot 3" in w
                            for w in lane["warnings"]))

    def test_family(self):
        for t, f in (("PLA", "PLA"), ("PLA+", "PLA"), ("Matte PLA", "PLA"),
                     ("PETG-CF", "PETG"), ("PET", "PET"), ("PA12-CF", "PA"),
                     ("ABS", "ABS"), ("", ""), ("Wood", "")):
            self.assertEqual(ifslane.family(t), f, t)

    def test_map_tool_command(self):
        svc = Service(tempfile.mkdtemp(), tempfile.mkdtemp())
        self.assertEqual(svc.map_tool_gcode({"tool": 0, "slot": 3}, self.st),
                         "IFS_MAP_TOOL TOOL=0 SLOT=3")
        for bad in ({"tool": 4, "slot": 1}, {"tool": 0, "slot": 5},
                    {"tool": "x", "slot": 1}):
            with self.assertRaises(blocks.SequenceError):
                svc.map_tool_gcode(bad, self.st)
        st = kseq.deep(self.st)
        st["print_stats"]["state"] = "printing"
        with self.assertRaises(blocks.SequenceError):
            svc.map_tool_gcode({"tool": 0, "slot": 3}, st)


class FileModes(unittest.TestCase):
    """mkstemp makes 0600 files: v0.2.0 left sequences.cfg -rw------- on
    the printer. Run with umask 077 so nothing comes from the umask."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old_umask = os.umask(0o077)
        self.st = kseq.load_status()
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"))

    def tearDown(self):
        os.umask(self.old_umask)
        shutil.rmtree(self.d)

    def mode(self, p):
        return oct(os.stat(p).st_mode & 0o777)

    def test_written_0644(self):
        self.svc.commit(self.st)
        self.assertEqual(self.mode(self.svc.cfg_path), "0o644")
        self.assertEqual(self.mode(self.svc.store_path), "0o644")
        self.assertEqual(self.mode(self.svc.dir), "0o755")
        self.svc.learned.add("home", 30.0)
        self.svc.learned.save()
        self.assertEqual(self.mode(self.svc.learned_path), "0o644")
        cfg = self.svc.config_dir
        self.assertEqual(navi.add(cfg), "added")
        self.assertEqual(self.mode(navi.path_for(cfg)), "0o644")
        self.assertEqual(self.mode(os.path.dirname(navi.path_for(cfg))),
                         "0o755")
        # No temp file left behind
        self.assertFalse([f for f in os.listdir(self.svc.dir)
                          if f.startswith(".tmp-")])

    def test_rewrite_repairs_0600_keeps_other_bits(self):
        self.svc.commit(self.st)
        os.chmod(self.svc.cfg_path, 0o600)
        os.chmod(self.svc.store_path, 0o664)
        self.svc.commit(self.st)
        self.assertEqual(self.mode(self.svc.cfg_path), "0o644")
        self.assertEqual(self.mode(self.svc.store_path), "0o664")

    def test_start_repairs_0600(self):
        """What v0.2.0 left: at Moonraker's start (ensure_cfg) the files
        become readable without being rewritten."""
        self.svc.commit(self.st)
        self.svc.learned.add("home", 30.0)
        self.svc.learned.save()
        for p in (self.svc.cfg_path, self.svc.store_path,
                  self.svc.learned_path):
            os.chmod(p, 0o600)
        os.chmod(self.svc.dir, 0o700)
        with open(self.svc.cfg_path) as f:
            before = f.read()
        self.assertFalse(self.svc.ensure_cfg({}))       # not rewritten
        with open(self.svc.cfg_path) as f:
            self.assertEqual(f.read(), before)
        for p in (self.svc.cfg_path, self.svc.store_path,
                  self.svc.learned_path):
            self.assertEqual(self.mode(p), "0o644", p)
        self.assertEqual(self.mode(self.svc.dir), "0o755")
        self.assertFalse(store.make_readable(self.svc.cfg_path))
        self.assertFalse(store.make_readable(
            os.path.join(self.d, "missing")))


class Upgrade(unittest.TestCase):
    """After an update of the plugin, Klipper ready: sequences.cfg is
    regenerated from sequences.json with this version's generator (the
    0.3.0 end fix reaches a file 0.2.5 wrote), the saved sequences kept,
    T0-T3 as Klipper's status says; never during a print or without a
    status; no write when nothing differs."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg = os.path.join(self.d, "config")
        self.gc = os.path.join(self.d, "gcodes")
        os.makedirs(os.path.join(self.cfg, "kiln-sequences"))
        os.makedirs(self.gc)
        shutil.copy(SLUG_SRC, os.path.join(self.gc, "slug.gcode"))
        # What 0.2.5 left (tests/fixtures: made with 0.2.5's code from a
        # store with the three switches on, its own end default with a
        # 7 s dwell, slug.gcode's own start with a 3 s dwell, T0-T3 in)
        for ext in ("cfg", "json"):
            shutil.copy(kseq.fixture("sequences_v025." + ext),
                        os.path.join(self.cfg, "kiln-sequences",
                                     "sequences." + ext))
        self.st = kseq.load_status()
        self.svc = Service(self.cfg, self.gc)

    def tearDown(self):
        shutil.rmtree(self.d)

    def text(self):
        with open(self.svc.cfg_path) as f:
            return f.read()

    def store_json(self):
        with open(self.svc.store_path) as f:
            return json.load(f)

    def end_default(self):
        cp = kseq.read_cfg(self.text())
        return cp.get("gcode_macro _KILN_SEQ_END_DEFAULT", "gcode")

    def test_v025_file_regenerated(self):
        before = self.store_json()
        self.assertEqual(generate.header_version(self.text()), "0.2.5")
        self.assertNotIn("_RESTORE_Z_OFFSET", self.end_default())
        self.assertFalse(self.svc.ensure_cfg({}))     # Moonraker's start
        self.assertEqual(generate.header_version(self.text()), "0.2.5")
        res = self.svc.refresh_cfg(self.st)           # Klipper ready
        self.assertEqual(res, {"written": True, "tools": False,
                               "deferred": False, "old": "0.2.5",
                               "version": VERSION})
        text = self.text()
        self.assertEqual(generate.header_version(text), VERSION)
        end = self.end_default()
        self.assertIn("_KILN_MOTION_RESET", end)
        self.assertIn("_RESTORE_Z_OFFSET", end)
        self.assertIn("G4 P7000", end)                # the saved dwell
        # The file's own start, the switches and T0-T3 (confirmed) kept
        names = [x.split(" ", 1)[1] for x in kseq.read_cfg(text).sections()]
        for n in ("PRINT_START", "PRINT_END", "T0", "T3",
                  "_KILN_SEQ_START_" + generate.file_id("slug.gcode")):
            self.assertIn(n, names)
        after = self.store_json()
        self.assertEqual(after["generation"], before["generation"] + 1)
        for k in ("default", "files", "use", "advanced"):
            self.assertEqual(after[k], before[k], k)
        st = kseq.deep(self.st)
        st["gcode_macro _KILN_SEQ_FILES"] = {"generation":
                                             before["generation"]}
        self.assertTrue(self.svc.state(st)["restart_needed"])
        # The same as this version writes from the store; once only
        self.assertEqual(text, Service(self.cfg, self.gc)._generate(self.st))
        self.assertFalse(self.svc.refresh_cfg(self.st)["written"])
        self.assertFalse(Service(self.cfg, self.gc).refresh_cfg(
            self.st)["written"])
        self.assertEqual(self.store_json()["generation"],
                         before["generation"] + 1)

    def test_no_change_no_write(self):
        self.svc.refresh_cfg(self.st)
        gen = self.svc.data["generation"]
        os.utime(self.svc.cfg_path, ns=(1, 1))
        svc = Service(self.cfg, self.gc)          # Moonraker restarted
        self.assertFalse(svc.ensure_cfg({}))
        res = svc.refresh_cfg(self.st)
        self.assertEqual((res["written"], res["tools"], res["deferred"],
                          res["old"]), (False, False, False, VERSION))
        self.assertEqual(os.stat(svc.cfg_path).st_mtime_ns, 1)
        self.assertEqual(svc.data["generation"], gen)

    def test_deterministic_after_reload(self):
        """A save from the page (keys in any order) and the same store read
        back after a restart generate the same bytes: no rewrite, no
        warning after every Moonraker restart."""
        st = self.st
        for kind in ("start", "swap", "end"):
            seq = blocks.kiln_default(kind)
            seq = json.loads(json.dumps(seq), object_pairs_hook=lambda p:
                             dict(reversed(p)))
            self.svc.save({"target": "default", "kind": kind,
                           "sequence": seq}, st)
        written = self.text()
        svc = Service(self.cfg, self.gc)
        self.assertEqual(svc._generate(st), written)
        self.assertFalse(svc.refresh_cfg(st)["written"])

    def test_not_during_a_print(self):
        before = self.text()
        for state in ("printing", "paused"):
            st = kseq.deep(self.st)
            st["print_stats"]["state"] = state
            res = self.svc.refresh_cfg(st)
            self.assertTrue(res["deferred"])
            self.assertFalse(res["written"])
            self.assertEqual(self.text(), before)
        # No status (the query failed): not known, left as well
        st = kseq.deep(self.st)
        del st["print_stats"]
        self.assertTrue(self.svc.refresh_cfg(st)["deferred"])
        self.assertTrue(self.svc.refresh_cfg({})["deferred"])
        self.assertEqual(self.text(), before)
        # Print over: written
        st = kseq.deep(self.st)
        st["print_stats"]["state"] = "complete"
        self.assertTrue(self.svc.refresh_cfg(st)["written"])
        self.assertIn("_RESTORE_Z_OFFSET", self.end_default())

    def test_tools_follow_klipper(self):
        """T0-T3 as the real status says, the same rules as before."""
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["enabled"] = ["bambufy-compat", "sequences"]
        res = self.svc.refresh_cfg(st)
        self.assertTrue(res["written"])
        self.assertTrue(res["tools"])
        self.assertNotIn("[gcode_macro T0]", self.text())
        self.assertIn("_RESTORE_Z_OFFSET", self.end_default())
        res = self.svc.refresh_cfg(self.st)      # disabled again
        self.assertTrue(res["tools"])
        self.assertIn("[gcode_macro T0]", self.text())
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["ifs_owner"] = "happy-hare"
        self.assertTrue(self.svc.refresh_cfg(st)["tools"])
        self.assertNotIn("[gcode_macro T0]", self.text())

    def test_broken_store_keeps_cfg(self):
        """sequences.json unreadable: kept aside, and the last good
        sequences.cfg isn't replaced from the empty store."""
        before = self.text()
        with open(self.svc.store_path, "w") as f:
            f.write("{not json")
        svc = Service(self.cfg, self.gc)
        self.assertTrue(svc.data.get("broken"))
        self.assertFalse(svc.refresh_cfg(self.st)["written"])
        self.assertEqual(self.text(), before)

    def test_failing_rule_leaves_both(self):
        """A store that fails a rule of this version (here hand-edited:
        the file's start without its home) isn't written in, never let
        through: both files stay as they were, the caller warns."""
        data = self.store_json()
        seq = data["files"]["slug.gcode"]["sequences"]["start"]
        seq["blocks"] = [b for b in seq["blocks"] if b["type"] != "home"]
        with open(self.svc.store_path, "w") as f:
            json.dump(data, f)
        cfg_before, store_before = self.text(), self.store_json()
        svc = Service(self.cfg, self.gc)
        with self.assertRaises(blocks.SequenceError) as e:
            svc.refresh_cfg(self.st)
        self.assertIn("slug.gcode", str(e.exception))
        self.assertEqual(self.text(), cfg_before)
        self.assertEqual(self.store_json(), store_before)
        self.assertEqual(svc.data["generation"], store_before["generation"])


class Navi(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def read(self):
        with open(navi.path_for(self.d)) as f:
            return json.load(f)

    def test_add_remove(self):
        self.assertEqual(navi.add(self.d), "added")
        self.assertEqual(navi.add(self.d), "present")
        e = self.read()
        self.assertEqual(len(e), 1)
        self.assertEqual(set(e[0]), {"title", "href", "target", "icon",
                                     "position"})
        self.assertEqual(navi.remove(self.d), "removed file")
        self.assertFalse(os.path.exists(os.path.join(self.d, ".theme")))

    def test_keeps_yours(self):
        os.makedirs(os.path.join(self.d, ".theme"))
        mine = [{"title": "Cam", "href": "http://192.0.2.5/", "position": 1}]
        with open(navi.path_for(self.d), "w") as f:
            json.dump(mine, f)
        navi.add(self.d)
        self.assertEqual(len(self.read()), 2)
        navi.remove(self.d)
        self.assertEqual(self.read(), mine)

    def test_not_a_list(self):
        os.makedirs(os.path.join(self.d, ".theme"))
        with open(navi.path_for(self.d), "w") as f:
            f.write('{"oops": 1}')
        self.assertTrue(navi.add(self.d).startswith("skipped"))
        with open(navi.path_for(self.d)) as f:
            self.assertEqual(f.read(), '{"oops": 1}')

    def test_enabled(self):
        self.assertIsNone(navi.plugin_enabled(self.d, "sequences"))
        p = os.path.join(self.d, "plugins.cfg")
        with open(p, "w") as f:
            f.write("[include /data/ad5x/plugins/sequences/plugi[n].cfg]\n")
        self.assertTrue(navi.plugin_enabled(self.d, "sequences"))
        with open(p, "w") as f:
            f.write("#[include /data/ad5x/plugins/sequences/plugi[n].cfg]\n"
                    "[include /data/ad5x/plugins/notify/plugi[n].cfg]\n")
        self.assertFalse(navi.plugin_enabled(self.d, "sequences"))


class PauseText(unittest.TestCase):
    """The pause words follow what the printer has (v0.3.2)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"),
                           os_release=os.path.join(self.d, "none"))
        self.st = kseq.load_status()

    def tearDown(self):
        shutil.rmtree(self.d)

    def text(self, st):
        return " ".join(self.svc.state(st)["pause"])

    def test_old_kiln_no_park(self):
        for api in ("1.13", "1.17", "1.18"):
            st = kseq.deep(self.st)
            st["ad5x_plugins"]["api_version"] = api
            t = self.text(st)
            self.assertIn("PAUSE stops where the head is: no park", t)
            self.assertIn("From Kiln OS v1.2.2 (plugin API 1.19)", t)
            self.assertNotIn("parks the head over the purge box, so", t)

    def test_park_from_macro(self):
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["api_version"] = "1.19"
        st["gcode_macro _KILN_PAUSE_PARK"] = dict(
            service.PAUSE_PARK_DEFAULTS)
        t = self.text(st)
        self.assertIn("PAUSE parks the head over the purge box", t)
        self.assertIn("retracts 1 mm", t)
        self.assertIn("bed goes down 5 mm", t)
        self.assertIn("primes 2 mm at the box (the retract back plus 1 mm), "
                      "brushes the nozzle", t)
        self.assertNotIn("no park", t)
        self.assertNotIn("min paused", t)       # standby_temp 0: none
        # The owner's settings (local.cfg) are what the page says
        st["gcode_macro _KILN_PAUSE_PARK"].update(
            retract=0.0, lift=10.0, standby_temp=180, standby_wait=5,
            prime=1.5, wipe=False)
        t = self.text(st)
        self.assertNotIn("retracts", t)
        self.assertIn("bed goes down 10 mm", t)
        self.assertIn("after 5 min paused the nozzle goes down to 180 C", t)
        self.assertIn("primes 1.5 mm at the box and travels back", t)
        self.assertNotIn("brushes", t)

    def test_park_switched_off(self):
        """enable: False wins over the API: the head stays where it is."""
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["api_version"] = "1.19"
        st["gcode_macro _KILN_PAUSE_PARK"] = dict(
            service.PAUSE_PARK_DEFAULTS, enable=False)
        t = self.text(st)
        self.assertIn("PAUSE stops where the head is", t)
        self.assertIn("switched off", t)
        self.assertNotIn("parks the head", t)

    def test_api_119_without_macro_status(self):
        """1.19 reported but the macro's variables not read: Kiln's
        defaults."""
        st = kseq.deep(self.st)
        st["ad5x_plugins"]["api_version"] = "1.19"
        self.assertIn("PAUSE parks the head over the purge box",
                      self.text(st))

    def test_unknown_names_both(self):
        st = kseq.deep(self.st)
        del st["ad5x_plugins"]
        t = self.text(st)
        self.assertIn("Kiln OS v1.2.2 and later", t)
        self.assertIn("On older Kiln OS, PAUSE stops where the head is", t)

    def test_queried(self):
        self.assertIn("gcode_macro _KILN_PAUSE_PARK", service.STATUS_OBJECTS)

    def test_defaults_match_kiln(self):
        """PAUSE_PARK_DEFAULTS and the queried fields are ad5x.cfg's
        _KILN_PAUSE_PARK variables (KILN_OS=, a v1.2.2 tree)."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "ad5x.cfg")) as f:
            cp = kseq.read_cfg(f.read())
        sec = "gcode_macro _KILN_PAUSE_PARK"
        if not cp.has_section(sec):
            self.skipTest("KILN_OS is older than v1.2.2")
        import ast
        have = {k[len("variable_"):]: ast.literal_eval(v)
                for k, v in cp.items(sec) if k.startswith("variable_")}
        self.assertEqual(have, service.PAUSE_PARK_DEFAULTS)
        self.assertEqual(sorted(service.STATUS_OBJECTS[sec]), sorted(have))


if __name__ == "__main__":
    unittest.main()
