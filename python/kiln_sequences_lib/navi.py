# kiln-sequences: the menu item in Mainsail. Mainsail (2.x) reads a custom
# navigation file, .theme/navi.json in the config folder: a JSON list of
# {"title", "href", "target", "icon" (an SVG path), "position"}. The plugin
# adds its entry when its Moonraker part starts and takes it out when the
# plugin is switched off (components/kiln_sequences.py: at Moonraker's stop,
# when plugins.cfg no longer enables it). Entries of yours stay as they are;
# ours is the one whose href is HREF.
#
# Fluidd (1.38.1, the newest release on 2026-12-01) has no custom
# navigation: its sidebar links are fixed (an open pull request, fluidd-core
# /fluidd #1786, would add them). There, the KILN_SEQUENCES macro button
# answers with the page's link in the console.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import json
import os

from .store import write_atomic

HREF = "/server/kiln_sequences/ui"
TITLE = "Sequences"
# mdi "timeline-outline"-like path (Material Design Icons, Apache 2.0)
ICON = ("M2,2H4V20H22V22H2V2M7,10H17V13H7V10M11,15H21V18H11V15M6,4H22V8H20"
        "V6H8V8H6V4Z")
POSITION = 85


def path_for(config_dir):
    return os.path.join(config_dir, ".theme", "navi.json")


def _read(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return [], True
    except (ValueError, OSError):
        return None, False
    if not isinstance(data, list):
        return None, False
    return data, True


def ours(entry):
    return isinstance(entry, dict) and str(entry.get("href", "")).rstrip(
        "/") == HREF


def add(config_dir):
    """Our entry in navi.json; 'added', 'present' or 'skipped: <why>'
    (a navi.json that isn't a JSON list is never touched)."""
    path = path_for(config_dir)
    data, ok = _read(path)
    if data is None:
        return "skipped: %s is not a JSON list" % path
    want = {"title": TITLE, "href": HREF, "target": "_self", "icon": ICON,
            "position": POSITION}
    mine = [e for e in data if ours(e)]
    if mine == [want]:
        return "present"
    data = [e for e in data if not ours(e)] + [want]
    write_atomic(path, json.dumps(data, indent=2) + "\n")
    return "added"


def remove(config_dir):
    """Take our entry out; the file goes when nothing else is left in it
    (and .theme with it when that is empty)."""
    path = path_for(config_dir)
    data, ok = _read(path)
    if not data:
        return "absent"
    rest = [e for e in data if not ours(e)]
    if len(rest) == len(data):
        return "absent"
    if not rest:
        os.unlink(path)
        try:
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass
        return "removed file"
    write_atomic(path, json.dumps(rest, indent=2) + "\n")
    return "removed"


def plugin_enabled(config_dir, plugin_name):
    """plugins.cfg enables the plugin (an include line of its plugin.cfg,
    not commented out)."""
    path = os.path.join(config_dir, "plugins.cfg")
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    needle = "/%s/plugi" % plugin_name
    for ln in lines:
        s = ln.strip()
        if s.startswith("[include") and needle in s:
            return True
    return False
