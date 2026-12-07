#!/bin/bash
# The generated sequences.cfg in real klippy, batch mode, with the Kiln
# config: Kiln OS's batch-mode oracle (tools/edge-oracle.sh of a Kiln OS
# tree that has the v1.2 print start, branch print-start-v12 / the Rust
# port's stage 10) runs klippy natively in a sandbox with the printer's
# config, plus this plugin's generated macros as an overlay (all three use
# switches on). Moonraker isn't there: each case sets _KILN_SEQ_FILES ok
# itself, as Moonraker does when the files' fingerprints match.
# Not a test_*.py: it needs that tree and its cache (docs/plugin-first.md:
# such tests get another name).
#
# usage: tests/emu_klippy_batch.sh KILN_TREE [WORKDIR]
#   KILN_EDGE_CACHE: the tree's oracle cache (default ~/.cache/kiln-edge)
#
# Cases (each an SD print of the stage 10 fixture file, IFS slot 1 loaded):
#   seq01-default   the default sequence (Kiln's, soak 0) through PRINT_START
#   seq02-file      a file with its own sequence (an extra Wait block): the
#                   dispatcher picks it by name, size and ok
#   seq03-change    the first colour changes (T0 -> slot 3); IFS_SWAP is
#                   stood in for (it can't finish in batch mode)
#   seq04-resliced  the file's size differs: the default runs, with the line
#   seq05-unconfirmed  the file with its own sequence, but not in ok
#                   (Moonraker found it changed): the default runs
#   seq06-live      PRINT_START's standby_temp changed to 150 and the list
#                   Moonraker would confirm set (_KILN_SEQ_FILES live): the
#                   start follows the variables (no "saved start values"
#                   line, which every other case shows: no Moonraker there)
#   seq07-live-stale  the same, but the list doesn't match the variables
#                   (the fixture's local.cfg has soak_per_degree 0, the
#                   list 3): the saved values run, with the line
#   seq08-flush     a file whose start sets the first colour's flush (120):
#                   _PRINT_START_TOOL CHANNEL=3 FLUSH=120, through Kiln
#                   1.13's _PRINT_START_TOOL (added in the case's local.cfg
#                   when the tree's has no FLUSH=) to the IFS_SWAP stand-in
#   seq09-zauto     Kiln's Z mode saved as auto (KILN_Z_MODE MODE=auto, a
#                   tree with plugin API 1.14): the default's Bed mesh
#                   block probes the centre through _CHECK_Z_APPLY
#                   MODE=auto ("Z before print: auto" line; skipped on a
#                   tree without KILN_Z_MODE)
#   seq10-blocks    v0.3.0's blocks in a file's own start (Check the loaded
#                   spools passing for its PLA T0 in a PLA slot, Purge box
#                   full check, First-layer Z nudge after the mesh, Shake
#                   out the purge box, light, sound, aux fan) and own end
#                   (Brush hot, Unload, Shake, Heaters off, Cool the bed,
#                   Notify, Sound); IFS_UNLOAD stood in for. Calls into
#                   macros the tree lacks (NOTIFY, the chamber light, the
#                   aux fan) are skipped
#   seq11-spools    the same file with slot 1 set to magenta PETG (the
#                   2026-12-01 slug mistake): the start stops at the check,
#                   before any heater
#   seq12-map       a start whose Check block maps T0 to slot 3 first: the
#                   wrapper's IFS_MAP_TOOL, then the start reads the new map
# Every case also runs the block marks (_KILN_SEQ_MARK, SET_GCODE_VARIABLE
# with a list) during the print, and the first colour is loaded through
# Kiln's _PRINT_START_TOOL; PRINT_END (test only) shows how many the
# start left: 18 on the already-loaded path (start, 16 blocks, done), 20
# when the first colour changes (18 blocks).
# Passes when klippy loads the config, every case exits 0, and the console
# lines show the expected sequence ran.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PLUGIN=$(dirname "$HERE")
TREE=$(cd "${1:?usage: $0 KILN_TREE [WORKDIR]}" && pwd)
W=${2:-$(mktemp -d)}
K=$TREE/tools/edge-oracle/kiln
[ -f "$K/ps/sd/ps_print.gcode" ] || { echo "no stage 10 fixture in $TREE"; exit 2; }
rm -rf "$W/seq" "$W/out"
mkdir -p "$W/seq/sd" "$W/seq/fs"
cp "$K/ps/variables.cfg" "$W/seq/"
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/ps_print.gcode"
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/own seq #1.gcode"
SIZE=$(stat -c %s "$W/seq/sd/own seq #1.gcode")
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/resliced.gcode"
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/zflush.gcode"
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/blocks.gcode"
cp "$K/ps/sd/ps_print.gcode" "$W/seq/sd/mapped.gcode"

