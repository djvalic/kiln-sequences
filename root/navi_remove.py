#!/usr/bin/python3
"""Take the Kiln Sequences entry out of Mainsail's menu file
(.theme/navi.json in the config folder). Run by uninstall.sh as root when the plugin is switched
off or removed: Moonraker is stopped then without running its components'
close(), so the component can't do it itself. Only our entry (href
/server/kiln_sequences/ui) goes; others stay; the file keeps its owner. A file
that isn't a JSON list is left alone. Reads the file as data only."""
import json
import os
import sys
import tempfile

PATH = "/data/ad5x/printer_data/config/.theme/navi.json"
HREF = "/server/kiln_sequences/ui"


def main():
    try:
        st = os.stat(PATH)
        with open(PATH) as f:
            data = json.load(f)
    except FileNotFoundError:
        return "no navi.json"
    except (OSError, ValueError) as e:
        return "left alone (%s)" % e
    if not isinstance(data, list):
        return "left alone (not a JSON list)"
    rest = [e for e in data if not (isinstance(e, dict) and
                                    str(e.get("href", "")).rstrip("/") == HREF)]
    if len(rest) == len(data):
        return "no Kiln Sequences entry"
    if not rest:
        os.unlink(PATH)
        try:
            os.rmdir(os.path.dirname(PATH))
        except OSError:
            pass
        return "removed (file was only ours)"
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PATH), prefix=".navi-")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(rest, indent=2) + "\n")
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o777)
    os.replace(tmp, PATH)
    return "removed"


if __name__ == "__main__":
    print("sequences: Mainsail menu entry " + main())
    sys.exit(0)
