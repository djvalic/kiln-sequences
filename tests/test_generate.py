#!/usr/bin/env python3
"""The generated sequences.cfg: Klipper's config reader takes it, the default
sequence renders to the same steps as Kiln v1.2's print_start.cfg on every
path, the per-file dispatch picks the right macro (and the default for a
re-sliced file or one Moonraker didn't confirm unchanged), nothing of
Kiln's is replaced unless a use switch is on (start: PRINT_START, end:
PRINT_END, colour change: T0-T3; bambufy-compat's T0-T3 win when it is
there), and the block marks (_KILN_SEQ_MARK) build the log the backend
learns from (no mark for a swap with nothing to do; a clear sent late
doesn't take a new start's marks). The start follows PRINT_START's
variables only while they are the ones Moonraker confirmed (live), loads
the first colour through _PRINT_START_TOOL, and the review fixes hold:
a file name that would break the RESPOND line, the retraction owed after
an empty swap, the cancel point after a Wait.

usage: python3 tests/test_generate.py
"""
import ast
import os
import re
import shlex
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, generate, store  # noqa: E402

with open(kseq.fixture("print_start_v12.cfg")) as f:
    V12 = kseq.read_cfg(f.read())
# Kiln's start before the Z mode (plugin API 1.13, no KILN_Z_MODE)
with open(kseq.fixture("print_start_v12_beccd720.cfg")) as f:
    V12_113 = kseq.read_cfg(f.read())


def gen_cp(data=None, **kw):
    return kseq.read_cfg(generate.generate(data or store.empty(), **kw))


PARAMS = {"BED": 55, "EXTRUDER": 220, "TOOL": 0}
ALL = {"start": True, "swap": True, "end": True}

# PRINT_START's variables changed from v1.2's (local.cfg), and the list
# Moonraker sends for them (blocks.LIVE_VARS order, soak_mode 1 = probe,
# whole numbers without ".0", as service.live_gcode writes them)
CHANGED_VARS = {"standby_temp": 150, "brush_temp": 175, "retract": 2.5,
                "z_speed": 12, "z_lift": 4, "box_z": 6, "soak_per_degree": 2,
                "soak_max": 300, "soak_mode": "time", "soak_points": 5}
CHANGED_LIVE = [150, 175, 2.5, 12, 4, 6, 2, 300, 0, 5]


def with_vars(pr, variables, live=None):
    """printer state with PRINT_START's variables and the confirmed list."""
    ps = dict(pr["gcode_macro PRINT_START"])
    ps.update(variables)
    pr["gcode_macro PRINT_START"] = ps
    files = dict(pr["gcode_macro _KILN_SEQ_FILES"])
    files["live"] = list(live or [])
    pr["gcode_macro _KILN_SEQ_FILES"] = files
    return pr


def set_var(pr, macro, line):
    """Run one SET_GCODE_VARIABLE line on the printer state, as Klipper
    does (the value read with ast.literal_eval)."""
    m = re.match(r'SET_GCODE_VARIABLE MACRO=(\S+) VARIABLE=(\S+) '
                 r'VALUE=(?:"(.*)"|(\S+))$', line)
    assert m and m.group(1) == macro, line
    pr["gcode_macro " + macro][m.group(2)] = ast.literal_eval(
        m.group(3) if m.group(3) is not None else m.group(4))


class DefaultMatchesKiln(unittest.TestCase):
    def compare(self, params=PARAMS, variables=None, live=None, **state):
        pr = with_vars(kseq.printer_state(**state), {}, live)
        theirs = kseq.render(V12, "gcode_macro PRINT_START", pr, params,
                             variables=variables)
        if variables:
            pr = with_vars(pr, variables, live)
        ours = kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                           pr, params)
        self.assertEqual(kseq.steps(ours), kseq.steps(theirs))
        self.assertEqual(kseq.statuses(ours), kseq.statuses(theirs))
        return kseq.steps(ours)

    def test_first_colour_changes(self):
        s = self.compare(change=True)
        self.assertIn("SWAP 1", s)
        # Kiln's order: home, heat + swap at the box, brush, soak, mesh,
        # print temperature, prime line
        order = [x.split()[0] for x in s if x.split()[0] in (
            "G28", "SWAP", "_NOZZLE_BRUSH", "BED_SOAK_START", "MESH",
            "_PRIME_LINE", "END")]
        self.assertEqual(order, ["G28", "SWAP", "_NOZZLE_BRUSH",
                                 "BED_SOAK_START", "MESH", "_PRIME_LINE",
                                 "END"])

    def test_already_loaded(self):
        s = self.compare(change=False)
        self.assertFalse([x for x in s if x.startswith("SWAP")])

    def test_already_loaded_hot_nozzle(self):
        s = self.compare(change=False, hot=True)
        self.assertIn("M106 S255", s)

    def test_slicer_purges(self):
        self.compare(change=True, slicer_purges=True)

    def test_mapped_tool(self):
        s = self.compare(change=True, tool_map={"0": 3, "1": 2, "2": 1,
                                                "3": 4})
        self.assertIn("SWAP 3", s)

    def test_level0_no_tool(self):
        self.compare(params={"BED": 60, "EXTRUDER": 215, "TOOL": -1,
                             "LEVEL": 0})

    def test_soak_param_and_adaptive0(self):
        self.compare(params={"BED": 80, "EXTRUDER": 240, "TOOL": 1,
                             "SOAK": 120, "ADAPTIVE": 0})

    def test_live_variables_followed(self):
        """PRINT_START's variables changed in local.cfg and confirmed by
        Moonraker: the default start uses them, as Kiln's own does."""
        for change in (True, False):
            s = self.compare(variables=CHANGED_VARS, live=CHANGED_LIVE,
                             change=change)
            self.assertIn("M104 S150.0", s)
            self.assertIn("LIFT MM=4 SPEED=12", s)
            soak = [x for x in s if x.startswith("BED_SOAK_START")][0]
            self.assertIn("PER_DEGREE=2 MAX=300 MODE=time POINTS=5", soak)

    def test_live_not_confirmed_uses_saved(self):
        """The variables now aren't the confirmed ones (changed since
        Moonraker checked them, or never checked): the saved values run,
        with a console line."""
        for live in ([], [150, 175, 2.5, 12, 4, 6, 2, 300, 0, 1]):
            pr = with_vars(kseq.printer_state(), CHANGED_VARS, live)
            lines = kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                                pr, PARAMS)
            self.assertIn("M104 S140.0", lines)
            self.assertNotIn("M104 S150.0", lines)
            self.assertTrue([x for x in lines if "saved start values" in x])

    def test_own_value_not_live(self):
        """A value changed in the editor stays the user's: standby_temp out
        of live keeps 130 while the other values follow PRINT_START."""
        d = store.empty()
        seq = blocks.kiln_default("start")
        seq["settings"]["standby_temp"] = 130
        seq["live"].remove("standby_temp")
        store.set_default(d, "start", seq)
        pr = with_vars(kseq.printer_state(), CHANGED_VARS, CHANGED_LIVE)
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertIn("M104 S130.0", lines)
        self.assertIn("_KILN_SEQ_TO_BOX Z=6 SPEED=12", lines)

    def test_frozen_start_ignores_live(self):
        """A start saved before v0.2 (no live names) keeps its values."""
        d = store.empty()
        seq = blocks.kiln_default("start")
        seq["live"] = []
        store.set_default(d, "start", seq)
        pr = with_vars(kseq.printer_state(), CHANGED_VARS, CHANGED_LIVE)
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertIn("M104 S140.0", lines)
        self.assertFalse([x for x in lines if "saved start values" in x])

    def test_first_colour_through_print_start_tool(self):
        """As v1.2: _PRINT_START_TOOL CHANNEL=<the tool map's slot>, so a
        local.cfg version applies; a set flush too, as its FLUSH= (plugin
        API 1.13), never IFS_SWAP directly."""
        pr = kseq.printer_state(change=True, tool_map={"0": 3, "1": 2,
                                                       "2": 1, "3": 4})
        lines = kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertIn("_PRINT_START_TOOL CHANNEL=3", lines)
        self.assertFalse([x for x in lines if x.startswith("IFS_SWAP")])
        i = lines.index("_PRINT_START_TOOL CHANNEL=3")
        self.assertEqual(lines[i + 1], "_PRINT_START_CHECK")
        d = store.empty()
        seq = blocks.kiln_default("start")
        [b for b in seq["blocks"] if b["type"] == "swap"][0]["params"][
            "flush"] = 120
        store.set_default(d, "start", seq)
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertIn("_PRINT_START_TOOL CHANNEL=3 FLUSH=120", lines)
        self.assertFalse([x for x in lines if x.startswith("IFS_SWAP")])
        i = lines.index("_PRINT_START_TOOL CHANNEL=3 FLUSH=120")
        self.assertEqual(lines[i + 1], "_PRINT_START_CHECK")
        # 0 is a set flush as well (Kiln: "0 or more")
        [b for b in seq["blocks"] if b["type"] == "swap"][0]["params"][
            "flush"] = 0
        store.set_default(d, "start", seq)
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertIn("_PRINT_START_TOOL CHANNEL=3 FLUSH=0", lines)

    def test_flush_reaches_ifs_swap_through_kiln(self):
        """Kiln 1.13's own _PRINT_START_TOOL (KILN_OS=<kiln-os checkout>,
        klipper/macros/print_start.cfg) turns the generated call into
        IFS_SWAP CHANNEL= FLUSH=, and without a flush into the plain swap."""
        kiln = os.environ.get("KILN_OS")
        if not kiln:
            self.skipTest("KILN_OS not set")
        cfg = os.path.join(os.path.expanduser(kiln), "klipper", "macros",
                           "print_start.cfg")
        with open(cfg) as f:
            kcp = kseq.read_cfg(f.read())
        sec = "gcode_macro _PRINT_START_TOOL"
        if "FLUSH" not in kcp.get(sec, "gcode"):
            self.skipTest("this Kiln OS's _PRINT_START_TOOL has no FLUSH=")
        for call, want in (("CHANNEL=3 FLUSH=120", "IFS_SWAP CHANNEL=3 FLUSH=120"),
                           ("CHANNEL=3 FLUSH=0", "IFS_SWAP CHANNEL=3 FLUSH=0"),
                           ("CHANNEL=3", "IFS_SWAP CHANNEL=3")):
            params = dict(w.split("=", 1) for w in call.split())
            lines = kseq.render(kcp, sec, kseq.printer_state(), params)
            self.assertEqual(lines, [want])

    def test_bad_parameters_refused_alike(self):
        for params in ({"BED": "[bed_temperature]", "EXTRUDER": 220},
                       {"BED": 60, "EXTRUDER": 100},
                       {"BED": 200, "EXTRUDER": 220}):
            pr = kseq.printer_state()
            with self.assertRaises(kseq.MacroError) as a:
                kseq.render(V12, "gcode_macro PRINT_START", pr, params)
            with self.assertRaises(kseq.MacroError) as b:
                kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, params)
            self.assertEqual(str(a.exception), str(b.exception))