# The generated config: soak 0 (no wall-clock wait in batch mode)
python3 - "$PLUGIN" "$W/seq/gen.cfg" "$SIZE" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1] + "/python")
from kiln_sequences_lib import blocks, generate, store
d = store.empty()
d["use"] = {"start": True, "swap": True, "end": True}
d["generation"] = 5
def no_soak(s):
    for b in s["blocks"]:
        if b["type"] == "soak":
            b["params"]["seconds"] = 0
    return s
store.set_default(d, "start", no_soak(blocks.kiln_default("start")))
own = no_soak(blocks.kiln_default("start"))
own["blocks"].insert(3, blocks.block("dwell", status="Own sequence", seconds=1))
store.set_file(d, "own seq #1.gcode", {"size": int(sys.argv[3]),
                                       "fingerprint": "t"}, "start", own)
store.set_file(d, "resliced.gcode", {"size": 1, "fingerprint": "t"},
               "start", own)
flush = no_soak(blocks.kiln_default("start"))
[b for b in flush["blocks"] if b["type"] == "swap"][0]["params"]["flush"] = 120
store.set_file(d, "zflush.gcode", {"size": int(sys.argv[3]),
                                   "fingerprint": "t"}, "start", flush)
# v0.3.0's blocks (seq10, seq11)
B = blocks.block
start = no_soak(blocks.kiln_default("start"))
start["blocks"][0:0] = [B("check_spools", colour="check", tolerance=120),
                        B("purge_full", limit=5000)]
i = [j for j, b in enumerate(start["blocks"]) if b["type"] == "prime_line"][0]
start["blocks"][i:i] = [B("z_nudge", mm=0.04), B("light", brightness=50),
                        B("sound", sound="start"), B("aux_fan", speed=40)]
k = [j for j, b in enumerate(start["blocks"]) if b["type"] == "brush"][0]
start["blocks"].insert(k, B("shake", times=2))
end = blocks.kiln_default("end")
end["blocks"][1:1] = [B("brush_end"), B("unload"), B("shake", times=1)]
end["blocks"] += [B("cool_bed", temp=60, minutes=1, fan="on", beep="on"),
                  B("notify", message="Done", snapshot="yes"),
                  B("sound", sound="complete")]
info = {"size": int(sys.argv[3]), "fingerprint": "t", "tools_used": [0],
        "types": ["PLA"], "colors": ["#FF0000"]}
