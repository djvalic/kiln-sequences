# Kiln Sequences: design (v0.3.5)

A page on the printer where you see and build the print start, the colour
change and the print end from blocks. You can see what each block costs in
time and filament, see which IFS slot each tool will load, and save the
result as the default or for one file. The printer runs it as plain
Klipper macros that the plugin generates.

Enabling the plugin changes nothing for your prints. The page opens on
what the printer runs now, and a sequence you save runs only after you
turn on its "use" switch.

## Pieces

| Piece | Where | Language |
|---|---|---|
| Logic: blocks, safety rules, estimator, learned times, G-code reader, IFS lane, store, generator, the printer's current sequences, Mainsail menu | `python/kiln_sequences_lib/` | Python, no Moonraker or Klipper imports |
| Moonraker glue: page, API, file and print events, menu at start/stop | `moonraker/components/kiln_sequences.py` | Python (Moonraker component) |
| Page | `web/index.html`, `app.js`, `rules.js`, `style.css` | Plain HTML/CSS/JS, no build step, nothing loaded from the internet |
| Printer side | `printer_data/config/kiln-sequences/sequences.cfg`, generated, included by `plugin.cfg` | `gcode_macro` sections only |
| Link button for Fluidd | `plugin.cfg` `KILN_SEQUENCES` | macro, which calls a Moonraker remote method |
| Laptop dev server | `tools/dev_server.py` | Python stdlib, 127.0.0.1 only |

The plugin is named `sequences` (repo `kiln-sequences`, the same pattern
as `macro-pack` / `kiln-macro-pack`). As an official Kiln plugin it uses
`kiln_` / `KILN_` names: component `kiln_sequences`, macros
`KILN_SEQUENCES`, `KILN_SEQ_*`, `_KILN_SEQ_*`, and the Python package
`kiln_sequences_lib`.

## Plugin API

- **Editing needs plugin API 1.13** (`service.EDIT_API`). That is Kiln OS
  v1.2, where the print start helpers the generated start calls become
  public ("Kiln side needed" below).
- **It loads from 1.12** (`plugin.json` `requires_os: "1.12"`). On 1.12 it
  is **read-only**: the page shows the printer's sequences with the
  message "This Kiln OS has plugin API 1.12. Editing needs plugin API
  1.13 (Kiln OS v1.2) ...". Saving and turning a use switch on are
  refused (400, the same text). Turning a switch off and "Reset to Kiln's
  default" still work. `sequences.cfg` is written with every use switch
  off.
- `requires_os` stays at 1.12 because Kiln refuses and skips a plugin
  whose `requires_os` is newer than the system's (`docs/plugin-api.md`,
  "ENABLE_PLUGIN refuses an incompatible plugin"). With 1.13 the read-only
  fallback could never be shown.
- **Plugin API 1.14** (Kiln OS v1.2.0-rc5) adds the saved Z mode
  (`KILN_Z_MODE`). The generated start follows it where it exists and
  does what it did before where it doesn't (a Jinja `in printer` guard,
  "Z mode" under "Block model"), so neither `requires_os` nor the
  editing API changes for it.
- **Plugin API 1.19** (Kiln OS v1.2.2) parks a pause over the purge box
  (`_KILN_PAUSE_PARK`; `RESUME` heats, primes, brushes and goes back).
  Before, `PAUSE` stopped where the head was. The plugin only describes
  pause and resume (read-only), so nothing it generates changes; the
  "Cancel & pause" tab picks its words (`service.pause_text`):
  - `printer['gcode_macro _KILN_PAUSE_PARK']` read (it is in
    `STATUS_OBJECTS`): the park with that printer's settings (retract,
    bed down, standby temperature, prime, brush), or "switched off" when
    its `enable` is False;
  - else plugin API 1.19 or later: the park with Kiln's defaults;
  - else below 1.19: "no park", and that v1.2.2 parks;
  - else (nothing known): both ways, by Kiln version.
  `requires_os` doesn't change for it.
- **Where the version comes from:** `printer.kiln_plugins.api_version`
  (plugin API 1.20: Kiln's name for the plugin manager; the AD5X has the
  one object under both names, another printer only this one), else
  `printer.ad5x_plugins.api_version`, else `AD5X_PLUGIN_API` in
  `/usr/lib/os-release`. When none is known, the page is read-only, but
  the cfg keeps the stored switches. Everything the service reads from
  the plugin manager (`api_version`, `host`, `ifs_owner`, `enabled`,
  `device`) goes through `service.plugins_status`, `kiln_plugins` first;
  both names are in `STATUS_OBJECTS` (Klipper leaves out an object it
  doesn't have).
- **The generated macros keep the AD5X names** (`'ad5x_sound' in
  printer` for Sound and the cool-down beep, `printer.ad5x_plugins` in
  `_KILN_SEQ_UNLOAD`). They run only on the AD5X ("Other printers"
  below), which keeps the `ad5x_` names for good (Kiln's
  `docs/devices.md`, "Kiln names"), and changing them would change the
  macro text (v0.3.4 keeps it byte for byte, `tests/test_golden.py`).
  The service and the page read no sound object.
- **Other printers (v0.3.4).** The generated macros are the AD5X's: on a
  printer with a Z-min endstop, or without `stepper_z`'s
  `position_endstop`, the print end's park fails before "Heaters off",
  leaving the heaters on; the start's purge box, brush and IFS blocks are
  the AD5X's too. So the plugin stays AD5X-only, and
  `Service.device(status)` asks which printer this is:
  - Klipper's word: `plugins_status(status)["device"]` (API 1.22:
    `{id, ad5x, compatible}`; `id` other than `ad5x`, or `ad5x: false`);
    the last one seen is kept for writes without a status (a rename);
  - Kiln OS's word, read once at Moonraker's start the way
    `GET /machine/kiln_os/info` makes `device.id` (Kiln's `kiln_os.py`
    `read_device`): `/etc/kiln/device.json`'s `id` (schema 1, with
    `features`), else `VERSION_CODENAME` from `/usr/lib/os-release`,
    taken only when that file is Kiln's (it has `AD5X_PLUGIN_API`);
  - any of them naming another printer decides (the safe side); none
    known (Kiln OS before v1.3, which runs on the AD5X only) means the
    AD5X, as before.

  On another printer:
  - the use switches count as off (`state.use` all off, `state.saved_use`
    what sequences.json has), turning one on or off is refused (400),
    saving is refused, the page is read-only with the reason ("Kiln
    Sequences is made for the Flashforge AD5X only, and this printer is
    creator5 (as Klipper reports it). ...") and its chip says
    "Read-only: not an AD5X";
  - `sequences.cfg` is the header and a comment, no macros
    (`Service._generate`): `ensure_cfg` writes it that way, and when
    Klipper is ready `refresh_cfg` replaces a file with macros (a copied
    config) with it, with the warning "this printer is creator5, not the
    AD5X, so sequences.cfg no longer has the plugin's macros (your saved
    sequences are kept) - restart Klipper", never during a print. The
    warning goes at the first ready where Klipper has no
    `_KILN_SEQ_FILES` (`Service.cfg_loaded`);
  - sequences.json isn't written, nor its generation moved, except by
    "Reset to Kiln's default" (rule 7), which works without checking the
    saved sequences against this printer's limits (nothing of them goes
    into the cfg);
  - nothing is sent to Klipper: no `_KILN_SEQ_FILES` `ok`/`live`, no
    purge box count.

  `requires_os` stays 1.12 (the device fields are read where they exist).
  `plugin.json` doesn't declare `devices` (read from `requires_os` 1.22
  only).
- **Who reported it** (`service.api_source`, `state.api_source`): the
  read-only message starts with it, and Settings shows it next to the
  version.
  - From 1.13 Klipper also reports its host (`printer.ad5x_plugins.host`,
    `klippy` or `kiln-host`): "Klipper runs on kiln-host (Kiln's Rust
    Klipper host), which reports plugin API 1.12."
  - kiln-host in Kiln OS v1.2.0-rc1 and rc2 reports 1.12 on a 1.13
    system (fixed in rc3). When os-release has a higher version than
    kiln-host reports, the message adds "This Kiln OS itself has 1.13
    (/usr/lib/os-release, what Python klippy reports) ...", and says to
    switch back to Python klippy or update. Klipper's word still decides:
    the page stays read-only there.
  - Before 1.13 there is no host field: "This Kiln OS has plugin API 1.12
    (as Klipper reports it)." Only os-release, or nothing: said so.

## Screens

The page is at `/server/kiln_sequences/ui`. nginx already sends
`/server/` to Moonraker, so the page works on port 80 next to Fluidd or
Mainsail. On a phone the layout is one column.

- **Top bar:** a back link to `/`, and chips for:
  - "In use: start, colour change, end" or "Kiln's own sequences run";
  - "Read-only" (below API 1.13);
  - "Printing";
  - "Restart to apply".
- **File:** "Default (every file)" or a G-code file.
  - Each file is marked "own sequence", "own sequence (older version)" or
    "file gone".
  - An Upload button uses Moonraker's own `/server/files/upload`.
  - For a file the page shows the start line, the slicer, temperatures,
    each tool with its colour and material, layers, colour changes, model
    time and prime tower.
  - A file sliced again shows "Saved for an older version of this file".
- **IFS lane:** the 4 slots (colour, material, empty, "in the nozzle").
  - For a file it also shows each tool and the slot the tool map sends it
    to, with any problem: wrong material, wrong colour, empty slot, two
    tools on one slot.
  - A "Map T0 to slot 3" button sends `IFS_MAP_TOOL`. It is refused during
    a print.
