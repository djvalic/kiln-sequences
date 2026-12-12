# kiln-sequences: Moonraker component. Serves the editor page and its API,
# writes the generated Klipper macros (printer_data/config/kiln-sequences/
# sequences.cfg, included by the plugin's plugin.cfg) and the Mainsail menu
# entry.
#
# Kiln OS plugin (loads from plugin API 1.12; editing needs 1.13, below it
# the page is read-only): Moonraker loads this component from the plugin's
# moonraker/components while the plugin is enabled (the plugin's
# moonraker.conf has the [kiln_sequences] section). The logic is in the
# plugin's python/kiln_sequences_lib (on Moonraker's sys.path while the
# plugin is on); this file is only the glue.
#
# AD5X only: on a printer Kiln OS names as another one (Kiln OS v1.3:
# printer.kiln_plugins' device, /machine/kiln_os/info's device id) the use
# switches count as off, sequences.cfg has no macros and the page is
# read-only (service.Service.device).
#
# Enabling the plugin replaces nothing: Kiln's PRINT_START, PRINT_END and
# T0-T3 run until the page's use switch for that sequence is turned on.
#
# Page:  GET /server/kiln_sequences/ui  (and /app.js, /rules.js, /style.css)
# API (JSON; the same auth as the rest of Moonraker's API):
#   GET  /server/kiln_sequences/state            catalog, defaults, IFS lane, flags
#   GET  /server/kiln_sequences/files            G-code files, which have sequences
#   GET  /server/kiln_sequences/file?filename=   one file: start line, colours,
#                                                tools, changes, lane, estimates
#   POST /server/kiln_sequences/check            {kind, sequence, filename?, change?}
#   POST /server/kiln_sequences/save             {target: default|file, kind,
#                                                 sequence, filename?}
#   POST /server/kiln_sequences/reset            {target, kind|"all", filename?}
#   POST /server/kiln_sequences/settings         {use?: {start|swap|end: bool},
#                                                 advanced?}
#   POST /server/kiln_sequences/apply            RESTART Klipper (only when idle)
#   POST /server/kiln_sequences/learned          {action: reset}: learned times
#   POST /server/kiln_sequences/map_tool         {tool, slot}: IFS_MAP_TOOL
#   POST /server/kiln_sequences/menu             {action: add|remove}: Mainsail entry
# Uploads use Moonraker's own POST /server/files/upload.
# Remote method kiln_sequences_link (the KILN_SEQUENCES macro): the page's
# link in the console.
# Events: when Klipper is ready, sequences.cfg is regenerated from the
# saved sequences and rewritten if it differs (an update of the plugin, or
# T0-T3 that no longer fit: bambufy-compat enabled since, they are left
# out), with a Moonraker warning to restart Klipper; during a print that
# waits for the print's end. That warning goes once Klipper has loaded the
# new file (a later ready whose _KILN_SEQ_FILES generation is the saved
# one). Then Kiln's PRINT_START variables are checked
# with the starts that follow them and sent as confirmed (_KILN_SEQ_FILES
# live);
# then and whenever a G-code file changes, the files whose fingerprint
# still matches their saved sequence are sent to Klipper (_KILN_SEQ_FILES
# ok); when a print starts, a file changed since its sequence was saved
# gets a console line and a Moonraker warning (the default sequence runs);
# when a print completes, the block marks (_KILN_SEQ_MARK log) are
# learned, and at every end the log is cleared unless a new start has
# begun since (_KILN_SEQ_MARK CLEAR=<run>).
# No login of its own: the API uses Moonraker's auth (trusted_clients),
# as Fluidd and Mainsail do.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import asyncio
import logging
import os
import sys
from typing import TYPE_CHECKING, Any, Dict

if TYPE_CHECKING:
    from ..confighelper import ConfigHelper
    from ..common import WebRequest

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
PLUGIN_NAME = "sequences"
_py = os.path.join(PLUGIN_DIR, "python")
if _py not in sys.path:
    # Kiln OS puts it on the path while the plugin is on; this keeps the
    # component working when it is loaded some other way
    sys.path.append(_py)

