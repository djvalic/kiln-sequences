# Changelog

## 0.3.5

- **Fix: the print end's park into the purge box keeps to Kiln's purge
  box speed limits.** Kiln OS v1.2.2 runs every move at the purge box
  (its own `_PURGE_BOX`, the brush, the wipes, the colour change) at
  5000 mm/s² at most, because at full acceleration so close to the back
  of the frame the motors could skip steps (layer shifts, issue #117
  thread). The plugin's end park with "Park at: purge box" made the same
  three moves at full acceleration. It now calls Kiln's
  `_KILN_BOX_MOTION` before them and puts the limits from before the
  park back after the `M400`, as Kiln's `_PURGE_BOX` does. On a Kiln
  before v1.2.2 (no `_KILN_BOX_MOTION`) the park makes the moves alone,
  as before; `requires_os` stays 1.12. The default park (X/Y) and the
  way out of the box along Y first are unchanged, as in Kiln's
  `_PARK_END`. The estimate is unchanged (three short moves: a fraction
  of a second).
- **The generated macros change only there:** `_KILN_SEQ_PARK_END` in
  sequences.cfg (the goldens were written again; nothing else differs).
  The update rewrites sequences.cfg once and asks for one Klipper
  restart.

## 0.3.4

- **AD5X only, safely.** Kiln OS v1.3 (plugin API 1.20/1.22) can run on
  other printers, where this plugin's macros could be unsafe: its print
  end expects the AD5X's Z switch at the bottom, so on a printer with a
  Z-min endstop or without `position_endstop` it fails before switching
  the heaters off. When Kiln OS says the printer isn't the AD5X (Klipper's
  `printer.kiln_plugins` device, or the device id `/machine/kiln_os/info`
  reports, from `/etc/kiln/device.json` or Kiln's os-release):
  - the use switches count as off and can't be changed, nothing can be
    saved, and the page is read-only with the reason ("Kiln Sequences is
    made for the Flashforge AD5X only, and this printer is ...");
  - sequences.cfg gets no macros (plugin.cfg's `KILN_SEQUENCES` link
    stays); a copied one with macros is emptied
    when Klipper is ready, never during a print, with a warning to
    restart Klipper that goes once Klipper runs without them;
  - nothing is sent to Klipper (file checks, live start values, purge
    box count);
  - your saved sequences (sequences.json) are left as they are, and
    "Reset to Kiln's default" still works.
  When Kiln OS doesn't say (Kiln OS before v1.3, which only runs on the
  AD5X), nothing changes.
- **Kiln's new names.** The plugin manager is read as
  `printer.kiln_plugins` first and `printer.ad5x_plugins` after it (plugin
  version, Klipper host, IFS owner, enabled plugins), so it also works
  where only the new name exists. The generated macros still check
  `ad5x_sound` and `ad5x_plugins`, which the AD5X keeps for good.
- **The generated macros are unchanged** apart from the version in
  sequences.cfg's first line (a new test compares them with 0.3.3's byte
  for byte). So this update rewrites the file once and asks for one
  Klipper restart, as every update does. `requires_os` unchanged (1.12).

## 0.3.3

