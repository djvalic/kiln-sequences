#!/usr/bin/env python3
"""moonraker/components/kiln_sequences.py with a stand-in Moonraker: its
endpoints are registered (the page without login, the API with it), the
page is served as HTML, a save writes sequences.cfg, Apply is refused
unless the printer is idle and map_tool during a print, the Mainsail entry
is added at start and removed at Moonraker's stop only when plugins.cfg no
longer enables the plugin, KILN_SEQUENCES answers with the link; the
unchanged files are sent to Klipper (ok) when it is ready, a print of a
file changed since its save warns (console and Moonraker warning), a
completed print's block marks are learned and the log cleared only if no
new start began since (CLEAR=<run>), and the learned times can be reset.
When Klipper is ready the confirmed PRINT_START variables are sent (live),
and sequences.cfg loses its T0-T3 when bambufy-compat was enabled since.
After an update of the plugin sequences.cfg is regenerated when Klipper is
ready, with a warning to restart Klipper (after the print during one);
the warning goes at the ready after that restart (Klipper's generation is
the saved one), not before, and isn't added again at Moonraker's start.

usage: python3 tests/test_component.py
"""
import asyncio
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "kiln_sequences", os.path.join(kseq.PLUGIN, "moonraker", "components",
                                   "kiln_sequences.py"))
K = importlib.util.module_from_spec(spec)
spec.loader.exec_module(K)


class ServerError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.status_code = code


class Klippy:
    def __init__(self, status):
        self.status = status
        self.gcode = []

    async def query_objects(self, objects):
        if "configfile" in objects:
            return {"configfile": self.status["configfile"]}
        return {k: v for k, v in self.status.items() if k in objects}

    async def run_gcode(self, script):
        self.gcode.append(script)


class FM:
    def __init__(self, d):
        self.d = d

    def get_directory(self, root):
        return os.path.join(self.d, root)

    def get_file_list(self, root, list_format=False):
        base = self.get_directory(root)
        return [{"path": n, "size": os.path.getsize(os.path.join(base, n)),
                 "modified": 1.0} for n in sorted(os.listdir(base))]


class Machine:
    def get_system_info(self):
        return {"network": {"wlan0": {"ip_addresses": [
            {"family": "ipv4", "address": "192.0.2.10",
             "is_link_local": False},
            {"family": "ipv6", "address": "fe80::1", "is_link_local": True}]}}}


class Server:
    def __init__(self, d, status):
        self.endpoints = {}
        self.remote = {}
        self.events = {}
        self.warnings = {}
        self.sent = []
        self.comps = {"file_manager": FM(d), "klippy_apis": Klippy(status),
                      "machine": Machine()}

    def register_endpoint(self, path, methods, cb, wrap_result=True,
                          content_type=None, auth_required=True, **kw):
        self.endpoints[path] = dict(methods=methods, cb=cb, wrap=wrap_result,
                                    ctype=content_type, auth=auth_required)

    def register_remote_method(self, name, cb):
        self.remote[name] = cb

    def register_event_handler(self, name, cb):
        self.events[name] = cb

    def lookup_component(self, name, default=None):
        return self.comps.get(name, default)

    def add_warning(self, msg, warn_id=None, **kw):
        self.warnings[warn_id] = msg

    def remove_warning(self, warn_id):
        self.warnings.pop(warn_id, None)

    def send_event(self, name, *args):
        self.sent.append((name,) + args)

    def error(self, msg, code=400):
        return ServerError(msg, code)

    def get_app_args(self):
        return {}


class Config:
    def __init__(self, server):
        self.server = server

    def get_server(self):
        return self.server

    def getboolean(self, name, default):
        return default


class Req:
    def __init__(self, args=None):
        self.args = args or {}

    def get_args(self):
        return self.args

    def get_str(self, k, default=None):
        return str(self.args.get(k, default))


def run(coro):
    async def go():
        r = await coro
        for _ in range(10):      # let background G-code finish
            await asyncio.sleep(0)
        return r
    return asyncio.run(go())