Z_MODES = ("", "mesh", "auto", "stock")
LEVELS = ({}, {"LEVEL": 0}, {"LEVEL": 1}, {"ADAPTIVE": 0},
          {"LEVEL": 1, "ADAPTIVE": 0})


def start_with(*types_params):
    """Kiln's default start with its Bed mesh block replaced by these
    blocks ((type, params) pairs)."""
    d = store.empty()
    seq = blocks.kiln_default("start")
    i = next(i for i, b in enumerate(seq["blocks"]) if b["type"] == "mesh")
    seq["blocks"][i:i + 1] = [blocks.block(t, **p) for t, p in types_params]
    store.set_default(d, "start", blocks.normalize(seq, "start"))
    return d


def z_lines(lines):
    return [x for x in lines if x.startswith("_KILN_SEQ_MESH")]


class ZMode(unittest.TestCase):
    """The saved Z mode (KILN_Z_MODE, plugin API 1.14): the default start
    does what Kiln's PRINT_START does in every mode, with every LEVEL= /
    ADAPTIVE= and with mesh_every_print 0; a Kiln without KILN_Z_MODE gets
    the start from before (no MODE=, mesh_every_print); a Bed mesh block
    with its own area meshes whatever the mode; a Z check block probes the
    centre as a file's LEVEL=0 does (auto in mode auto, else stock)."""

    def both(self, kiln, params, variables=None, **state):
        pr = kseq.printer_state(**state)
        theirs = kseq.render(kiln, "gcode_macro PRINT_START", pr, params,
                             variables=variables)
        if variables:
            pr = with_vars(pr, variables)
        ours = kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                           pr, params)
        return kseq.steps(ours), kseq.steps(theirs)

    def test_default_follows_every_mode(self):
        for zm in Z_MODES:
            for extra in LEVELS:
                for mep in (1, 0):
                    params = dict(PARAMS, **extra)
                    ours, theirs = self.both(
                        V12, params, {"mesh_every_print": mep}, z_mode=zm)
                    self.assertEqual(ours, theirs, (zm, extra, mep))

    def test_default_mesh_calls(self):
        """What the mode turns the default's Bed mesh (auto) block into."""
        want = {
            ("", ()): "MESH MESH=1 ADAPTIVE=1",
            ("mesh", ()): "MESH MESH=1 ADAPTIVE=1 MODE=stock",
            ("auto", ()): "MESH MESH=0 ADAPTIVE=1 MODE=auto",
            ("stock", ()): "MESH MESH=0 ADAPTIVE=1 MODE=stock",
            ("mesh", (("LEVEL", 0),)): "MESH MESH=0 ADAPTIVE=1 MODE=stock FILE=1",
            ("auto", (("LEVEL", 0),)): "MESH MESH=0 ADAPTIVE=1 MODE=auto",
            ("auto", (("LEVEL", 1),)): "MESH MESH=1 ADAPTIVE=1 MODE=auto FILE=1",
            ("", (("LEVEL", 0),)): "MESH MESH=0 ADAPTIVE=1 FILE=1",
        }
        for (zm, extra), call in want.items():
            ours, _ = self.both(V12, dict(PARAMS, **dict(extra)), z_mode=zm)
            self.assertIn(call, ours, (zm, extra))

    def test_old_kiln_unchanged(self):
        """No KILN_Z_MODE (plugin API 1.13): the start from before, the
        same steps as that Kiln's PRINT_START, no MODE= or FILE=, even
        with a kiln_z_mode left in variables.cfg (a downgrade)."""
        for extra in LEVELS:
            for mep in (1, 0):
                params = dict(PARAMS, **extra)
                ours, theirs = self.both(
                    V12_113, params, {"mesh_every_print": mep}, z_mode=None)
                self.assertEqual(ours, theirs, (extra, mep))
                pr = with_vars(kseq.printer_state(z_mode=None),
                               {"mesh_every_print": mep})
                pr["save_variables"]["variables"]["kiln_z_mode"] = "auto"
                lines = kseq.render(
                    gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT", pr,
                    params)
                for ln in z_lines(lines):
                    self.assertNotIn("MODE=", ln)
                    self.assertNotIn("FILE=", ln)

    def test_no_save_variables(self):
        """KILN_Z_MODE without [save_variables] (not on Kiln, but no
        error): as no mode saved."""
        pr = kseq.printer_state(z_mode="auto")
        del pr["save_variables"]
        pr["configfile"]["settings"].pop("ifs")
        lines = kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        self.assertEqual(z_lines(lines), ["_KILN_SEQ_MESH MESH=1 ADAPTIVE=1"])

    def test_explicit_mesh_wins(self):
        """A Bed mesh block with its own area meshes that area in every
        mode, also with LEVEL=0 in the file; no MODE= (no centre probe)."""
        for area, adaptive in (("full", 0), ("adaptive", 1)):
            d = start_with(("mesh", {"mode": area}))
            for zm in Z_MODES + (None,):
                for extra in ({}, {"LEVEL": 0}):
                    lines = kseq.render(
                        gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                        kseq.printer_state(z_mode=zm), dict(PARAMS, **extra))
                    self.assertEqual(z_lines(lines), [
                        "_KILN_SEQ_MESH MESH=1 ADAPTIVE=%d BLOCK=1" % adaptive],
                        (area, zm, extra))

    def test_zcheck_block_follows_mode(self):
        """A Z check block: the centre probe with the mode's handling of
        the drift (as a file's LEVEL=0): auto in mode auto, stock in mesh
        and stock; none saved or no KILN_Z_MODE: no MODE= (apply_drift)."""
        d = start_with(("zcheck", {}))
        want = {"": "", "mesh": " MODE=stock", "auto": " MODE=auto",
                "stock": " MODE=stock", None: ""}
        for zm, arg in want.items():
            for extra in ({}, {"LEVEL": 1}, {"LEVEL": 0}):
                lines = kseq.render(
                    gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                    kseq.printer_state(z_mode=zm), dict(PARAMS, **extra))
                self.assertEqual(z_lines(lines), [
                    "_KILN_SEQ_MESH MESH=0 ADAPTIVE=0" + arg], (zm, extra))

    def test_helper_matches_print_start_mesh(self):
        """_KILN_SEQ_MESH renders as Kiln's _PRINT_START_MESH for every
        call the start makes; BLOCK=1 only adds its note to the line."""
        cp = gen_cp()
        pr = kseq.printer_state()
        for mesh in (0, 1):
            for adaptive in (0, 1):
                for extra in ({}, {"MODE": "auto"}, {"MODE": "stock"},
                              {"FILE": 1}, {"MODE": "stock", "FILE": 1}):
                    params = dict({"MESH": mesh, "ADAPTIVE": adaptive},
                                  **extra)
                    ours = kseq.render(cp, "gcode_macro _KILN_SEQ_MESH", pr,
                                       params)
                    theirs = kseq.render(V12, "gcode_macro _PRINT_START_MESH",
                                         pr, params)
                    self.assertEqual(ours, theirs, params)
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_MESH", pr,
                            {"MESH": 1, "ADAPTIVE": 0, "BLOCK": 1})
        self.assertIn('RESPOND MSG="Z before print: mesh of the whole bed '
                      '(the Bed mesh block of this sequence)"', lines)
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_MESH", pr,
                            {"MESH": 0, "ADAPTIVE": 0, "MODE": "auto"})
        self.assertIn("_CHECK_Z_APPLY MODE=auto", lines)


def start_with_swap(when):
    """Kiln's default with the first-colour swap set to run `when`."""
    d = store.empty()
    seq = blocks.kiln_default("start")
    for b in seq["blocks"]:
        if b["type"] == "swap":
            b["when"] = when
    store.set_default(d, "start", seq)
    return d


class ReviewFixes(unittest.TestCase):
    """The macro review of 90efe79 (generate.py)."""

    def owed(self, d, change, slicer_purges=False):
        pr = kseq.printer_state(change=change, slicer_purges=slicer_purges)
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_DEFAULT",
                            pr, PARAMS)
        sets = [x for x in lines if "VARIABLE=owed" in x]
        self.assertEqual(len(sets), 1)
        self.assertTrue([x for x in lines if x.startswith(
            "_KILN_SEQ_START_END MM=")])
        return float(sets[0].rsplit("=", 1)[1]), lines

    def test_owed_after_empty_swap(self):
        """A swap with nothing to change (its colour in the nozzle) leaves
        no retraction for the prime line to put back: an "always" block
        owes it only when the colour changes, a "no_change" one never.
        Before the fix the prime line pushed 3 mm into a full nozzle."""
        for when in ("always", "change"):
            d = start_with_swap(when)
            self.assertEqual(self.owed(d, change=False)[0], 0)
            self.assertEqual(self.owed(d, change=True)[0], 3)
            self.assertEqual(self.owed(d, change=True,
                                       slicer_purges=True)[0], 0)
        d = start_with_swap("no_change")
        for change in (True, False):
            owed, lines = self.owed(d, change=change)
            self.assertEqual(owed, 0)
            self.assertFalse([x for x in lines if x.startswith(
                ("_PRINT_START_TOOL", "IFS_SWAP"))])

    def test_wait_block_has_cancel_point(self):
        """A cancel during a Wait block ends the start right after it."""
        d = data_with_file("slug.gcode", 1234)      # ends with a 5 s Wait
        lines = kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_START_" +
                            generate.file_id("slug.gcode"),
                            kseq.printer_state(), PARAMS)
        i = lines.index("G4 P5000")
        self.assertEqual(lines[i - 1], "M400")
        self.assertEqual(lines[i + 1], "_PRINT_START_CHECK")
        from kiln_sequences_lib import service
        seq = d["files"]["slug.gcode"]["sequences"]["start"]
        self.assertEqual(service.cancel_points(seq)[-1],
                         "This step finishes, then the start ends.")

    def test_file_name_safe_in_respond(self):
        """A file name with ';', '"' or a trailing '\\' made the warning a
        malformed command, which ended the print start instead of falling
        back to the default. The line must parse as Klipper parses it
        (gcode.py: cut at ';', then the parameters as shlex reads them)."""
        for name in ('semi;colon.gcode', 'say "hi".gcode', 'back\\',
                     'all ;"\\ #x.gcode\\'):
            d = data_with_file(name, 1234)
            for ok, why in ((True, "changed since"),
                            (False, "not confirmed")):
                size = 9999 if ok else 1234
                cp = gen_cp(d)
                pr = kseq.printer_state(extra={
                    "print_stats": {"state": "printing", "filename": name},
                    "virtual_sdcard": {"file_size": size},
                    "gcode_macro _KILN_SEQ_FILES": files_vars(cp, ok)})
                lines = kseq.render(cp, "gcode_macro KILN_SEQ_PRINT_START",
                                    pr, PARAMS)
                resp = lines[0]
                self.assertTrue(resp.startswith("RESPOND TYPE=error"), lines)
                self.assertNotIn(";", resp)
                args = dict(a.split("=", 1) for a in shlex.split(
                    resp.split(None, 1)[1]))
                self.assertIn(why, args["MSG"])
                self.assertTrue(lines[-1].startswith(
                    "_KILN_SEQ_START_DEFAULT"))