store.set_file(d, "blocks.gcode", info, "start", start)
store.set_file(d, "blocks.gcode", info, "end", end)
mapped = no_soak(blocks.kiln_default("start"))
mapped["blocks"].insert(0, B("check_spools", colour="ignore", t0=3))
store.set_file(d, "mapped.gcode", info, "start", mapped)
open(sys.argv[2], "w").write(generate.generate(d))
EOF
# Each file's number in the map (Moonraker's ok list holds these): files
# are numbered by name
n_of() {
    python3 -c "import ast,re,sys; t=open(sys.argv[1]).read(); m=ast.literal_eval(re.search(r'^variable_files: (.*)$', t, re.M).group(1)); print(m[sys.argv[2]]['n'])" "$W/seq/gen.cfg" "$1"
}
N_OWN=$(n_of "own seq #1.gcode"); N_FLUSH=$(n_of zflush.gcode)
N_BLOCKS=$(n_of blocks.gcode); N_MAPPED=$(n_of mapped.gcode)
# Test only: PRINT_END first shows how many block marks the start left
# (rendered before it runs: the end's own marks come after)
MARKS='[gcode_macro PRINT_END]
gcode:
  RESPOND MSG="marks {printer['"'"'gcode_macro _KILN_SEQ_MARK'"'"'].log|length} (test)"
  KILN_SEQ_PRINT_END'
{ cat "$K/overlay.cfg"; echo; cat "$W/seq/gen.cfg"; echo
  sed -n '/^\[gcode_macro KILN_SEQUENCES\]/,$p' "$PLUGIN/plugin.cfg" | \
      sed 's/{action_call_remote_method("kiln_sequences_link")}/RESPOND MSG="link (test)"/'
  echo; printf '%s\n' "$MARKS"
} > "$W/seq/overlay.cfg"

fixture() {   # NAME [extra local.cfg text]
    mkdir -p "$W/seq/fs/$1/pd/config"
    sed -n '1,/^\[gcode_macro _PRINT_START_TOOL\]/p' \
        "$K/ps/fs/ps03-change-box/pd/config/local.cfg" | sed '$d' \
        > "$W/seq/fs/$1/pd/config/local.cfg"
    printf '%s\n' "${2:-}" >> "$W/seq/fs/$1/pd/config/local.cfg"
}
case_() {     # NAME FILE CHANNEL [extra cfg] [extra gcode] [ok list]
    fixture "$1" "${4:-}"
    printf 'SET_STEPPER_ENABLE STEPPER=extruder ENABLE=1\nIFS_SET_CHANNEL CHANNEL=%s\n%s\nSET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=ok VALUE=%s\n_KILN_SEQ_FILES\nSDCARD_PRINT_FILE FILENAME="%s"\n' \
        "$3" "${5:-}" "${6:-[$N_OWN,$N_FLUSH]}" "$2" > "$W/seq/$1.gcode"
}
SWAP_STANDIN='[gcode_macro IFS_SWAP]
rename_existing: _SEQ_IFS_SWAP
gcode:
  RESPOND MSG="first colour: slot {params.CHANNEL|int} (test)"
  IFS_SET_CHANNEL CHANNEL={params.CHANNEL|int}'
# Kiln 1.13's _PRINT_START_TOOL (v1.2.0-rc1, klipper/macros/print_start.cfg)
# for a tree whose own doesn't take FLUSH= yet
TOOL_113=$(cat <<'EOT'
[gcode_macro _PRINT_START_TOOL]
gcode:
  {% set flush = params.FLUSH|default('')|string %}
  {% if flush and not flush.replace('.', '', 1).isdigit() %}
    { action_raise_error("_PRINT_START_TOOL: FLUSH=" ~ flush ~ " is not a length in mm") }
  {% endif %}
  IFS_SWAP CHANNEL={params.CHANNEL|int}{(' FLUSH=' ~ flush) if flush else ''}
EOT
)
grep -q 'FLUSH' <(sed -n '/^\[gcode_macro _PRINT_START_TOOL\]/,/^\[/p' \
    "$TREE/klipper/macros/print_start.cfg") && TOOL_113=
FLUSH_STANDIN="[gcode_macro IFS_SWAP]
rename_existing: _SEQ_IFS_SWAP
gcode:
  RESPOND MSG=\"first colour: slot {params.CHANNEL|int} flush {params.FLUSH|default('none')} (test)\"
  IFS_SET_CHANNEL CHANNEL={params.CHANNEL|int}
