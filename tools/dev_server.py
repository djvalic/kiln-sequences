#!/usr/bin/env python3
"""The editor page on the laptop, without a printer: a small HTTP server
(127.0.0.1 only) that serves web/ and the same API as the Moonraker
component, from python/kiln_sequences_lib, with a stand-in printer status
(tests/fixtures/sample_status.json: an IFS with the tool-map mistake of
2026-12-01, T0 mapped to a magenta PETG slot; plugin API 1.13, --api 1.12
shows the read-only page; --host kiln-host --os-api 1.13 with --api 1.12
shows kiln-host of v1.2.0-rc1/rc2, which reports 1.12; --z-mode adds
KILN_Z_MODE, plugin API 1.14, with that saved mode, "none" none saved) and
the fixture G-code files. Nothing is sent anywhere; Apply and map_tool only answer.

usage: tools/dev_server.py [--port 7125] [--dir WORKDIR] [--api 1.12]
                           [--host klippy|kiln-host] [--os-api 1.13]
                           [--z-mode mesh|auto|stock|none]
Then open http://127.0.0.1:7125/server/kiln_sequences/ui
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "python"))

from kiln_sequences_lib import service as svc_mod  # noqa: E402
from kiln_sequences_lib.blocks import SequenceError  # noqa: E402

WEB = {"ui": ("index.html", "text/html; charset=utf-8"),
       "app.js": ("app.js", "application/javascript; charset=utf-8"),
       "rules.js": ("rules.js", "application/javascript; charset=utf-8"),
       "style.css": ("style.css", "text/css; charset=utf-8")}


def kiln_v12_macros(fx):
    """The stand-in printer's PRINT_START, PRINT_END and T0 as Klipper's
    configfile.settings has them: Kiln v1.2's (tests/fixtures)."""
    import configparser
    with open(os.path.join(fx, "print_start_v12.cfg")) as f:
        text = "\n".join(ln[:ln.find("#")] if "#" in ln else ln
                         for ln in f.read().split("\n"))
    cp = configparser.RawConfigParser(strict=False,
                                      inline_comment_prefixes=(";", "#"))
    cp.read_string(text)
    return {
        "gcode_macro print_start": {
            "gcode": cp.get("gcode_macro PRINT_START", "gcode")},
        "gcode_macro print_end": {"gcode": "\nM400\n_PARK_END\nM104 S0\n"
                                  "M140 S0\nM106 S0\nM84 X Y E\n"},
        "gcode_macro t0": {"gcode": "\nIFS_SWAP CHANNEL={printer.ifs."
                           "tool_map[\"0\"]}\n"}}


