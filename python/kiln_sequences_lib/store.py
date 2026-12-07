# kiln-sequences: the saved sequences, one JSON file in the config folder
# (printer_data/config/kiln-sequences/sequences.json, so config backups
# keep it), and the generated sequences.cfg next to it.
#
#   {"version": 1, "generation": 7, "advanced": false,
#    "use": {"start": false, "swap": false, "end": false},
#    "default": {"start": <sequence> | null, "swap": ..., "end": ...},
#    "files": {"<path in gcodes>": {
#        "size": 7023476, "fingerprint": "e9f6...", "slicer": "OrcaSlicer 2.5.2",
#        "saved": 1796085905.0,
#        "sequences": {"start": <sequence> | absent, "swap": ..., "end": ...}}}}
#
# null / absent = Kiln's default (blocks.kiln_default), so an update of the
# plugin brings Kiln's newer default to everyone who didn't change theirs.
#
# "use": nothing the plugin saves runs until its switch is on, one per
# sequence (start, colour change, end), all off after install: enabling the
# plugin never replaces Kiln's PRINT_START, PRINT_END or T0-T3. With a
# switch on, the generated config routes that macro through the plugin
# (the default and each file's own sequence). A store of v0.1 with
# "takeover": true reads as all three on.
#
# A file is keyed by its name (its path under gcodes/) and keeps the
# slicer's fingerprint (gcodefile.fingerprint) and size: a re-slice under
# the same name shows "saved for an older version of this file", and at
# print start a different size makes the dispatcher use the default.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import copy
import json
import os
import tempfile
import time

from .blocks import KINDS, SequenceError, kiln_default, normalize
from .ifslane import family

STORE_VERSION = 1
MAX_FILES = 200


def empty():
    return {"version": STORE_VERSION, "generation": 0, "advanced": False,
            "use": {k: False for k in KINDS},
            "default": {k: None for k in KINDS}, "files": {}}


def uses(data):
    """{kind: bool} of the use switches (missing or odd values: off)."""
    u = data.get("use") if isinstance(data.get("use"), dict) else {}
    return {k: u.get(k) is True for k in KINDS}


def load(path):
    """The store, or an empty one when missing. A broken file is kept as
    .broken-<time> and an empty store returned (with "broken": the name)."""
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
            raise ValueError("not a version %d store" % STORE_VERSION)
    except FileNotFoundError:
        return empty()
    except (ValueError, OSError) as e:
        keep = "%s.broken-%d" % (path, int(time.time()))
        try:
            os.replace(path, keep)
        except OSError:
            keep = None
        out = empty()
        out["broken"] = "%s (%s)" % (keep, e)
        return out
    out = empty()
    out.update({k: data.get(k, out[k]) for k in out})
    if not isinstance(out["files"], dict):
        out["files"] = {}
    if not isinstance(out["default"], dict):
        out["default"] = {k: None for k in KINDS}
    if "use" not in data and data.get("takeover") is True:
        # v0.1's single switch
        out["use"] = {k: True for k in KINDS}
    out["use"] = uses(out)
    return out


# File modes. Kiln's rule for files in the config folder: readable by
# klipper and www-data (umask 022, Kiln issue #31). mkstemp makes its file
# 0600, so the mode is set before the rename: 0644 for a new file, and an
# existing one keeps its own bits plus 0644 (an older plugin version wrote
# 0600, which this repairs). A folder this creates is 0755.
FILE_MODE = 0o644
DIR_MODE = 0o755


def write_atomic(path, text):
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        os.chmod(d, DIR_MODE)
    try:
        mode = (os.stat(path).st_mode & 0o777) | FILE_MODE
    except FileNotFoundError:
        mode = FILE_MODE
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=d)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def make_readable(path, dir_too=False):
    """An existing file (and with dir_too its folder) gets the read bits
    of FILE_MODE (DIR_MODE) added, its other bits kept: what an older
    version wrote 0600 is readable at the next start. Missing or not
    changeable: left alone. True when a mode changed."""
    changed = False
    for p, want in ([(os.path.dirname(path), DIR_MODE)] if dir_too else []) \
            + [(path, FILE_MODE)]:
        try:
            m = os.stat(p).st_mode & 0o777
            if m | want != m:
                os.chmod(p, m | want)
                changed = True
        except OSError:
            pass        # missing, or not ours to change: left as it is
    return changed


def save(path, data):
    clean = {k: v for k, v in data.items() if k != "broken"}
    write_atomic(path, json.dumps(clean, indent=1, sort_keys=True) + "\n")