$TOOL_113"
case_ seq01-default ps_print.gcode 1
case_ seq02-file "own seq #1.gcode" 1
case_ seq03-change ps_print.gcode 1 "$SWAP_STANDIN" "IFS_MAP_TOOL TOOL=0 SLOT=3"
case_ seq04-resliced resliced.gcode 1
case_ seq05-unconfirmed "own seq #1.gcode" 1 "" "" "[]"
case_ seq06-live ps_print.gcode 1 "" 'SET_GCODE_VARIABLE MACRO=PRINT_START VARIABLE=standby_temp VALUE=150
SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=live VALUE=[150,180,3,15,5,5,0,600,0,1]'
case_ seq07-live-stale ps_print.gcode 1 "" 'SET_GCODE_VARIABLE MACRO=PRINT_START VARIABLE=standby_temp VALUE=150
SET_GCODE_VARIABLE MACRO=_KILN_SEQ_FILES VARIABLE=live VALUE=[150,180,3,15,5,5,3,600,0,1]'
case_ seq08-flush zflush.gcode 1 "$FLUSH_STANDIN" "IFS_MAP_TOOL TOOL=0 SLOT=3" "[$N_FLUSH]"
UNLOAD_STANDIN='[gcode_macro IFS_UNLOAD]
rename_existing: _SEQ_IFS_UNLOAD
gcode:
  RESPOND MSG="unload at the end: slot {printer.ifs.channel} (test)"'
case_ seq10-blocks blocks.gcode 1 "$UNLOAD_STANDIN" 'IFS_SET_MATERIAL SLOT=1 TYPE=PLA COLOR=EE1111' "[$N_BLOCKS]"
case_ seq11-spools blocks.gcode 1 "" 'IFS_SET_MATERIAL SLOT=1 TYPE=PETG COLOR=FF00FF' "[$N_BLOCKS]"
case_ seq12-map mapped.gcode 3 "$SWAP_STANDIN" 'IFS_SET_MATERIAL SLOT=3 TYPE=PLA COLOR=FF0000' "[$N_MAPPED]"
ZMODE=
if grep -q '^\[gcode_macro KILN_Z_MODE\]' "$TREE/klipper/ad5x.cfg"; then
    ZMODE=seq09-zauto
    case_ seq09-zauto ps_print.gcode 1 "" "KILN_Z_MODE MODE=auto"
fi

cd "$TREE"
KILN_EDGE_SD=$W/seq/sd tools/edge-oracle.sh -O "$W/seq/overlay.cfg" -o "$W/out" \
    "$W/seq"/seq*.gcode || true
fail=0
want() {      # CASE TEXT [absent]
    local log=$W/out/$1/klippy.log
    if grep -aq -- "$2" "$log"; then
        [ "${3:-}" = absent ] && { echo "FAIL $1: has '$2'"; fail=1; } || echo "ok   $1: '$2'"
    else
        [ "${3:-}" = absent ] && echo "ok   $1: no '$2'" || { echo "FAIL $1: no '$2'"; fail=1; }
    fi
}
for c in seq01-default seq02-file seq03-change seq04-resliced seq05-unconfirmed seq06-live seq07-live-stale seq08-flush seq10-blocks seq12-map $ZMODE; do
    e=$(sed -n 's/^klippy_exit: \([0-9]*\).*/\1/p' "$W/out/$c/manifest.txt")
    [ "$e" = 0 ] && echo "ok   $c: klippy exit 0" || { echo "FAIL $c: klippy exit $e"; fail=1; }
