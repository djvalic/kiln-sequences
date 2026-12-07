# kiln-sequences: every number the time and filament estimates use, in one
# place. They are ESTIMATES, the shipped defaults: measured on one AD5X,
# 2026-12-01 (the maintainer's printer, on Kiln OS). Source: that printer's
# klippy.log of the slug print on kiln-host (bed 55 C and nozzle 220 C
# reached within a minute of the start, "Bed heat soak: 600 s", a 9-point
# adaptive mesh with 3 samples per point, an IFS swap "flush volume 208, 1
# rounds of 90 mm") and the factory config (ad5x.cfg, ifs.cfg,
# prime_line.cfg). That log writes a Stats line once a minute, so the
# measured times are only good to about a minute.
#
# Every other printer learns its own times (learn.py): the generated macros
# mark each block, the backend keeps a rolling median per block type and
# parameters from completed prints and uses it from LEARN_MIN_SAMPLES prints
# on; until then these defaults are used. The page says "default" or
# "learned (n prints)" next to each block, and "estimates" next to every
# number. Change the defaults here; nothing else holds a copy.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

# --- Heaters (degrees C per second, linear) ------------------------------
# Heating slows near the target in reality; a straight line is close enough
# for a start sequence and keeps the model easy to read.
BED_HEAT_RATE = 0.5          # 25 -> 55 C in about a minute
BED_COOL_RATE = 1.0 / 60.    # "this heavy bed loses about 1 C a minute"
NOZZLE_HEAT_RATE = 3.5       # 25 -> 220 C in under a minute
NOZZLE_COOL_RATE = 0.6       # no fan
NOZZLE_COOL_RATE_FAN = 1.8   # part fan at full speed
AMBIENT = 25.0               # a cold printer
# A wait that "settles" (M109-like, within 1 C both ways) needs this long
# after the line reaches the target
SETTLE_EXTRA = 5.0

# --- Bed heat soak (ad5x_soak.py soak_seconds, the same rule) ------------
SOAK_HOT = 5.0               # a bed within 5 C of its target gets none
SOAK_PER_DEGREE = 3.0        # without a calibration (print_start.cfg)
SOAK_MAX = 600.0

# --- Moves ---------------------------------------------------------------
HOME_TIME = 25.0             # G28 on the AD5X: Z to the bottom switch, X, Y
HOME_Z = 220.0               # where homing leaves Z (bed at the bottom)
LIFT_TIME = 1.0              # off the bottom switch first (5 mm at 15 mm/s)
XY_SPEED = 200.0             # mm/s, travel in the start macros (F12000)
BOX_IN_SPEED = 50.0          # mm/s into the box (F3000)
BRUSH_TIME = 4.0             # _NOZZLE_BRUSH: 10 short moves
WIPE_TIME = 2.0              # _PURGE_WIPE
BOX_X = 52.5                 # the purge box (plus the printer's offset)
BOX_Y = 229.0
BOX_OUT_Y = 220.0

# --- Probing -------------------------------------------------------------
PROBE_SAMPLE_TIME = 3.0      # one touch: down at 5 mm/s, retract
PROBE_MOVE_TIME = 1.5        # to the next point at 300 mm/s, Z up and down
TARE_TIME = 2.0              # WEIGHT_TARE before a probe or a mesh
PROBE_SAMPLES = 3            # [probe] samples
MESH_FULL_POINTS = 25        # [bed_mesh] probe_count 5, 5
MESH_ADAPTIVE_MIN_AXIS = 3   # Klipper's adaptive mesh: at least 3 per axis
MESH_ADAPTIVE_POINTS = 9     # objects unknown (no file): 3 x 3
BED_SIZE = 215.0             # mesh_max

# --- Extrusion -----------------------------------------------------------
FILAMENT_DIAMETER = 1.75
PURGE_SPEED = 300.0          # mm/min, the box purge's default
PRIME_LINE_LENGTH = 60.0     # prime_line.cfg defaults
PRIME_LINE_SPEED = 600.0     # mm/min
PRIME_LINE_PRIME = 8.0       # mm in place
PRIME_LINE_PRIME_SPEED = 150.0
PRIME_LINE_HEIGHT = 0.3
PRIME_LINE_WIDTH_FACTOR = 2.5    # width = 2.5 x nozzle
PRIME_LINE_WIPE_TIME = 2.0
NOZZLE_SIZE = 0.4            # [extruder] nozzle_diameter unless known

# --- IFS swap (ifs.cfg, ifs.py) ------------------------------------------
SWAP_FIXED_TIME = 90.0       # select, cut, unload 60 mm, retract 70 mm,
                             # load up to the toolhead, back to the print