- **Fix: the "restart Klipper to load it" warning goes away after the
  restart.** After an update rewrote sequences.cfg, Moonraker's warning
  "sequences.cfg updated by Kiln Sequences ... restart Klipper to load it"
  (and HelixScreen's "Printer warning" toast) stayed after Klipper was
  restarted, until Moonraker itself restarted. Now, when Klipper is ready
  again and runs the new file (its `_KILN_SEQ_FILES` generation is the
  saved one), the warning is removed. The same holds for the T0-T3
  warning. A warning shown after a print stays through the next print
  until Klipper is restarted, as before; the file is still never
  rewritten during a print. "couldn't be brought up to date" goes once a
  later refresh works. The generated macros are the same apart from the
  version in sequences.cfg's first line, so this update itself rewrites
  the file once more and asks for one Klipper restart, and that warning
  now clears after it. `requires_os` unchanged.

## 0.3.2

- **Fix: the "Cancel & pause" tab tells how a pause works on your Kiln
  OS.** It said "PAUSE stops where the head is: no park", which is wrong
  from Kiln OS v1.2.2 (plugin API 1.19): there a pause parks the head
  over the purge box and RESUME heats, primes, brushes and goes back.
  The tab now reads Kiln's `_KILN_PAUSE_PARK` settings and says what this
  printer does:
  - park on: the retract, how far the bed goes down, the standby
    temperature (when set), the prime and the brush, as set in
    `local.cfg`;
  - park switched off (`enable: False`): the head stays where it is;
  - Kiln OS v1.2.0 / v1.2.1: no park, as before, and that v1.2.2 parks;
  - version unknown: both ways.
  Nothing the plugin generates changes: it never pauses, and its blocks
  and time estimates don't count a pause. Still works from the same
  Kiln OS as before (`requires_os` unchanged).

## 0.3.1

- **Fix: an update of the plugin now reaches the generated macros.**
  sequences.cfg was only rewritten when something was saved (or T0-T3
  changed), so after updating from 0.2.5 the print end still lacked
  0.3.0's `_KILN_MOTION_RESET` / `_RESTORE_Z_OFFSET` until the next save
  in the editor. When Klipper is ready, the file is now generated again
  from the saved sequences (sequences.json) with Klipper's real status and
  rewritten when it differs. Moonraker then says "sequences.cfg updated
  by Kiln Sequences 0.3.1 (it was written by 0.2.5) ... restart Klipper
  to load it". Klipper isn't restarted for you.
  - Nothing you saved changes. T0-T3 follow the same rules as before
    (Klipper's report of bambufy-compat and the IFS owner).
  - An unchanged file isn't written and gets no warning.
  - Never during a print: the update waits for the print's end (or the
    next Klipper ready).
  - A saved sequence that fails a rule of the new version is never let
    through: nothing is written, and Moonraker says so.
  - A sequences.json that can't be read keeps the last good
    sequences.cfg.

## 0.3.0

Works on Kiln OS v1.2.1 (plugin API 1.17). What needs v1.2.2 (plugin API
1.18) is guarded and left out before it, and the page says so.

- **Fix: the print end now does what Kiln's `PRINT_END` does around its
  steps.** Every end runs `_KILN_MOTION_RESET` (v1.2.2: speed and flow
  factors back to 100 %, the config's velocity limits) before its first
  block, and `_RESTORE_Z_OFFSET` (the live Z offset back to the saved
  one, drift 0) after its last, each only where that Kiln has the macro.
  Before, a file's Z offset (or a baby-step) stayed for the next print
  when the plugin's end ran.
- **Brush passes:** Kiln's own number or 1-5 (`_NOZZLE_BRUSH PASSES=`,
  v1.2.2; v1.2.1 brushes its own number).
- **Prime line:** on/off, length, flow and speed for this print. All four
  are written before the line and put back to the config's values after
  it, so nothing stays for the next print. Off still counts as the
  extruding block after the Z check for the rules.
- **New start blocks:**
  - **Check the loaded spools** (first, before any heater): each of the
    file's tools against the IFS slot it loads now (material family,
    optionally colour within a tolerance, an empty slot, a slot material
    that can't extrude at the file's temperature). It stops the print with
    every problem in the message, and can map the tools first
    (`IFS_MAP_TOOL`). The 2026-12-01 slug mistake (T0 red PLA mapped to a
    magenta PETG slot) is a test case.
  - **Purge box full check** (off unless added): stops the print with
    "empty the purge box" when the estimated purge since the box was last
    emptied is over the limit. Moonraker counts each print's purge at the
    box in the save variable `kiln_seq_purge_mm`; Settings > "I emptied the
    purge box" (or `KILN_SEQ_PURGE_EMPTIED`) resets it.
  - **First-layer Z nudge** (±0.20 mm, after the Z check or mesh): this
    print only, never saved, undone by the end's `_RESTORE_Z_OFFSET`; the
    page warns when it is negative.
  - **Nozzle guard off** (a file's own start only): the start doesn't arm
    the nozzle guard for that file; the page warns.
- **New blocks for the start and the end:** Shake out the purge box
  (`_PURGE_BOX_POS`, the colour change's speeds, out along Y first),
  Chamber light, Sound (`M300` or `PLAY_SOUND EVENT=`), Aux / exhaust fan
  (`M106 P2`, with the aux-fan plugin).
- **New end blocks:** Brush the nozzle (hot), Unload the filament (skipped
  when Happy Hare, AFC or bambufy-compat drive the IFS; a failed unload
  switches the heaters off through a guard, as zmod-compat's END_PRINT),
  Cool the bed for part removal (with a time limit, cancellable, part fan
  and beep optional), Notify (kiln-notify's `NOTIFY`, the macro pack's
  `KILN_CAMERA_SNAPSHOT`, each only when installed).
- **Colour change temperature:** the IFS colour change at a set nozzle
  temperature (`IFS_SWAP TEMP=`). The editor refuses one below
  `min_extrude_temp` or the file's materials; at run time a slot whose
  material needs more uses the IFS's own temperature, with a line.
- **New safety rules** (page and backend, each with a failing test):
  `check_first`, `nudge_after_probe`, `guard_file`, `end_lowered` (nothing
  into the purge box before the park lowered the bed), `end_hot` (brush
  and unload before the nozzle is off), `swap_temp`; warnings
  `nudge_down` and `end_after_off`.
- **Estimates** (`constants.py`, not measured: worked out from the
  macros' moves): shake 1.5 s + 0.5 s a round, unload 35 s, brush 4 s a
  pass, bed cooling at 1 C a minute up to the set minutes; the prime line
  uses its length, speed and flow. New learned keys for the set values; a
  block left at its defaults writes the same mark as before, so learned
  times stay.
- The generated file now has one `delayed_gcode` section (the unload's
  guard) besides its `gcode_macro` sections.
- A file's tools (material family, colour) are kept with its sequences
  when it is saved, for its Check the loaded spools block.
- Tests: generated lines and helper behaviour for every block (also
  against the Kiln tree under `KILN_OS=`: PRINT_END's order,
  `_RESTORE_Z_OFFSET` undoing the nudge, `_PRIME_LINE`'s variable names),
  the rules (Python and page, every new block at every place), the
  estimates, learned keys, the purge count in Moonraker, the store, the
  page, and three new klippy batch cases (`emu_klippy_batch.sh`: all
  pass on a Kiln v1.2.2 and a v1.2.1 tree, with kiln-host's config
  check).

## 0.2.5

- **The bed lowers at 20 mm/s at the end of a print** (Discord idea #8),
  the speed Z homing uses, instead of 10 mm/s. This is for both "Lower the
  bed" choices: "to bottom" now takes about 9.5 s from a 30 mm print top
  instead of 19 s, and "by lift" keeps matching Kiln's own `_PARK_END`,
  which moves to 20 mm/s in Kiln OS v1.2.2. The bed moves away from the
  nozzle, and the stop 1 mm short of the bottom switch is unchanged.
- **A cancel at the purge box no longer sweeps the head through the box**
  (Discord report #7, the same fix as Kiln's `_PARK_END`). When the end
  park starts with the head in the purge box (Y past 220 + the
  `TRASH_OFFSET` dy, for example after a cancel during the print start),
  it first leaves the box straight along Y. Before, the park to X/Y was
  one diagonal move, and "purge box" moved X first, so the head could go
  sideways into the waste chute lever. Nothing changes when the head is
  outside the box, or on a system without Kiln's `_PURGE_BOX_POS`.
- **Time estimate:** the park's bed travel is counted at 20 mm/s
  (`PARK_END_Z_SPEED`), and its base time (`PARK_END_TIME`) goes from 6 s
  to 5.5 s, since its 10 mm of bed travel is now 0.5 s. These are worked
  out from the feed rates (F1200, `max_z_accel` 500), not measured in a
  log. Park times your printer has already learned stay until new prints
  replace them.
- Tests: the new speed for every way, Y out of the box first for every
  way and box offset (and no extra move outside the box or without
  `_PURGE_BOX_POS`), and the default way against Kiln's own `_PARK_END`
  when `KILN_OS=` names a Kiln tree.

## 0.2.4

- **End park: into the purge box, bed all the way down.** Two new
  settings on "Retract, lift and park" (asked for on Discord):
  - **Park at:** "position" (X/Y, as before) or "purge box". The purge
    box option makes the moves of Kiln's `_PURGE_BOX` after the bed has
    been lowered: to the box's X, then Y 220, then slowly into the box at
    Y 229, all with the purge box offset you set with `TRASH_OFFSET`
    (`_PURGE_BOX_POS`). Park X/Y are hidden while the box is chosen. They
    are used only on a system without Kiln's purge box macros, and then
    the console says so.
  - **Lower the bed:** "by lift" (the set mm, as before) or "to bottom":
    the bed goes down to the bottom Z switch at 10 mm/s and stops 1 mm
    short of it, allowing for your Z offset and the bed mesh, so the
    park move can't run past the axis limit. It doesn't use `G28 Z`: the
    printer is still homed at the end of a print, and homing would make
    extra moves of its own.
  - The order stays: retract, lower the bed, then move the head.
  - Saved sequences don't change. An end saved before 0.2.4 writes the
    same macro, byte for byte.
- **Time estimate:** the park now counts the bed travel (lift, or to the
  bottom from a typical 30 mm print top) and the move into the box.
  Each way learns its own time, so a park to the bottom doesn't spoil the
  learned time of the 10 mm park.
- Tests: generated lines and moves for every way (Z offset, a lower
  `position_max`, a bed already lower, a moved purge box, no
  `_PURGE_BOX_POS`, not homed), the box moves against Kiln's own
  `_PURGE_BOX` (`KILN_OS=`), an old saved end byte for byte, the values
  refused, the end rules in Python and on the page, and the estimates and
  learned keys.

## 0.2.3

- **The print start follows Kiln's Z mode.** Kiln OS v1.2.0-rc5 (plugin
  API 1.14) saves what happens to Z before each print: `KILN_Z_MODE
  MODE=mesh|auto|stock`. Up to 0.2.2 a Sequences start ignored it and
  did what `mesh_every_print` said, without a word, so `auto` or `stock`
  only worked with Kiln's own start. Now the generated start reads the
  saved mode the way Kiln's `PRINT_START` does: mesh meshes the print
  area; auto probes the bed centre and applies the difference when it
  is at most 0.30 mm, otherwise it meshes the print area; stock runs the
  stock centre check. A file's `PRINT_START LEVEL=` still wins for that
  print. The console shows the same "Z before print: ..." line as with
  Kiln's start.
- **Which blocks follow the mode:** a Bed mesh block set to auto (Kiln's
  default has one) does what the mode says. A Bed mesh block set to a
  fixed area (print area or whole bed) always meshes that area, in every
  mode, and its console line says it came from that block. A Z check
  block stays a centre probe; the mode decides what happens to the
  difference (auto: applied within 0.30 mm, else a mesh of the print
  area; mesh or stock: shown, not applied, as stock).
- **Older Kiln OS:** without `KILN_Z_MODE` (plugin API 1.13 and below)
  the start does what it did before. `requires_os` stays 1.12.
- **Page:** the start tab says which Z mode is in use ("Kiln's Z mode:
  auto (saved with KILN_Z_MODE)", or that this Kiln has none), and the
  Bed mesh and Z check blocks say what they do in that mode. The time
  estimate counts a centre probe instead of a mesh in auto and stock.
- Tests: `tests/fixtures/print_start_v12.cfg` is Kiln rc5's print start
  (with the Z mode); the one before it is kept as
  `print_start_v12_beccd720.cfg`. The default start matches Kiln's in
  every mode, with every `LEVEL=`/`ADAPTIVE=` and with
  `mesh_every_print` 0, and matches the older start on a Kiln without
  `KILN_Z_MODE`. `_KILN_SEQ_MESH` renders the same as Kiln's
  `_PRINT_START_MESH`. There are tests for fixed-area meshes and Z check
  blocks in every mode, the page's mode line, and a klippy batch case
  (`tests/emu_klippy_batch.sh` seq09) with the mode set to auto.
  `tools/dev_server.py --z-mode` sets up a stand-in printer with a saved
  mode.

## 0.2.2

- Switching the plugin off now takes "Sequences" out of Mainsail's menu.
  Kiln OS stops Moonraker without running the component's own clean-up
  when a plugin is switched off, so the entry stayed. The plugin now has
  one root script, `root/uninstall.sh`, which only removes that entry
  (`root/navi_remove.py`: just our entry, other entries kept, the file
  keeps its owner). Because of it, Kiln OS asks once to run it as root:
  switch the plugin on with `ENABLE_PLUGIN NAME=sequences ROOT=1`, or Turn
  On in Settings > Plugins. **After updating from 0.2.1**, Kiln OS shows a
  warning at each start until you switch it off and on again that way;
  Sequences keeps working meanwhile.

## 0.2.1 (Unreleased)

- First colour with a set flush: the generated start calls
  `_PRINT_START_TOOL CHANNEL=<slot> FLUSH=<mm>` (plugin API 1.13, Kiln OS
  v1.2.0-rc1, passes `FLUSH=` on to `IFS_SWAP`) instead of `IFS_SWAP`
  itself, so a `_PRINT_START_TOOL` of yours in `local.cfg` runs with a
  set flush too (it gets `FLUSH=` and may ignore it). The block's help
  says so; docs/design.md "Kiln side needed" lists the helpers as
  available. No direct `IFS_SWAP` path is left: the generated start only
  runs from 1.13.
- File modes: `sequences.cfg`, `sequences.json`, `learned.json` and
  Mainsail's `.theme/navi.json` are written 0644 (they were 0600, from
  the temporary file of the atomic write), a folder the plugin creates
  0755, whatever Moonraker's umask (Kiln issue #31: config files readable
  by klipper and www-data). Files v0.2.0 wrote 0600 become 0644 when
  Moonraker starts; other mode bits of an existing file are kept.
- Read-only message: it says who reported which plugin API. From 1.13
  Klipper names its host (`printer.ad5x_plugins.host`): "Klipper runs on
  kiln-host (Kiln's Rust Klipper host), which reports plugin API 1.12."
  When os-release has a higher version (kiln-host in Kiln OS
  v1.2.0-rc1/rc2 reports 1.12 on a 1.13 system, fixed in rc3), it adds
  that version and says to switch back to Python klippy or update.
  Settings shows the source next to the version (`state.api_source`).
- Tests: the set flush through `_PRINT_START_TOOL` (also through Kiln's
  own macro with `KILN_OS=`), file modes under umask 077 and the repair
  of 0600 files, the read-only message per host and source (backend and
  page); the batch-mode klippy run gains a set-flush case (eight prints).
- tools/dev_server.py: `--host klippy|kiln-host` and `--os-api X.Y`.
- Wording: "maintainer" in the docs and comments.

## 0.2.0 (2026-12-01)

The design decisions of 2026-12-01 (docs/design.md, "Design decisions").

- No takeover: enabling the plugin replaces nothing of Kiln's. The single
  takeover switch is gone; each sequence has its own use switch (start,
  colour change, end), all off after install. Turning one on with no
  saved default saves the printer's current sequence as the default first
  (it must pass the safety rules). A v0.1 store with takeover on reads as
  all three on.
- The editor opens on the printer's current sequences, read from its live
  macros and variables (current.py): Kiln v1.2's start with its
  variables, Kiln v1.1's start as the nearest blocks (with a note), the
  plugin's own, or something else (Kiln's default with a note); PRINT_END
  and T0-T3 likewise. A saved default that isn't in use is offered with
  "Open it".
- Plugin API: editing needs 1.13 (the print start helpers become public
  there; docs/design.md "Kiln side needed" lists them with their
  parameters). On 1.12 the page is read-only with a message: saving and
  turning a switch on are refused, turning off and resets work, and
  sequences.cfg is written with every switch off. plugin.json keeps
  requires_os 1.12 so the read-only page can load there.
- Apply (Klipper restart) only while the printer is idle: not printing or
  paused, and no G-code running (idle_timeout); the page says so.
- Per-file sequences are checked against the file's fingerprint: Moonraker
  sends the files still unchanged to Klipper (_KILN_SEQ_FILES ok) when it
  is ready and after every G-code change, and the dispatcher only runs a
  file's own sequence when it is in ok (and its size matches). At print
  start a changed or missing file gets a console line and a Moonraker
  warning, and the default runs.
- Learned times: the generated macros mark each block (_KILN_SEQ_MARK,
  print_stats total_duration into a list variable, only while printing);
  the backend learns from completed prints a rolling median per block type
  and parameters (last 15, used from 3 prints on, at most 100 keys,
  kiln-sequences/learned.json) and clears the log at every print end. Each
  block shows "default" or "learned (n prints)"; Settings has "Reset
  learned times". The default constants are documented as measured on one
  AD5X, 2026-12-01.
- hot_extrude takes the IFS slot's material (printer.ifs_materials): the
  slot in the nozzle until the first-colour change, the mapped slot after
  it, with the file's material as the floor, in the page and the backend.
  A print temperature below it (a PETG slot for a PLA file at 205 C) is
  refused with its own message.
- Login: none of its own, as Mainsail and Fluidd (documented).
- The colour change stays one block in v0.x; splitting it is a later item.
- Tests: learning maths, bounds and fallback (test_learn.py); the current
  sequences (test_current.py); the print-start check for unchanged,
  changed and missing files; use switches; read-only; slot materials
  (failing cases, and about 390 page/backend parity cases with slots);
  the block marks; the batch-mode klippy run gains a not-confirmed case
  and a mark count.
- Found: Kiln v1.2 with soak_mode "probe" probes before the nozzle is back
  at standby after a first-colour change (probe_cold refuses it). Fixed in
  Kiln (beccd720); current.py recognises the fix and reads that start with
  a standby settle before the probing soak, which passes. The test
  fixture is now beccd720's start; the first v1.2 stays flagged.
- Review fixes (macro review of 90efe79): a file name with ";", '"' or
  a trailing "\" no longer breaks the dispatcher's warning line (which
  ended the print start instead of falling back to the default); a swap
  with nothing to change owes no retraction (the prime line pushed 3 mm
  into a full nozzle); a Wait block has a cancel point after it (also in
  the cancel texts). Regression tests for all three.
- bambufy-compat (maintainer's decision): while it is enabled, "Use my colour
  change" is refused in the backend and on the page with the reason, and
  T0-T3 are never generated. Enabled later with the switch on: when
  Klipper is ready sequences.cfg is rewritten without them (Moonraker
  warning, "Restart to apply", the reason on the page), and until that
  restart the generated T0-T3 hand over to bambufy's _NOPOOP_T.
- T0-T3 are written only once Klipper has confirmed that no plugin drives
  the IFS (printer.ad5x_plugins); unsure, as at Moonraker's start
  (ensure_cfg), they are left out and written when Klipper is ready.
- The first colour is loaded through Kiln's _PRINT_START_TOOL, as v1.2's
  start does, so a local.cfg version still applies (a set flush calls
  IFS_SWAP FLUSH= itself; the block says so). The swap block runs only
  when the first colour changes, like v1.2's.
- Live start values: standby/brush temperatures, retract, bed speed and
  lift, box_z and the soak values follow Kiln's PRINT_START variables at
  run time unless changed in the editor (a start's "live" list; the
  printer's v1.2 start and Kiln's default have them all, starts saved
  before have none). Moonraker checks the variables against the rules
  when Klipper is ready and sends them as confirmed (_KILN_SEQ_FILES
  live); the start uses them only while they still match, else its saved
  values with a console line; a variable that would break a rule gets a
  Moonraker warning.
- A first-colour swap with nothing to do leaves no learned-time mark and
  costs nothing in the estimate.
- Mark log: Moonraker's clear after a print is CLEAR=<run> (a counter the
  start's RESET bumps), so a quick next print no longer loses its first
  marks.
- Emulator (tests/emu_klippy_batch.sh): two live-value cases; seven SD
  prints pass in real klippy, and kiln-host's config check loads the
  macros.

## 0.1.0 (not released)

- First version: the editor page (start, colour change, end, whole print,
  cancel and pause), the IFS lane with the tool-map check and
  "map T0 to slot N", per-file and default sequences, generated Klipper
  macros (takeover switch), safety rules in the page and the backend, the
  time and filament estimator, Mainsail menu entry, KILN_SEQUENCES link
  macro for Fluidd.
