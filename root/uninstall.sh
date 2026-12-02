#!/bin/sh
# Kiln Sequences switched off or removed: its entry in Mainsail's menu goes
# (navi_remove.py is root's own copy, not PLUGIN_DIR). Kiln OS stops
# Moonraker without running the component's close() then, so the component
# can't take the entry out itself. This is the plugin's only root script.
/usr/bin/python3 ./navi_remove.py