SWAP_ROUND_PAUSES = 9.0      # purge_gcode's three 3 s pauses
SWAP_ROUND_WIPES = 6.0       # its wipes on the box edge
SWAP_PUSH = 90.0             # push_length: through the hotend, each round
SWAP_FLUSH = 90.0            # flush_length (stock), unless IFS_SET_FLUSH
SWAP_FLUSH_SPEED = 300.0     # mm/min
SWAP_PRIME = 40.0            # a swap that only primes (slicer purges)
SWAP_ROUNDS_THRESHOLD = 400  # purge_volume_threshold: 2 rounds above it

# --- v0.3.0 blocks: NOT measured yet ------------------------------------
# Worked out from the moves the macros make and ifs.py's steps, not from a
# log; learned times (learn.py) replace them after LEARN_MIN_SAMPLES prints.
# Shake out the purge box: 9 mm into the box at 50 mm/s and out at
# 200 mm/s is about 0.25 s of travel; with the stops between moves about
# half a second a round
SHAKE_ROUND_TIME = 0.5
SHAKE_APPROACH_TIME = 1.5    # to the box's front and X from anywhere
# Unload at the end (IFS_UNLOAD while hot: lift, cut at the front, to the
# box, unload 60 mm and retract 70 mm into the IFS, back): the swap's
# unload half, about a third of SWAP_FIXED_TIME
END_UNLOAD_TIME = 35.0
# Brush at the end: BRUSH_TIME per pass (Kiln's own number of passes is 1
# unless its material_passes says otherwise)
# Bed cooling for part removal: BED_COOL_RATE with the part fan on as
# well (it blows on the plate, not the bed's underside: not counted)
COOL_BED_FROM = 60.0         # the bed when the print ends, if not known
# The purge box's count (Purge box full check) adds each print's purge at
# the box: the start's Purge at the box blocks and the first colour's and
# every colour change's purge (swap_cost); the prime line goes on the bed

# --- Print end -----------------------------------------------------------
PARK_END_TIME = 5.5          # retract, 10 mm down, to the back (0.5 s
                             # less since v0.2.5: the bed at 20 mm/s)
PARK_END_LIFT = 10.0         # the bed travel PARK_END_TIME includes
PARK_END_Z_SPEED = 20.0      # mm/s, the park's bed move (F1200: stepper_z
                             # homing_speed; max_z_accel 500 reaches it in
                             # 0.4 mm, so no ramp is counted)
# Bed to the bottom (park_end lower: to_bottom): the print's top isn't
# known, so a typical one; from it to 1 mm short of the bottom switch
# (HOME_Z): about 189 mm at 20 mm/s, some 9.5 s instead of 0.5
PARK_END_PRINT_TOP = 30.0
PARK_END_BOX_EXTRA = 1.0     # into the purge box: X, Y 220 + dy, then 9 mm
                             # at 50 mm/s (F3000) and an M400 (ad5x.cfg
                             # _PURGE_BOX), instead of one move

# --- Material ------------------------------------------------------------
# Lowest nozzle temperature at which a material may be pushed through the
# nozzle (purge, prime line, swap). Klipper's min_extrude_temp (170 on the
# AD5X) applies on top. Conservative values below the usual print range.
# The safety rule takes the highest of: min_extrude_temp, the file's
# material (the floor) and the material of the IFS slot that is in the
# nozzle at that point (printer.ifs_materials; safety.py, rules.js).
MATERIAL_MIN_EXTRUDE = {
    "PLA": 180, "PETG": 210, "ABS": 220, "ASA": 220, "TPU": 200,
    "PA": 240, "PC": 250, "PVA": 180, "HIPS": 220, "PET": 210,
}
DENSITY = {
    "PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "ASA": 1.07, "TPU": 1.21,
    "PA": 1.14, "PC": 1.20, "PVA": 1.19, "HIPS": 1.04, "PET": 1.27,
}
DEFAULT_DENSITY = 1.24

# --- Learned times (learn.py) ----------------------------------------------
# Not estimates of the printer but the bounds of what the plugin keeps:
# a learned value replaces the default from this many completed prints on
LEARN_MIN_SAMPLES = 3
# the rolling median is over the last this many samples of one block key
LEARN_WINDOW = 15
# at most this many keys; the least recently updated goes first
LEARN_MAX_KEYS = 100
# a block that took longer than this (or no time at all) is not a sample
LEARN_MAX_SECONDS = 7200.0
# temperatures in a key are rounded to this many degrees (heat from 140 to
# 220 C and from 143 to 218 C are the same key)
LEARN_TEMP_STEP = 10
