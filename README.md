# Kiln Sequences

A Kiln OS plugin. You see and edit the printer's macro sequences on a
page: the print start, the IFS colour change and the print end, built from
blocks. Each block shows its estimated time and filament. Save the result
as the default for every print, or for one G-code file.

Switching the plugin on changes nothing for your prints. The page opens on
what the printer runs now (read from its macros: Kiln v1.2's start, or
v1.1's), and what you save runs only once you switch it on, one switch
per sequence.

- **Start:** home, heat (bed or nozzle, with or without a wait), bed heat
  soak, park in the purge box, purge, brush (Kiln's number of passes or
  1-5), first-colour change, Z check, bed mesh, prime line (on or off, its
  length, flow and speed for this print), wait, and custom G-code
  (advanced switch). Kiln's own v1.2 start is the default, block for
  block, and "Reset to Kiln's default" is always there.
- **Checks before anything heats:** "Check the loaded spools" stops the
  print when a tool would load the wrong material or colour (it can map
  the tools first), and "Purge box full check" stops it when about the
  set length of filament went into the purge box since you last emptied
  it (Settings > I emptied the purge box).
- **More start blocks:** a first-layer Z nudge for this print (never
  saved, ±0.20 mm), shake out the purge box, chamber light, sound, the
  aux/exhaust fan, and (in a file's own start only) nozzle guard off.
- **Z before the print** follows Kiln's saved Z mode (`KILN_Z_MODE
  MODE=mesh|auto|stock`, Kiln OS v1.2.0-rc5 on) as Kiln's own start does:
  a Bed mesh block set to auto and a Z check block do what the mode says,
  a Bed mesh block with its own area (print area, whole bed) always
  meshes. The start tab shows the mode in use.
- **Colour change:** the flush, purge rounds and purge/prime of every T0-T3.
- **End:** park, heaters off, fan off, motors off, wait, custom. The park
  goes to an X/Y spot or into the purge box, and lowers the bed by a set
  amount or all the way to the bottom switch. Also: brush while hot,
  unload the filament, shake out the purge box, cool the bed for part
  removal, notify (with the kiln-notify plugin, a camera snapshot with
  the macro pack), chamber light, sound and aux fan. Like Kiln's own
  `PRINT_END`, every end puts the Z offset back to the saved one and, on
  Kiln v1.2.2, resets speed and flow factors first.
- **Colour change temperature:** the IFS colour change can run at a set
  nozzle temperature (`IFS_SWAP TEMP=`); never below what the slot's
  material needs.
- **IFS lane:** what's in the nozzle, which slot each of the file's tools
  loads, and a warning when the slot holds another colour or material
  than the file wants. "Map T0 to slot 3" fixes the tool map for the next
  print.
- **Whole print:** start, colour changes and end on one timeline with the
  colour in the nozzle under it, and the overhead (time and filament
  outside the model).
- **Cancel and pause** are shown read-only: what a cancel does at each
  step, and what pause and resume do on your printer (from Kiln OS
  v1.2.2 a pause parks the head over the purge box; before, it stops
  where the head is).

The page refuses unsafe sequences, and so does the printer side before it
writes anything:

- moving before homing;
- extruding with a nozzle that may be too cold for the material, including
  the material of the IFS slot it loads (a PETG slot for a PLA file at
  205 C is refused);
- probing with a hot nozzle;
- a prime line or print with no Z check or mesh before it;
- a soak before the bed is hot;
- waits that can never end;
- values outside the printer's limits;
- a check that stops the print placed after a heater;
- a Z nudge before the Z check or mesh;
- at the end: going into the purge box before the bed is lowered, and
  brushing or unloading after the nozzle is off;
- a colour change temperature below the material's.

Blocks that call other plugins (kiln-notify's `NOTIFY`, the macro pack's
`KILN_CAMERA_SNAPSHOT`, the aux fan, the chamber light, the sound module)
do nothing on a printer without them. Brush passes and the end's motion
reset need Kiln OS v1.2.2 (plugin API 1.18); on v1.2.1 they are left
out, and the page says so.

## Use it

1. Install and switch it on. From the console:
   `INSTALL_PLUGIN NAME=sequences ENABLE=1 ROOT=1` once it is in the
   catalog. By hand: clone it as `/data/ad5x/plugins/sequences`, then
   `ENABLE_PLUGIN NAME=sequences ROOT=1`. It asks for root once: its only
   root script takes "Sequences" out of Mainsail's menu when you switch
   the plugin off (`root/uninstall.sh`).
2. Open the page:
   - **Mainsail:** "Sequences" in the menu.
   - **Fluidd:** press the `KILN_SEQUENCES` macro. The console shows the
     link, `http://<printer-ip>/server/kiln_sequences/ui`.
   - Or open that address on a phone.
3. Pick a file (or upload one), or keep "Default". Edit the blocks, then
   save for this file or as the default.
4. **Apply** restarts Klipper so it reads the new macros. This is never
   done during a print.
5. Settings > **Use my print start** / **Use my colour change** / **Use my
   print end**. All three are off after install: until then Kiln's own
   `PRINT_START`, T0-T3 and `PRINT_END` run, whatever you saved. With one
   on, that macro (and zMod's `START_PRINT`, which calls `PRINT_START`)
   runs your default and each file's own. With no default saved yet, the
   printer's current one is saved as your default first. The slicer can
   also call `KILN_SEQ_PRINT_START BED=... EXTRUDER=... TOOL=...` directly.
   **Use my colour change** can't be turned on while the `bambufy-compat`
   plugin is enabled: its own T0-T3 run every colour change then.

Values you didn't change in the editor (standby and brush temperatures,
retract, bed speed and lift, the Z at the purge box, the soak settings)
keep following Kiln's `PRINT_START` variables, so a change in `local.cfg`
still applies with your start on. Moonraker checks them against the
safety rules whenever Klipper starts; if they would break one, your start
runs with the values it was saved with, and Fluidd / Mainsail show why.

**Apply** and turning a switch on take effect after Klipper restarts; the
page only restarts it while the printer is idle.

A file's own sequence is matched by its name and checked against the
file's fingerprint: Moonraker checks it whenever a file changes and again
when the print starts. If you slice the file again, the page shows
"saved for an older version of this file", and the print uses the default
for it, with a console line and a warning in Fluidd / Mainsail, until you
save again.

Times and filament are **estimates**. The defaults were measured on one
AD5X (2026-12-01, `python/kiln_sequences_lib/constants.py`). Every
printer learns its own: after 3 completed prints that ran these sequences,
a block uses this printer's median time, and the page says "learned (n
prints)" instead of "default". Settings > **Reset learned times** forgets
them.

## Files

- `printer_data/config/kiln-sequences/sequences.json`: your sequences
- `printer_data/config/kiln-sequences/learned.json`: this printer's
  learned block times (small, at most 100 entries)
- `printer_data/config/kiln-sequences/sequences.cfg`: the generated
  macros Klipper reads (don't edit)
- `printer_data/config/.theme/navi.json`: Mainsail's menu entry (yours
  are kept)

They are written readable for Klipper and the web interface (0644).

## Remove it

`DISABLE_PLUGIN NAME=sequences`. This removes the Mainsail menu entry, and
Kiln's own sequences run again after the restart (if a use switch was on). To delete it:
`REMOVE_PLUGIN NAME=sequences`, plus the `kiln-sequences` folder in the
config directory if you don't want to keep your sequences.

## Works with

Kiln OS with plugin API 1.13 (Kiln OS v1.2) for editing: the generated
start calls Kiln's print start helpers, which 1.13 makes public. On 1.12
it loads and shows the printer's sequences read-only, with a message. The
printer side is only `gcode_macro` sections (and one `delayed_gcode`, the
end unload's heater guard), so it runs the same on Python klippy and on
kiln-host. Kiln's saved Z mode (plugin API 1.14) is
followed where Kiln has it; on an older Kiln the start does about Z what
it did before (`mesh_every_print`). kiln-host in Kiln OS v1.2.0-rc1 and rc2 reports
plugin API 1.12 by mistake (fixed in rc3): there the page is read-only and
says which host reported which version.

## AD5X only

The macros this plugin makes are for the Flashforge AD5X. From Kiln OS
v1.3 the printer says which model it is; on any other printer the
plugin installs none of its sequence macros (only the `KILN_SEQUENCES`
link stays), its use switches count as off, and the page
is read-only and says why. Kiln's own print start, colour change and
print end run there. Sequences saved on an AD5X are kept as they are.
On a Kiln OS that doesn't say (before v1.3, the AD5X only) nothing
changes.

## Login

No login of its own, like Mainsail and Fluidd: the page's API uses
Moonraker's, which on Kiln trusts the local network unless you turn
Moonraker's login on.

## Develop

- `python3 tests/test_*.py`: offline tests. `test_page.py` and
  `test_rules_js.py` need `node`. `test_golden.py` compares the
  generated macros with 0.3.3's byte for byte (apart from the version
  line); `python3 tests/test_golden.py --write` rewrites the goldens when
  a change to the macros is meant.
- `KILN_TOOLS=<kiln-os>/tools python3 tests/test_plugin.py`: loads the
  plugin through Kiln's plugin manager.
- `tests/emu_klippy_batch.sh <kiln-os tree with the v1.2 start>`: real
  klippy in batch mode with the Kiln config, and kiln-host's config check.
- `tools/dev_server.py`: the page on the laptop with sample data (a v1.2
  printer; `--api 1.12` for the read-only page, with `--host kiln-host
  --os-api 1.13` as kiln-host of v1.2.0-rc1/rc2 reports it; `--api 1.22
  --device creator5` for another printer than the AD5X), at
  http://127.0.0.1:7125/server/kiln_sequences/ui.

Design: `docs/design.md`. GPLv3.