class Component(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "config"))
        os.makedirs(os.path.join(self.d, "gcodes"))
        shutil.copy(kseq.fixture("slug_curled_up_NOBRIMS.gcode"),
                    os.path.join(self.d, "gcodes", "slug.gcode"))
        self.status = kseq.load_status()
        self.srv = Server(self.d, self.status)
        self.c = K.load_component(Config(self.srv))
        run(self.c.component_init())
        run(self.c._on_ready())
        self.cfg_dir = os.path.join(self.d, "config")

    def tearDown(self):
        shutil.rmtree(self.d)

    def ep(self, name):
        return self.srv.endpoints["/server/kiln_sequences/" + name]

    def call(self, name, args=None):
        return run(self.ep(name)["cb"](Req(args)))

    def test_endpoints(self):
        for n in ("ui", "app.js", "rules.js", "style.css"):
            e = self.ep(n)
            self.assertFalse(e["auth"])
            self.assertFalse(e["wrap"])
        self.assertTrue(self.ep("ui")["ctype"].startswith("text/html"))
        html = self.call("ui")
        self.assertIn("<title>Kiln Sequences</title>", html)
        self.assertNotIn("http", html.split("<body>")[0].replace(
            "http-equiv", ""))      # nothing from the internet
        for n in ("state", "files", "file", "check", "save", "reset",
                  "settings", "apply", "map_tool", "menu", "learned",
                  "purge"):
            self.assertTrue(self.ep(n)["auth"], n)
        self.assertIn("kiln_sequences_link", self.srv.remote)

    def test_start_writes_cfg_and_menu(self):
        self.assertTrue(os.path.exists(os.path.join(
            self.cfg_dir, "kiln-sequences", "sequences.cfg")))
        with open(os.path.join(self.cfg_dir, ".theme", "navi.json")) as f:
            self.assertEqual(json.load(f)[0]["href"],
                             "/server/kiln_sequences/ui")

    def test_state_file_check_save(self):
        st = self.call("state")
        self.assertEqual(st["version"], K.VERSION)
        self.assertTrue(st["restart_needed"])
        files = self.call("files")["files"]
        self.assertEqual(files[0]["path"], "slug.gcode")
        f = self.call("file", {"filename": "slug.gcode"})
        self.assertEqual(f["info"]["start"]["line"],
                         "PRINT_START BED=55 EXTRUDER=220 TOOL=0")
        self.assertEqual(f["lane"]["fixes"][0]["slot"], 3)
        seq = f["sequences"]["start"]
        chk = self.call("check", {"kind": "start", "sequence": seq,
                                  "filename": "slug.gcode"})
        self.assertTrue(chk["ok"])
        self.assertIn("estimate", chk)
        res = self.call("save", {"target": "file", "kind": "start",
                                 "sequence": seq, "filename": "slug.gcode"})
        self.assertEqual(res["generation"], 1)
        with open(os.path.join(self.cfg_dir, "kiln-sequences",
                               "sequences.cfg")) as fh:
            self.assertIn("_KILN_SEQ_START_F", fh.read())
        bad = kseq.deep(seq)
        bad["blocks"] = [b for b in bad["blocks"] if b["type"] != "home"]
        with self.assertRaises(ServerError) as e:
            self.call("save", {"target": "default", "kind": "start",
                               "sequence": bad})
        self.assertEqual(e.exception.status_code, 400)

    def test_apply_and_map(self):
        self.call("apply")
        self.call("map_tool", {"tool": 0, "slot": 3})
        kl = self.srv.comps["klippy_apis"]
        self.assertEqual(kl.gcode, ["RESTART", "IFS_MAP_TOOL TOOL=0 SLOT=3"])
        self.status["idle_timeout"]["state"] = "Printing"    # G-code runs
        with self.assertRaises(ServerError) as e:
            self.call("apply")
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("idle", str(e.exception))
        self.status["idle_timeout"]["state"] = "Ready"
        self.status["print_stats"]["state"] = "printing"
        with self.assertRaises(ServerError):
            self.call("apply")
        with self.assertRaises(ServerError):
            self.call("map_tool", {"tool": 0, "slot": 3})
        self.assertEqual(len(kl.gcode), 2)

    def test_link(self):
        run(self.srv.remote["kiln_sequences_link"]())
        g = self.srv.comps["klippy_apis"].gcode[-1]
        self.assertIn("http://192.0.2.10/server/kiln_sequences/ui", g)
        self.assertNotIn("fe80", g)

    def test_menu_kept_on_restart_removed_when_off(self):
        navi = os.path.join(self.cfg_dir, ".theme", "navi.json")
        with open(os.path.join(self.cfg_dir, "plugins.cfg"), "w") as f:
            f.write("[include /data/ad5x/plugins/sequences/plugi[n].cfg]\n")
        run(self.c.close())
        self.assertTrue(os.path.exists(navi))
        with open(os.path.join(self.cfg_dir, "plugins.cfg"), "w") as f:
            f.write("\n")
        run(self.c.close())
        self.assertFalse(os.path.exists(navi))

    def test_rename_event(self):
        f = self.call("file", {"filename": "slug.gcode"})
        self.call("save", {"target": "file", "kind": "start",
                           "sequence": f["sequences"]["start"],
                           "filename": "slug.gcode"})
        os.rename(os.path.join(self.d, "gcodes", "slug.gcode"),
                  os.path.join(self.d, "gcodes", "slug2.gcode"))
        run(self.srv.events["file_manager:filelist_changed"]({
            "action": "move_file",
            "item": {"root": "gcodes", "path": "slug2.gcode"},
            "source_item": {"root": "gcodes", "path": "slug.gcode"}}))
        self.assertIn("slug2.gcode", self.c.svc.data["files"])