class Shape(unittest.TestCase):
    def test_no_comment_characters(self):
        """Klipper cuts a line at '#' and ';' starts a comment: neither may
        be in a generated line that isn't a comment, whatever the file
        names are."""
        d = data_with_file("a #1; b%.gcode", 10)
        st = blocks.kiln_default("start")
        st["blocks"][2]["status"] = "Homing now"
        store.set_file(d, "x'y\"z.gcode", {"size": 1, "fingerprint": "f"},
                       "start", st)
        for ln in generate.generate(d, use=ALL).split("\n"):
            if ln.lstrip().startswith("#"):
                continue
            self.assertNotIn("#", ln)
            self.assertNotIn(";", ln)
        files = kseq.macro_vars(gen_cp(d), "gcode_macro _KILN_SEQ_FILES")[
            "files"]
        self.assertEqual(sorted(files), ["a #1; b%.gcode", "x'y\"z.gcode"])

    def test_only_gcode_macros(self):
        """gcode_macro sections, and one delayed_gcode (the end unload's
        guard, Klipper's own section, which kiln-host has too): nothing
        that needs a Python module of its own."""
        cp = gen_cp(use=ALL)
        other = [s for s in cp.sections() if not s.startswith("gcode_macro ")]
        self.assertEqual(other, ["delayed_gcode _KILN_SEQ_END_GUARD"])

    def test_names_parse_as_one_command(self):
        """Klipper's G-code parser (gcode.py args_r) cuts a command name at
        a digit after a letter: every macro name must survive it."""
        import re
        args_r = re.compile(r"([A-Z_]+|[A-Z*])")
        d = data_with_file("one.gcode", 1)
        store.set_file(d, "two 2.gcode", {"size": 1, "fingerprint": "f"},
                       "end", blocks.kiln_default("end"))
        for s in gen_cp(d, use=ALL).sections():
            name = s.split(" ", 1)[1]
            parts = args_r.split(name.upper())
            cmd = parts[1] + parts[2].strip()
            if name not in ("T0", "T1", "T2", "T3"):
                self.assertEqual(cmd, name)

    def test_names(self):
        cp = gen_cp()
        names = [s.split(" ", 1)[1] for s in cp.sections()]
        for n in names:
            self.assertTrue(n.lstrip("_").startswith("KILN_SEQ"), n)
        self.assertIn("KILN_SEQ_PRINT_START", names)
        self.assertNotIn("PRINT_START", names)

    def test_nothing_replaced_by_default(self):
        """Enabling the plugin replaces nothing: a new store (every use
        switch off) defines none of Kiln's macros."""
        names = [s.split(" ", 1)[1] for s in gen_cp().sections()]
        for n in ("PRINT_START", "PRINT_END", "T0", "T1", "T2", "T3"):
            self.assertNotIn(n, names)
        d = store.empty()
        d["takeover"] = True        # v0.1's switch means nothing to generate
        names = [s.split(" ", 1)[1] for s in gen_cp(d).sections()]
        self.assertNotIn("PRINT_START", names)

    def test_use_switches(self):
        def names(**use):
            return [s.split(" ", 1)[1] for s in gen_cp(use=use).sections()]
        self.assertIn("PRINT_START", names(start=True))
        self.assertNotIn("PRINT_END", names(start=True))
        self.assertNotIn("T0", names(start=True))
        self.assertIn("PRINT_END", names(end=True))
        self.assertNotIn("PRINT_START", names(end=True))
        n = names(swap=True)
        for t in ("T0", "T1", "T2", "T3"):
            self.assertIn(t, n)
        self.assertNotIn("PRINT_START", n)
        n = [s.split(" ", 1)[1] for s in gen_cp(
            use=ALL, with_tools=False).sections()]
        self.assertNotIn("T0", n)
        # The store's switches are read when use= isn't given
        d = store.empty()
        d["use"]["end"] = True
        n = [s.split(" ", 1)[1] for s in gen_cp(d).sections()]
        self.assertIn("PRINT_END", n)
        self.assertNotIn("PRINT_START", n)
        v = kseq.macro_vars(gen_cp(d), "gcode_macro _KILN_SEQ_FILES")
        self.assertEqual((v["use_start"], v["use_swap"], v["use_end"]),
                         (0, 0, 1))
        self.assertEqual(v["ok"], [])

    def test_end_matches_print_end(self):
        cp = gen_cp()
        pr = kseq.printer_state()
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_END_DEFAULT", pr)
        lines = [x for x in lines if not x.startswith("_KILN_SEQ_MARK")]
        self.assertEqual(lines, [
            "M400", "_KILN_SEQ_PARK_END LIFT=10 X=107.5 Y=215",
            "M104 S0", "M140 S0", "M106 S0", "M84 X Y E",
            "_KILN_START_DONE RESET=1"])

    def test_end_motion_reset_and_z_offset(self):
        """What Kiln's PRINT_END does around its steps (ad5x.cfg): the
        motion reset (plugin API 1.18) before the park, which here is
        before the first block, and _RESTORE_Z_OFFSET (drift 0, the saved
        offset back) after the motors, so after the last block; each only
        where that Kiln has the macro (v1.2.1 has no _KILN_MOTION_RESET)."""
        cp = gen_cp()
        for have in ((), ("_RESTORE_Z_OFFSET",),
                     ("_KILN_MOTION_RESET", "_RESTORE_Z_OFFSET")):
            pr = kseq.printer_state(extra=dict(
                ("gcode_macro " + m, {}) for m in have))
            lines = kseq.render(cp, "gcode_macro _KILN_SEQ_END_DEFAULT", pr)
            lines = [x for x in lines if not x.startswith("_KILN_SEQ_MARK")]
            want = ["M400"] + (["_KILN_MOTION_RESET"] if
                               "_KILN_MOTION_RESET" in have else []) + [
                "_KILN_SEQ_PARK_END LIFT=10 X=107.5 Y=215",
                "M104 S0", "M140 S0", "M106 S0", "M84 X Y E"] + (
                ["_RESTORE_Z_OFFSET"] if have else []) + [
                "_KILN_START_DONE RESET=1"]
            self.assertEqual(lines, want, have)
        # Every end sequence has them, whatever its blocks
        d = store.empty()
        store.set_default(d, "end", {"kind": "end", "blocks": [
            blocks.block("dwell", seconds=2)]})
        pr = kseq.printer_state(extra={
            "gcode_macro _KILN_MOTION_RESET": {},
            "gcode_macro _RESTORE_Z_OFFSET": {}})
        lines = [x for x in kseq.render(gen_cp(d),
                                        "gcode_macro _KILN_SEQ_END_DEFAULT",
                                        pr)
                 if not x.startswith("_KILN_SEQ_MARK")]
        self.assertEqual(lines, ["M400", "_KILN_MOTION_RESET", "G4 P2000",
                                 "_RESTORE_Z_OFFSET",
                                 "_KILN_START_DONE RESET=1"])

    def test_end_places_match_kiln(self):
        """Against Kiln's own PRINT_END (KILN_OS=): _KILN_MOTION_RESET
        right before the park when that Kiln has it, _RESTORE_Z_OFFSET
        after the motors off, as the last step before _KILN_START_DONE."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "ad5x.cfg")) as f:
            kiln = kseq.read_cfg(f.read())
        theirs = kseq.render(kiln, "gcode_macro PRINT_END", {})
        has_reset = kiln.has_section("gcode_macro _KILN_MOTION_RESET")
        extra = {"gcode_macro _RESTORE_Z_OFFSET": {}}
        if has_reset:
            extra["gcode_macro _KILN_MOTION_RESET"] = {}
        ours = [x for x in kseq.render(
            gen_cp(), "gcode_macro _KILN_SEQ_END_DEFAULT",
            kseq.printer_state(extra=extra))
            if not x.startswith("_KILN_SEQ_MARK")]
        park = {"_PARK_END": "PARK", "_KILN_SEQ_PARK_END": "PARK"}
        theirs = [park.get(x.split()[0], x) for x in theirs]
        ours = [park.get(x.split()[0], x) for x in ours]
        if has_reset:
            self.assertEqual(theirs[theirs.index("PARK") - 1],
                             "_KILN_MOTION_RESET")
            self.assertEqual(ours[ours.index("PARK") - 1],
                             "_KILN_MOTION_RESET")
        else:
            self.assertNotIn("_KILN_MOTION_RESET", ours)
        for seq in (theirs, ours):
            self.assertEqual(seq[-2:], ["_RESTORE_Z_OFFSET",
                                        "_KILN_START_DONE RESET=1"])
            self.assertEqual(seq[-3], "M84 X Y E")


# An end as v0.2.3 and before saved it (no lower/where) and its
# _KILN_SEQ_END_DEFAULT exactly as v0.2.3 wrote it
OLD_END = {"kind": "end", "settings": {}, "blocks": [
    {"type": "park_end", "when": "always",
     "params": {"lift": 15.0, "x": 100.0, "y": 200.0}},
    {"type": "heaters_off", "when": "always", "params": {"which": "both"}}]}
# (v0.3.0 adds Kiln's PRINT_END steps around the blocks: the motion reset
# and _RESTORE_Z_OFFSET, test_end_motion_reset_and_z_offset; the block
# lines stay as they were)
OLD_END_MACRO = """[gcode_macro _KILN_SEQ_END_DEFAULT]
gcode:
  M400
  {% if 'gcode_macro _KILN_MOTION_RESET' in printer %}
    _KILN_MOTION_RESET
  {% endif %}
  _KILN_SEQ_MARK B=100 C=20
  _KILN_SEQ_PARK_END LIFT=15 X=100 Y=200
  _KILN_SEQ_MARK B=101 C=21
  M104 S0
  M140 S0
  _KILN_SEQ_MARK B=199 C=0
  {% if 'gcode_macro _RESTORE_Z_OFFSET' in printer %}
    _RESTORE_Z_OFFSET
  {% endif %}
  _KILN_START_DONE RESET=1
