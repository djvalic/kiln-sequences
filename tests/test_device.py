#!/usr/bin/env python3
"""Plugin API 1.20/1.22 names and the AD5X-only safety net (v0.3.4).

- printer.kiln_plugins is read first, printer.ad5x_plugins after it (the
  AD5X has both, another printer only kiln_plugins);
- the printer is the AD5X unless Klipper (kiln_plugins / ad5x_plugins
  device), /etc/kiln/device.json or Kiln's os-release names another one;
  nothing known: the AD5X, as before;
- on another printer the use switches count as off, sequences.cfg has no
  macros, the page is read-only with the reason, nothing is pushed to
  Klipper, and sequences.json stays as the AD5X saved it; "Reset to
  Kiln's default" still works.

usage: python3 tests/test_device.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kseq  # noqa: E402

from kiln_sequences_lib import blocks, store  # noqa: E402
from kiln_sequences_lib.service import Service, os_device  # noqa: E402
from kiln_sequences_lib.service import plugins_status  # noqa: E402
from kiln_sequences_lib.service import STATUS_OBJECTS  # noqa: E402

ALL_ON = {"start": True, "swap": True, "end": True}
ALL_OFF = {"start": False, "swap": False, "end": False}


def other_printer(st, did="creator5"):
    """The status another printer's Klipper gives (API 1.22): only
    kiln_plugins, with its device."""
    st = kseq.deep(st)
    kp = dict(st.pop("ad5x_plugins"), api_version="1.22",
              device={"id": did, "ad5x": False, "compatible": []})
    st["kiln_plugins"] = kp
    return st


def ad5x_122(st):
    """The AD5X's status on API 1.22: one object under both names."""
    st = kseq.deep(st)
    st["ad5x_plugins"]["api_version"] = "1.22"
    st["ad5x_plugins"]["device"] = {"id": "ad5x", "ad5x": True,
                                    "compatible": ["flashforge,ad5x"]}
    st["kiln_plugins"] = st["ad5x_plugins"]
    return st


class Names(unittest.TestCase):
    def test_kiln_plugins_first(self):
        st = {"kiln_plugins": {"ifs_owner": "afc"},
              "ad5x_plugins": {"ifs_owner": "happy_hare"}}
        self.assertEqual(plugins_status(st)["ifs_owner"], "afc")
        del st["kiln_plugins"]
        self.assertEqual(plugins_status(st)["ifs_owner"], "happy_hare")
        self.assertEqual(plugins_status({}), {})
        # An empty kiln_plugins (not reported) falls back
        st["kiln_plugins"] = {}
        self.assertEqual(plugins_status(st)["ifs_owner"], "happy_hare")

    def test_queried_under_both_names(self):
        for n in ("kiln_plugins", "ad5x_plugins"):
            self.assertIn("device", STATUS_OBJECTS[n])
            self.assertIn("api_version", STATUS_OBJECTS[n])

    def test_service_reads_kiln_plugins(self):
        d = tempfile.mkdtemp()
        try:
            svc = Service(os.path.join(d, "config"), os.path.join(d, "g"),
                          os_release=os.path.join(d, "none"),
                          device_json=os.path.join(d, "none"))
            st = {"kiln_plugins": {"api_version": "1.22", "host": "kiln-host",
                                   "ifs_owner": "afc", "enabled": ["x"]},
                  "ad5x_plugins": {"api_version": "1.12", "host": "klippy",
                                   "ifs_owner": "", "enabled": []}}
            self.assertEqual(svc.api(st), (1, 22))
            self.assertEqual(svc.api_source(st), "kiln-host")
            self.assertIn("afc", svc.tools_blocked(st))
            self.assertEqual(svc.state(dict(kseq.load_status(), **st))[
                "ifs_owner"], "afc")
        finally:
            shutil.rmtree(d)