def effective(data, name=None, current=None):
    """The sequences the editor opens for this file (or the default):
    {kind: sequence}, with "source" per kind: file (its own), default
    (yours, while its use switch is on), printer (what the printer runs
    now, read from its macros: current, see current.py) or kiln (Kiln's
    default, when the printer's can't be read). A saved default whose
    switch is off isn't opened: the page offers it separately."""
    out, source = {}, {}
    entry = (data.get("files") or {}).get(name) if name else None
    use = uses(data)
    for k in KINDS:
        seq = None
        cur = (current or {}).get(k) or {}
        if entry and (entry.get("sequences") or {}).get(k):
            seq, source[k] = entry["sequences"][k], "file"
        elif use[k] and (data.get("default") or {}).get(k):
            seq, source[k] = data["default"][k], "default"
        elif use[k]:
            seq, source[k] = kiln_default(k), "kiln"
        elif cur.get("sequence") and cur.get("layout") not in (
                "other", "unknown"):
            seq, source[k] = cur["sequence"], "printer"
        else:
            seq, source[k] = kiln_default(k), "kiln"
        out[k] = copy.deepcopy(seq)
    return out, source


def runs(data, name=None):
    """What a print of this file runs per kind: file, default (the
    plugin's default) or printer (Kiln's own macros: the switch is off)."""
    entry = (data.get("files") or {}).get(name) if name else None
    use = uses(data)
    out = {}
    for k in KINDS:
        if not use[k]:
            out[k] = "printer"
        elif entry and (entry.get("sequences") or {}).get(k):
            out[k] = "file"
        else:
            out[k] = "default"
    return out


def file_status(data, name, info):
    """"none": no sequence of its own; "current": saved for this version of
    the file; "stale": saved for another version (re-sliced, replaced)."""
    entry = (data.get("files") or {}).get(name)
    if not entry or not entry.get("sequences"):
        return "none"
    if info is None:
        return "current"
    if entry.get("fingerprint") != info.get("fingerprint") or \
            int(entry.get("size") or 0) != int(info.get("size") or 0):
        return "stale"
    return "current"


def set_default(data, kind, seq, limits=None):
    if kind not in KINDS:
        raise SequenceError("unknown kind")
    data["default"][kind] = None if seq is None else normalize(
        seq, kind, limits, advanced=True)
    data["generation"] = int(data.get("generation", 0)) + 1


def set_file(data, name, info, kind, seq, limits=None):
    """Save (seq) or clear (None) one kind of a file's own sequences. info:
    the file's gcodefile.parse() result (its fingerprint and size are kept;
    saving again for a re-sliced file brings them up to date)."""
    if kind not in KINDS:
        raise SequenceError("unknown kind")
    if not name or name.startswith("/") or ".." in name.split("/"):
        raise SequenceError("not a file in gcodes: %r" % (name,))
    files = data.setdefault("files", {})
    entry = files.get(name)
    if seq is None:
        if entry:
            entry.get("sequences", {}).pop(kind, None)
            if not entry.get("sequences"):
                files.pop(name, None)
        data["generation"] = int(data.get("generation", 0)) + 1
        return
    if entry is None and len(files) >= MAX_FILES:
        raise SequenceError("at most %d files with their own sequences; "
                            "remove some first" % MAX_FILES)
    entry = entry or {"sequences": {}}
    entry["sequences"][kind] = normalize(seq, kind, limits, advanced=True)
    entry["size"] = int(info["size"])
    entry["fingerprint"] = info["fingerprint"]
    entry["slicer"] = info.get("slicer", "")
    fil = filaments(info)
    if fil:
        entry["filaments"] = fil
    else:
        entry.pop("filaments", None)
    entry["saved"] = time.time()
    files[name] = entry
    data["generation"] = int(data.get("generation", 0)) + 1


def filaments(info):
    """A file's tools for its Check the loaded spools block, kept with its
    sequences: [[tool, family, colour], ...] for each tool it prints with
    (T0-T3; family as ifslane.family, "" not known; the slicer's colour
    text, "" none). The generated check compares the IFS slots with them
    at the print's start (the file's types aren't in printer.ifs)."""
    types = info.get("types") or []
    colors = info.get("colors") or []
    out = []
    for t in info.get("tools_used") or []:
        try:
            t = int(t)
        except (TypeError, ValueError):
            continue
        if not 0 <= t <= 3:
            continue
        typ = str(types[t]) if t < len(types) else ""
        col = str(colors[t]) if t < len(colors) else ""
        out.append([t, family(typ), col[:16]])
    return out


def rename_file(data, old, new):
    files = data.get("files") or {}
    if old in files and new not in files:
        files[new] = files.pop(old)
        data["generation"] = int(data.get("generation", 0)) + 1
        return True
    return False


def drop_file(data, name):
    if name in (data.get("files") or {}):
        del data["files"][name]
        data["generation"] = int(data.get("generation", 0)) + 1
        return True
    return False