"""


def end_store(**way):
    d = store.empty()
    seq = blocks.kiln_default("end")
    seq["blocks"][0]["params"].update(way)
    d["default"]["end"] = blocks.normalize(seq, "end")
    return d


def park_state(z=50.0, offset=0.0, box=True, homed="xyz", dx=0.0, dy=0.0):
    """printer.* for _KILN_SEQ_PARK_END: the toolhead at Z z (toolhead
    position, what Klipper checks against position_max) with a gcode Z
    offset (the gcode Z is z - offset), the purge box moved by dx/dy."""
    pr = kseq.printer_state()
    pr["toolhead"] = {"homed_axes": homed,
                      "position": {"x": 120.0, "y": 80.0, "z": z, "e": 0.0},
                      "axis_maximum": {"x": 225.0, "y": 232.0, "z": 220.0}}
    pr["gcode_move"] = {"gcode_position": {"x": 120.0, "y": 80.0,
                                           "z": z - offset, "e": 0.0},
                        "homing_origin": {"x": 0.0, "y": 0.0, "z": offset}}
    pr["extruder"]["can_extrude"] = True
    if box:
        pr["gcode_macro _PURGE_BOX_POS"] = {
            "x": 52.5 + dx, "y": 229.0 + dy, "dx": dx, "dy": dy}
    else:
        del pr["gcode_macro _PURGE_BOX_POS"]
    return pr


def box_motion_state(pr):
    """pr on a Kiln with _KILN_BOX_MOTION (v1.2.2): the macro (its
    variables) in printer, the toolhead's limits (the AD5X config's)."""
    pr["gcode_macro _KILN_BOX_MOTION"] = {"accel": 5000,
                                          "square_corner_velocity": 5.0}
    pr["toolhead"].update(max_velocity=600.0, max_accel=20000.0,
                          square_corner_velocity=25.0,
                          minimum_cruise_ratio=0.75)
    return pr


class EndPark(unittest.TestCase):
    """The end park's choices (v0.2.4): where (position / purge box) and
    how far the bed goes down (by_lift / to_bottom). The default way
    writes exactly what it wrote before."""

    def park(self, pr, line):
        params = dict(kv.split("=", 1) for kv in line.split()[1:])
        return kseq.render(gen_cp(), "gcode_macro _KILN_SEQ_PARK_END", pr,
                           params)

    def end_lines(self, d):
        return kseq.render(gen_cp(d), "gcode_macro _KILN_SEQ_END_DEFAULT",
                           kseq.printer_state())

    def test_old_saved_end_same_blocks(self):
        d = store.empty()
        d["default"]["end"] = kseq.deep(OLD_END)
        text = generate.generate(d)
        self.assertIn(OLD_END_MACRO, text)
        # The same sequence saved again (normalized, with the new
        # defaults) writes the same macro
        d["default"]["end"] = blocks.normalize(kseq.deep(OLD_END), "end")
        self.assertIn(OLD_END_MACRO, generate.generate(d))
        # Kiln's default end too (test_end_matches_print_end)
        self.assertIn("  _KILN_SEQ_MARK B=100 C=20\n"
                      "  _KILN_SEQ_PARK_END LIFT=10 X=107.5 Y=215\n",
                      generate.generate(store.empty()))

    def test_lines_per_way(self):
        cases = [({}, "LIFT=10 X=107.5 Y=215", "C=20"),
                 ({"lower": "to_bottom"}, "LIFT=10 X=107.5 Y=215 BOTTOM=1",
                  "C=20 W=1"),
                 ({"where": "purge_box"}, "LIFT=10 X=107.5 Y=215 BOX=1",
                  "C=20 W=2"),
                 ({"lower": "to_bottom", "where": "purge_box"},
                  "LIFT=10 X=107.5 Y=215 BOTTOM=1 BOX=1", "C=20 W=3")]
        for way, args, mark in cases:
            lines = self.end_lines(end_store(**way))
            self.assertEqual(lines[1], "_KILN_SEQ_MARK B=100 " + mark, way)
            self.assertEqual(lines[2], "_KILN_SEQ_PARK_END " + args, way)

    def test_default_way_moves(self):
        # As before: retract, bed LIFT down (never past the switch), X/Y
        self.assertEqual(self.park(park_state(z=50.0),
                                   "P LIFT=10 X=107.5 Y=215"),
                         ["G91", "G1 E-2 F1800", "G90", "G1 Z60.0 F1200",
                          "G1 X107.5 Y215.0 F9000"])
        self.assertEqual(self.park(park_state(z=215.0), "P LIFT=10 X=1 Y=2")[3],
                         "G1 Z220.0 F1200")

    def test_bottom(self):
        # 1 mm short of the switch in the toolhead's position: gcode Z
        # 219 with no offset, 218.8 with a +0.2 Z offset (toolhead 219)
        for offset, gz in ((0.0, "219.0"), (0.2, "218.8"), (-0.1, "219.1")):
            out = self.park(park_state(z=50.0, offset=offset),
                            "P LIFT=10 X=107.5 Y=215 BOTTOM=1")
            self.assertEqual(out, ["G91", "G1 E-2 F1800", "G90",
                                   "G1 Z%s F1200" % gz,
                                   "G1 X107.5 Y215.0 F9000"], offset)
            self.assertFalse([x for x in out if x.startswith("G28")])
        # A lower position_max wins over the switch
        pr = park_state(z=50.0)
        pr["toolhead"]["axis_maximum"]["z"] = 200.0
        self.assertEqual(self.park(pr, "P LIFT=10 X=1 Y=2 BOTTOM=1")[3],
                         "G1 Z199.0 F1200")
        # Never up: a bed already lower stays where it is
        self.assertEqual(self.park(park_state(z=219.5),
                                   "P LIFT=10 X=1 Y=2 BOTTOM=1")[3],
                         "G1 Z219.5 F1200")

    def test_purge_box(self):
        # After the lift, Kiln's _PURGE_BOX moves to the TRASH_OFFSET spot
        out = self.park(park_state(z=50.0, dx=-3.0, dy=-2.0),
                        "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertEqual(out, ["G91", "G1 E-2 F1800", "G90", "G1 Z60.0 F1200",
                               "G1 X49.5 F12000", "G1 Y218.0 F12000",
                               "G1 Y227.0 F3000", "M400"])
        both = self.park(park_state(z=50.0),
                         "P LIFT=10 X=107.5 Y=215 BOTTOM=1 BOX=1")
        self.assertEqual(both[3:], ["G1 Z219.0 F1200", "G1 X52.5 F12000",
                                    "G1 Y220.0 F12000", "G1 Y229.0 F3000",
                                    "M400"])

    def test_purge_box_motion_limits(self):
        """v0.3.5: with Kiln's _KILN_BOX_MOTION (v1.2.2, issue #117
        thread) the box moves run within its limits, and the limits from
        before the park are put back after, as Kiln's _PURGE_BOX; only on
        the box way, never on the X/Y park."""
        pr = box_motion_state(park_state(z=50.0, dx=-3.0, dy=-2.0))
        out = self.park(pr, "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertEqual(out, ["G91", "G1 E-2 F1800", "G90", "G1 Z60.0 F1200",
                               "_KILN_BOX_MOTION",
                               "G1 X49.5 F12000", "G1 Y218.0 F12000",
                               "G1 Y227.0 F3000", "M400",
                               "SET_VELOCITY_LIMIT VELOCITY=600.0 "
                               "ACCEL=20000.0 SQUARE_CORNER_VELOCITY=25.0 "
                               "MINIMUM_CRUISE_RATIO=0.75"])
        # Leaving the box first (a cancel during the start): the way out
        # as before (Kiln's _PARK_END isn't capped), then the capped moves
        pr = box_motion_state(park_state(z=5.0, dy=-2.0))
        pr["toolhead"]["position"].update(x=52.5, y=227.0)
        out = self.park(pr, "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertEqual(out[4:6], ["G1 Y218.0 F3000", "_KILN_BOX_MOTION"])
        self.assertTrue(out[-1].startswith("SET_VELOCITY_LIMIT "))
        # The X/Y park: nothing changes
        out = self.park(box_motion_state(park_state(z=50.0)),
                        "P LIFT=10 X=107.5 Y=215")
        self.assertEqual(out[4:], ["G1 X107.5 Y215.0 F9000"])
        # No purge box position: X/Y with the line, nothing capped
        pr = box_motion_state(park_state(z=50.0, box=False))
        out = self.park(pr, "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertFalse([x for x in out if "VELOCITY" in x or "BOX_MOTION" in x])

    def test_purge_box_without_box_motion(self):
        """A Kiln before v1.2.2 has no _KILN_BOX_MOTION: the box moves
        alone, as 0.3.4 wrote them (no call to a macro that isn't there,
        no SET_VELOCITY_LIMIT)."""
        out = self.park(park_state(z=50.0), "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertNotIn("gcode_macro _KILN_BOX_MOTION", park_state())
        self.assertEqual(out[4:], ["G1 X52.5 F12000", "G1 Y220.0 F12000",
                                   "G1 Y229.0 F3000", "M400"])

    def test_purge_box_matches_kiln(self):
        """The box moves are ad5x.cfg's _PURGE_BOX for the same
        TRASH_OFFSET, when a Kiln tree is given: from v1.2.2 within
        _KILN_BOX_MOTION's limits (the plugin's macro sees the macro in
        printer), before it the moves alone."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "ad5x.cfg")) as f:
            kiln = kseq.read_cfg(f.read())
        pr = park_state(z=50.0, dx=4.0, dy=-6.0)
        if kiln.has_section("gcode_macro _KILN_BOX_MOTION"):
            pr = box_motion_state(pr)
        want = kseq.render(kiln, "gcode_macro _PURGE_BOX", pr)
        got = self.park(pr, "P LIFT=10 X=107.5 Y=215 BOX=1")
        self.assertEqual([x for x in want if x != "G90"], got[4:])

    def in_box(self, pr, y):
        pr["toolhead"]["position"].update(x=pr["gcode_macro _PURGE_BOX_POS"]["x"], y=y)
        pr["gcode_move"]["gcode_position"].update(
            x=pr["gcode_macro _PURGE_BOX_POS"]["x"], y=y)
        return pr

    @staticmethod
    def x_inside_box(out, start_y, box_out):
        """The first G1 with X while the head's Y (from start_y and the
        G1 Y moves) is past box_out, or None."""
        y = start_y
        for line in out:
            w = dict((a[0], a[1:]) for a in line.split()[1:]
                     if line.startswith("G1 "))
            if "X" in w and y > box_out:
                return line
            if "Y" in w:
                y = float(w["Y"])
        return None

    def test_out_of_box_along_y_first(self):
        """A head in the purge box (a cancel during the print start)
        leaves it straight along Y before any X move (Discord report #7,
        as Kiln's _PARK_END), every way, with the box moved too."""
        for dy in (0.0, -2.0, 1.5):
            for args in ("BOTTOM=0 BOX=0", "BOTTOM=1 BOX=0",
                         "BOTTOM=0 BOX=1", "BOTTOM=1 BOX=1"):
                pr = self.in_box(park_state(z=5.0, dx=-3.0, dy=dy),
                                 229.0 + dy)
                out = self.park(pr, "P LIFT=10 X=107.5 Y=215 " + args)
                self.assertEqual(out[4], "G1 Y%s F3000" % (220.0 + dy),
                                 (dy, args))
                self.assertIsNone(self.x_inside_box(out, 229.0 + dy,
                                                    220.0 + dy), (dy, args))
        # Right at the box front (Y 220 + dy) or outside it: no extra move
        for y in (220.0, 80.0):
            pr = park_state(z=50.0)
            pr["toolhead"]["position"]["y"] = y
            out = self.park(pr, "P LIFT=10 X=107.5 Y=215")
            self.assertEqual(out[4:], ["G1 X107.5 Y215.0 F9000"], y)
        # Without _PURGE_BOX_POS (not Kiln's macros) nothing to leave
        pr = park_state(z=50.0, box=False)
        pr["toolhead"]["position"]["y"] = 229.0
        self.assertEqual(self.park(pr, "P LIFT=10 X=107.5 Y=215")[4:],
                         ["G1 X107.5 Y215.0 F9000"])

    def test_default_way_matches_kiln_park_end(self):
        """The default way's moves are ad5x.cfg's _PARK_END (Kiln OS
        v1.2.2: bed at F1200, out of the box along Y first), in and out of
        the box, when a Kiln tree is given (KILN_OS=)."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "ad5x.cfg")) as f:
            text = f.read()
        if "_PURGE_BOX_POS'].dy %}\n      {% if th.position.y" not in text \
                and "out_y = 220 + printer['gcode_macro _PURGE_BOX_POS'].dy" not in text:
            # Kiln OS before v1.2.2: its _PARK_END is the old one (F600, the
            # diagonal out of the box); the catalog serves those too
            self.skipTest("Kiln tree older than v1.2.2's _PARK_END")
        kiln = kseq.read_cfg(text)

        def norm(lines):
            out = []
            for line in lines:
                if line.startswith("G1 "):
                    line = " ".join(a[0] + ("%g" % float(a[1:])
                                            if a[0] in "XYZE" else a[1:])
                                    for a in line.split()[1:])
                out.append(line)
            return out
        for in_box in (False, True):
            pr = park_state(z=50.0, dy=-2.0)
            pr.pop("bed_mesh", None)
            if in_box:
                self.in_box(pr, 227.0)
            # gcode_move.position: the toolhead's, offset included
            pr["gcode_move"]["position"] = dict(pr["toolhead"]["position"])
            want = kseq.render(kiln, "gcode_macro _PARK_END", pr)
            got = self.park(pr, "P LIFT=10 X=107.5 Y=215")
            self.assertEqual(norm(got), norm(want), in_box)

    def test_purge_box_without_kiln_macros(self):
        # Not Kiln's macros (no _PURGE_BOX_POS): Park X/Y, with a line,
        # and no error that would skip the heaters off after it
        out = self.park(park_state(z=50.0, box=False),
                        "P LIFT=10 X=100 Y=200 BOX=1")
        self.assertTrue(out[4].startswith("RESPOND MSG="), out)
        self.assertEqual(out[5], "G1 X100.0 Y200.0 F9000")

    def test_not_homed_nothing(self):
        for line in ("P LIFT=10 X=1 Y=2", "P LIFT=10 X=1 Y=2 BOTTOM=1 BOX=1"):
            self.assertEqual(self.park(park_state(homed="xy"), line), [])

    def test_marks_learn_per_way(self):
        from kiln_sequences_lib import learn
        keys = {}
        for way in ({}, {"lower": "to_bottom"}, {"where": "purge_box"},
                    {"lower": "to_bottom", "where": "purge_box"}):
            b = blocks.normalize({"kind": "end", "blocks": [
                blocks.block("park_end", **way)]}, "end")["blocks"][0]
            w = learn.park_end_way(b["params"])
            keys[learn.key_for(learn.CODES["park_end"], w=w)] = way
        self.assertEqual(sorted(keys), [
            "park_end", "park_end|bottom|box", "park_end|bottom|xy",
            "park_end|lift|box"])
        # A block saved before v0.2.4 is the default way
        self.assertEqual(learn.park_end_way(OLD_END["blocks"][0]["params"]),
                         0)


def data_with_file(name, size, fp="abc", swap=None):
    d = store.empty()
    seq = blocks.kiln_default("start")
    seq["blocks"].append(blocks.block("dwell", seconds=5))
    info = {"size": size, "fingerprint": fp}
    store.set_file(d, name, info, "start", seq)
    if swap:
        store.set_file(d, name, info, "swap", swap)
    return d


def files_vars(cp, ok=True):
    """_KILN_SEQ_FILES as Klipper holds it; ok=True: Moonraker confirmed
    every file unchanged (SET_GCODE_VARIABLE ... VARIABLE=ok)."""
    v = kseq.macro_vars(cp, "gcode_macro _KILN_SEQ_FILES")
    if ok is True:
        v["ok"] = [f["n"] for f in v["files"].values()]
    elif ok:
        v["ok"] = list(ok)
    return v


class Dispatch(unittest.TestCase):
    def pick(self, d, filename, size, state="printing", ok=True):
        cp = gen_cp(d)
        pr = kseq.printer_state(extra={
            "print_stats": {"state": state, "filename": filename},
            "virtual_sdcard": {"file_size": size},
            "gcode_macro _KILN_SEQ_FILES": files_vars(cp, ok)})
        return kseq.render(cp, "gcode_macro KILN_SEQ_PRINT_START", pr,
                           PARAMS)

    def test_file_own(self):
        name = "sub dir/slug #2; v1 100%.gcode"
        d = data_with_file(name, 1234)
        lines = self.pick(d, name, 1234)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("_KILN_SEQ_START_" +
                                            generate.file_id(name)), lines)
        self.assertIn("TOOL=0", lines[0])

    def test_resliced_uses_default(self):
        d = data_with_file("slug.gcode", 1234)
        lines = self.pick(d, "slug.gcode", 9999)
        self.assertTrue(lines[0].startswith("RESPOND TYPE=error"))
        self.assertIn("changed since its sequence was saved", lines[0])
        self.assertTrue(lines[-1].startswith("_KILN_SEQ_START_DEFAULT"))

    def test_not_confirmed_uses_default(self):
        """Same size, but Moonraker found the fingerprint changed (or never
        checked): the file isn't in ok, the default runs."""
        d = data_with_file("slug.gcode", 1234)
        for ok in (False, [7]):
            lines = self.pick(d, "slug.gcode", 1234, ok=ok)
            self.assertTrue(lines[0].startswith("RESPOND TYPE=error"), lines)
            self.assertIn("not confirmed unchanged", lines[0])
            self.assertTrue(lines[-1].startswith("_KILN_SEQ_START_DEFAULT"))

    def test_map_numbers_and_fingerprints(self):
        d = data_with_file("b.gcode", 1, fp="bbb")
        store.set_file(d, "a.gcode", {"size": 2, "fingerprint": "aaa"},
                       "end", blocks.kiln_default("end"))
        files = kseq.macro_vars(gen_cp(d), "gcode_macro _KILN_SEQ_FILES")[
            "files"]
        self.assertEqual((files["a.gcode"]["n"], files["a.gcode"]["fp"]),
                         (1, "aaa"))
        self.assertEqual((files["b.gcode"]["n"], files["b.gcode"]["fp"]),
                         (2, "bbb"))

    def test_other_file_default(self):
        d = data_with_file("slug.gcode", 1234)
        lines = self.pick(d, "other.gcode", 1234)
        self.assertTrue(lines[0].startswith("_KILN_SEQ_START_DEFAULT"))

    def test_not_printing_default(self):
        d = data_with_file("slug.gcode", 1234)
        lines = self.pick(d, "slug.gcode", 1234, state="standby")
        self.assertTrue(lines[0].startswith("_KILN_SEQ_START_DEFAULT"))

    def test_file_macro_renders(self):
        d = data_with_file("slug.gcode", 1234)
        cp = gen_cp(d)
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_START_" +
                            generate.file_id("slug.gcode"),
                            kseq.printer_state(), PARAMS)
        self.assertIn("G4 P5000", lines)

    def test_swap_settings(self):
        swap = blocks.kiln_default("swap")
        swap["blocks"][0]["params"].update(flush=150, rounds=1,
                                           purge="purge")
        d = data_with_file("slug.gcode", 1234, swap=swap)
        cp = gen_cp(d, use=ALL)
        pr = kseq.printer_state(extra={
            "print_stats": {"state": "printing", "filename": "slug.gcode"},
            "virtual_sdcard": {"file_size": 1234},
            "gcode_macro _KILN_SEQ_FILES": files_vars(cp)})
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_SWAP", pr,
                            {"TOOL": 2})
        self.assertEqual(lines, ["IFS_SWAP CHANNEL=3 FLUSH=150 ROUNDS=1 "
                                 "PURGE=1"])
        lines = kseq.render(cp, "gcode_macro T2", pr)
        self.assertEqual(lines, ["_KILN_SEQ_SWAP TOOL=2"])

    def test_bambufy_tool_change_wins(self):
        """bambufy-compat enabled after sequences.cfg was written (with the
        swap switch on): until the backend leaves T0-T3 out, the T0-T3 Klipper
        kept run bambufy's tool change (its _NOPOOP_T), never ours."""
        cp = gen_cp(use=ALL)
        pr = kseq.printer_state(extra={"gcode_macro _NOPOOP_T": {}})
        for t in range(4):
            self.assertEqual(kseq.render(cp, "gcode_macro T%d" % t, pr),
                             ["_NOPOOP_T TOOL=%d" % t])