- **Start:** a banner first says what is shown: the printer's current
  start ("read from its macros (Kiln v1.2)"), Kiln's default, your default
  or this file's own.
  - With the use switch off it adds "Kiln's own print start runs for your
    prints: what you save here runs once 'Use my start' is on".
  - With a saved default that is not in use: "You have a saved default
    print start that isn't in use. [Open it]".
  - Notes from reading the printer (v1.1 approximation, a start that isn't
    Kiln's) show under it.

  Then the block diagram as a vertical flow. Each card shows:
  - the title and a summary;
  - "only when the first colour changes" / "...already loaded";
  - the estimated time, the clock time at the end of the block, filament,
    and "default" or "learned (n prints)";
  - a rail dot with the slot that is in the nozzle at that point.

  Errors and warnings appear on the card they belong to. Tapping a card
  opens its settings, plus up/down/remove. A palette adds blocks; "Custom
  G-code" only appears when the Advanced switch is on. The "Sequence
  settings" panel has standby/brush temperatures, retract, bed speed and
  lift. A path toggle switches between "first colour changes" and
  "already loaded" (taken from the IFS for a file). The total time and
  filament are at the bottom.

  Read-only mode hides the palette, the move buttons and the save buttons.
- **Colour change:** Kiln's swap steps, read-only, with the purge settings
  you can edit (flush mm, rounds, purge/prime). For a file it also lists
  every colour change: layer, from → to, time, filament.
- **End:** the same block editor (park, heaters off, fan off, motors off,
  wait, custom).
- **Whole print:** one timeline: start, model with a mark at each colour
  change, end. Under it is the IFS lane, the colour in the nozzle by
  layer. A table shows the overhead (start + changes + end) in time,
  filament and grams, next to the slicer's model time and grams.
- **Cancel & pause (read-only):** what a cancel does at each start block
  and how PAUSE / RESUME behave on this printer: parked over the purge
  box from Kiln OS v1.2.2 (plugin API 1.19), where the head stopped
  before ("Plugin API" above).
- **Settings:**
  - the three use switches: "Use my print start", "Use my colour change",
    "Use my print end";
  - the advanced switch;
  - learned times ("n print(s), m of k block kinds learned") with "Reset
    learned times";
  - a login note;
  - add or remove the Mainsail menu entry;
  - the file locations, generations and plugin API.
- **Save bar:**
  - "Save for this file" and "Save as default";
  - "Undo changes";
  - "Use the default for this file";
  - "Reset to Kiln's default": this loads Kiln's sequence into the editor,
    which you then save;
  - "Apply (restart Klipper)".

  Save buttons are disabled while there are errors. Apply is only offered,
  and only accepted, while the printer is idle: not printing or paused,
  and `idle_timeout` not "Printing". The page says "Klipper restarts to
  load it; only while the printer is idle".

## The editor opens on the printer's current sequence

`current.py` reads what the printer runs now from Klipper's status:

| Kind | Read from | Recognised |
|---|---|---|
| start | `configfile.settings["gcode_macro print_start"].gcode`, variables from `printer["gcode_macro PRINT_START"]` (else the config's `variable_*`) | `v1.2`: `_PRINT_START_TO_BOX` and `_PRINT_START_MESH` in it. Kiln's default sequence with the live `standby_temp`, `brush_temp`, `retract`, `z_speed`, `z_lift`, `box_z`, `soak_per_degree`, `soak_max`, `soak_mode`, `soak_points`, all of them live (they follow the variables at run time, see "Live start values"). With the probe-soak fix (an extruder wait between `BED_SOAK_START` and `BED_SOAK_WAIT`, Kiln commit beccd720) and `soak_mode: "probe"`, a nozzle settle at standby (fan if the colour changed) comes right before the soak block: the nearest place in blocks, and the time counts as soak either way, as ad5x_soak counts from the bed reaching its temperature. `v1.1`: `_CHECK_Z MESH=` and `_PRINT_START_TOOL`. The nearest block sequence, with a note: the front-edge probe and scrub has no block (it shows as the cool-down to 140 C), and after a first-colour change v1.1 draws no prime line. `plugin`: `KILN_SEQ_PRINT_START` (a use switch on), shown as the saved default. `other`: Kiln's default, with a note. `unknown`: Klipper didn't report |
| end | `gcode_macro print_end` | `kiln` (`_PARK_END`, the same in v1.1 and v1.2), `plugin`, `other`, `unknown` |
| colour change | `gcode_macro t0` | `kiln` (`IFS_SWAP`), `plugin` (`_KILN_SEQ_SWAP`), `other` (another plugin's T0-T3), `unknown` |

A variable outside the editor's ranges falls back to Kiln's default, with
a note naming the value.

`store.effective` decides what the editor opens:

1. a file's own sequence;
2. else your saved default, while its use switch is on;
3. else the printer's current sequence (source `printer`);
4. else Kiln's default.

`store.runs` says what a print of that file runs: `file`, `default`, or
`printer` (switch off: Kiln's own macros).

## Use switches

There is one switch per sequence (start, colour change, end), and all
are off after install.

- **Switch on:** the generated config routes that Kiln macro through the
  plugin (`PRINT_START`, `T0`-`T3`, `PRINT_END`), for the default and
  each file's own.
- **No default saved yet:** turning a switch on first saves the printer's
  current sequence as the default, so what runs stays what ran. It must
  pass the safety rules like any save. The first Kiln v1.2 (51370e1b)
  with `soak_mode: "probe"` does not; with the fix (beccd720) it does
  (see "Found while checking"). Its variables stay live: turning the
  switch on doesn't freeze them.
- **Turning on** needs API 1.13. **Turning off** always works and keeps
  the saved sequences.
- A v0.1 store with `"takeover": true` reads as all three on.
- A file's own colour change and end only run while that switch is on.
- The slicer can always call `KILN_SEQ_PRINT_START` directly.

### T0-T3 and other plugins

The colour change switch replaces T0-T3 only when nothing else drives
the tool changes (`Service.tools_blocked`):

- **bambufy-compat** (maintainer, 2026-12-01). Its own T0-T3
  (`plugins/bambufy-compat/plugin.cfg`, `_NOPOOP_T`) let the prime tower
  take a change's purge after `_NOPOOP`. While it is enabled, in
  `printer.ad5x_plugins.enabled` or in `plugins.cfg` for the next start:
  - turning "Use my colour change" on is refused, in the backend (400) and
    on the page (the switch is disabled, the reason is under it): "bambufy-
    compat is enabled: its own T0-T3 run every colour change ... Disable
    bambufy-compat (DISABLE_PLUGIN NAME=bambufy-compat) to use yours.";
  - T0-T3 are never generated.
  - Enabled later with the switch on (`ENABLE_PLUGIN` restarts only
    Klipper, which loads the old sequences.cfg): when Klipper is ready
    the backend rewrites sequences.cfg without T0-T3 (a new generation,
    a Moonraker warning, the page's "Restart to apply" and the reason on
    the colour change tab and the switch). The switch stays on and can be
    turned off. Until that restart, the generated T0-T3 call bambufy's
    `_NOPOOP_T` whenever it exists, so bambufy's tool change runs
    whichever plugin's T0-T3 Klipper kept.
- **A plugin that drives the IFS** (`ifs_owner`): T0-T3 left out, as
  before.
- **Unsure:** T0-T3 are written only once Klipper has reported
  `printer.ad5x_plugins` (`ifs_owner`, and `enabled` or a readable
  `plugins.cfg`); the last report is kept for writes without one (a file
  rename). At Moonraker's start (`ensure_cfg`) Klipper hasn't reported
  yet, so a missing sequences.cfg is written without them; when Klipper
  is ready, `refresh_cfg` writes them in (a restart loads them).

## Block model

A sequence is `{"kind": "start"|"swap"|"end", "settings": {...},
"blocks": [{"type", "when", "params", "status"?}]}`. The catalog lives in
`blocks.py`; the page gets it from `/state`.

- `when` (start only): `always`, `change` (only when the file's first
  colour isn't in the nozzle) or `no_change`. Kiln's v1.2 start has both
  paths; this keeps them in one list.
- Temperatures are a number or a word: `print` (the file's), `standby`,
  `brush` (the sequence settings, never above the print temperature),
  `target` (for "wait for"), `off`.
- `status` is the screen line (`_PRINT_STATUS`). It defaults to Kiln's
  texts, which HelixScreen's print start steps read. It is checked: no
  quotes, no "Print start".
- `live` (start only): the names of `blocks.LIVE_VARS` that follow Kiln's
  PRINT_START variables at run time (see "Live start values"). Missing
  (a start saved before) means none.

Start blocks:

- **Home:** lift off the bottom switch, then G28.
- **Heat:** bed or nozzle; target; wait `none`/`reach`/`settle`/`cool`;
  wait for; part fan `off`/`on`/`if_hot`/`if_change`.
- **Bed heat soak:** time or probe; seconds or auto from the calibration;
  per degree; max; points.
- **Park in the purge box:** Z.
- **Purge at the box:** length, speed.
- **Brush the nozzle:** passes `auto` (Kiln's own: its
  `variable_material_passes`, else 1) or 1-5 (`_NOZZLE_BRUSH PASSES=`,
  plugin API 1.18; an older `_NOZZLE_BRUSH` takes no parameters and
  brushes its own number, and the page says so).
- **Colour change (first colour):** flush. It runs only when the first
  colour changes (whatever its `when`): `_PRINT_START_TOOL CHANNEL=<the
  tool map's slot>`, as v1.2's start, so a `_PRINT_START_TOOL` of the
  user's in `local.cfg` still applies. A set flush is its `FLUSH=<mm>`
  (plugin API 1.13), which Kiln's `_PRINT_START_TOOL` passes on to
  `IFS_SWAP`; a local.cfg version gets it too and may ignore it (the
  block's help says so). The plugin never calls `IFS_SWAP` directly here
  (up to v0.2.0 a set flush did, which skipped a local.cfg version). No
  older path is kept: the generated start only runs from 1.13 (below it
  every use switch is written off) and calls the other 1.13 helpers
  anyway. The safety rules treat the block as it is placed (hot nozzle
  before it), and the IFS lane checks the same slot
  (`printer.ifs.tool_map`) the load uses.
- **Z check (bed centre):** tare and probe at the centre, then
  `_CHECK_Z_APPLY` with the saved Z mode's handling of the drift ("Z
  mode" below).
- **Bed mesh:** auto (Kiln's choice: the file's `LEVEL=`, else the saved
  Z mode) / adaptive / full (that area, whatever the mode).
- **Prime line:** on/off, length, flow, speed (each auto = Kiln's,
  v0.3.0; see "v0.3.0 blocks").
- **Wait:** seconds.
- **Custom G-code:** advanced only. Plain commands, at most 20 lines.
  `{ } % # ; [ ] \ "` are refused, and so are commands that restart,
  save config, cancel, or set positions.

**Colour change:** exactly one IFS colour change block in v0.x (flush per
round; rounds auto/1/2/3; at the box auto/purge/prime). Splitting it into
its steps is a later item.

**End blocks:** Retract/lift/park (lower, lift, where, X, Y), Heaters
off, Part fan off, Motors off, Wait, Custom, and from v0.3.0 Brush (hot),
Unload, Shake out the purge box, Cool the bed, Notify, Chamber light,
Sound, Aux fan.

### v0.3.0 blocks

Every one is plain G-code and Jinja (`HELPERS` / `SPOOLS_HELPER` in
`generate.py`), and anything that calls another plugin or a newer Kiln
is behind an `in printer` check, so it is skipped on Kiln v1.2.1 (plugin
API 1.17) or without that plugin.

| Block | Kinds | Generates (one example) |
|---|---|---|
| Brush passes | start, end | `_NOZZLE_BRUSH PASSES=3` (1.18; nothing added for auto) |
| Prime line options | start | inside the `_PRIME_LINE` guard: `SET_GCODE_VARIABLE MACRO=_PRIME_LINE VARIABLE=length VALUE=100.0` (and prime_line, flow, speed), `_PRIME_LINE`, then the same four back at the config's values |
| Check the loaded spools | start | `_KILN_SEQ_SPOOLS TOOL={tool} NOZZLE={nozzle} TOL=100 COLOUR=1 EXPECT=0:PLA:FF0000` |
| Purge box full check | start | `_KILN_SEQ_PURGE_CHECK LIMIT=2000` |
| First-layer Z nudge | start | `_KILN_SEQ_Z_NUDGE MM=-0.05` |
| Nozzle guard off | start (a file's only) | `RESPOND MSG="Kiln Sequences: this print runs without the nozzle guard ..."`, and the epilogue leaves `NOZZLE_GUARD ARM=1` out |
| Shake out the purge box | start, end | `_KILN_SEQ_SHAKE N=3` |
| Chamber light | start, end | `SET_LED LED=chamber_led WHITE=0.5` (if `led chamber_led`) |
| Sound | start, end | `M300` or `PLAY_SOUND EVENT=complete` (if `ad5x_sound`) |
| Aux fan | start, end | `M106 P2 S102` (if `fan_generic chamber_fan`, plugin API 1.15; else a line) |
| Brush (hot) | end | `_KILN_SEQ_END_BRUSH PASSES=2` |
| Unload | end | `_KILN_SEQ_UNLOAD` |
| Cool the bed | end | `M140 S0`, `M106 S255`, `_KILN_SEQ_COOL MAXIMUM=35 MINUTES=20`, `M106 S0`, `M300` |
| Notify | end | `NOTIFY MSG="Print finished: {file}" PHOTO=1` (if kiln-notify's `NOTIFY`), `KILN_CAMERA_SNAPSHOT` (if the macro pack's) |
| Colour change temperature | swap | `IFS_SWAP CHANNEL=2 ... TEMP=230` from `_KILN_SEQ_SWAP` |

Details:

- **The print end, as Kiln's PRINT_END around the blocks** (ad5x.cfg:
  M400, heaters, fan, `_KILN_MOTION_RESET`, `_PARK_END`, M84,
  `_RESTORE_Z_OFFSET`, `_KILN_START_DONE RESET=1`): every generated end
  runs `_KILN_MOTION_RESET` (1.18) right after M400, before the first
  block (the first that may move), and `_RESTORE_Z_OFFSET` after the
  last block and the done mark, before `_KILN_START_DONE RESET=1`. Each
  only when that Kiln has the macro. Up to v0.2.5 the plugin's end left
  a file's Z offset (and, on 1.18, the speed and flow factors) for the
  next print.
- **Prime line:** the values are written before every line and put back
  after it, so nothing of this print stays for the next (Kiln's own
  start or another sequence). The config's values come from
  `printer.configfile.settings['gcode_macro _prime_line']` (local.cfg
  merged), else the variables at the start, else Kiln's defaults. Off
  writes `prime_line 0`: `_PRIME_LINE` then draws nothing, the start's
  end still pushes the owed retraction back, and a slicer's
  `LINE_PURGE` draws its own (Kiln's rule for `prime_line: 0`). Off still
  counts as an extruding block after the probe for the rules. The
  estimate uses the length, speed and flow.
- **Check the loaded spools** comes first, before any heater (rule
  `check_first`). The file's tools (`store.filaments`: tool, material
  family, colour, kept with its sequences at save time) are baked into a
  file's start as `EXPECT=`; the default checks only the first tool's
  slot (the file's types aren't in `printer.ifs`). For each tool the
  slot from `printer.ifs.tool_map`: it must not be empty (`inserted`, or
  loaded in the head), its `ifs_materials` type must be the family
  (`ifslane.family` ported to Jinja and tested equal), and with colour
  on its colour within TOL (RGB distance, 0-441). The first tool's slot's
  material must extrude at the file's temperature. A slot with no
  material set is a line, not a stop. Anything wrong:
  `action_raise_error` with every problem. **Map tools first:** t0-t3
  other than keep make the start two macros: the named one runs the
  `IFS_MAP_TOOL` lines and then `<name>_RUN {rawparams}`, which is the
  start; it reads the tool map when it is rendered, after the map (a
  macro reads `printer` once).
- **Purge box full check:** `_KILN_SEQ_PURGE_CHECK` reads the save
  variable `kiln_seq_purge_mm`; over the limit it stops with "empty the
  purge box". Moonraker adds each print's estimated purge at the box
  when a print ends (`service.purge_count_gcode`: the start's purge and
  first-colour load, a completed print's colour changes, not the prime
  line; whether the first colour changed is noted at the start), only
  while a saved start has the check. Reset: Settings > I emptied the
  purge box (`POST /purge {action: reset}`), or `KILN_SEQ_PURGE_EMPTIED`.
  It is not reset after a check passes: a passing check only says the
  box isn't full yet.
- **First-layer Z nudge:** after a Z check or mesh (rule
  `nudge_after_probe`); `_SET_GCODE_OFFSET Z_ADJUST=<mm>` (the renamed
  base command, plugin API 1.13: not saved) and the same mm added to
  `_CHECK_Z_APPLY`'s `drift`, so a `SET_GCODE_OFFSET Z=` during the print
  saves the offset without it (Kiln saves Z= minus drift; a baby-step
  `Z_ADJUST=` during a print moves the saved offset by the step only).
  Clamped to ±0.20 in the macro too. The end's `_RESTORE_Z_OFFSET` sets
  the drift to 0 and the saved offset back (tested against Kiln's
  macro). Note: Kiln's plugin API documents the drift as "set to 0"; the
  nudge adds to it, as asked. A probe after the nudge would replace it.
- **Shake out the purge box:** from `_PURGE_BOX_POS` (x, y, dy, never a
  fixed 229): out along Y first when the head is already in the box (at
  F3000), to the box's X at Y 220+dy, then N times `G1 Y{box.y} F3000` /
  `G1 Y{220+dy} F12000` (ifs.cfg purge_gcode's speeds; its literal
  `Y220` is 220+dy here, as `_PURGE_BOX` and `_PURGE_WIPE` use, so a
  negative dy doesn't start behind the box), M400. Not homed or no
  `_PURGE_BOX_POS`: a line, no move.
- **Brush (hot) at the end:** Kiln's `_NOZZLE_BRUSH`, which enters along
  Y (to Y 220+dy, X, then into the box) and leaves along Y (Discord report
  #7). After a park that lowered the bed (`end_lowered`), before the
  nozzle is off (`end_hot`).
- **Unload:** `IFS_UNLOAD` (ifs.py allows it during a print; it lifts,
  cuts at the front, unloads at the box, goes back). Skipped with a line
  without Kiln's IFS module, with an `ifs_owner` (Happy Hare, AFC), with
  bambufy-compat (`_NOPOOP_T`), nothing loaded, the tube blocked or not
  homed. **A failed unload** ends the end there, before its Heaters off:
  a guard is armed first (as zmod-compat's END_PRINT): the check macro's
  `armed` 1 and `UPDATE_DELAYED_GCODE ID=_KILN_SEQ_END_GUARD DURATION=1`;
  after a good unload armed 0 and the timer off. When it fires after a
  failure, `_KILN_SEQ_END_GUARD_CHECK` (rendered when it runs) switches
  the heaters and the part fan off. This `delayed_gcode` is the one
  generated section that isn't a `gcode_macro`; Klipper and kiln-host
  both have it.
- **Cool the bed:** bed off, optional part fan, then `_KILN_SEQ_COOL`:
  12 × minutes steps of `_KILN_SEQ_COOL_STEP` (each reads the bed and
  waits 5 s while it is above the temperature) and a last step that says
  where it got. `_PRINT_START_WAIT` has no time limit, so it isn't used. A
  cancel (`ad5x_soak.cancel`) raises "bed cooling cancelled". Then M300
  when chosen.
- **Notify:** text (60 characters, no quotes, braces, `%`, `#`, `;` or
  backslash) and optionally the file name (`print_stats.filename` with
  `"`, `;`, `\` removed); `PHOTO=` only when set (else kiln-notify's own
  setting).
- **Colour change temperature:** kept in the files map (`temp`) and
  `_KILN_SEQ_FILES.swap_temp`, not in the swap's arguments:
  `_KILN_SEQ_SWAP` passes `TEMP=` only when the slot's material
  (`ifs_materials`) can be pushed at it, else the IFS's own temperature
  and an error line (stopping a print mid-way would be worse). The
  editor refuses a temperature below `min_extrude_temp` or any of the
  file's materials (`swap_temp`).

### End park (v0.2.4)

`park_end` runs `_KILN_SEQ_PARK_END` (ad5x.cfg's `_PARK_END` with
values): retract 2 mm, lower the bed, then move the head. Nothing happens
when the axes aren't homed. Two choices (asked for on Discord, approved by
the owner):

- **Lower the bed** (`lower`): `by_lift` (the default) moves the bed
  `lift` mm down, never past the bottom switch, as before. `to_bottom`
  moves it to the bottom switch (`stepper_z.position_endstop`, or
  `position_max` when that is lower), and never up. It stops
  1 mm short of the switch, measured in the toolhead position (the one
  Klipper checks against `position_max`): the G-code Z is converted with
  the offset in use now (the Z offset and the mesh correction at this
  spot, `toolhead.position.z - gcode_move.gcode_position.z`), and the
  1 mm leaves room for the mesh correction at the park spot. It isn't
  `G28 Z`: the axes are still homed at the end of a print, and Kiln's
  homing makes moves of its own (lift off the switch, X/Y). The block's
  help says so.
- **Bed speed** (v0.2.5): both ways lower the bed at 20 mm/s (F1200),
  stepper_z's `homing_speed`, as Kiln's `_PARK_END` does from v1.2.2
  (Discord idea #8). Before v0.2.5 it was 10 mm/s (F600). The bed moves
  away from the nozzle, so the faster move adds no risk.
- **Out of the purge box first** (v0.2.5, Discord report #7): when the
  head is in the purge box (toolhead Y past `220 + _PURGE_BOX_POS.dy`, as
  after a cancel during the print start), the macro first moves
  `G1 Y{220 + dy} F3000`, before any X move, as Kiln's `_PARK_END` and
  `KILN_PARK` do. Both ways need it: the X/Y park is one diagonal move,
  and the purge box way moves X first. Without `_PURGE_BOX_POS` there is
  no box to leave and no extra move. `tests/test_generate.py`
  `EndPark.test_out_of_box_along_y_first` walks the moves and fails on
  any X move while Y is past the box front.
- **Park at** (`where`): `position` (the default) moves to X/Y.
  `purge_box` makes the moves of Kiln's `_PURGE_BOX`: X `box.x`, Y
  `220 + dy` at F12000, then slowly to Y `box.y` (229 + dy) at F3000,
  then M400. The values come from `_PURGE_BOX_POS` (the TRASH_OFFSET
  spot), the same variable the start's park and purge blocks read.
  From v0.3.5, as Kiln's `_PURGE_BOX` from Kiln OS v1.2.2 (plugin API
  1.19, layer shifts at the box, issue #117 thread): when
  `_KILN_BOX_MOTION` is in `printer`, the macro calls it before the three
  moves and after the M400 sends `SET_VELOCITY_LIMIT` with
  `printer.toolhead`'s limits as rendered before (the limits from before
  the park). Without it (Kiln before v1.2.2, still within `requires_os`
  1.12) the moves alone, as before. The way out of the box along Y
  (below) stays uncapped, as in Kiln's `_PARK_END`.
  `EndPark.test_purge_box_matches_kiln` (`KILN_OS=`) compares with the
  tree's `_PURGE_BOX` either way. The
  plugin's macro does these moves itself, the way `_KILN_SEQ_TO_BOX`
  stands in for `_PRINT_START_TO_BOX`, so a `_PURGE_BOX` override in
  local.cfg doesn't change the end. `_PURGE_BOX_POS` is in every Kiln
  since v1.0, below `requires_os` 1.12. Where it's missing (not Kiln's
  macros), the park goes to X/Y and prints a console line. It doesn't
  stop with an error, because that would skip the heaters off after it.
  X/Y stay in the block for that case; the page hides them while the box
  is chosen, and hides `lift` while `to_bottom` is chosen (as it hides a
  Heat block's wait fields with no wait).
- **Same output as before:** the default way writes the same
  `_KILN_SEQ_PARK_END LIFT= X= Y=` line and mark as v0.2.3. A park saved
  before v0.2.4 has no `lower`/`where`; the generator, estimator and page
  read the missing values as the defaults, so its macro is unchanged
  byte for byte (`tests/test_generate.py` `EndPark`). The other ways
  add `BOTTOM=1` and/or `BOX=1`.
- **Safety:** these choices add no rule. Only their own words are
  accepted, `lift` and X/Y keep their limits, and the homed check and the
  bottom-switch cap are in the macro. The end's rule (heaters left on)
  is unchanged.
- **Time and learning:** the mark gets `W=` (`learn.park_end_way`:
  +1 bottom, +2 box; none for the default way). Each way learns under
  its own key (`park_end|bottom|box` ...), and the default way keeps
  `park_end`. The default times are in `constants.py` (`PARK_END_*`).

### Z mode (KILN_Z_MODE, plugin API 1.14)

Kiln OS v1.2.0-rc5 (plugin API 1.14, issue #111) saves what happens to Z
before each print: `KILN_Z_MODE MODE=mesh|auto|stock`, kept as the save
variable `kiln_z_mode`. Kiln's `PRINT_START` (macros/print_start.cfg)
reads it; the generated start reads it the same way (owner's choice,
2026-12-02), so a user who picks auto or stock gets it with a Sequences
start too. Up to v0.2.2 the generated start called `_CHECK_Z_APPLY`
without `MODE=` and only knew `mesh_every_print`, so auto and stock were
ignored without a word.

- **Resolved at run time, in the start prologue** (`generate.START_PROLOGUE`),
  with Kiln's own lines: `zsaved` is `kiln_z_mode` when the printer has
  `gcode_macro KILN_Z_MODE` (and `save_variables`), else empty; a valid
  one is the mode, otherwise `mesh_every_print` decides (1 mesh, 0
  stock) and no `MODE=` is passed, so `_CHECK_Z_APPLY` keeps its
  `apply_drift`. `level` is the file's `LEVEL=`, else 1 in mode mesh and
  0 otherwise; `zcheck` is `auto` in mode auto, `stock` with any other
  saved mode, empty with none; `zfile` (passed as `FILE=1`) when the
  file's `LEVEL=` overrode the mode.
- **Old Kiln (no `KILN_Z_MODE`, API 1.13 and below):** the `in printer`
  guard keeps the start as it was: `mesh_every_print`, no `MODE=` or
  `FILE=`. A `kiln_z_mode` left in variables.cfg after a downgrade is
  not used. So `requires_os` stays 1.12 and editing still needs 1.13.
- **The saved variable, not `KILN_Z_MODE.mode`:** Kiln's start reads
  `kiln_z_mode`; `KILN_Z_MODE`'s `mode` is the same value with the
  legacy mode filled in, but it is empty for about a second after
  Klipper starts and its legacy `stock` would pass `MODE=stock` where
  Kiln's start passes none (apply_drift). Reading the saved variable keeps
  the two starts the same in every case. The page reads the same
  (`service.z_mode`).
- **Which blocks follow it (the rule for explicit blocks):** a block
  follows the mode only where it leaves the choice to Kiln. A block that
  names what it does keeps doing it.
  - **Bed mesh, area auto** (Kiln's default has it): exactly Kiln's
    `_PRINT_START_MESH MESH={level} ADAPTIVE={adaptive} [MODE=] [FILE=1]`
    call. Mode mesh: a mesh; auto: the centre probe, applied within
    `auto_max` (0.30 mm), else a mesh of the print area; stock: the stock
    centre check. The file's `LEVEL=` wins, as in Kiln.
  - **Bed mesh, area print area / whole bed:** always that mesh, in every
    mode and also with `LEVEL=0` in the file (as before). `BLOCK=1` only
    puts "(the Bed mesh block of this sequence)" in the "Z before print:"
    line, so the console says why the mode didn't apply. A mesh is never
    less safe than a centre check, so the explicit choice wins.
  - **Z check:** it stays a centre probe, and the mode says what is done
    with the drift, as for a file's `LEVEL=0` in Kiln's start: mode auto
    `MODE=auto` (applied within 0.30 mm, else `_CHECK_Z_APPLY` meshes the
    print area itself), modes mesh and stock `MODE=stock` (shown, not
    applied; more than `max_rise` above the mesh stops the start), none
    saved or no `KILN_Z_MODE`: no `MODE=` (apply_drift, as before).
- **`_KILN_SEQ_MESH`** is Kiln 1.14's `_PRINT_START_MESH` under the
  plugin's name (renders the same for every call the start makes,
  `tests/test_generate.py` `ZMode`), plus `BLOCK=1`.
- **The page** shows the mode in use under the start's settings
  (`state.z_mode.text`, e.g. "Kiln's Z mode: auto (saved with
  KILN_Z_MODE)"), and the Bed mesh (auto) and Z check blocks say what
  they do in it. Without `KILN_Z_MODE`: "This Kiln has no KILN_Z_MODE
  (before plugin API 1.14): mesh_every_print 1 decides (mesh)". The page
  doesn't change the mode: that is Kiln's setting (`KILN_Z_MODE MODE=` in
  the console).
- **Safety rules:** unchanged. Both a mesh and a centre probe count as
  the Z check before the prime line, and both run at the place the block
  stands, so `probe_cold` and `probe_first` see the same sequence in every
  mode.

**Kiln's defaults:**

- start: `blocks.kiln_default("start")`, v1.2's `print_start.cfg` in the
  same order, 19 blocks, every variable live;
- end: ad5x.cfg's `PRINT_END` (the park's default way is its `_PARK_END`);
- colour change: ifs.cfg's T0-T3 with no extra parameters.

## Live start values

Kiln's PRINT_START variables (`standby_temp`, `brush_temp`, `retract`,
`z_speed`, `z_lift`, `box_z`, `soak_per_degree`, `soak_max`, `soak_mode`,
`soak_points`; `blocks.LIVE_VARS`) can change in `local.cfg` after a
start was saved. A start lists in `live` the ones it follows; the others
are the user's own.

- **Which:** the printer's v1.2 start and Kiln's default have all of them
  live. Changing one in the editor (a sequence setting, a park block's Z
  for `box_z`, a soak value for `soak_*`) takes it out of `live`; the page
  marks the live ones "(follows PRINT_START's ...)". Starts saved before
  have none.
- **Saved values** stay in the sequence: the printer's values when it was
  read or saved. The editor, the estimator and the safety rules at save
  use them, and the printer falls back to them.
- **Checked by Moonraker** (`Service.live_check`, `live_gcode`): when
  Klipper is ready it reads `printer["gcode_macro PRINT_START"]`, each
  value in its editor range (none missing), puts them into every saved
  start that follows them (`blocks.apply_live`) and runs the safety rules
  (the default for a range of temperatures, a file's start for its
  material). All pass: it sends them,
  `SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=live
  VALUE=[150,180,3,15,5,5,3,600,0,1]` (numbers only, in `LIVE_VARS`
  order, `soak_mode` 1 probe / 0 time). Any fails: `VALUE=[]` and a
  Moonraker warning naming the start and the rule. Example: `soak_mode:
  "probe"` with a start that has no standby settle before its soak.
- **At run time** the start uses a live value only when the list is set
  and every PRINT_START variable equals its entry now (`live_ok`); else
  every value is its saved one, with the console line "Kiln Sequences:
  the saved start values are used (PRINT_START's variables now aren't
  the ones Moonraker checked)". Without Moonraker, or after a
  `SET_GCODE_VARIABLE` on PRINT_START, the checked values run. So the
  rules hold for whatever runs.

## Data files

All are in the config folder, the plugin's own folder there, so config
backups include them:

- `kiln-sequences/sequences.json`: the store, `{"version": 1,
  "generation", "advanced", "use": {start, swap, end}, "default": {start,
  swap, end}, "files": {name: {size, fingerprint, slicer, saved,
  filaments?, sequences: {...}}}}`. `filaments` (v0.3.0): the file's
  tools at save time, `[[tool, family, colour], ...]`, for its Check the
  loaded spools block.
  - A null default means Kiln's, so a plugin update brings Kiln's newer
    default to everyone who never changed theirs.
  - If the file can't be read, it is kept as `.broken-<time>` and a
    Moonraker warning is shown.
- `kiln-sequences/learned.json`: learned block times, `{"version": 1,
  "prints", "keys": {key: {"s": [seconds], "u": updated}}}`. At most 100
  keys × 15 samples, a few kilobytes; a broken file reads as empty.
- `kiln-sequences/sequences.cfg`: generated. It is written atomically,
  before the store, and every saved sequence is checked again first.
- `.theme/navi.json`: Mainsail's custom navigation (our entry only).
- Klipper's save variable `kiln_seq_purge_mm` (v0.3.0): the purge box
  count, written by Moonraker at a print's end and by the reset, only
  while a saved start has a Purge box full check.

**Modes** (`store.write_atomic`, `store.make_readable`). Kiln's rule for
the config folder is that klipper and www-data can read its files (umask
022, Kiln issue #31). The atomic write goes through a `mkstemp` file,
which is 0600, so its mode is set before the rename: 0644 for a new
file; an existing file keeps its other bits plus 0644. A folder the
plugin creates (`kiln-sequences/`, `.theme/`) is 0755. Up to v0.2.0 the
files came out 0600; at Moonraker's start (`ensure_cfg`) the plugin's
own files and folder get the read bits added (a chmod that fails is left
alone). Nothing in them is secret.

## API

These use Moonraker's normal auth (see Login). The page assets don't need
a login, since they are static.

| Method | Path | Body / query | Answer |
|---|---|---|---|
| GET | `/server/kiln_sequences/ui`, `/app.js`, `/rules.js`, `/style.css` | | the page |
| GET | `/server/kiln_sequences/state` | | catalog; Kiln's defaults; `current` (per kind: sequence, layout, note); `defaults` and `default_source` (what the editor opens); `saved` (your defaults); `use` (as they work here: all off on another printer than the AD5X), `saved_use` (v0.3.4, sequences.json's), `device` (v0.3.4: `id`, `ad5x`, `source`); `read_only`, `read_only_reason`, `api_version`, `api_source` (klippy, kiln-host, klipper, os-release or ""), `edit_api`; `tool_clash` (bambufy-compat when enabled), `tools_blocked` (why T0-T3 are left out, or ""); `learned` (prints, keys, learned, min_samples); `busy`; generation vs the one Klipper loaded; printing; IFS lane; limits; pause/cancel texts |
| GET | `/server/kiln_sequences/files` | | gcodes with `sequence`: none/current/stale/missing |
| GET | `/server/kiln_sequences/file` | `filename` | parsed file, lane, `slots` (the start's IFS materials), status, sequences and `source`, `runs`, first-colour change now, whole-print estimate |
| POST | `/server/kiln_sequences/check` | `kind, sequence, filename?, change?` | `ok`, issues, normalized sequence, estimate, cancel texts, whole print |
| POST | `/server/kiln_sequences/save` | `target: default\|file, kind, sequence, filename?` | refused (400, plain message) on any error or below API 1.13; else generation |
| POST | `/server/kiln_sequences/reset` | `target, kind\|"all", filename?` | always works |
| POST | `/server/kiln_sequences/settings` | `use?: {start\|swap\|end: bool}, advanced?` | turning on refused below API 1.13; the colour change also while bambufy-compat is enabled |
| POST | `/server/kiln_sequences/apply` | | `RESTART`, refused (409) unless idle |
| POST | `/server/kiln_sequences/map_tool` | `tool, slot` | sends `IFS_MAP_TOOL`; refused during a print |
| POST | `/server/kiln_sequences/menu` | `action: add\|remove` | Mainsail entry |
| POST | `/server/kiln_sequences/learned` | `action: reset` | learned times forgotten |
| POST | `/server/kiln_sequences/purge` | `action: reset` | sends `SAVE_VARIABLE VARIABLE=kiln_seq_purge_mm VALUE=0` |

`state` also has (v0.3.0) `purge` (`mm`: the count, `limit`: the lowest
limit of any saved start's check, null none) and `api_118` (brush passes
and the end's motion reset work).

Remote method `kiln_sequences_link` (the `KILN_SEQUENCES` macro) answers
in the console with `http://<printer-ip>/server/kiln_sequences/ui`.

Events the component handles:

- **`server:klippy_ready`:** it reads the config (limits, the macros for
  `current.py`) and sends `ok` (below).
- **`file_manager:filelist_changed`:** for any G-code change it sends `ok`
  again; a move also moves the entry.
- **`server:klippy_ready`** also: sequences.cfg brought up to date
  (`refresh_cfg`, below), and the live values sent (`live_gcode`).
- **`job_state:state_changed`:**
  - `started`: the print-start check (below);
  - `started`: also notes whether the first colour changes (for the
    purge box count);
  - `complete`: learn the marks;
  - `complete`, `cancelled`, `error`: add the print's purge to
    `kiln_seq_purge_mm` while a saved start has a Purge box full check;
  - `complete`, `cancelled`, `error`: clear the mark log, only if no new
    start began since (`CLEAR=<run>`);
  - `complete`, `cancelled`, `error`: the sequences.cfg refresh that a
    print put off at `klippy_ready`.

**Keeping sequences.cfg up to date** (`Service.refresh_cfg`, v0.3.1).
sequences.cfg is only written by a save, a reset, a switch, a rename, or
at Moonraker's start when it is missing (`ensure_cfg`). An update of the
plugin changes the generator but not the store, so before v0.3.1 a file
written by the old version stayed until the user saved something: 0.3.0's
end fix (`_KILN_MOTION_RESET`, `_RESTORE_Z_OFFSET`) never reached a
0.2.5 file. Now, when Klipper is ready, the file is generated again from
sequences.json with Klipper's real status (the use switches the plugin
API allows, T0-T3 by `tools_blocked`) and compared byte for byte with
the one on disk:

- Equal: nothing written, no warning.
- Different: a new generation, then `commit` (every saved sequence
  checked again by the current rules, the cfg then the store written
  atomically). Moonraker warns "sequences.cfg updated by Kiln Sequences
  0.3.1 (it was written by 0.2.5) ... restart Klipper to load it"
  (`kiln_sequences_update`; the version comes from the file's first
  line, `generate.header_version`), or the T0-T3 warning as before
  (`kiln_sequences_tools`) when T0-T3 changed. Klipper is never
  restarted by the plugin; the page shows the restart as needed (the
  generation differs).
- A saved sequence that fails a rule of the new version: nothing is
  written (a rule is never weakened to let it through), Moonraker warns
  "couldn't be brought up to date"; the page shows the failing check
  when that sequence is opened.
- A sequences.json that couldn't be read (kept aside as `.broken-<time>`,
  Moonraker warns): the last good sequences.cfg is kept, not replaced
  from the empty store.
- During a print (`printing`, `paused`) or when Klipper's status could
  not be read (no `print_stats`): not written, put off to the print's
  end event or the next `klippy_ready`.

**The restart warning goes after the restart** (v0.3.3). Moonraker keeps
its warnings until Moonraker itself restarts, so before v0.3.3 the
"restart Klipper to load it" warning stayed in `/server/info` (and as
HelixScreen's "Printer warning") after the user had restarted Klipper.
The component now remembers the warnings it added for a rewrite
(`kiln_sequences_update`, `kiln_sequences_tools`) and, at every
`klippy_ready`, removes them with `server.remove_warning` once Klipper
runs the new file: the `generation` of its `_KILN_SEQ_FILES` (the file's
`variable_generation`) equals the saved one.

- A ready that rewrote the file itself, a reconnect with the old file
  loaded, or a Klipper without `_KILN_SEQ_FILES`: the warning stays.
- During and after a print the warning stays until Klipper is restarted
  (no ready comes during a print); the rewrite itself still waits for
  the print's end.
- "couldn't be brought up to date" is not a restart warning: a ready
  doesn't remove it; the next refresh that works does.
- Moonraker restarted while Klipper runs the new file: the file already
  matches, nothing is written and no warning is added.
- A Moonraker without `remove_warning` (every Kiln OS line has it): no
  error, the warning stays until Moonraker restarts.

The comparison needs a deterministic generator: the same store, switches
and T0-T3 choice give the same bytes (files sorted by name, maps built in
a fixed order, no time or random values), including a store read back
after Moonraker's restart (`sort_keys` JSON) against the one the page
saved. A test keeps it so (`tests/test_store.py` Upgrade).

## Login

The page has no login and no auth code of its own; it works like Mainsail
and Fluidd. Its API goes through Moonraker's normal auth. On Kiln,
Moonraker's `trusted_clients` let the local network in, and Moonraker's
own login applies when the user turns it on. This follows Kiln's "no
forced login" rule.

## Generated macros

```
[gcode_macro _KILN_SEQ_FILES]           generation, use_start, use_swap, use_end,
                                        swap_default,
                                        files: {name: {n, size, fp, start, end, swap}},
                                        ok: []  (set by Moonraker: the n of each file
                                                 unchanged since its save)
                                        live: [] (set by Moonraker: PRINT_START's
                                                 variables, checked; see above)
[gcode_macro _KILN_SEQ_START_DEFAULT]   prologue + blocks + epilogue
[gcode_macro _KILN_SEQ_START_F<8 letters>]   per file (letters only: Klipper's
                                        parser cuts a command name at a digit)
[gcode_macro _KILN_SEQ_END_DEFAULT] / _KILN_SEQ_END_F...
[gcode_macro KILN_SEQ_PRINT_START]      dispatcher
[gcode_macro KILN_SEQ_PRINT_END]        dispatcher
[gcode_macro _KILN_SEQ_SWAP]            IFS_SWAP CHANNEL=<map> + the print's FLUSH/ROUNDS/PURGE
helpers: _KILN_SEQ_LIFT, _KILN_SEQ_TO_BOX, _KILN_SEQ_MESH,
         _KILN_SEQ_START_END, _KILN_SEQ_PARK_END   (v1.2 print_start.cfg's, renamed)
         _KILN_SEQ_MARK                            (block marks, learn.py; run, CLEAR=)
         _KILN_SEQ_SPOOLS, _KILN_SEQ_PURGE_CHECK, KILN_SEQ_PURGE_EMPTIED,
         _KILN_SEQ_Z_NUDGE, _KILN_SEQ_SHAKE, _KILN_SEQ_END_BRUSH,
         _KILN_SEQ_UNLOAD, _KILN_SEQ_END_GUARD_CHECK, _KILN_SEQ_COOL,
         _KILN_SEQ_COOL_STEP                       (v0.3.0 blocks)
[delayed_gcode _KILN_SEQ_END_GUARD]     the unload's heater guard (v0.3.0)
a start whose Check block maps tools: [gcode_macro <name>] (IFS_MAP_TOOL
         lines) -> [gcode_macro <name>_RUN] (the start)
use start on: [gcode_macro PRINT_START] -> KILN_SEQ_PRINT_START {rawparams}
use end on:   [gcode_macro PRINT_END]   -> KILN_SEQ_PRINT_END
use swap on:  [gcode_macro T0..T3]      -> _KILN_SEQ_SWAP TOOL=n (_NOPOOP_T TOOL=n
              when bambufy-compat's exists); not written while another
              plugin drives the IFS, bambufy-compat is enabled, or Klipper
              hasn't confirmed either (see "T0-T3 and other plugins")
every switch off: none of Kiln's macros is defined
```

- **The start prologue** is print_start.cfg's own parameter handling and
  checks:
  - BED/EXTRUDER/TOOL validation;
  - the Z mode (`zhave`, `zmode`, `level`, `zcheck`, `zfile`, "Z mode"
    above) and ADAPTIVE from the file or PRINT_START's `adaptive_mesh`;
  - the first-colour `change` rule;
  - `slicer_purges` / `owed` (the purge's retraction, owed only when the
    first colour changes and the slicer doesn't purge);
  - `live_ok` and the sequence settings, live or saved;
  - then `_KILN_SEQ_MARK RESET=<n>` (0 is the default sequence).

  The epilogue is the start's done mark, `_KILN_SEQ_START_END`,
  `_PRINT_STATUS` and the nozzle guard.
- **Cancel points:** a `_PRINT_START_CHECK` comes after homing, every
  wait (also a Wait block's `G4`), the swap, the soak and the probing.
- **Block marks:** each block starts with `_KILN_SEQ_MARK B=<index>
  C=<type code>` and its key values, inside the block's `when` condition
  so a skipped block leaves none:
  - heat: `H=<heater> Z=<temperature waited for> W=<wait kind>`;
  - first colour: only when it changes; a swap with nothing to do leaves
    no mark, so its instant is never learned as a colour change;
  - soak: `A={bed} Z={bed_from} W=<mode>`;
  - first colour: `A=<slicer purges>`;
  - mesh: `A=<centre/full/adaptive>`;
  - purge: `A=<mm> Z=<speed>`.

  End blocks are marked `B=100+i`; the end's done mark is `B=199`.

  `_KILN_SEQ_MARK` only writes while `print_stats.state` is `printing`.
  It appends `[B, total_duration, C, A, Z, W]` to its `log` variable
  (`SET_GCODE_VARIABLE ... VALUE="{log + [[...]]}"`, numbers only, at most
  64 entries). It reads the heater's temperature itself (H=), because the
  start macro's template is rendered whole before it runs. `RESET=`
  starts a new log and counts up `run` (the start entry carries it as A).
- **Clearing the log** (`CLEAR=<run>`): when a print ends, Moonraker reads
  `log` and `run` and then sends `_KILN_SEQ_MARK CLEAR=<the run it
  read>`. The macro clears only if `run` is still that, so when a quick
  next print's start has begun before the clear arrives, its marks stay.
  The clear works in any print state. A macro from before `run` existed
  gets the plain `VALUE=[]`.
- **Klipper's config reader cuts every line at `#`**, and `;` starts a
  comment. Neither appears in generated lines. File names go into the map
  with `\x23`/`\x3b` escapes, which `ast.literal_eval` reads back.
- Klipper merges sections, so with the start switch on, the variables of
  print_start.cfg's `PRINT_START` (mesh_every_print, ...) stay and are
  read; only its `gcode` is ours.

## Safety rules

These are enforced by the page (`rules.js`, live) and by the backend
(`safety.py`) before any save or cfg write. A test runs both on about 400
cases, with and without IFS slot materials, and checks that they agree.

The sequence is walked block by block, for each path (first colour
changes / already loaded). For a file this uses its temperatures, its
material and the IFS slots; for the default it uses a range of
temperatures (170/0, 220/60, 300/110 C) and no slot.

| Rule | Refused when |
|---|---|
| home_first | a block that moves comes before Home, or there is no Home |
| hot_extrude | purge, colour change, prime line, custom or the first layer comes without a wait that guarantees the lowest extrusion temperature of what is in the nozzle (see below), or the file's print temperature itself is below it |
| probe_cold | Z check, mesh or a probing soak happens without the nozzle known to be at or below standby (a settle at standby, or a cool wait) |
| probe_first | the prime line, or the print, comes with no Z check or mesh before it |
| bed_soak | the soak comes before the bed has been waited to its print temperature |
| wait_never | a wait can't finish (waiting for more than the set target, or cooling below it) |
| settle | a "settle" wait for a temperature other than the one the block sets |
| limits | the bed above its max_temp, or a nozzle word used on the bed; any value outside its range is refused when the sequence is read |
| check_first | Check the loaded spools or Purge box full check after a block that heats (a Heat block not set to off, the first-colour change) |
| nudge_after_probe | the First-layer Z nudge before any Z check or mesh |
| guard_file | Nozzle guard off in a default sequence (it is for one file) |
| end_lowered | at the end, a block that goes into the purge box (Brush hot, Unload, Shake) before a Retract, lift and park that lowers the bed (lift > 0, or to the bottom) |
| end_hot | at the end, Brush hot or Unload after Heaters off switched the nozzle off |
| swap_temp | the colour change's set temperature below `min_extrude_temp`, or below any of the file's materials |

**Lowest extrusion temperature** (`safety.extrude_mins`,
`rules.js extrudeMins`). It is the highest of:

- Klipper's `min_extrude_temp`;
- the file's material (`MATERIAL_MIN_EXTRUDE`: PLA 180, PETG 210, ABS/ASA
  220, ...), which is the floor;
- for a file's start, the material of the IFS slot in the nozzle at that
  point (`printer.ifs_materials`, `ifslane.start_materials`):
  - the slot loaded now, until the first-colour change;
  - the slot the tool map sends the first tool to, after it.

The colour change itself needs both, since it pushes the new filament
through the old. Examples:

- a PETG slot for a PLA file printed at 205 C is refused ("The print
  temperature (205 C) is below 210 C (PETG's lowest extrusion temperature,
  slot 1)");
- so is a first-colour change at 205 C with PETG in the nozzle.

**Where the slot rule is checked:**

- on `check` and `save` of a file's start, with the slots as they are
  then;
- `verify_all` (every saved sequence, before each cfg write) uses the
  file's material only. The slots change with every spool, and one file
  mapped to another slot today must not block saving others, or a reset
  (rule 7).

**Warnings** (saving is allowed):

- the print starts before the bed is at temperature;
- a custom block is not checked;
- the end leaves a heater on;
- a colour change for a file with no tool;
- a negative First-layer Z nudge (`nudge_down`);
- Cool the bed or Notify while the nozzle is still on (`end_after_off`).

Each rule has a sequence that breaks it in `tests/test_safety.py`
(`NewRules` for v0.3.0's), and `tests/test_rules_js.py` runs the page's
rules on the same cases (every v0.3.0 block at every place).

## Estimator

`estimate.py`. All constants are in `constants.py` and labelled as
estimates; the page says "estimates" next to the numbers. The shipped
defaults were **measured on one AD5X, 2026-12-01** (the maintainer's printer:
the slug log on kiln-host and the factory config).

- **Heaters** follow straight lines at fixed rates: bed 0.5 C/s up, 1
  C/min down; nozzle 3.5 C/s up, 0.6 C/s down, 1.8 C/s with the fan. They
  run in the background, so the bed heats while homing. A wait lasts
  until its heater gets there.
- **Soak** uses ad5x_soak's own `soak_seconds`: the calibration's settle
  time for the nearest temperature, else seconds per degree, capped. Time
  since the bed reached its temperature is subtracted.
- **Probing:** points × samples × 3 s + 1.5 s moves + a tare. A Bed
  mesh (auto) block is a mesh or a centre probe as the Z mode and the
  file's `LEVEL=` say (`service.context` `level`). A centre probe in
  mode auto is estimated as the probe: the mesh it runs instead when the
  bed is more than 0.30 mm off isn't foreseen. The
  adaptive point count comes from the file's `EXCLUDE_OBJECT_DEFINE` area
  (the slug: 3×3, as the log shows).
- **Moves** are distance over speed (Z at the bed speed). **Purge and
  prime line** are length over speed. Filament is reported in mm and in
  grams from the file's density.
- **An IFS swap** is 90 s fixed plus, per round, 9 s pauses, 6 s wipes,
  and push + flush at the flush speed. Rounds are decided by ifs.py's
  colour formula (ported, and tested equal to Kiln's when `KILN_OS` is
  set). It is prime only when the file has a prime tower.
- **End park:** `PARK_END_TIME` (5.5 s: retract, 10 mm down, to the back;
  6 s before v0.2.5) plus the bed travel above or below 10 mm at the
  park's 20 mm/s (`PARK_END_Z_SPEED`, F1200 since v0.2.5). Bed to the
  bottom counts from a typical 30 mm print top
  (`PARK_END_PRINT_TOP`), because the file's height isn't known. The purge
  box adds 1 s (`PARK_END_BOX_EXTRA`: two moves and the slow 9 mm in). These
  come from ad5x.cfg's feed rates, not from a log.
- **v0.3.0 blocks** (not measured; worked out from the macros' moves and
  ifs.py's steps, `constants.py`): shake `SHAKE_APPROACH_TIME` 1.5 s +
  `SHAKE_ROUND_TIME` 0.5 s per round; unload `END_UNLOAD_TIME` 35 s;
  brush `BRUSH_TIME` × passes; cool the bed from the print's bed
  temperature at `BED_COOL_RATE`, at most the minutes. The checks, the
  nudge, light, sound, fan, notify and guard off take no time and aren't
  learned. The prime line uses its set length, speed and flow; off is the
  owed retraction only.
- **Seeded** from the 2026-12-01 slug log: about 1 min heating, 600 s
  soak, 9 points × 3 samples. That log writes Stats once a minute, so the
  times are only good to about a minute.

### Learned times (per printer)

`learn.py`. Other printers learn their own times:

- **Collecting:** the backend reads the mark log when a print
  **completes** (cancelled or failed prints teach nothing) and clears it
  whenever a print ends, unless the next start has begun (`CLEAR=<run>`).
- **Durations:** block i lasted `t[next entry] - t[i]` within the same
  sequence. The start's last block ends at its done mark, not at the end
  sequence.
- **Keys:** block type and parameters, with temperatures rounded to 10 C:
  - `heat|nozzle|settle|140|220` (from, waited for);
  - `soak|time|60|20` (bed, bed at the start);
  - `swap|purge` / `swap|prime`;
  - `probe|adaptive` / `probe|full` / `probe|centre`;
  - `purge_box|30|300`;
  - `park_end` (the default way), `park_end|bottom|xy`,
    `park_end|lift|box`, `park_end|bottom|box` (the mark's `W=`);
  - `home`, `park_box`, `brush`, `prime_line`, ...;
  - v0.3.0: `brush|3` / `brush_end|2` (set passes; auto keeps `brush`),
    `prime_line|on|100|1200` / `prime_line|off|0|0` (set values; all
    auto keeps `prime_line`), `shake|3`, `cool_bed|60|40` (from, to),
    `unload`. A block at its defaults writes the same mark as before, so
    learned times stay.

  Waits of N seconds, custom blocks and heat blocks without a wait aren't
  learned.
- **Median:** a rolling median of the last 15 samples per key. It is used
  once there are **3 or more**; before that the default model is used.
  Each row says `"source": "default"|"learned"` and `"samples"`, and the
  page shows "default" or "learned (n prints)". The estimator builds the
  same key from its own heater model, so "heat from 140 to 220" matches
  what the printer measured.
- **Bounds:** samples above 0 and up to 2 h; at most 100 keys (the least
  recently updated goes first); a hand-edited or broken file is cleaned
  or read as empty. The limits are in `constants.py` (`LEARN_*`).
- **Reset:** "Reset learned times" (`POST .../learned {action: reset}`).
- **Accuracy:** `total_duration` is taken when a mark is executed. Moves
  are queued, so a block made only of moves (park, brush) looks short and
  the next blocking block (a wait, probing) takes the rest. Waits, probing
  and homing block, so they measure well.
- Prints learn only while the plugin's sequences run (a use switch on).
  Colour changes during the print aren't marked yet (later item).

## How a print picks its sequence

`PRINT_START` (with the start switch on), or `KILN_SEQ_PRINT_START` called
from the slicer, looks up `print_stats.filename` in the map. The file's
own entry is used only:

- while printing;
- when its saved size equals `virtual_sdcard.file_size`;
- when its number is in `_KILN_SEQ_FILES.ok`.

Otherwise the default runs, with a console line: "changed since its
sequence was saved" (size) or "is not confirmed unchanged" (not in ok).

**`ok`** is set by Moonraker:
`SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok VALUE=[1,3]`
(numbers only, nothing to quote). It lists the files of Klipper's loaded
map whose fingerprint matches the one saved: SHA-256 over the size, the
first 64 KB and the last 64 KB. It is sent when Klipper is ready and
after every G-code file change, so it is fail-safe: without Moonraker, no
file's own sequence runs.

**At print start** (`job_state` started) the backend checks the file
again (`Service.print_start_check`):

- unchanged: nothing to say;
- changed or missing: a console line and a Moonraker warning ("... was
  changed (re-sliced or replaced) since its own sequence was saved: this
  print uses the default sequence ..."), and `ok` is sent again.

No check runs when no use switch is on, since nothing of the plugin's
runs then.

**Known gap:** "upload and print" of a re-slice with the same size and
name. Moonraker starts the print right after the upload, and the new `ok`
can reach Klipper after the start line. The print-start check still
warns, but that start may have run the file's own sequence. The page's
"older version" flag covers it before printing.

A rename in Moonraker moves the entry. A deleted file keeps its entry,
shown as "file gone".

A saved change runs only after Klipper restarts (Apply, only when idle).
The page compares the store's generation with `printer['gcode_macro
_KILN_SEQ_FILES'].generation` and shows "Restart to apply". A no-restart
variant was considered and is not planned (maintainer, 2026-12-01).

## klippy and kiln-host

The printer side is only `gcode_macro` sections (and, from v0.3.0, one
`delayed_gcode`) and existing commands, so it runs the same on Python
klippy and on kiln-host. There is no Python in Klipper.

Checked:

- **Real klippy:** `tests/emu_klippy_batch.sh` runs it in batch mode with
  the Kiln config (the Rust port's stage-10 oracle tree, which has the
  first v1.2 start). Eight SD prints pass:
  - the default;
  - a file's own sequence (in ok);
  - the first colour changing (through Kiln's `_PRINT_START_TOOL`);
  - a re-sliced file falling back to the default;
  - a file not in ok falling back to the default;
  - live values confirmed (standby 150 in PRINT_START, the list set):
    no fallback line;
  - a live list that doesn't match the variables: the saved values, with
    the line;
  - a file whose start sets the first colour's flush (120): Kiln 1.13's
    `_PRINT_START_TOOL` (added to the case's local.cfg when the tree's
    has no `FLUSH=`) hands `FLUSH=120` to the `IFS_SWAP` stand-in;
  - on a tree with `KILN_Z_MODE` (1.14), `KILN_Z_MODE MODE=auto` before
    the print: the default's Bed mesh block runs `_CHECK_Z_APPLY
    MODE=auto` ("Z before print: auto, centre ... applied"), and the
    default case says "Z before print: mesh of the print area".

  v0.2.3 ran it on the Rust port's tree with Kiln rc5-merge e86aed85
  (`be-19-rc5`: all nine cases and the kiln-host config check pass) and
  on a tree before 1.14 (`be-18-async-late`: the eight cases pass, the
  Z mode case is skipped, the default meshes as before).

  v0.3.0 adds three cases (seq10-seq12): a file's start and end with
  the new blocks (spools checked, purge count, Z nudge, shake, light,
  sound, aux fan skipped without the plugin; brush, unload through a
  stand-in, shake, cool the bed, notify skipped), the slug mistake (slot
  1 magenta PETG for red PLA: stopped at the check), and a Check block
  that maps T0 to slot 3 first. Run on a v1.2.2 tree (v12-next-cat's
  klipper/) and a v1.2.1 tree (tag v1.2.1's klipper/), both with the
  Rust port's oracle tools (2026-12-07): every case and the kiln-host
  config check pass on both (56 checks each; seq11's print stops with
  the check's error, as it should).

  The marks run in every case. A test-only PRINT_END shows 18 entries
  after the start on the already-loaded path and 20 when the first colour
  changes.
- **kiln-host config check:** `kiln-config-check` loads the generated
  macros without error.
- **Print-path guard:**
  kiln-host's print-path allowlist is empty (every
  command has a kiln-host handler).
- **What the marks and the `ok` check use:** `SET_GCODE_VARIABLE` with a
  list literal, `print_stats.total_duration`, list `+`, `not in`,
  `|round`, `printer[name]`; the live values: list indexing, `|length`,
  `|default` on a missing variable, a float compared to an int, nested
  `x if c else y` in parentheses. In kiln-template:
  - list `+` and `not in` are implemented (`kiln-template/src/ops.rs`,
    `parser.rs`);
  - `print_stats.total_duration` has a status port;
  - Kiln's own `_KILN_START_DONE` reads it too.

v0.3.0's helpers also use: `|int(0, 16)`, `**`, `str % tuple`,
`.startswith`, `.strip(chars)`, `.lstrip`, `.split()`, list `.append`,
`|join`, `is not none` (kiln-template: `methods.rs`, `ops.rs`).

Not checked: a G-code run on kiln-host (so neither the live values'
comparisons, the `CLEAR=` branch nor `SAFE_KEY`'s `'\x3b'` string escape
have run there; `kiln-config-check` only loads them).

The other dependencies on kiln-host are the Jinja features used
(`|replace`, `|min`, list literals, `in`, `none`) and `ast.literal_eval`
of `\x23` escapes in a variable.

## Menus

- **Mainsail:** `.theme/navi.json` (Mainsail 2.19 reads title, href,
  target, icon, position).
  - The entry is added when the component starts.
  - It is removed in the component's `close()` when `plugins.cfg` no
    longer enables the plugin (DISABLE_PLUGIN edits plugins.cfg, then
    restarts Moonraker). A reboot keeps it.
  - Your own entries are kept, and a navi.json that isn't a list is never
    touched.
- **Fluidd:** 1.38.1 (the newest release, 2026-11-17) has no custom
  navigation. Its theme folder `.fluidd-theme` only takes a logo and CSS.
  PR fluidd-core/fluidd#1779 (custom sidebar links) was closed without
  merging; #1786 (custom links with reorder) is open and unmerged. So
  Fluidd gets the `KILN_SEQUENCES` macro button, which writes the link in
  the console. No Fluidd patch.

## Kiln side needed

The plugin calls these macros. **Now available:** they are public from
plugin API 1.13 (Kiln OS v1.2.0-rc1, Kiln's `docs/plugin-api.md`, "Print
start helpers"), on Python klippy and kiln-host, with their `_` names
kept as an exception to the naming rule. The parameters below are as the
generated macros use them.

| Macro | Parameters as used | Where the plugin calls it |
|---|---|---|
| `_PRINT_START_WAIT` | `HEATER=extruder\|heater_bed` and one of: nothing (as M109: settle at the target), `MINIMUM=<C>` (bed reach: `{bed - 1}`), `MAXIMUM=<C>` (cool wait). Needs v1.2's `_PRINT_START_HEAT ... MAXIMUM=` under it (ad5x_soak), and a cancel ends the wait | every Heat block with a wait |
| `_PRINT_START_CHECK` | none; raises "Print start cancelled" when `printer.ad5x_soak.cancel` | after homing, each wait, the first colour, the soak, the Z check / mesh |
| `_KILN_START_DONE` | `RESET=1` (start prologue, end sequence); `STEP=mesh` (after a mesh, issue #73) | prologue, `_KILN_SEQ_MESH`, end |
| `_SET_GCODE_OFFSET` | `Z=0` (the base SET_GCODE_OFFSET Kiln renames; no zoffset save) | prologue |
| `_CHECK_Z_APPLY` | none (API 1.13); 1.14: `MODE=auto\|stock` when a Z mode is saved, `FILE=1` when the file's `LEVEL=` overrode it (through `_KILN_SEQ_MESH`, as Kiln's `_PRINT_START_MESH`); plus its variable `drift`, set with `SET_GCODE_VARIABLE MACRO=_CHECK_Z_APPLY VARIABLE=drift VALUE=0` | prologue (drift), Z check, Bed mesh (auto) when it probes the centre |
| `KILN_Z_MODE` (1.14) | not called; `'gcode_macro KILN_Z_MODE' in printer` tells a 1.14 Kiln, and the save variable `kiln_z_mode` is the mode (Kiln's `docs/plugin-api.md`, "Save variables"). The page also reads its `mode`/`source` and `_CHECK_Z_APPLY`'s `apply_drift`, `auto_max` | prologue, `service.z_mode` |
| `_APPLY_Z_OFFSET` | none (`DRIFT=` not used) | after a mesh |
| `_PRINT_START_TOOL` | `CHANNEL=<slot>`, and `FLUSH=<mm>` for a set flush; the first colour's load, replaceable in local.cfg. **Now available:** API 1.13 (Kiln OS v1.2.0-rc1) passes `FLUSH=` on to `IFS_SWAP`, so a set flush keeps a local.cfg version too (used from v0.2.1) | the first-colour block |
| `_RESTORE_Z_OFFSET` (in v1.2.0, v1.2.1) | none; guarded | every end, after the last block |
| `_KILN_MOTION_RESET` (1.18, v1.2.2) | none; guarded | every end, before the first block |
| `_NOZZLE_BRUSH PASSES=` (1.18) | 1-5; ignored before | Brush, Brush (hot) |
| `_SET_GCODE_OFFSET Z_ADJUST=` and `_CHECK_Z_APPLY` `drift` (1.13) | the nudge's mm; the drift is set to drift + mm (Kiln documents setting it to 0) | First-layer Z nudge |
| `IFS_UNLOAD`, `IFS_SWAP TEMP=`, `IFS_MAP_TOOL` | as ifs.py takes them | Unload, colour change temperature, Check (map) |
| `M106 P2 S` (1.15), `SET_LED LED=chamber_led WHITE=`, `M300`, `PLAY_SOUND EVENT=` (1.4) | guarded by their objects | Aux fan, Chamber light, Sound |
| kiln-notify `NOTIFY MSG= [PHOTO=]`, macro pack `KILN_CAMERA_SNAPSHOT` | guarded by `gcode_macro` | Notify |
| `printer["gcode_macro PRINT_START"]` variables | read: `mesh_every_print` (only while no Z mode is saved, or without `KILN_Z_MODE`), `adaptive_mesh` (start prologue); `standby_temp`, `brush_temp`, `retract`, `z_speed`, `z_lift`, `box_z`, `soak_per_degree`, `soak_max`, `soak_mode`, `soak_points` (reading the current sequence; at run time while live and confirmed) | prologue, `current.py`, `service.live_check` |

Already public, used as documented: `_PRINT_STATUS [MSG=]`,
`_PURGE_WIPE`, `_NOZZLE_BRUSH`, `_PRIME_LINE` and its variable `owed`,
`_PURGE_BOX_POS` (`x`, `y`, `dy`; also read by the end park's purge
box way, guarded with `in printer`), `IFS_SWAP CHANNEL= [FLUSH=] [ROUNDS=]
[PURGE=]`, `IFS_MAP_TOOL TOOL= SLOT=`, `BED_SOAK_START BED= FROM=
SECONDS= PER_DEGREE= MAX= MODE= POINTS=`, `BED_SOAK_WAIT`, `NOZZLE_GUARD
ARM=1`, `WEIGHT_TARE`, `printer.ifs` (`tool_map`, `channel`,
`loaded_source`), `printer.ifs_materials`, `printer.kiln_plugins`
(1.20), else `printer.ad5x_plugins` (`ifs_owner`, `enabled`; 1.22
`device`), bambufy-compat's `_NOPOOP_T TOOL=`.

## Design decisions (2026-12-01)

1. **No takeover.** Enabling replaces nothing. The editor opens on the
   printer's current sequence. Each sequence has its own use switch,
   default off.
2. **The helpers become public in API 1.13.** Editing needs 1.13; 1.12
   is read-only with a message. "Kiln side needed" lists the helpers.
3. **Restart to load:** kept, only when idle, and the page says so.
4. **The colour change stays one block** in v0.x. Splitting it is a later
   item.
5. **Fingerprint check at print start:** a changed file runs the default,
   with a console line and a Moonraker warning.
6. **Estimates per printer:** the shipped defaults are measured on one
   AD5X (2026-12-01); each printer learns its own (median of 3 or more
   prints). The page shows default/learned, with a reset button.
7. **Minimum extrusion temperature from the IFS slot's material,** with
   the file's material as the floor, in the editor and the backend.
8. **No forced login:** it works like Mainsail and Fluidd; no auth code.
9. **bambufy-compat wins T0-T3:** while it is enabled the colour change
   switch is refused (backend and page, with the reason) and T0-T3 are
   never generated; enabled later with the switch on, the generator
   leaves them out and the page says why.

## Later items

- Split the colour change into its steps (brush after it, ...). That
  needs template changes inside ifs.cfg's swap.
- Mark and learn the colour changes during the print (the log's 64
  entries would need a separate counter per key).
- Release path: the GitHub repo `djvalic/kiln-sequences` is public
  (v0.2.0) and Kiln v1.2 has the catalog entry; the builder test
  (`tools/test_plugin_repos.sh`) doesn't run this plugin yet.
- `plugin.json` `"hosts": ["klippy", "kiln-host"]` (1.13, ignored by
  older systems) once kiln-host's G-code run is checked.

## Found while checking

- **The first Kiln v1.2 (51370e1b) with `soak_mode: "probe"` probes hot
  after a first-colour change.** The soak's probing comes before the
  standby settle, while the nozzle is still cooling from `brush_temp`.
  `probe_cold` refuses it, so the start switch can't take that start as
  its default. **Fixed on the Kiln side** in Kiln's v1.2 print start (beccd720) (probe mode
  settles the nozzle at standby between `BED_SOAK_START` and
  `BED_SOAK_WAIT`); `current.py` recognises the fix and reads that start
  with the settle, which passes (`tests/test_current.py`,
  `test_v12_probe_soak_flagged`: the old layout stays flagged, the new
  one passes). `tests/fixtures/print_start_v12.cfg` is now beccd720's,
  `print_start_v12_51370e1b.cfg` the old one. Since v0.2.3
  `print_start_v12.cfg` is Kiln rc5's (c3132557, the Z mode) and
  beccd720's is `print_start_v12_beccd720.cfg`, which the default must
  still match on a Kiln without `KILN_Z_MODE`.
- **Review of 90efe79 (macro review), fixed:** a file name with
  `;`, `"` or a trailing `\` broke the dispatcher's warning line, which
  ended the print start instead of falling back (`SAFE_KEY`); a swap with
  nothing to change still owed the purge's retraction, so the prime line
  pushed 3 mm into a full nozzle; a Wait block had no cancel point after
  it. Each has a test that fails without its fix
  (`tests/test_generate.py`, `ReviewFixes`).