done
# seq11's print ends with the check's error: the batch run exits non-zero
e=$(sed -n 's/^klippy_exit: \([0-9]*\).*/\1/p' "$W/out/seq11-spools/manifest.txt")
[ "$e" != 0 ] && echo "ok   seq11-spools: the print stopped (klippy exit $e)" || { echo "FAIL seq11-spools: the print ran to its end"; fail=1; }
want seq01-default "Kiln Sequences: default start"
want seq01-default "first colour: slot" absent
want seq01-default "marks 18 (test)"
want seq02-file "Kiln Sequences: start for own seq"
want seq02-file "echo: Own sequence"
want seq03-change "first colour: slot 3 (test)"
want seq03-change "marks 20 (test)"
want seq04-resliced "changed since its sequence was saved"
want seq04-resliced "Kiln Sequences: default start"
want seq05-unconfirmed "not confirmed unchanged"
want seq05-unconfirmed "Kiln Sequences: default start"
want seq05-unconfirmed "echo: Own sequence" absent
want seq01-default "echo: Kiln Sequences: the saved start values are used"
want seq06-live "Kiln Sequences: default start"
want seq06-live "echo: Kiln Sequences: the saved start values are used" absent
want seq06-live "marks 18 (test)"
want seq07-live-stale "echo: Kiln Sequences: the saved start values are used"
want seq07-live-stale "marks 18 (test)"
want seq08-flush "Kiln Sequences: start for zflush.gcode"
want seq08-flush "first colour: slot 3 flush 120 (test)"
want seq08-flush "marks 20 (test)"
want seq10-blocks "Kiln Sequences: start for blocks.gcode"
want seq10-blocks "echo: Kiln Sequences: spools checked (1 tool(s))"
want seq10-blocks "echo: Kiln Sequences: purge box about 0 of 5000 mm full"
want seq10-blocks "echo: Kiln Sequences: first layer Z 0.04 mm for this print (not saved)"
want seq10-blocks "echo: Kiln Sequences: no aux fan"
want seq10-blocks "echo: unload at the end: slot 1 (test)"
want seq10-blocks "Kiln Sequences: the bed is at"
want seq10-blocks "echo: Kiln Sequences: no brush at the end" absent
want seq10-blocks "echo: Kiln Sequences: purge box not shaken out" absent
want seq11-spools "the loaded spools don't match this print: T0 wants PLA, slot 1 has PETG"
want seq11-spools "T0 wants colour FF0000, slot 1 has FF00FF"
want seq11-spools "echo: Kiln Sequences: purge box about" absent
want seq11-spools "echo: Homing" absent
want seq11-spools "echo: Heating" absent
want seq12-map "Kiln Sequences: start for mapped.gcode"
want seq12-map "echo: Kiln Sequences: spools checked (1 tool(s))"
want seq12-map "echo: first colour: slot" absent
want seq12-map "echo: First colour: T0 is slot 3, already in the nozzle"
if [ -n "$ZMODE" ]; then
    want seq01-default "echo: Z before print: mesh of the print area"
    want seq09-zauto "Kiln Sequences: default start"
    want seq09-zauto "echo: Z before print: auto, centre"
    want seq09-zauto "echo: Z before print: mesh of the print area" absent
else
    echo "skip seq09-zauto (no KILN_Z_MODE in this tree)"
fi
# kiln-host (the Rust klippy): its config loader on the same macros, when
# the tree has a built kiln-config-check (no G-code run on kiln-host here)
RS=$TREE/rust/target/release/kiln-config-check
if [ -x "$RS" ]; then
    { cat "$W/seq/gen.cfg"; echo; sed -n '/^\[gcode_macro KILN_SEQUENCES\]/,$p' "$PLUGIN/plugin.cfg"; } \
        > "$W/seq/plain.cfg"
    mkdir -p "$W/rs"
    tools/edge-oracle.sh -O "$W/seq/plain.cfg" -o "$W/rs/out" -T "$W/rs/trace.json" -R "$RS" \
        > "$W/rs/log" 2>&1 || true
    if python3 -c "import json,sys; r=json.load(open(sys.argv[1]))['result']; sys.exit(1 if r.get('error') or r.get('not_ported') else 0)" "$W/rs/trace.json" 2>/dev/null; then
        echo "ok   kiln-host config check: loads the generated macros"
    else
        echo "FAIL kiln-host config check (see $W/rs)"; fail=1
    fi
else
    echo "skip kiln-host config check (no $RS)"
fi
[ $fail = 0 ] && echo "emu_klippy_batch: all passed (work dir $W)" || echo "emu_klippy_batch: FAILED (work dir $W)"
exit $fail