class Marks(unittest.TestCase):
    """The marks run in order and build the log learn.py reads."""

    def run_start(self, state="printing", d=None, **pstate):
        cp = gen_cp(d)
        pr = kseq.printer_state(**pstate)
        pr["print_stats"]["state"] = state
        pr["print_stats"]["total_duration"] = 0.0
        pr["gcode_macro _KILN_SEQ_MARK"] = kseq.macro_vars(
            cp, "gcode_macro _KILN_SEQ_MARK")
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_START_DEFAULT", pr,
                            PARAMS)
        self.run_marks(cp, pr, lines)
        return lines, pr["gcode_macro _KILN_SEQ_MARK"]["log"]

    def run_marks(self, cp, pr, lines):
        """Run the mark lines one after the other as Klipper would, the
        print's clock moving 10 s per mark and the nozzle warming."""
        for ln in lines:
            if not ln.startswith("_KILN_SEQ_MARK"):
                continue
            pr["print_stats"]["total_duration"] += 10.0
            pr["extruder"]["temperature"] += 5.0
            self.mark(cp, pr, ln)

    def mark(self, cp, pr, ln):
        params = dict(kv.split("=", 1) for kv in ln.split()[1:])
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_MARK", pr, params,
                          variables=pr["gcode_macro _KILN_SEQ_MARK"])
        for o in out:
            set_var(pr, "_KILN_SEQ_MARK", o)

    def test_log(self):
        from kiln_sequences_lib import learn
        lines, log = self.run_start(change=False)
        self.assertEqual(log[0][0], -1)         # the start began
        self.assertEqual(log[-1][0], learn.START_DONE)
        # one mark per block that ran: 19 blocks, 3 only when it changes
        self.assertEqual(len(log), 1 + 16 + 1)
        heat = [e for e in log if e[2] == learn.CODES["heat_nozzle"] and
                e[5] == 2]
        self.assertTrue(heat)
        self.assertEqual(heat[0][4], 140.0)     # waits for standby
        keys = [k for k, d in learn.durations(log)]
        self.assertIn("home", keys)
        self.assertIn("probe|adaptive", keys)
        self.assertTrue(all(d == 10.0 for k, d in learn.durations(log)))
        for ln in lines:
            if ln.startswith("_KILN_SEQ_MARK"):
                self.assertNotIn("{", ln)

    def test_change_path_marks_swap(self):
        from kiln_sequences_lib import learn
        _, log = self.run_start(change=True)
        self.assertIn(learn.CODES["swap"], [e[2] for e in log])
        self.assertIn("swap|purge", [k for k, d in learn.durations(log)])
        _, log = self.run_start(change=True, slicer_purges=True)
        self.assertIn("swap|prime", [k for k, d in learn.durations(log)])

    def test_not_printing_no_log(self):
        _, log = self.run_start(state="standby")
        self.assertEqual(log, [])

    def test_empty_swap_not_marked(self):
        """A swap block that runs "always" with its colour already in the
        nozzle does nothing: it leaves no mark (learn.py would take its
        instant for a colour change's time), and doesn't call the load."""
        from kiln_sequences_lib import learn
        d = start_with_swap("always")
        lines, log = self.run_start(d=d, change=False)
        self.assertNotIn(learn.CODES["swap"], [e[2] for e in log])
        self.assertFalse([k for k, _ in learn.durations(log)
                          if k.startswith("swap")])
        self.assertFalse([x for x in lines if x.startswith(
            ("_PRINT_START_TOOL", "IFS_SWAP"))])
        lines, log = self.run_start(d=d, change=True)
        self.assertIn(learn.CODES["swap"], [e[2] for e in log])

    def test_late_clear_keeps_new_marks(self):
        """Moonraker reads the log and run when a print ends, then sends
        CLEAR=<run>. When the next print's start has begun meanwhile, the
        clear leaves its log alone; otherwise it clears."""
        cp = gen_cp()
        _, log = self.run_start(change=False)
        self.assertEqual(log[0][3], 1)          # the start entry: run 1
        pr = kseq.printer_state()
        pr["print_stats"].update(state="printing", total_duration=0.0)
        pr["gcode_macro _KILN_SEQ_MARK"] = kseq.macro_vars(
            cp, "gcode_macro _KILN_SEQ_MARK")
        self.mark(cp, pr, "_KILN_SEQ_MARK RESET=0")
        self.mark(cp, pr, "_KILN_SEQ_MARK B=0 C=1")
        read_run = pr["gcode_macro _KILN_SEQ_MARK"]["run"]
        pr["print_stats"]["state"] = "complete"
        # The next print starts before Moonraker's clear arrives
        pr["print_stats"]["state"] = "printing"
        self.mark(cp, pr, "_KILN_SEQ_MARK RESET=0")
        self.mark(cp, pr, "_KILN_SEQ_MARK B=0 C=1")
        new = list(pr["gcode_macro _KILN_SEQ_MARK"]["log"])
        self.mark(cp, pr, "_KILN_SEQ_MARK CLEAR=%d" % read_run)
        self.assertEqual(pr["gcode_macro _KILN_SEQ_MARK"]["log"], new)
        self.assertEqual(len(new), 2)
        # In time (no new start): cleared, also while not printing
        pr["print_stats"]["state"] = "complete"
        self.mark(cp, pr, "_KILN_SEQ_MARK CLEAR=%d" %
                  pr["gcode_macro _KILN_SEQ_MARK"]["run"])
        self.assertEqual(pr["gcode_macro _KILN_SEQ_MARK"]["log"], [])