from kiln_sequences_lib import VERSION, navi  # noqa: E402
from kiln_sequences_lib.blocks import SequenceError  # noqa: E402
from kiln_sequences_lib.service import STATUS_OBJECTS, Service  # noqa: E402
from kiln_sequences_lib.service import is_busy  # noqa: E402

WEB = {"ui": ("index.html", "text/html; charset=utf-8"),
       "app.js": ("app.js", "application/javascript; charset=utf-8"),
       "rules.js": ("rules.js", "application/javascript; charset=utf-8"),
       "style.css": ("style.css", "text/css; charset=utf-8")}
CFG_KEYS = ("extruder", "heater_bed", "stepper_z", "ifs", "bed_mesh",
            "probe", "gcode_macro print_start", "gcode_macro print_end",
            "gcode_macro t0")
WARN_PRINT = "kiln_sequences_print"
WARN_LIVE = "kiln_sequences_live"
WARN_TOOLS = "kiln_sequences_tools"
WARN_UPDATE = "kiln_sequences_update"


class KilnSequences:
    def __init__(self, config: ConfigHelper) -> None:
        self.server = config.get_server()
        self.menu = config.getboolean("mainsail_menu", True)
        fm = self.server.lookup_component("file_manager")
        self.config_dir = fm.get_directory("config")
        self.gcodes_dir = fm.get_directory("gcodes")
        self.svc = Service(self.config_dir, self.gcodes_dir)
        self.cfg_settings: Dict[str, Any] = {}
        self.lock = asyncio.Lock()
        self._ok_task: Any = None
        # sequences.cfg's refresh was put off (a print, or no status)
        self._refresh_pending = False
        # Moonraker warnings of refresh_cfg still shown, by warn_id:
        # "restart" (rewritten: goes when Klipper has loaded it) or
        # "failed" (goes after the next refresh that works)
        self._cfg_warns: Dict[str, str] = {}
        for name in WEB:
            self.server.register_endpoint(
                "/server/kiln_sequences/" + name, ["GET"],
                self._web_handler(name), wrap_result=False,
                content_type=WEB[name][1], auth_required=False)
        api = [("state", ["GET"], self._state),
               ("files", ["GET"], self._files),
               ("file", ["GET"], self._file),
               ("check", ["POST"], self._check),
               ("save", ["POST"], self._save),
               ("reset", ["POST"], self._reset),
               ("settings", ["POST"], self._settings),
               ("apply", ["POST"], self._apply),
               ("map_tool", ["POST"], self._map_tool),
               ("menu", ["POST"], self._menu),
               ("learned", ["POST"], self._learned),
               ("purge", ["POST"], self._purge)]
        for name, methods, cb in api:
            self.server.register_endpoint(
                "/server/kiln_sequences/" + name, methods, cb)
        self.server.register_remote_method(
            "kiln_sequences_link", self._remote_link)
        self.server.register_event_handler(
            "server:klippy_ready", self._on_ready)
        self.server.register_event_handler(
            "file_manager:filelist_changed", self._on_files)
        self.server.register_event_handler(
            "job_state:state_changed", self._on_job)

    async def component_init(self) -> None:
        if self.menu:
            try:
                res = navi.add(self.config_dir)
                logging.info("kiln_sequences: Mainsail menu %s", res)
            except OSError as e:
                logging.info("kiln_sequences: Mainsail menu: %s", e)
        try:
            if self.svc.ensure_cfg({}):
                logging.info("kiln_sequences: wrote %s", self.svc.cfg_path)
        except (OSError, SequenceError) as e:
            self.server.add_warning(
                "kiln-sequences: can't write %s: %s" % (self.svc.cfg_path, e),
                warn_id="kiln_sequences_cfg")
        if self.svc.data.get("broken"):
            self.server.add_warning(
                "kiln-sequences: sequences.json couldn't be read and was "
                "kept as %s; Kiln's default sequences are used" %
                self.svc.data["broken"], warn_id="kiln_sequences_store")

    async def close(self) -> None:
        # Switched off (DISABLE_PLUGIN edits plugins.cfg, then Moonraker is
        # restarted): the Mainsail entry goes with it. A plain restart or a
        # reboot keeps it.
        try:
            if navi.plugin_enabled(self.config_dir, PLUGIN_NAME) is False:
                logging.info("kiln_sequences: plugin off, Mainsail menu %s",
                             navi.remove(self.config_dir))
        except OSError:
            logging.exception("kiln_sequences: Mainsail menu")

    # --- helpers -------------------------------------------------------
    def _web_handler(self, name: str):
        fname = WEB[name][0]

        async def handler(web_request: WebRequest) -> str:
            path = os.path.join(PLUGIN_DIR, "web", fname)
            with open(path, encoding="utf-8") as f:
                return f.read()
        return handler

    async def _status(self) -> Dict[str, Any]:
        kapis = self.server.lookup_component("klippy_apis")
        try:
            st = await kapis.query_objects(dict(STATUS_OBJECTS))
        except Exception:
            st = {}
        st["configfile"] = {"settings": self.cfg_settings}
        return st

    async def _on_ready(self) -> None:
        kapis = self.server.lookup_component("klippy_apis")
        try:
            res = await kapis.query_objects({"configfile": ["settings"]})
            sett = (res.get("configfile") or {}).get("settings") or {}
            self.cfg_settings = {k: sett[k] for k in CFG_KEYS if k in sett}
        except Exception:
            logging.exception("kiln_sequences: configfile")
        st = await self._status()
        await self.refresh_cfg(st)
        self.clear_loaded(st)
        await self.push_live(st)
        await self.push_ok()

    async def refresh_cfg(self, st: Dict[str, Any]) -> None:
        """sequences.cfg brought up to date (svc.refresh_cfg): after an
        update of the plugin, or when its T0-T3 no longer fit. Rewritten
        with a Moonraker warning to restart Klipper (never restarted from
        here); during a print, or when Klipper's status couldn't be read,
        left for the end of the print or the next ready."""
        async with self.lock:
            try:
                res = await self._run(self.svc.refresh_cfg, st)
            except Exception as e:
                logging.exception("kiln_sequences: sequences.cfg refresh")
                self.server.add_warning(
                    "Kiln Sequences: sequences.cfg couldn't be brought up "
                    "to date (%s); Klipper keeps the one it has. Open the "
                    "Kiln Sequences page." % e, warn_id=WARN_UPDATE)
                self._cfg_warns[WARN_UPDATE] = "failed"
                return
        self._refresh_pending = res["deferred"]
        if not res["deferred"]:
            # Worked this time: an earlier "couldn't be brought up to
            # date" is no longer true
            for wid, why in list(self._cfg_warns.items()):
                if why == "failed":
                    self._drop_warning(wid)
        if not res["written"]:
            return
        if res.get("device"):
            # Not the AD5X (Kiln OS v1.3's device id): the macros came out
            wid = WARN_UPDATE
            msg = ("Kiln Sequences: this printer is %s, not the AD5X, so "
                   "sequences.cfg no longer has the plugin's macros (your "
                   "saved sequences are kept) - restart Klipper to load it."
                   % res["device"])
        elif res["tools"]:
            msg = ("Kiln Sequences: T0-T3 changed in sequences.cfg "
                   "(%s) - restart Klipper to load it." % (
                       self.svc.tools_blocked(st) or
                       "nothing else drives them now"))
            wid = WARN_TOOLS
        else:
            wid = WARN_UPDATE
            msg = "Kiln Sequences: sequences.cfg "
            if res["old"] != res["version"]:
                msg += ("updated by Kiln Sequences %s (it was written by "
                        "%s)" % (res["version"],
                                 res["old"] or "an unknown version"))
            else:
                msg += "brought up to date with the saved sequences"
            msg += ", your saved sequences unchanged - restart Klipper to " \
                "load it."
        logging.info(msg)
        self.server.add_warning(msg, warn_id=wid)
        self._cfg_warns[wid] = "restart"

    def clear_loaded(self, st: Dict[str, Any]) -> None:
        """At Klipper's ready: the restart warnings of refresh_cfg are
        removed once Klipper runs the file they asked to load
        (svc.cfg_loaded): its _KILN_SEQ_FILES generation
        (variable_generation, written into sequences.cfg) is the saved
        one; on another printer than the AD5X, Klipper has no
        _KILN_SEQ_FILES. A ready that rewrote the file itself keeps them
        (the generation moved on); so does a print (no ready comes during
        one)."""
        restart = [w for w, why in self._cfg_warns.items()
                   if why == "restart"]
        if not restart or not self.svc.cfg_loaded(st):
            return
        logging.info("kiln_sequences: Klipper runs generation %s, "
                     "restart warning removed",
                     (st.get("gcode_macro _KILN_SEQ_FILES") or {}).get(
                         "generation"))
        for wid in restart:
            self._drop_warning(wid)

    def _drop_warning(self, wid: str) -> None:
        self._cfg_warns.pop(wid, None)
        remove = getattr(self.server, "remove_warning", None)
        if remove is not None:
            remove(wid)

    async def push_live(self, st: Dict[str, Any]) -> None:
        """Tell Klipper which PRINT_START variables the starts may follow
        (_KILN_SEQ_FILES live): the ones now, when every start that
        follows them passes the rules with them; else none (saved values)."""
        try:
            gcode, problem = await self._run(self.svc.live_gcode, st)
        except Exception:
            logging.exception("kiln_sequences: live values")
            return
        if problem:
            self.server.add_warning(problem, warn_id=WARN_LIVE)
        if gcode:
            self._gcode_bg(gcode)

    async def push_ok(self) -> None:
        """Tell Klipper which files are unchanged since their sequences
        were saved (_KILN_SEQ_FILES ok): only those run their own."""
        st = await self._status()
        try:
            gcode = await self._run(self.svc.ok_gcode, st)
        except Exception:
            logging.exception("kiln_sequences: checking files")
            return
        if gcode:
            self._gcode_bg(gcode)

    def _gcode_bg(self, script: str) -> None:
        """Send G-code without waiting for it (during a print start the
        G-code queue can be busy for minutes)."""
        kapis = self.server.lookup_component("klippy_apis")

        async def send() -> None:
            try:
                await kapis.run_gcode(script)
            except Exception as e:
                logging.info("kiln_sequences: %s: %s", script, e)
        asyncio.ensure_future(send())

    def _console(self, msg: str) -> None:
        self.server.send_event("server:gcode_response", "// " + msg)

    async def _on_files(self, info: Dict[str, Any]) -> None:
        item = info.get("item") or {}
        src = info.get("source_item") or {}
        if item.get("root") != "gcodes":
            return
        if info.get("action") == "move_file" and src.get("root") == "gcodes":
            async with self.lock:
                try:
                    if self.svc.on_file_moved(src.get("path"),
                                              item.get("path")):
                        logging.info("kiln_sequences: %s renamed to %s",
                                     src.get("path"), item.get("path"))
                except (OSError, SequenceError):
                    logging.exception("kiln_sequences: rename")
        # Any change to a G-code file (upload, edit, delete, move): which
        # files are unchanged is sent again
        await self.push_ok()

    async def _on_job(self, job_event: Any, prev_stats: Dict[str, Any],
                      new_stats: Dict[str, Any]) -> None:
        evt = str(job_event).lower()
        if evt == "started":
            await self._print_started(new_stats.get("filename") or "")
        elif evt in ("complete", "cancelled", "error"):
            await self._print_ended(evt == "complete",
                                    new_stats.get("filename") or "")

    async def _print_started(self, filename: str) -> None:
        st = await self._status()
        try:
            await self._run(self.svc.purge_print_started, filename, st)
        except Exception:
            logging.exception("kiln_sequences: purge box count")
        res = await self._run(self.svc.print_start_check, filename, st)
        if res["message"]:
            self._console(res["message"])
            self.server.add_warning(res["message"], warn_id=WARN_PRINT)
            gcode = await self._run(self.svc.ok_gcode, st)
            if gcode:
                self._gcode_bg(gcode)

    async def _print_ended(self, completed: bool, filename: str = "") -> None:
        # The purge box's count (a Purge box full check in a saved start)
        try:
            st = await self._status()
            gcode = await self._run(self.svc.purge_count_gcode, filename, st,
                                    completed)
            if gcode:
                self._gcode_bg(gcode)
        except Exception:
            logging.exception("kiln_sequences: purge box count")
        if self._refresh_pending:
            # Put off at Klipper's ready because a print ran: now
            await self.refresh_cfg(await self._status())
        kapis = self.server.lookup_component("klippy_apis")
        try:
            res = await kapis.query_objects(
                {"gcode_macro _KILN_SEQ_MARK": ["log", "run"]})
        except Exception:
            return
        mark = res.get("gcode_macro _KILN_SEQ_MARK")
        if mark is None:
            return
        log = mark.get("log") or []
        if log:
            async with self.lock:
                try:
                    n = await self._run(self.svc.on_print_done, log,
                                        completed)
                    if n:
                        logging.info("kiln_sequences: learned %d block "
                                     "time(s)", n)
                except Exception:
                    logging.exception("kiln_sequences: learning")
            self._gcode_bg(self.svc.clear_gcode(mark))

    async def _run(self, fn, *args):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, fn, *args)
        except SequenceError as e:
            raise self.server.error(str(e), 400)

    # --- endpoints -----------------------------------------------------
    async def _state(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        return await self._run(self.svc.state, st)

    async def _files(self, web_request: WebRequest) -> Dict[str, Any]:
        fm = self.server.lookup_component("file_manager")

        def listing():
            files = fm.get_file_list("gcodes", list_format=True)
            return self.svc.list_files(files if isinstance(files, list)
                                       else [])
        return {"files": await self._run(listing)}

    async def _file(self, web_request: WebRequest) -> Dict[str, Any]:
        name = web_request.get_str("filename")
        st = await self._status()
        return await self._run(self.svc.file, name, st)

    async def _check(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        return await self._run(self.svc.check, web_request.get_args(), st)

    async def _save(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        async with self.lock:
            return await self._run(self.svc.save, web_request.get_args(), st)

    async def _reset(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        async with self.lock:
            return await self._run(self.svc.reset, web_request.get_args(), st)

    async def _settings(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        async with self.lock:
            return await self._run(self.svc.settings,
                                   web_request.get_args(), st)

    async def _apply(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        if is_busy(st):
            raise self.server.error(
                "Only when the printer is idle: Klipper restarts to load the "
                "sequences (not during a print or while G-code runs)", 409)
        kapis = self.server.lookup_component("klippy_apis")
        await kapis.run_gcode("RESTART")
        return {"restarting": True}

    async def _map_tool(self, web_request: WebRequest) -> Dict[str, Any]:
        st = await self._status()
        gcode = await self._run(self.svc.map_tool_gcode,
                                web_request.get_args(), st)
        kapis = self.server.lookup_component("klippy_apis")
        await kapis.run_gcode(gcode)
        return {"sent": gcode}

    async def _menu(self, web_request: WebRequest) -> Dict[str, Any]:
        action = web_request.get_str("action")
        if action == "add":
            return {"mainsail": navi.add(self.config_dir)}
        if action == "remove":
            return {"mainsail": navi.remove(self.config_dir)}
        raise self.server.error("action: add or remove", 400)

    async def _learned(self, web_request: WebRequest) -> Dict[str, Any]:
        if web_request.get_str("action") != "reset":
            raise self.server.error("action: reset", 400)
        async with self.lock:
            return {"learned": await self._run(self.svc.reset_learned)}

    async def _purge(self, web_request: WebRequest) -> Dict[str, Any]:
        """The purge box was emptied: its count back to 0."""
        if web_request.get_str("action") != "reset":
            raise self.server.error("action: reset", 400)
        gcode = self.svc.purge_reset_gcode()
        kapis = self.server.lookup_component("klippy_apis")
        await kapis.run_gcode(gcode)
        return {"sent": gcode}

    async def _remote_link(self) -> None:
        addrs = []
        try:
            machine = self.server.lookup_component("machine")
            net = machine.get_system_info().get("network", {})
            for iface, d in net.items():
                for a in d.get("ip_addresses", []):
                    if a.get("family") == "ipv4" and not a.get(
                            "is_link_local") and \
                            not a.get("address", "").startswith("127."):
                        addrs.append(a["address"])
        except Exception:
            pass
        path = navi.HREF
        links = ["http://%s%s" % (a, path) for a in addrs] or [path]
        kapis = self.server.lookup_component("klippy_apis")
        await kapis.run_gcode(
            'RESPOND MSG="Kiln Sequences %s: open %s (Mainsail: Sequences in '
            'the menu)"' % (VERSION, " or ".join(links)))


def load_component(config: ConfigHelper) -> KilnSequences:
    return KilnSequences(config)