class Device(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def path(self, name, text):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def svc(self, os_release="none", device_json="none"):
        return Service(os.path.join(self.d, "config"),
                       os.path.join(self.d, "gcodes"),
                       os_release=os.path.join(self.d, os_release),
                       device_json=os.path.join(self.d, device_json))

    def test_os_device(self):
        none = os.path.join(self.d, "none")
        self.assertEqual(os_device(none, none), (None, ""))
        dj = self.path("device.json", json.dumps(
            {"schema": 1, "id": "creator5", "features": {}}))
        self.assertEqual(os_device(dj, none), ("creator5", "device.json"))
        # device.json without schema 1 / features: os-release decides, as
        # kiln_os.read_device
        bad = self.path("bad.json", json.dumps({"id": "creator5"}))
        self.assertEqual(os_device(bad, none), (None, ""))
        osr = self.path("os-release", 'NAME="Kiln OS"\nVERSION_CODENAME='
                        '"Creator5Pro"\nAD5X_PLUGIN_API="1.22"\n')
        self.assertEqual(os_device(bad, osr), ("creator5pro", "os-release"))
        osr = self.path("os-release", 'VERSION_CODENAME="AD5X"\n'
                        'AD5X_PLUGIN_API="1.22"\n')
        self.assertEqual(os_device(none, osr), ("ad5x", "os-release"))
        # Not Kiln's os-release (a laptop): its codename is no printer
        deb = self.path("debian", 'NAME="Debian"\nVERSION_CODENAME=bookworm\n')
        self.assertEqual(os_device(none, deb), (None, ""))

    def test_unknown_is_ad5x(self):
        svc = self.svc()
        st = kseq.load_status()
        self.assertEqual(svc.device(st), {"id": None, "ad5x": True,
                                          "source": ""})
        self.assertTrue(svc.is_ad5x({}))
        self.assertEqual(svc.device_text(st), "")
        self.assertFalse(svc.read_only(st))

    def test_ad5x_reported(self):
        svc = self.svc()
        st = ad5x_122(kseq.load_status())
        self.assertEqual(svc.device(st), {"id": "ad5x", "ad5x": True,
                                          "source": "klipper"})
        self.assertFalse(svc.read_only(st))

    def test_other_from_klipper(self):
        svc = self.svc()
        st = other_printer(kseq.load_status())
        self.assertEqual(svc.device(st), {"id": "creator5", "ad5x": False,
                                          "source": "klipper"})
        self.assertTrue(svc.read_only(st))
        r = svc.read_only_reason(st)
        self.assertIn("made for the Flashforge AD5X only", r)
        self.assertIn("creator5 (as Klipper reports it)", r)
        self.assertNotIn("Editing needs plugin API", r)
        # Remembered for writes without a status (a file rename)
        self.assertFalse(svc.is_ad5x({}))
        # Only "ad5x": false, no id
        svc = self.svc()
        st["kiln_plugins"]["device"] = {"ad5x": False}
        self.assertFalse(svc.is_ad5x(st))

    def test_other_from_device_json(self):
        self.path("device.json", json.dumps(
            {"schema": 1, "id": "creator5", "features": {}}))
        svc = self.svc(device_json="device.json")
        st = kseq.load_status()               # Klipper says nothing
        self.assertFalse(svc.is_ad5x(st))
        self.assertIn("/etc/kiln/device.json", svc.read_only_reason(st))
        # The safe side: another printer named anywhere wins
        self.assertFalse(svc.is_ad5x(ad5x_122(st)))

    def test_other_from_os_release(self):
        self.path("os-release", 'VERSION_CODENAME="Creator5"\n'
                  'AD5X_PLUGIN_API="1.22"\n')
        svc = self.svc(os_release="os-release")
        self.assertFalse(svc.is_ad5x({}))
        self.assertIn("creator5 (as /usr/lib/os-release says)",
                      svc.device_text({}))


class OtherPrinter(unittest.TestCase):
    """A config with AD5X saves (0.2.5's store, every switch on) on a
    printer Klipper names creator5."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cfg = os.path.join(self.d, "config")
        self.seq = os.path.join(self.cfg, "kiln-sequences")
        os.makedirs(self.seq)
        os.makedirs(os.path.join(self.d, "gcodes"))
        shutil.copy(kseq.fixture("slug_curled_up_NOBRIMS.gcode"),
                    os.path.join(self.d, "gcodes", "slug.gcode"))
        for ext in ("cfg", "json"):
            shutil.copy(kseq.fixture("sequences_v025." + ext),
                        os.path.join(self.seq, "sequences." + ext))
        with open(os.path.join(self.seq, "sequences.json"), "rb") as f:
            self.saved = f.read()
        self.svc = Service(self.cfg, os.path.join(self.d, "gcodes"),
                           os_release=os.path.join(self.d, "none"),
                           device_json=os.path.join(self.d, "none"))
        self.st = other_printer(kseq.load_status())

    def tearDown(self):
        shutil.rmtree(self.d)

    def cfg_text(self):
        with open(self.svc.cfg_path) as f:
            return f.read()

    def json_bytes(self):
        with open(self.svc.store_path, "rb") as f:
            return f.read()

    def assert_no_macros(self):
        text = self.cfg_text()
        self.assertEqual(kseq.read_cfg(text).sections(), [])
        self.assertNotIn("[gcode_macro", text)
        self.assertTrue(text.startswith("# kiln-sequences "))
        self.assertIn("this\n# printer is creator5", text)

    def test_refresh_takes_the_macros_out(self):
        self.assertIn("[gcode_macro PRINT_START]", self.cfg_text())
        res = self.svc.refresh_cfg(self.st)
        self.assertTrue(res["written"])
        self.assertEqual(res["device"], "creator5")
        self.assert_no_macros()
        # The AD5X's saves untouched, the generation too
        self.assertEqual(self.json_bytes(), self.saved)
        self.assertEqual(store.uses(self.svc.data), ALL_ON)
        # Once more: nothing to write
        self.assertFalse(self.svc.refresh_cfg(self.st)["written"])
        # Never during a print
        os.remove(self.svc.cfg_path)
        st = kseq.deep(self.st)
        st["print_stats"]["state"] = "printing"
        self.assertTrue(self.svc.refresh_cfg(st)["deferred"])
        self.assertFalse(os.path.exists(self.svc.cfg_path))

    def test_broken_store_still_loses_macros(self):
        self.svc.data["broken"] = "sequences.json.broken"
        self.assertTrue(self.svc.refresh_cfg(self.st)["written"])
        self.assert_no_macros()

    def test_ensure_cfg_writes_no_macros(self):
        os.remove(self.svc.cfg_path)
        self.svc.device(self.st)                    # Klipper said it once
        self.assertTrue(self.svc.ensure_cfg({}))
        self.assert_no_macros()

    def test_state_read_only_switches_off(self):
        r = self.svc.state(self.st)
        self.assertTrue(r["read_only"])
        self.assertEqual(r["use"], ALL_OFF)
        self.assertEqual(r["saved_use"], ALL_ON)
        self.assertEqual(r["device"]["id"], "creator5")
        self.assertIn("made for the Flashforge AD5X only",
                      r["read_only_reason"])
        self.assertEqual(r["api_version"], "1.22")   # from kiln_plugins

    def test_no_changes_but_reset(self):
        with self.assertRaises(blocks.SequenceError) as e:
            self.svc.save({"target": "default", "kind": "start",
                           "sequence": blocks.kiln_default("start")},
                          self.st)
        self.assertIn("AD5X only", str(e.exception))
        for v in (True, False):
            with self.assertRaises(blocks.SequenceError):
                self.svc.settings({"use": {"end": v}}, self.st)
        self.assertEqual(self.json_bytes(), self.saved)
        # Reset to Kiln's default always works (rule 7), even where a
        # saved sequence would break this printer's limits; the cfg
        # stays without macros
        st = kseq.deep(self.st)
        st["configfile"]["settings"]["heater_bed"] = {"max_temp": 40}
        self.svc.reset({"target": "default", "kind": "end"}, st)
        self.assertIsNone(self.svc.data["default"].get("end"))
        self.assert_no_macros()

    def test_nothing_pushed(self):
        st = kseq.deep(self.st)
        st["gcode_macro _KILN_SEQ_FILES"] = {"generation": 1, "files": {},
                                             "use_start": 1}
        self.assertIsNone(self.svc.ok_gcode(st))
        self.assertEqual(self.svc.live_gcode(st), (None, ""))
        # The purge box count isn't kept on another printer
        seq = blocks.kiln_default("start")
        seq["blocks"].insert(0, blocks.block("purge_full"))
        self.svc.data["default"]["start"] = blocks.normalize(seq, "start")
        self.assertIsNotNone(self.svc.purge_limit())
        self.assertIsNone(self.svc.purge_count_gcode("slug.gcode", st, True))

    def test_cfg_loaded(self):
        self.svc.refresh_cfg(self.st)
        st = kseq.deep(self.st)
        st["gcode_macro _KILN_SEQ_FILES"] = {"generation": 3}
        self.assertFalse(self.svc.cfg_loaded(st))    # old file still in
        del st["gcode_macro _KILN_SEQ_FILES"]
        self.assertTrue(self.svc.cfg_loaded(st))
        self.assertFalse(self.svc.cfg_loaded({}))    # status not read


class AD5XUnchanged(unittest.TestCase):
    """On the AD5X with API 1.22's names the service behaves as before."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.svc = Service(os.path.join(self.d, "config"),
                           os.path.join(self.d, "gcodes"),
                           os_release=os.path.join(self.d, "none"),
                           device_json=os.path.join(self.d, "none"))
        os.makedirs(self.svc.gcodes_dir)
        self.st = ad5x_122(kseq.load_status())

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_editable_and_switches(self):
        r = self.svc.state(self.st)
        self.assertFalse(r["read_only"])
        self.assertEqual(r["use"], r["saved_use"])
        self.svc.settings({"use": {"end": True}}, self.st)
        self.assertTrue(self.svc.state(self.st)["use"]["end"])
        with open(self.svc.cfg_path) as f:
            self.assertIn("[gcode_macro PRINT_END]", f.read())

    def test_cfg_loaded_by_generation(self):
        self.svc.commit(self.st)
        st = kseq.deep(self.st)
        st["gcode_macro _KILN_SEQ_FILES"] = {
            "generation": self.svc.data["generation"]}
        self.assertTrue(self.svc.cfg_loaded(st))
        st["gcode_macro _KILN_SEQ_FILES"]["generation"] += 1
        self.assertFalse(self.svc.cfg_loaded(st))
        del st["gcode_macro _KILN_SEQ_FILES"]
        self.assertFalse(self.svc.cfg_loaded(st))


if __name__ == "__main__":
    unittest.main()