def start_store(*bl, files=None):
    """Kiln's default start with these blocks put first (in order), as the
    default; files: {name: (info, start seq)} saved per file too."""
    d = store.empty()
    seq = blocks.kiln_default("start")
    seq["blocks"][0:0] = list(bl)
    store.set_default(d, "start", blocks.normalize(seq, "start"))
    return d


def ifs_state(slots, tool_map=None, inserted=None, loaded=None):
    """printer.* with printer.ifs and printer.ifs_materials: slots
    {slot: (type, colour)}."""
    pr = kseq.printer_state(tool_map=tool_map)
    pr["ifs"]["inserted"] = inserted or [True, True, True, True]
    pr["ifs"]["loaded_channels"] = loaded or []
    pr["ifs_materials"] = {"slots": {
        str(k): {"type": v[0], "color": v[1]} for k, v in slots.items()}}
    return pr


def spools(cp, pr, **params):
    return kseq.render(cp, "gcode_macro _KILN_SEQ_SPOOLS", pr, params)


def end_lines(seq_blocks, pr):
    d = store.empty()
    store.set_default(d, "end", {"kind": "end", "blocks": seq_blocks})
    cp = gen_cp(d)
    return cp, kseq.render(cp, "gcode_macro _KILN_SEQ_END_DEFAULT", pr)