class PrintEvents(unittest.TestCase):
    """A file with its own start, the start switch on, Klipper's loaded
    map in the status (as after Apply)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg_dir = os.path.join(self.d, "config")
        os.makedirs(self.cfg_dir)
        os.makedirs(os.path.join(self.d, "gcodes"))
        self.slug = os.path.join(self.d, "gcodes", "slug.gcode")
        shutil.copy(kseq.fixture("slug_curled_up_NOBRIMS.gcode"), self.slug)
        self.status = kseq.load_status()
        self.srv = Server(self.d, self.status)
        self.c = K.load_component(Config(self.srv))
        run(self.c.component_init())
        run(self.c._on_ready())
        f = self.call("file", {"filename": "slug.gcode"})
        self.call("save", {"target": "file", "kind": "start",
                           "sequence": f["sequences"]["start"],
                           "filename": "slug.gcode"})
        self.call("settings", {"use": {"start": True}})
        self.load_cfg()
        self.kl = self.srv.comps["klippy_apis"]
        self.kl.gcode.clear()

    def tearDown(self):
        shutil.rmtree(self.d)

    def call(self, name, args=None):
        return run(self.srv.endpoints["/server/kiln_sequences/" + name][
            "cb"](Req(args)))

    def load_cfg(self):
        with open(os.path.join(self.cfg_dir, "kiln-sequences",
                               "sequences.cfg")) as f:
            cp = kseq.read_cfg(f.read())
        self.status["gcode_macro _KILN_SEQ_FILES"] = kseq.macro_vars(
            cp, "gcode_macro _KILN_SEQ_FILES")
        self.status["gcode_macro _KILN_SEQ_MARK"] = {"log": []}

    def job(self, evt, filename="slug.gcode"):
        run(self.srv.events["job_state:state_changed"](
            evt, {}, {"filename": filename}))

    def test_ok_pushed_when_ready(self):
        run(self.c._on_ready())
        self.assertEqual(self.kl.gcode, [
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=live VALUE=[]",
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok VALUE=[1]"])

    def test_live_pushed_when_ready(self):
        self.status["gcode_macro PRINT_START"] = {
            "mesh_every_print": 1, "adaptive_mesh": 1, "retract": 3,
            "standby_temp": 150, "brush_temp": 180, "z_speed": 15,
            "z_lift": 5, "box_z": 5, "soak_per_degree": 3, "soak_max": 600,
            "soak_mode": "time", "soak_points": 1}
        run(self.c._on_ready())
        self.assertEqual(self.kl.gcode[0],
                         "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES "
                         "VARIABLE=live VALUE=[150,180,3,15,5,5,3,600,0,1]")
        self.assertNotIn(K.WARN_LIVE, self.srv.warnings)
        # Variables the starts can't take: none confirmed, a warning
        self.status["gcode_macro PRINT_START"]["soak_mode"] = "probe"
        self.kl.gcode.clear()
        run(self.c._on_ready())
        self.assertEqual(self.kl.gcode[0],
                         "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES "
                         "VARIABLE=live VALUE=[]")
        self.assertIn("safety rule", self.srv.warnings[K.WARN_LIVE])

    def test_bambufy_enabled_later(self):
        """The swap switch on, then bambufy-compat enabled (ENABLE_PLUGIN
        restarts Klipper only): when Klipper is ready, sequences.cfg loses
        its T0-T3 and Moonraker asks for a restart."""
        self.call("settings", {"use": {"swap": True}})
        cfg = os.path.join(self.cfg_dir, "kiln-sequences", "sequences.cfg")
        with open(cfg) as f:
            self.assertIn("[gcode_macro T0]", f.read())
        self.status["ad5x_plugins"]["enabled"] = ["bambufy-compat",
                                                  "sequences"]
        run(self.c._on_ready())
        with open(cfg) as f:
            self.assertNotIn("[gcode_macro T0]", f.read())
        self.assertIn("bambufy-compat", self.srv.warnings[K.WARN_TOOLS])
        st = self.call("state")
        self.assertTrue(st["use"]["swap"])
        self.assertEqual(st["tool_clash"], "bambufy-compat")
        self.assertTrue(st["restart_needed"])
        with self.assertRaises(ServerError) as e:
            self.call("settings", {"use": {"swap": False}})
            self.call("settings", {"use": {"swap": True}})
        self.assertIn("bambufy-compat is enabled", str(e.exception))

    def test_unchanged_no_warning(self):
        self.job("started")
        self.assertEqual(self.srv.warnings.get(K.WARN_PRINT), None)
        self.assertFalse([e for e in self.srv.sent
                          if "Kiln Sequences" in str(e)])

    def test_changed_warns_and_drops_ok(self):
        with open(self.slug) as f:
            text = f.read()
        with open(self.slug, "w") as f:      # sliced again, same size
            f.write(text.replace("at 07:56:49", "at 09:00:00", 1))
        self.job("started")
        w = self.srv.warnings[K.WARN_PRINT]
        self.assertIn("slug.gcode was changed", w)
        self.assertIn("uses the default sequence", w)
        self.assertIn(("server:gcode_response", "// " + w), self.srv.sent)
        self.assertEqual(self.kl.gcode, [
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok VALUE=[]"])

    def test_file_event_pushes_ok(self):
        os.unlink(self.slug)
        run(self.srv.events["file_manager:filelist_changed"]({
            "action": "delete_file",
            "item": {"root": "gcodes", "path": "slug.gcode"}}))
        self.assertEqual(self.kl.gcode, [
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok VALUE=[]"])

    def test_complete_learns_and_clears(self):
        log = [[-1, 1.0, 1, 0, 0, 0], [0, 2.0, 2, 24.0, 0, 0],
               [2, 3.0, 1, 0, 0, 0], [3, 30.0, 5, 0, 0, 0],
               [99, 40.0, 0, 0, 0, 0]]
        self.status["gcode_macro _KILN_SEQ_MARK"]["log"] = log
        self.status["gcode_macro _KILN_SEQ_MARK"]["run"] = 7
        for _ in range(3):
            self.job("complete")
        # Cleared only if no new start began since it was read (run 7)
        clear = "_KILN_SEQ_MARK CLEAR=7"
        self.assertEqual(self.kl.gcode, [clear] * 3)
        st = self.call("state")
        self.assertEqual(st["learned"]["prints"], 3)
        self.assertGreaterEqual(st["learned"]["learned"], 2)
        self.assertTrue(os.path.exists(os.path.join(
            self.cfg_dir, "kiln-sequences", "learned.json")))
        # A cancelled print teaches nothing, but its log is cleared too
        self.job("cancelled")
        self.assertEqual(self.call("state")["learned"]["prints"], 3)
        self.assertEqual(self.kl.gcode[-1], clear)
        # A macro from before the run counter: the plain clear
        del self.status["gcode_macro _KILN_SEQ_MARK"]["run"]
        self.job("cancelled")
        self.assertEqual(self.kl.gcode[-1], "SET_GCODE_VARIABLE "
                         "MACRO=_KILN_SEQ_MARK VARIABLE=log VALUE=[]")
        res = self.call("learned", {"action": "reset"})
        self.assertEqual(res["learned"]["prints"], 0)
        with self.assertRaises(ServerError):
            self.call("learned", {"action": "x"})


    def test_purge_count(self):
        """No Purge box full check saved: nothing counted. With one: each
        print's purge at the box is added at its end (a completed one's
        colour changes too); Reset sends 0."""
        self.job("started")
        self.job("complete")
        self.assertFalse([g for g in self.kl.gcode if "kiln_seq_purge_mm"
                          in g])
        self.assertIsNone(self.call("state")["purge"]["limit"])
        f = self.call("file", {"filename": "slug.gcode"})
        seq = kseq.deep(f["sequences"]["start"])
        seq["blocks"].insert(0, {"type": "purge_full",
                                 "params": {"limit": 1500}})
        self.call("save", {"target": "default", "kind": "start",
                           "sequence": seq})
        self.assertEqual(self.call("state")["purge"],
                         {"mm": 0.0, "limit": 1500})
        self.kl.gcode.clear()
        self.status["save_variables"]["variables"]["kiln_seq_purge_mm"] = 100
        # The first colour already in the nozzle (slot 1 for T0): no purge
        self.job("started")
        self.job("complete")
        self.assertFalse([g for g in self.kl.gcode if "kiln_seq_purge_mm"
                          in g])
        # Slot 2 in the nozzle when it starts: the first colour's purge,
        # even when the nozzle holds slot 1 by the end
        self.status["ifs"]["channel"] = 2
        self.job("started")
        self.status["ifs"]["channel"] = 1
        self.job("cancelled")
        g = [x for x in self.kl.gcode if "kiln_seq_purge_mm" in x]
        self.assertEqual(len(g), 1)
        self.assertGreater(int(g[0].split("VALUE=")[1]), 150)
        self.kl.gcode.clear()
        self.call("purge", {"action": "reset"})
        self.assertEqual(self.kl.gcode, [
            "SAVE_VARIABLE VARIABLE=kiln_seq_purge_mm VALUE=0"])
        with self.assertRaises(ServerError):
            self.call("purge", {"action": "x"})

class Upgrade(unittest.TestCase):
    """Moonraker starts with the files 0.2.5 left (an update of the
    plugin): when Klipper is ready sequences.cfg is regenerated (the end
    fix reaches it) with a warning to restart Klipper, which isn't
    restarted from here; during a print only after the print."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg_dir = os.path.join(self.d, "config")
        self.seq_dir = os.path.join(self.cfg_dir, "kiln-sequences")
        os.makedirs(self.seq_dir)
        os.makedirs(os.path.join(self.d, "gcodes"))
        shutil.copy(kseq.fixture("slug_curled_up_NOBRIMS.gcode"),
                    os.path.join(self.d, "gcodes", "slug.gcode"))
        for ext in ("cfg", "json"):
            shutil.copy(kseq.fixture("sequences_v025." + ext),
                        os.path.join(self.seq_dir, "sequences." + ext))
        self.status = kseq.load_status()
        self.srv = Server(self.d, self.status)
        self.kl = self.srv.comps["klippy_apis"]

    def tearDown(self):
        shutil.rmtree(self.d)

    def start(self):
        self.c = K.load_component(Config(self.srv))
        run(self.c.component_init())
        run(self.c._on_ready())

    def text(self):
        with open(os.path.join(self.seq_dir, "sequences.cfg")) as f:
            return f.read()

    def end_default(self):
        return kseq.read_cfg(self.text()).get(
            "gcode_macro _KILN_SEQ_END_DEFAULT", "gcode")

    def test_updated_with_warning(self):
        self.start()
        self.assertIn("_RESTORE_Z_OFFSET", self.end_default())
        self.assertIn("_KILN_MOTION_RESET", self.end_default())
        self.assertIn("[gcode_macro T0]", self.text())
        msg = self.srv.warnings[K.WARN_UPDATE]
        self.assertIn("updated by Kiln Sequences %s (it was written by "
                      "0.2.5)" % K.VERSION, msg)
        self.assertIn("restart Klipper", msg)
        self.assertNotIn(K.WARN_TOOLS, self.srv.warnings)
        self.assertNotIn("RESTART", " ".join(self.kl.gcode))
        # The next ready (Klipper restarted): nothing to do
        self.srv.warnings.clear()
        text = self.text()
        run(self.c._on_ready())
        self.assertEqual(self.text(), text)
        self.assertEqual(self.srv.warnings, {})

    def test_no_change_no_warning(self):
        self.start()
        self.srv.warnings.clear()
        text = self.text()
        self.start()                      # Moonraker restarted
        self.assertEqual(self.text(), text)
        self.assertEqual(self.srv.warnings, {})

    def test_after_the_print(self):
        before = self.text()
        self.status["print_stats"] = {"state": "printing",
                                      "filename": "slug.gcode"}
        self.start()                      # Moonraker restarted mid-print
        self.assertEqual(self.text(), before)
        self.assertEqual(self.srv.warnings, {})
        run(self.c._on_ready())
        self.assertEqual(self.text(), before)
        self.status["print_stats"]["state"] = "complete"
        run(self.srv.events["job_state:state_changed"](
            "complete", {}, {"filename": "slug.gcode"}))
        self.assertIn("_RESTORE_Z_OFFSET", self.end_default())
        self.assertIn("0.2.5", self.srv.warnings[K.WARN_UPDATE])

    def test_tools_change_warns_as_before(self):
        self.status["ad5x_plugins"]["enabled"] = ["bambufy-compat",
                                                  "sequences"]
        self.start()
        self.assertNotIn("[gcode_macro T0]", self.text())
        self.assertIn("_RESTORE_Z_OFFSET", self.end_default())
        self.assertIn("bambufy-compat", self.srv.warnings[K.WARN_TOOLS])

    def test_failing_rule_warns(self):
        p = os.path.join(self.seq_dir, "sequences.json")
        with open(p) as f:
            data = json.load(f)
        seq = data["files"]["slug.gcode"]["sequences"]["start"]
        seq["blocks"] = [b for b in seq["blocks"] if b["type"] != "home"]
        with open(p, "w") as f:
            json.dump(data, f)
        before = self.text()
        self.start()
        self.assertEqual(self.text(), before)
        self.assertIn("couldn't be brought up to date",
                      self.srv.warnings[K.WARN_UPDATE])

    # --- the restart warning goes once Klipper has loaded the file -----
    def klipper_restarted(self, gen=None):
        """Klipper restarted and loaded sequences.cfg as it is on disk:
        its _KILN_SEQ_FILES generation is the file's."""
        if gen is None:
            gen = int(kseq.read_cfg(self.text()).get(
                "gcode_macro _KILN_SEQ_FILES", "variable_generation"))
        self.status["gcode_macro _KILN_SEQ_FILES"] = {"generation": gen}
        run(self.c._on_ready())

    def test_warning_cleared_after_klipper_restart(self):
        old_gen = int(kseq.read_cfg(self.text()).get(
            "gcode_macro _KILN_SEQ_FILES", "variable_generation"))
        self.status["gcode_macro _KILN_SEQ_FILES"] = {"generation": old_gen}
        self.start()
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)
        self.assertEqual(self.c.svc.data["generation"], old_gen + 1)
        # A ready that still has the old file (Klipper reconnected, not
        # restarted): the warning stays
        run(self.c._on_ready())
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)
        text = self.text()
        self.klipper_restarted()
        self.assertEqual(self.text(), text)
        self.assertEqual(self.srv.warnings, {})
        self.assertNotIn("RESTART", " ".join(self.kl.gcode))

    def test_no_generation_keeps_warning(self):
        """Klipper without _KILN_SEQ_FILES (the plugin's include not
        loaded): nothing says the new file runs, the warning stays."""
        self.start()
        run(self.c._on_ready())
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)

    def test_no_warning_at_moonraker_start_on_new_file(self):
        """Klipper restarted (warning gone), then Moonraker restarted:
        Klipper already runs the new file, nothing is added again."""
        self.start()
        self.klipper_restarted()
        self.assertEqual(self.srv.warnings, {})
        text = self.text()
        self.srv = Server(self.d, self.status)
        self.kl = self.srv.comps["klippy_apis"]
        self.start()
        self.assertEqual(self.text(), text)
        self.assertEqual(self.srv.warnings, {})

    def test_after_the_print_cleared_after_restart(self):
        old_gen = int(kseq.read_cfg(self.text()).get(
            "gcode_macro _KILN_SEQ_FILES", "variable_generation"))
        self.status["gcode_macro _KILN_SEQ_FILES"] = {"generation": old_gen}
        self.status["print_stats"] = {"state": "printing",
                                      "filename": "slug.gcode"}
        self.start()
        self.assertEqual(self.srv.warnings, {})
        self.status["print_stats"]["state"] = "complete"
        run(self.srv.events["job_state:state_changed"](
            "complete", {}, {"filename": "slug.gcode"}))
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)
        # The next print starts before any restart: still shown
        self.status["print_stats"]["state"] = "printing"
        run(self.srv.events["job_state:state_changed"](
            "started", {}, {"filename": "slug.gcode"}))
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)
        self.status["print_stats"]["state"] = "complete"
        self.klipper_restarted()
        self.assertNotIn(K.WARN_UPDATE, self.srv.warnings)

    def test_tools_warning_cleared_after_restart(self):
        self.status["ad5x_plugins"]["enabled"] = ["bambufy-compat",
                                                  "sequences"]
        self.start()
        self.assertIn(K.WARN_TOOLS, self.srv.warnings)
        self.klipper_restarted()
        self.assertNotIn(K.WARN_TOOLS, self.srv.warnings)

    def test_failure_warning_not_cleared_by_ready(self):
        """"couldn't be brought up to date": Klipper's generation is the
        saved one (nothing was written), the warning stays; it goes once
        a refresh works."""
        p = os.path.join(self.seq_dir, "sequences.json")
        with open(p) as f:
            good = f.read()
        data = json.loads(good)
        seq = data["files"]["slug.gcode"]["sequences"]["start"]
        seq["blocks"] = [b for b in seq["blocks"] if b["type"] != "home"]
        with open(p, "w") as f:
            json.dump(data, f)
        self.start()
        self.klipper_restarted()
        self.assertIn("couldn't be brought up to date",
                      self.srv.warnings[K.WARN_UPDATE])
        # Fixed (here: the store as 0.2.5 left it); the next ready rewrites
        # the file, the failure gives way to the restart warning
        with open(p, "w") as f:
            f.write(good)
        self.c.svc.data = json.loads(good)
        run(self.c._on_ready())
        self.assertIn("restart Klipper", self.srv.warnings[K.WARN_UPDATE])
        self.klipper_restarted()
        self.assertEqual(self.srv.warnings, {})

    def test_other_printer_macros_taken_out(self):
        """v0.3.4: a config with AD5X saves on a printer Klipper names
        another one (kiln_plugins device, plugin API 1.22, no
        ad5x_plugins): the macros come out of sequences.cfg with a warning
        to restart Klipper, sequences.json stays, nothing is sent to
        Klipper; the warning goes once Klipper runs without the macros."""
        p = os.path.join(self.seq_dir, "sequences.json")
        with open(p, "rb") as f:
            saved = f.read()
        kp = dict(self.status.pop("ad5x_plugins"), api_version="1.22",
                  device={"id": "creator5", "ad5x": False, "compatible": []})
        self.status["kiln_plugins"] = kp
        self.status["gcode_macro _KILN_SEQ_FILES"] = {
            "generation": 1, "files": {}, "use_start": 1}
        self.start()
        self.assertNotIn("[gcode_macro", self.text())
        msg = self.srv.warnings[K.WARN_UPDATE]
        self.assertIn("this printer is creator5, not the AD5X", msg)
        self.assertIn("restart Klipper", msg)
        self.assertEqual(self.kl.gcode, [])
        with open(p, "rb") as f:
            self.assertEqual(f.read(), saved)
        st = run(self.c._state(Req()))
        self.assertTrue(st["read_only"])
        self.assertIn("AD5X only", st["read_only_reason"])
        # Klipper not restarted yet: the warning stays; restarted: gone
        run(self.c._on_ready())
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)
        del self.status["gcode_macro _KILN_SEQ_FILES"]
        run(self.c._on_ready())
        self.assertEqual(self.srv.warnings, {})

    def test_moonraker_without_remove_warning(self):
        """An older Moonraker without remove_warning: no error."""
        class Old(Server):
            remove_warning = None
        self.srv = Old(self.d, self.status)
        self.kl = self.srv.comps["klippy_apis"]
        self.start()
        self.klipper_restarted()
        self.assertIn(K.WARN_UPDATE, self.srv.warnings)


if __name__ == "__main__":
    unittest.main()