def make_handler(svc, status):
    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, result, code=200):
            self._send(code, json.dumps({"result": result}))

        def _err(self, msg, code=400):
            self._send(code, json.dumps({"error": {"code": code,
                                                   "message": msg}}))

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            name = u.path[len("/server/kiln_sequences/"):] \
                if u.path.startswith("/server/kiln_sequences/") else None
            try:
                if name in WEB:
                    with open(os.path.join(PLUGIN, "web", WEB[name][0]),
                              "rb") as f:
                        return self._send(200, f.read(), WEB[name][1])
                if name == "state":
                    return self._json(svc.state(status))
                if name == "files":
                    files = []
                    for fn in sorted(os.listdir(svc.gcodes_dir)):
                        p = os.path.join(svc.gcodes_dir, fn)
                        files.append({"path": fn, "size": os.path.getsize(p),
                                      "modified": os.path.getmtime(p)})
                    return self._json({"files": svc.list_files(files)})
                if name == "file":
                    return self._json(svc.file(q.get("filename"), status))
            except SequenceError as e:
                return self._err(str(e))
            self._err("not found", 404)

        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n)
            if u.path == "/server/files/upload":
                return self._err("uploads are off in the dev server", 403)
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._err("bad JSON")
            name = u.path[len("/server/kiln_sequences/"):]
            try:
                if name == "check":
                    return self._json(svc.check(body, status))
                if name == "save":
                    return self._json(svc.save(body, status))
                if name == "reset":
                    return self._json(svc.reset(body, status))
                if name == "settings":
                    return self._json(svc.settings(body, status))
                if name == "apply":
                    return self._json({"restarting": False, "dev": True})
                if name == "map_tool":
                    g = svc.map_tool_gcode(body, status)
                    t, s = body["tool"], body["slot"]
                    status["ifs"]["tool_map"][str(t)] = int(s)
                    return self._json({"sent": g})
                if name == "menu":
                    return self._json({"mainsail": "dev server: not changed"})
                if name == "learned":
                    if body.get("action") != "reset":
                        return self._err("action: reset")
                    return self._json({"learned": svc.reset_learned()})
            except SequenceError as e:
                return self._err(str(e))
            self._err("not found", 404)
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7125)
    ap.add_argument("--dir", help="work directory (default: a new temp one)")
    ap.add_argument("--api", help="plugin API the stand-in printer reports")
    ap.add_argument("--host", choices=("klippy", "kiln-host"),
                    help="the Klipper host it reports (1.13 on)")
    ap.add_argument("--os-api", help="AD5X_PLUGIN_API in a stand-in "
                    "os-release (default: none)")
    ap.add_argument("--device", help="the printer Klipper reports "
                    "(kiln_plugins device id, plugin API 1.22: ad5x, "
                    "creator5); another than ad5x: the page is read-only")
    ap.add_argument("--z-mode", choices=("mesh", "auto", "stock", "none"),
                    help="the printer has KILN_Z_MODE (plugin API 1.14) "
                    "with this mode saved (none: none saved)")
    a = ap.parse_args()
    work = a.dir or tempfile.mkdtemp(prefix="kiln-seq-dev-")
    cfg = os.path.join(work, "config")
    gc = os.path.join(work, "gcodes")
    os.makedirs(cfg, exist_ok=True)
    os.makedirs(gc, exist_ok=True)
    fx = os.path.join(PLUGIN, "tests", "fixtures")
    for fn in os.listdir(fx):
        if fn.endswith(".gcode") and not os.path.exists(os.path.join(gc, fn)):
            shutil.copy(os.path.join(fx, fn), gc)
    with open(os.path.join(fx, "sample_status.json")) as f:
        status = json.load(f)
    if a.api:
        status["ad5x_plugins"]["api_version"] = a.api
    if a.host:
        status["ad5x_plugins"]["host"] = a.host
    if a.device:
        # Kiln OS v1.3 (plugin API 1.22): the device in the plugin
        # manager's status; another printer has only kiln_plugins
        status["ad5x_plugins"]["device"] = {
            "id": a.device, "ad5x": a.device == "ad5x", "compatible": []}
        status["kiln_plugins"] = status["ad5x_plugins"]
        if a.device != "ad5x":
            del status["ad5x_plugins"]
    if a.z_mode:
        saved = a.z_mode if a.z_mode != "none" else ""
        status["gcode_macro KILN_Z_MODE"] = {
            "mode": saved or "mesh", "source": "saved" if saved else "default"}
        if saved:
            status["save_variables"]["variables"]["kiln_z_mode"] = saved
    status["configfile"]["settings"].update(kiln_v12_macros(fx))
    osr = os.path.join(work, "none")
    if a.os_api:
        osr = os.path.join(work, "os-release")
        with open(osr, "w") as f:
            f.write('NAME="Kiln OS"\nAD5X_PLUGIN_API="%s"\n' % a.os_api)
    svc = svc_mod.Service(cfg, gc, os_release=osr,
                          device_json=os.path.join(work, "none"))
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(svc, status))
    print("http://127.0.0.1:%d/server/kiln_sequences/ui  (work dir %s)" % (
        a.port, work), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