class NewBlocks(unittest.TestCase):
    """v0.3.0's blocks: what each generates and what its helper does."""

    def start_lines(self, d, pr=None, params=None):
        cp = gen_cp(d)
        return cp, kseq.render(cp, "gcode_macro _KILN_SEQ_START_DEFAULT",
                               pr or kseq.printer_state(), params or PARAMS)

    # Brush passes
    def test_brush_passes(self):
        for passes, want in (("auto", "_NOZZLE_BRUSH"),
                             (3, "_NOZZLE_BRUSH PASSES=3")):
            d = store.empty()
            seq = blocks.kiln_default("start")
            for b in seq["blocks"]:
                if b["type"] == "brush":
                    b["params"]["passes"] = passes
            store.set_default(d, "start", blocks.normalize(seq, "start"))
            _, lines = self.start_lines(d)
            self.assertIn(want, lines)
            self.assertEqual(len([x for x in lines
                                  if x.startswith("_NOZZLE_BRUSH")]), 1)

    # Prime line
    def prime(self, **p):
        d = store.empty()
        seq = blocks.kiln_default("start")
        for b in seq["blocks"]:
            if b["type"] == "prime_line":
                b["params"].update(p)
        store.set_default(d, "start", blocks.normalize(seq, "start"))
        return d

    def pl_sets(self, lines):
        out = [x.split()[2:] for x in lines
               if x.startswith("SET_GCODE_VARIABLE MACRO=_PRIME_LINE") and
               "owed" not in x]
        i = lines.index("_PRIME_LINE")
        before = [x for x in lines[:i]
                  if x.startswith("SET_GCODE_VARIABLE MACRO=_PRIME_LINE")
                  and "owed" not in x]
        return out, len(before)

    def test_prime_line_default_writes_config(self):
        """Every option at auto: the config's values, before and after
        the line (local.cfg's through configfile.settings; the live
        variables when the config doesn't say)."""
        pr = kseq.printer_state()
        pr["configfile"]["settings"]["gcode_macro _prime_line"] = {
            "variable_prime_line": "1", "variable_length": "45",
            "variable_flow": "1.1", "variable_speed": "900"}
        _, lines = self.start_lines(self.prime(), pr)
        sets, before = self.pl_sets(lines)
        self.assertEqual(before, 4)
        self.assertEqual(sets[:4], sets[4:])
        self.assertEqual(sets[:4], [
            ["VARIABLE=prime_line", "VALUE=1"],
            ["VARIABLE=length", "VALUE=45.0"],
            ["VARIABLE=flow", "VALUE=1.1"],
            ["VARIABLE=speed", "VALUE=900.0"]])
        # No config values: the variables now, else Kiln's defaults
        pr = kseq.printer_state()
        pr["gcode_macro _PRIME_LINE"].update(length=70, speed=500)
        _, lines = self.start_lines(self.prime(), pr)
        sets, _ = self.pl_sets(lines)
        self.assertEqual(sets[:4], [
            ["VARIABLE=prime_line", "VALUE=1"],
            ["VARIABLE=length", "VALUE=70.0"],
            ["VARIABLE=flow", "VALUE=1.0"],
            ["VARIABLE=speed", "VALUE=500.0"]])

    def test_prime_line_values_and_off(self):
        pr = kseq.printer_state()
        _, lines = self.start_lines(self.prime(length=100, flow=1.2,
                                               speed=1200), pr)
        sets, _ = self.pl_sets(lines)
        self.assertEqual(sets[:4], [
            ["VARIABLE=prime_line", "VALUE=1"],
            ["VARIABLE=length", "VALUE=100.0"],
            ["VARIABLE=flow", "VALUE=1.2"],
            ["VARIABLE=speed", "VALUE=1200.0"]])
        # put back after the line: nothing stays for the next print
        self.assertEqual(sets[4:], [
            ["VARIABLE=prime_line", "VALUE=1"],
            ["VARIABLE=length", "VALUE=60.0"],
            ["VARIABLE=flow", "VALUE=1.0"],
            ["VARIABLE=speed", "VALUE=600.0"]])
        _, lines = self.start_lines(self.prime(line="off"), pr)
        sets, _ = self.pl_sets(lines)
        self.assertEqual(sets[0], ["VARIABLE=prime_line", "VALUE=0"])
        self.assertEqual(sets[4], ["VARIABLE=prime_line", "VALUE=1"])
        self.assertIn("_PRIME_LINE", lines)   # still owes the retract back

    def test_prime_line_against_kiln(self):
        """_PRIME_LINE of the Kiln under KILN_OS reads the variables the
        start writes (no new names)."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "macros",
                               "prime_line.cfg")) as f:
            pl = kseq.read_cfg(f.read())
        v = kseq.macro_vars(pl, "gcode_macro _PRIME_LINE")
        for name in generate.PRIME_LINE_VARS + ("owed",):
            self.assertIn(name, v)

    # Check the loaded spools
    def test_spools_slug_mistake(self):
        """The 2026-12-01 slug run: file T0 red PLA, T0 mapped to slot 1,
        which held magenta PETG. Stopped, before any heater."""
        name = "slug.gcode"
        info = {"size": 10, "fingerprint": "x", "tools_used": [0],
                "types": ["PLA"], "colors": ["#FF0000"]}
        d = store.empty()
        seq = blocks.kiln_default("start")
        seq["blocks"].insert(0, blocks.block("check_spools"))
        store.set_file(d, name, info, "start", seq)
        cp = gen_cp(d)
        sec = "gcode_macro _KILN_SEQ_START_" + generate.file_id(name)
        body = kseq.render(cp, sec, kseq.printer_state(), PARAMS)
        i = [j for j, x in enumerate(body)
             if x.startswith("_KILN_SEQ_SPOOLS")][0]
        heat = ("M104", "M109", "M140", "M190", "_PRINT_START_WAIT",
                "_KILN_SEQ_TO_BOX", "G1", "G28", "_PRINT_START_TOOL")
        self.assertFalse([x for x in body[:i] if x.startswith(heat)])
        self.assertEqual(body[i], "_KILN_SEQ_SPOOLS TOOL=0 NOZZLE=220.0 "
                         "TOL=100 COLOUR=1 EXPECT=0:PLA:FF0000")
        args = dict(x.split("=", 1) for x in body[i].split()[1:])
        pr = ifs_state({1: ("PETG", "FF00FF"), 2: ("PLA", "FF0000")})
        with self.assertRaises(kseq.MacroError) as cm:
            spools(cp, pr, **args)
        msg = str(cm.exception)
        self.assertIn("T0 wants PLA, slot 1 has PETG", msg)
        self.assertIn("T0 wants colour FF0000, slot 1 has FF00FF", msg)
        # Mapped to the right slot: passes
        pr = ifs_state({1: ("PETG", "FF00FF"), 2: ("PLA", "EE1010")},
                       tool_map={"0": 2, "1": 1, "2": 3, "3": 4})
        out = spools(cp, pr, **args)
        self.assertTrue(out[-1].startswith(
            'RESPOND MSG="Kiln Sequences: spools checked'), out)
        # Colour off: only the material
        pr = ifs_state({1: ("PLA Matte", "0000FF")})
        args0 = dict(args, COLOUR="0")
        self.assertTrue(spools(cp, pr, **args0)[-1].endswith(
            '(1 tool(s))"'))
        with self.assertRaises(kseq.MacroError):
            spools(cp, pr, **args)

    def test_spools_default_first_tool(self):
        cp = gen_cp(start_store(blocks.block("check_spools")))
        # empty slot
        pr = ifs_state({1: ("PLA", "FF0000")},
                       inserted=[False, True, True, True])
        with self.assertRaises(kseq.MacroError) as cm:
            spools(cp, pr, TOOL=0, NOZZLE=220, TOL=100, COLOUR=1)
        self.assertIn("slot 1, which is empty", str(cm.exception))
        # loaded in the head (no runout sensor reading): not empty
        pr = ifs_state({1: ("PLA", "FF0000")},
                       inserted=[False, True, True, True], loaded=[1])
        spools(cp, pr, TOOL=0, NOZZLE=220, TOL=100, COLOUR=1)
        # PETG in the slot, the file prints at 200 C
        pr = ifs_state({1: ("PETG", "FF0000")})
        with self.assertRaises(kseq.MacroError) as cm:
            spools(cp, pr, TOOL=0, NOZZLE=200, TOL=100, COLOUR=1)
        self.assertIn("needs at least 210 C", str(cm.exception))
        # no material set: a note, not a stop
        pr = ifs_state({1: ("", "")})
        out = spools(cp, pr, TOOL=0, NOZZLE=200, TOL=100, COLOUR=1,
                     EXPECT="0:PLA:FF0000")
        self.assertIn("no material set", out[0])
        # no IFS module
        pr = kseq.printer_state()
        del pr["ifs"]
        self.assertIn("spools not checked", spools(cp, pr, TOOL=0)[0])

    def test_spools_family_jinja_matches_python(self):
        """The macro's family test is ifslane.family."""
        from kiln_sequences_lib import ifslane
        env = kseq.jinja_env()
        tmpl = env.from_string("\n".join(
            [generate.FAMILIES_JINJA] + generate.family_jinja("t", "f") +
            ["{f}"]))
        for t in ("PLA", "pla+", "PETG-CF", "PET", "PA6-CF", "Tough PLA",
                  "ABS_GF", "HIPS", "PCTG", "silk", "", "PLA PETG",
                  "TPU 95A", "PVA", "ASA-Aero", "Generic PLA Basic"):
            self.assertEqual(tmpl.render(t=t).strip(), ifslane.family(t), t)

    def test_spools_map_tools(self):
        """Mapping in the Check block: a wrapper maps first, then the
        start (rendered after the map, so it reads the new tool map)."""
        d = start_store(blocks.block("check_spools", t0=3, t2=1))
        cp = gen_cp(d)
        wrap = kseq.render(cp, "gcode_macro _KILN_SEQ_START_DEFAULT",
                           kseq.printer_state(), PARAMS)
        self.assertEqual(wrap[:2], ["IFS_MAP_TOOL TOOL=0 SLOT=3",
                                    "IFS_MAP_TOOL TOOL=2 SLOT=1"])
        self.assertTrue(wrap[2].startswith("_KILN_SEQ_START_DEFAULT_RUN"))
        self.assertIn("TOOL=0", wrap[2])
        self.assertTrue(cp.has_section("gcode_macro _KILN_SEQ_START_DEFAULT_RUN"))
        pr = kseq.printer_state()
        del pr["ifs"]
        self.assertEqual(len(kseq.render(
            cp, "gcode_macro _KILN_SEQ_START_DEFAULT", pr, PARAMS)), 1)

    # Purge box full
    def test_purge_full(self):
        cp = gen_cp(start_store(blocks.block("purge_full", limit=500)))
        _, lines = self.start_lines(start_store(
            blocks.block("purge_full", limit=500)))
        self.assertIn("_KILN_SEQ_PURGE_CHECK LIMIT=500", lines)
        pr = kseq.printer_state()
        pr["save_variables"]["variables"]["kiln_seq_purge_mm"] = 300.0
        self.assertIn("300 of 500", kseq.render(
            cp, "gcode_macro _KILN_SEQ_PURGE_CHECK", pr, {"LIMIT": 500})[0])
        pr["save_variables"]["variables"]["kiln_seq_purge_mm"] = 501.0
        with self.assertRaises(kseq.MacroError) as cm:
            kseq.render(cp, "gcode_macro _KILN_SEQ_PURGE_CHECK", pr,
                        {"LIMIT": 500})
        self.assertIn("empty the purge box", str(cm.exception))
        self.assertEqual(kseq.render(
            cp, "gcode_macro KILN_SEQ_PURGE_EMPTIED", pr)[0],
            "SAVE_VARIABLE VARIABLE=kiln_seq_purge_mm VALUE=0")

    # First-layer Z nudge
    def test_z_nudge(self):
        d = store.empty()
        seq = blocks.kiln_default("start")
        i = [j for j, b in enumerate(seq["blocks"])
             if b["type"] == "prime_line"][0]
        seq["blocks"].insert(i, blocks.block("z_nudge", mm=-0.05))
        store.set_default(d, "start", blocks.normalize(seq, "start"))
        cp, lines = self.start_lines(d)
        self.assertIn("_KILN_SEQ_Z_NUDGE MM=-0.05", lines)
        pr = kseq.printer_state(extra={
            "gcode_macro _CHECK_Z_APPLY": {"drift": 0.02}})
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_Z_NUDGE", pr,
                          {"MM": -0.05})
        self.assertEqual(out[0], "_SET_GCODE_OFFSET Z_ADJUST=-0.05")
        self.assertTrue(out[1].startswith(
            "SET_GCODE_VARIABLE MACRO=_CHECK_Z_APPLY VARIABLE=drift VALUE="))
        self.assertAlmostEqual(float(out[1].split("=")[-1]), -0.03)
        # clamped to 0.20 even if a hand edit says more
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_Z_NUDGE", pr,
                          {"MM": 0.5})
        self.assertEqual(out[0], "_SET_GCODE_OFFSET Z_ADJUST=0.2")
        self.assertEqual(kseq.render(cp, "gcode_macro _KILN_SEQ_Z_NUDGE",
                                     pr, {"MM": 0}), [])

    def test_z_nudge_undone_by_restore(self):
        """Kiln's _RESTORE_Z_OFFSET (KILN_OS) sets the drift to 0 and the
        offset back to the saved one: the nudge is gone."""
        tree = os.environ.get("KILN_OS")
        if not tree:
            self.skipTest("KILN_OS not set")
        with open(os.path.join(tree, "klipper", "ad5x.cfg")) as f:
            kiln = kseq.read_cfg(f.read())
        pr = kseq.printer_state(extra={
            "gcode_macro _CHECK_Z_APPLY": {"drift": -0.05},
            "gcode_macro _AD5X_UNIT": {"z_offset": 0.0},
            "gcode_macro SET_GCODE_OFFSET": {"min_z": -1.0, "max_z": 1.0}})
        pr["save_variables"]["variables"]["zoffset"] = {"z": 0.1}
        out = kseq.render(kiln, "gcode_macro _RESTORE_Z_OFFSET", pr)
        self.assertEqual(out, [
            "SET_GCODE_VARIABLE MACRO=_CHECK_Z_APPLY VARIABLE=drift VALUE=0",
            "_SET_GCODE_OFFSET Z=0.1"])

    # Nozzle guard off
    def test_guard_off(self):
        name = "big.gcode"
        d = store.empty()
        seq = blocks.kiln_default("start")
        seq["blocks"].insert(0, blocks.block("guard_off"))
        store.set_file(d, name, {"size": 1, "fingerprint": "f"}, "start",
                       seq)
        cp = gen_cp(d)
        pr = kseq.printer_state(extra={"ad5x_nozzle_guard": {}})
        own = kseq.render(cp, "gcode_macro _KILN_SEQ_START_" +
                          generate.file_id(name), pr, PARAMS)
        self.assertNotIn("NOZZLE_GUARD ARM=1", own)
        self.assertTrue(any("nozzle guard not armed" in x for x in own))
        dflt = kseq.render(cp, "gcode_macro _KILN_SEQ_START_DEFAULT", pr,
                           PARAMS)
        self.assertIn("NOZZLE_GUARD ARM=1", dflt)

    # Shake out the purge box
    def test_shake(self):
        cp = gen_cp(start_store())
        for dy, y_in in ((0.0, 220.0), (-3.0, 160.0)):
            pr = park_state(dy=dy)
            pr["toolhead"]["position"]["y"] = y_in + dy
            out = kseq.render(cp, "gcode_macro _KILN_SEQ_SHAKE", pr,
                              {"N": 2})
            front = 220 + dy
            self.assertEqual(out, [
                "G90", "G1 Y%s F12000" % front, "G1 X52.5 F12000",
                "G1 Y%s F3000" % (229 + dy), "G1 Y%s F12000" % front,
                "G1 Y%s F3000" % (229 + dy), "G1 Y%s F12000" % front,
                "M400"])
        # In the box (Y past its front): out along Y first, slowly
        pr = park_state()
        pr["toolhead"]["position"]["y"] = 228.0
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_SHAKE", pr, {"N": 1})
        self.assertEqual(out[1:3], ["G1 Y220.0 F3000", "G1 X52.5 F12000"])
        # Not homed or no box position: no move
        for pr in (park_state(homed=""), park_state(box=False)):
            out = kseq.render(cp, "gcode_macro _KILN_SEQ_SHAKE", pr, {"N": 1})
            self.assertEqual(len(out), 1)
            self.assertTrue(out[0].startswith("RESPOND"))

    # Shared simple blocks
    def test_light_sound_fan(self):
        seqb = [blocks.block("light", brightness=40),
                blocks.block("sound", sound="complete"),
                blocks.block("sound", sound="beep"),
                blocks.block("aux_fan", speed=50)]
        none = kseq.printer_state()
        have = kseq.printer_state(extra={
            "led chamber_led": {}, "ad5x_sound": {},
            "fan_generic chamber_fan": {}})
        _, out = end_lines(seqb, have)
        out = [x for x in out if not x.startswith("_KILN_SEQ_MARK")]
        self.assertEqual(out[1:5], ["SET_LED LED=chamber_led WHITE=0.4",
                                    "PLAY_SOUND EVENT=complete", "M300",
                                    "M106 P2 S128"])
        _, out = end_lines(seqb, none)
        out = [x for x in out if not x.startswith("_KILN_SEQ_MARK")]
        self.assertEqual(out[1], 'RESPOND MSG="Kiln Sequences: no aux fan '
                         '(fan_generic chamber_fan, the aux-fan plugin): '
                         'skipped"')
        self.assertEqual(len(out), 3)

    # End blocks
    def test_end_brush_unload_cool_notify(self):
        e = blocks.kiln_default("end")["blocks"]
        seqb = [e[0], blocks.block("brush_end", passes=2),
                blocks.block("unload"), e[1],
                blocks.block("cool_bed", temp=30, minutes=10),
                blocks.block("notify", message="Done", photo="yes",
                             snapshot="yes")] + e[2:]
        pr = kseq.printer_state(extra={
            "gcode_macro NOTIFY": {}, "gcode_macro KILN_CAMERA_SNAPSHOT": {},
            "ad5x_sound": {},
            "print_stats": {"state": "printing", "filename": "a\"b;c.gcode"}})
        cp, out = end_lines(seqb, pr)
        out = [x for x in out if not x.startswith("_KILN_SEQ_MARK")]
        self.assertEqual(out[2:5], ["_KILN_SEQ_END_BRUSH PASSES=2",
                                    "_KILN_SEQ_UNLOAD", "M104 S0"])
        i = out.index("_KILN_SEQ_COOL MAXIMUM=30 MINUTES=10")
        self.assertEqual(out[i - 2:i], ["M140 S0", "M106 S255"])
        self.assertEqual(out[i + 1:i + 3], ["M106 S0", "M300"])
        self.assertIn('NOTIFY MSG="Done: abc.gcode" PHOTO=1', out)
        self.assertIn("KILN_CAMERA_SNAPSHOT", out)

    def test_end_brush_helper(self):
        cp = gen_cp()
        pr = park_state()
        pr["gcode_macro _NOZZLE_BRUSH"] = {}
        self.assertEqual(kseq.render(cp, "gcode_macro _KILN_SEQ_END_BRUSH",
                                     pr, {"PASSES": 3}),
                         ["_NOZZLE_BRUSH PASSES=3"])
        self.assertEqual(kseq.render(cp, "gcode_macro _KILN_SEQ_END_BRUSH",
                                     pr), ["_NOZZLE_BRUSH"])

    def test_unload_helper(self):
        cp = gen_cp()
        pr = park_state()
        lines = kseq.render(cp, "gcode_macro _KILN_SEQ_UNLOAD", pr)
        self.assertEqual(lines, [
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_END_GUARD_CHECK "
            "VARIABLE=armed VALUE=1",
            "UPDATE_DELAYED_GCODE ID=_KILN_SEQ_END_GUARD DURATION=1",
            "IFS_UNLOAD",
            "SET_GCODE_VARIABLE MACRO=_KILN_SEQ_END_GUARD_CHECK "
            "VARIABLE=armed VALUE=0",
            "UPDATE_DELAYED_GCODE ID=_KILN_SEQ_END_GUARD DURATION=0"])
        skips = []
        p = park_state()
        p["ad5x_plugins"] = {"ifs_owner": "happy_hare"}
        skips.append((p, "happy_hare drives the IFS"))
        p = park_state()
        p["gcode_macro _NOPOOP_T"] = {}
        skips.append((p, "bambufy-compat"))
        p = park_state()
        p["ifs"]["channel"] = 0
        skips.append((p, "nothing loaded"))
        p = park_state()
        del p["ifs"]
        skips.append((p, "no IFS module"))
        skips.append((park_state(homed=""), "not homed"))
        for p, why in skips:
            out = kseq.render(cp, "gcode_macro _KILN_SEQ_UNLOAD", p)
            self.assertEqual(len(out), 1, why)
            self.assertIn(why, out[0])
        # The guard: after a failed unload (armed 1) heaters and fan off
        self.assertIn("gcode", cp.options("delayed_gcode _KILN_SEQ_END_GUARD"))
        self.assertEqual(kseq.render(
            cp, "delayed_gcode _KILN_SEQ_END_GUARD", p),
            ["_KILN_SEQ_END_GUARD_CHECK"])
        armed = kseq.render(cp, "gcode_macro _KILN_SEQ_END_GUARD_CHECK", p,
                            variables={"armed": 1})
        self.assertEqual(armed[1:3], ["TURN_OFF_HEATERS", "M106 S0"])
        self.assertEqual(kseq.render(
            cp, "gcode_macro _KILN_SEQ_END_GUARD_CHECK", p), [])

    def test_cool_helper(self):
        cp = gen_cp()
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_COOL", {},
                          {"MAXIMUM": 35, "MINUTES": 2})
        self.assertEqual(len([x for x in out if x.startswith(
            "_KILN_SEQ_COOL_STEP")]), 25)
        pr = kseq.printer_state()
        pr["heater_bed"]["temperature"] = 50.0
        self.assertEqual(kseq.render(cp, "gcode_macro _KILN_SEQ_COOL_STEP",
                                     pr, {"MAXIMUM": 35}), ["G4 P5000"])
        pr["heater_bed"]["temperature"] = 30.0
        self.assertEqual(kseq.render(cp, "gcode_macro _KILN_SEQ_COOL_STEP",
                                     pr, {"MAXIMUM": 35}), [])
        pr["ad5x_soak"]["cancel"] = True
        with self.assertRaises(kseq.MacroError):
            kseq.render(cp, "gcode_macro _KILN_SEQ_COOL_STEP", pr,
                        {"MAXIMUM": 35})

    # Colour change temperature
    def test_swap_temp(self):
        d = store.empty()
        store.set_default(d, "swap", {"kind": "swap", "blocks": [
            blocks.block("ifs_swap", temp=230)]})
        d["use"]["swap"] = True
        cp = gen_cp(d)
        v = kseq.macro_vars(cp, "gcode_macro _KILN_SEQ_FILES")
        self.assertEqual(v["swap_temp"], 230)
        pr = kseq.printer_state(extra={"gcode_macro _KILN_SEQ_FILES": v})
        pr["ifs_materials"] = {"slots": {"1": {"type": "PLA"},
                                         "2": {"type": "PA6-CF"}}}
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_SWAP", pr, {"TOOL": 0})
        self.assertTrue(out[-1].startswith("IFS_SWAP CHANNEL=1"), out)
        self.assertTrue(out[-1].endswith(" TEMP=230"), out)
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_SWAP", pr, {"TOOL": 1})
        self.assertTrue(out[0].startswith("RESPOND TYPE=error"), out)
        self.assertNotIn("TEMP=", out[-1])
        # No set temperature: no TEMP=, no variable
        cp = gen_cp()
        self.assertNotIn("variable_swap_temp", generate.generate(store.empty()))
        out = kseq.render(cp, "gcode_macro _KILN_SEQ_SWAP", kseq.printer_state(
            extra={"gcode_macro _KILN_SEQ_FILES": kseq.macro_vars(
                cp, "gcode_macro _KILN_SEQ_FILES")}), {"TOOL": 0})
        self.assertNotIn("TEMP=", out[-1])


if __name__ == "__main__":
    unittest.main()
