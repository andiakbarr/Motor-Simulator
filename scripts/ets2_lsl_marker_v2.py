"""ETS2 motorcycle simulator -> LSL marker + telemetry bridge, version 2."""

from __future__ import print_function
import ctypes
import csv
import mmap
import os
import socket
import struct
import sys
import time
from collections import deque, Counter
from datetime import datetime
from pylsl import StreamInfo, StreamOutlet, local_clock

try:
    import msvcrt            # Windows-only, same as the shared-memory tagname below
except ImportError:
    msvcrt = None

SCRIPT_VERSION      = "2.0.7"   # 2.0.1: redraw on M. 2.0.2/2.0.3: optional --feedback (turn result + live turn check); detection unchanged
FEEDBACK            = "--feedback" in sys.argv   # bench tests only (A3): tell the rider whether a turn was counted
feedback_line       = ""
feedback_counts     = {"LEFT": 0, "RIGHT": 0, "MISSED": 0}   # --feedback: turns counted / attempts not counted
feedback_ready_for  = None
fb_stop_seen        = 0       # --feedback brake/stop guide: vehicle_stop markers already shown
fb_stopped_at       = None
fb_go_beeped        = False
FB_WAIT_S           = 3.0     # A3 run03: stay still about 3 s before riding on (protocol), not a detection rule     # window_start_t of the turn whose "criteria met" sound was already played
SHARED_MEMORY_NAME  = "Local\\Ets2TelemetryServer"
POLL_INTERVAL_SEC   = 0.05   # 20 Hz target
DISPLAY_REFRESH_SEC = 0.5
MARKER_LOG_SIZE     = 8
#Speed Threshold
#  NOTE for A3 annotators: a speed_high_enter is suppressed if it comes less than SPEED_COOLDOWN_SEC after the previous speed marker. Put this rule in the written event definition so the video list follows it too.
SPEED_HIGH_KMH      = 50.0
SPEED_COOLDOWN_SEC  = 3.0

#Turn Threshold
TURN_ENTER_DEG_S     = 6.0
TURN_EXIT_DEG_S      = 2.5
MIN_TURN_DURATION_S  = 0.5
MIN_NET_HEADING_DEG  = 60.0
MIN_SPEED_DROP_PCT   = 12.5   # double check: rider must slow down in turns for a turn to count (open item 5)
BASELINE_LOOKBACK_S  = 1.5

#Stop / start (A3 event definition)
STOP_SPEED_KMH   = 1.0    # below this ...
STOP_MIN_DUR_S   = 1.0    # ... for at least this long = vehicle_stop
START_SPEED_KMH  = 2.0    # above this after a stop = vehicle_start

#Brake Thresholds, three autonomous signals, each separately tunable.
#
#  RIG NOTE: the analog brake is currently broken and stood in for by a button, so userBrake / lightsBrake read strictly 0 or 1 and only register at the ONSET of braking (they drop back to 0 while the vehicle is still slowing). Deceleration is therefore the signal that actually tracks a braking event end to end. The pedal thresholds below already follow the document's definition (0.30), which works for both the button (0/1) and a repaired analog lever. When the analog brake is back, consider raising BRAKE_PEDAL_MIN_DUR_S off its one-tick floor.

BRAKE_DECEL_ENABLED    = True
BRAKE_DECEL_ENTER      = 2.0    # m/s^2 of deceleration (accelerationZ, positive = slowing) -- double check against the protocol's braking (open item 5)
BRAKE_DECEL_EXIT       = 1.1    # above coasting/engine-brake background (~1.1 m/s^2) -- double check
BRAKE_DECEL_MIN_DUR_S  = 0.35

BRAKE_PEDAL_ENABLED    = True
USER_BRAKE_ENTER       = 0.30   # document: brake = userBrake >= 0.30 ...
USER_BRAKE_EXIT        = 0.15
BRAKE_PEDAL_MIN_DUR_S  = 0.05   # ... for >= 50 ms (one poll tick)

BRAKE_LIGHT_ENABLED    = True
BRAKE_LIGHT_MIN_DUR_S  = 0.05   # lightsBrake is already a clean game-side on/off flag

#LSL streams
LSL_STREAM_NAME = "ETS2Markers"
LSL_STREAM_TYPE = "Markers"
LSL_SOURCE_ID   = "ets2_markers_001"

LSL_TELEM_NAME      = "ETS2Telemetry"
LSL_TELEM_TYPE      = "Telemetry"
LSL_TELEM_SOURCE_ID = "ets2_telemetry_001"
#channel label, unit. Keep this list short and numeric: the full field set still goes to the telemetry CSV.
TELEM_CHANNELS = [
    ("speed_kmh",       "km/h"),
    ("userSteer",       "fraction"),
    ("userThrottle",    "fraction"),
    ("userBrake",       "fraction"),
    ("userClutch",      "fraction"),
    ("gameSteer",       "fraction"),
    ("gameBrake",       "fraction"),
    ("accelerationX",   "m/s^2"),
    ("accelerationY",   "m/s^2"),
    ("accelerationZ",   "m/s^2"),
    ("rotationX",       "fraction_of_turn"),
    ("yaw_rate_deg_s",  "deg/s"),
    ("coordinateX",     "m"),
    ("coordinateZ",     "m"),
    ("lightsBrake",     "bool"),
    ("engineRpm",       "rpm"),
    ("gear",            "index"),
    ("paused",          "bool"),
    ("shm_updated",     "bool"),
    ("armed",           "bool"),
]

MARKER_SPEED_ENTER = "speed_high_enter"
MARKER_SPEED_EXIT  = "speed_high_exit"

MARKER_TURN_LEFT_START  = "turn_left_start"
MARKER_TURN_LEFT_END    = "turn_left_end"
MARKER_TURN_RIGHT_START = "turn_right_start"
MARKER_TURN_RIGHT_END   = "turn_right_end"

MARKER_BRAKE_DECEL_START = "brake_decel_start"   # from accelerationZ
MARKER_BRAKE_DECEL_END   = "brake_decel_end"
MARKER_BRAKE_PEDAL_START = "brake_pedal_start"   # from userBrake
MARKER_BRAKE_PEDAL_END   = "brake_pedal_end"
MARKER_BRAKE_LIGHT_ON    = "brake_light_on"      # from lightsBrake
MARKER_BRAKE_LIGHT_OFF   = "brake_light_off"

MARKER_VEHICLE_STOP  = "vehicle_stop"
MARKER_VEHICLE_START = "vehicle_start"

MARKER_GAME_PAUSED  = "game_paused"
MARKER_GAME_RESUMED = "game_resumed"

MARKER_MANUAL_SYNC  = "manual_sync"

#OpenBCI GUI marker output (UDP -> the GUI's Marker widget)
#
#  The GUI's LSL support is OUTPUT ONLY, it cannot subscribe to an LSL marker stream. Its Marker widget instead listens for ONE FLOAT PER UDP DATAGRAM on the IP/port set in its own "Receive IP" / "Receive Port" fields, and writes the value into a dedicated Marker Channel column in the GUI's CSV. Confirm the port in the GUI itself, and note OpenBCI's own UDP marker example is known-buggy (GUI issue
#  #1270), so if markers never appear, flip OPENBCI_ENCODING to the other option.
#  The bench procedure records EEG through the GUI's LSL stream into the XDF and does not use this UDP path; it is kept for the GUI's own CSV.
OPENBCI_MARKER_ENABLED = True
OPENBCI_MARKER_IP      = "127.0.0.1"
OPENBCI_MARKER_PORT    = 12350
OPENBCI_ENCODING       = "ascii"

#Numeric codes for the EEG side. LSL still carries the text labels above (Oxysoft reads those); in turn, these are, in effect, the numeric equivalents so both recordings mark the same events. Keep this table with the data, it is the key for the Marker Channel.
MARKER_CODES = {
    MARKER_SPEED_ENTER:        1.0,
    MARKER_SPEED_EXIT:         2.0,
    MARKER_TURN_LEFT_START:   11.0,
    MARKER_TURN_LEFT_END:     12.0,
    MARKER_TURN_RIGHT_START:  13.0,
    MARKER_TURN_RIGHT_END:    14.0,
    MARKER_BRAKE_DECEL_START: 21.0,
    MARKER_BRAKE_DECEL_END:   22.0,
    MARKER_BRAKE_PEDAL_START: 23.0,
    MARKER_BRAKE_PEDAL_END:   24.0,
    MARKER_BRAKE_LIGHT_ON:    25.0,
    MARKER_BRAKE_LIGHT_OFF:   26.0,
    MARKER_VEHICLE_STOP:      31.0,
    MARKER_VEHICLE_START:     32.0,
    MARKER_GAME_PAUSED:       41.0,
    MARKER_GAME_RESUMED:      42.0,
    MARKER_MANUAL_SYNC:       99.0,
}

#Export Data
EXPORT_ALL_FIELDS = True
STEER_DEADZONE    = 0.02    # |userSteer| above this = rider is steering (turn onset)
BRAKE_DEADZONE    = 0.02    # userBrake above this  = rider is braking  (brake onset)
ACTION_LOOKBACK_S = 6.0     # how far back to hunt for the rider action that began an event

_EXPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ets2_lab_versi2_output")
os.makedirs(_EXPORT_DIR, exist_ok=True)

#Arming, the script can be launched early (so Oxysoft/LabRecorder can find the LSL streams) and held in standby. The session clock, the export files and all marker output start only when this key is pressed. The telemetry stream runs from launch. Ctrl+C still stops and saves.
ARM_KEY       = " "          # spacebar
ARM_KEY_NAME  = "SPACE"
SYNC_KEYS     = (b"m", b"M")

STR = 64

class Ets2Telemetry(ctypes.Structure):
    """Byte layout of the ETS2 Telemetry Server shared memory. This is the INPUT
    side (game -> script); it is not an LSL stream."""
    _fields_ = [
        ("time", ctypes.c_uint32), ("paused", ctypes.c_uint32),
        ("plugin_revision", ctypes.c_uint32),
        ("version_major", ctypes.c_uint32), ("version_minor", ctypes.c_uint32),
        ("_pad1", ctypes.c_ubyte), ("trailer_attached", ctypes.c_ubyte),
        ("_pad2", ctypes.c_ubyte), ("_pad3", ctypes.c_ubyte),
        ("speed", ctypes.c_float),
        ("accelerationX", ctypes.c_float), ("accelerationY", ctypes.c_float), ("accelerationZ", ctypes.c_float),
        ("coordinateX", ctypes.c_float), ("coordinateY", ctypes.c_float), ("coordinateZ", ctypes.c_float),
        ("rotationX", ctypes.c_float), ("rotationY", ctypes.c_float), ("rotationZ", ctypes.c_float),
        ("gear", ctypes.c_int32), ("gearsForward", ctypes.c_int32),
        ("gearRanges", ctypes.c_int32), ("gearRangeActive", ctypes.c_int32),
        ("engineRpm", ctypes.c_float), ("engineRpmMax", ctypes.c_float),
        ("fuel", ctypes.c_float), ("fuelCapacity", ctypes.c_float),
        ("fuelRate", ctypes.c_float), ("fuelAvgConsumption", ctypes.c_float),
        ("userSteer", ctypes.c_float), ("userThrottle", ctypes.c_float),
        ("userBrake", ctypes.c_float), ("userClutch", ctypes.c_float),
        ("gameSteer", ctypes.c_float), ("gameThrottle", ctypes.c_float),
        ("gameBrake", ctypes.c_float), ("gameClutch", ctypes.c_float),
        ("truckWeight", ctypes.c_float), ("trailerWeight", ctypes.c_float),
        ("modelOffset", ctypes.c_int32), ("modelLength", ctypes.c_int32),
        ("trailerOffset", ctypes.c_int32), ("trailerLength", ctypes.c_int32),
        ("timeAbsolute", ctypes.c_int32), ("gearsReverse", ctypes.c_int32),
        ("trailerMass", ctypes.c_float),
        ("trailerId", ctypes.c_ubyte * STR), ("trailerName", ctypes.c_ubyte * STR),
        ("jobIncome", ctypes.c_int32), ("jobDeadline", ctypes.c_int32),
        ("jobCitySource", ctypes.c_ubyte * STR), ("jobCityDestination", ctypes.c_ubyte * STR),
        ("jobCompanySource", ctypes.c_ubyte * STR), ("jobCompanyDestination", ctypes.c_ubyte * STR),
        ("retarderBrake", ctypes.c_int32), ("shifterSlot", ctypes.c_int32),
        ("shifterToggle", ctypes.c_int32), ("_pad4", ctypes.c_int32),
        ("cruiseControl", ctypes.c_ubyte), ("wipers", ctypes.c_ubyte),
        ("parkBrake", ctypes.c_ubyte), ("motorBrake", ctypes.c_ubyte),
        ("electricEnabled", ctypes.c_ubyte), ("engineEnabled", ctypes.c_ubyte),
        ("blinkerLeftActive", ctypes.c_ubyte), ("blinkerRightActive", ctypes.c_ubyte),
        ("blinkerLeftOn", ctypes.c_ubyte), ("blinkerRightOn", ctypes.c_ubyte),
        ("lightsParking", ctypes.c_ubyte), ("lightsBeamLow", ctypes.c_ubyte), ("lightsBeamHigh", ctypes.c_ubyte),
        ("lightsAuxFront", ctypes.c_uint32), ("lightsAuxRoof", ctypes.c_uint32),
        ("lightsBeacon", ctypes.c_ubyte), ("lightsBrake", ctypes.c_ubyte), ("lightsReverse", ctypes.c_ubyte),
        ("batteryVoltageWarning", ctypes.c_ubyte), ("airPressureWarning", ctypes.c_ubyte),
        ("airPressureEmergency", ctypes.c_ubyte), ("adblueWarning", ctypes.c_ubyte),
        ("oilPressureWarning", ctypes.c_ubyte), ("waterTemperatureWarning", ctypes.c_ubyte),
        ("airPressure", ctypes.c_float), ("brakeTemperature", ctypes.c_float),
        ("fuelWarning", ctypes.c_int32),
        ("adblue", ctypes.c_float), ("adblueConsumption", ctypes.c_float),
        ("oilPressure", ctypes.c_float), ("oilTemperature", ctypes.c_float),
        ("waterTemperature", ctypes.c_float), ("batteryVoltage", ctypes.c_float),
        ("lightsDashboard", ctypes.c_float),
        ("wearEngine", ctypes.c_float), ("wearTransmission", ctypes.c_float),
        ("wearCabin", ctypes.c_float), ("wearChassis", ctypes.c_float),
        ("wearWheels", ctypes.c_float), ("wearTrailer", ctypes.c_float),
        ("truckOdometer", ctypes.c_float), ("cruiseControlSpeed", ctypes.c_float),
        ("truckMake", ctypes.c_ubyte * STR), ("truckMakeId", ctypes.c_ubyte * STR),
        ("truckModel", ctypes.c_ubyte * STR),
        ("fuelWarningFactor", ctypes.c_float), ("adblueCapacity", ctypes.c_float),
        ("airPressureWarningValue", ctypes.c_float), ("airPressureEmergencyValue", ctypes.c_float),
        ("oilPressureWarningValue", ctypes.c_float), ("waterTemperatureWarningValue", ctypes.c_float),
        ("batteryVoltageWarningValue", ctypes.c_float),
        ("retarderStepCount", ctypes.c_uint32),
        ("cabinPositionX", ctypes.c_float), ("cabinPositionY", ctypes.c_float), ("cabinPositionZ", ctypes.c_float),
        ("headPositionX", ctypes.c_float), ("headPositionY", ctypes.c_float), ("headPositionZ", ctypes.c_float),
        ("hookPositionX", ctypes.c_float), ("hookPositionY", ctypes.c_float), ("hookPositionZ", ctypes.c_float),
        ("shifterType", ctypes.c_ubyte * 16),
        ("localScale", ctypes.c_float), ("nextRestStop", ctypes.c_int32),
        ("trailerCoordinateX", ctypes.c_float), ("trailerCoordinateY", ctypes.c_float), ("trailerCoordinateZ", ctypes.c_float),
        ("trailerRotationX", ctypes.c_float), ("trailerRotationY", ctypes.c_float), ("trailerRotationZ", ctypes.c_float),
        ("displayedGear", ctypes.c_int32),
        ("navigationDistance", ctypes.c_float), ("navigationTime", ctypes.c_float), ("navigationSpeedLimit", ctypes.c_float),
    ]

SIZE = ctypes.sizeof(Ets2Telemetry)

SECTIONS = [
    ("GAME / SESSION", ["paused", "plugin_revision", "version_major", "version_minor",
                         "timeAbsolute", "localScale", "nextRestStop"]),
    ("MOTION", ["speed", "cruiseControl", "cruiseControlSpeed",
                "accelerationX", "accelerationY", "accelerationZ",
                "coordinateX", "coordinateY", "coordinateZ",
                "rotationX", "rotationY", "rotationZ", "truckOdometer"]),
    ("DRIVER INPUT", ["userSteer", "gameSteer", "userThrottle", "gameThrottle",
                       "userBrake", "gameBrake", "userClutch", "gameClutch"]),
    ("TRUCK POSITIONS", ["truckWeight", "cabinPositionX", "cabinPositionY", "cabinPositionZ",
                          "headPositionX", "headPositionY", "headPositionZ",
                          "hookPositionX", "hookPositionY", "hookPositionZ"]),
    ("NAVIGATION", ["navigationDistance", "navigationTime", "navigationSpeedLimit"]),
]

def heading_delta_deg(current_frac, previous_frac):
    diff = current_frac - previous_frac
    diff = (diff + 0.5) % 1.0 - 0.5
    return diff * 360.0

STRING_FIELDS = {"trailerId", "trailerName", "jobCitySource", "jobCityDestination",
                 "jobCompanySource", "jobCompanyDestination", "truckMake", "truckMakeId",
                 "truckModel", "shifterType"}

if EXPORT_ALL_FIELDS:
    EXPORT_FIELDS = [name for name, _ in Ets2Telemetry._fields_ if not name.startswith("_pad")]
else:
    EXPORT_FIELDS = [f for _, fields in SECTIONS for f in fields]

def field_value(t, name):
    v = getattr(t, name)
    if name in STRING_FIELDS:
        return bytes(v).split(b"\0", 1)[0].decode("ascii", errors="replace")
    return v

BOOL_FIELDS = {"paused", "cruiseControl"}

KMH_FIELDS = {"speed", "cruiseControlSpeed", "navigationSpeedLimit"}

def format_field(name, value):
    if name in BOOL_FIELDS:
        return "Yes" if value else "No"
    if name in KMH_FIELDS:
        return "{:.1f} km/h".format(value * 3.6)
    if isinstance(value, float):
        return "{:.3f}".format(value)
    return str(value)

def render_sections(t):
    lines = []
    for title, fields in SECTIONS:
        lines.append("\n== {} ==".format(title))
        for f in fields:
            lines.append("  {:26s}: {}".format(f, format_field(f, getattr(t, f))))
    return "\n".join(lines)

def render_marker_log(marker_log):
    lines = ["\n== RECENT MARKERS =="]
    if not marker_log:
        lines.append("  (none yet)")
    else:
        for ts, label in marker_log:
            lines.append("  [{}]  {}".format(ts, label))
    return "\n".join(lines)

#Console output. ANSI escape codes redraw in place without spawning a process (v1's os.system("cls") could stall the loop by tens of ms).
if os.name == "nt":
    os.system("")            # one-off: switches the Windows 10+ console into ANSI (VT) mode
_screen_cleared = False

def redraw(text):
    global _screen_cleared
    out = []
    if not _screen_cleared:
        out.append("\033[2J")
        _screen_cleared = True
    out.append("\033[H")
    out.append(text.replace("\n", "\033[K\n"))
    out.append("\033[K\033[J")
    sys.stdout.write("".join(out))
    sys.stdout.flush()

#1 ms timer resolution on Windows, so the 50 ms tick is honoured
_timer_period_set = False
if os.name == "nt":
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
        _timer_period_set = True
    except Exception:
        pass


print("")
print("  ets2_lsl_marker v{}".format(SCRIPT_VERSION))
print("  Setting up LSL streams...")
info   = StreamInfo(LSL_STREAM_NAME, LSL_STREAM_TYPE, 1, 0, "string", LSL_SOURCE_ID)
outlet = StreamOutlet(info)

tinfo = StreamInfo(LSL_TELEM_NAME, LSL_TELEM_TYPE, len(TELEM_CHANNELS),
                   1.0 / POLL_INTERVAL_SEC, "float32", LSL_TELEM_SOURCE_ID)
_chns = tinfo.desc().append_child("channels")
for _label, _unit in TELEM_CHANNELS:
    _ch = _chns.append_child("channel")
    _ch.append_child_value("label", _label)
    _ch.append_child_value("unit", _unit)
tinfo.desc().append_child_value("script_version", SCRIPT_VERSION)
telem_outlet = StreamOutlet(tinfo)
print("  LSL streams ready: '{}' (markers), '{}' ({} channels @ {:.0f} Hz).".format(
    LSL_STREAM_NAME, LSL_TELEM_NAME, len(TELEM_CHANNELS), 1.0 / POLL_INTERVAL_SEC))

udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
if OPENBCI_MARKER_ENABLED:
    print("  OpenBCI marker UDP -> {}:{} ({})".format(
        OPENBCI_MARKER_IP, OPENBCI_MARKER_PORT, OPENBCI_ENCODING))
else:
    print("  OpenBCI marker UDP disabled.")

#Read shared memory
def open_shared_memory():
    while True:
        try:
            return mmap.mmap(-1, SIZE, tagname=SHARED_MEMORY_NAME, access=mmap.ACCESS_READ)
        except OSError:
            print("  Waiting for ETS2/ATS + telemetry plugin (shared memory not found yet)...")
            time.sleep(2.0)

print("")
print("  Connecting to shared memory '{}'...".format(SHARED_MEMORY_NAME))
shm = open_shared_memory()
print("  Connected.")
print("")
print("  Thresholds active:")
print("    Speed high   : > {} km/h (cooldown {} s)".format(SPEED_HIGH_KMH, SPEED_COOLDOWN_SEC))
print("    Turn         : yaw >{} deg/s, >={}s, >={} deg net heading, >={}% speed drop".format(
    TURN_ENTER_DEG_S, MIN_TURN_DURATION_S, MIN_NET_HEADING_DEG, MIN_SPEED_DROP_PCT))
print("    Brake decel  : {} (>{} m/s^2, >={}s)".format(
    "on" if BRAKE_DECEL_ENABLED else "OFF", BRAKE_DECEL_ENTER, BRAKE_DECEL_MIN_DUR_S))
print("    Brake pedal  : {} (userBrake >={}, >={}s)".format(
    "on" if BRAKE_PEDAL_ENABLED else "OFF", USER_BRAKE_ENTER, BRAKE_PEDAL_MIN_DUR_S))
print("    Brake light  : {} (lightsBrake flag)".format(
    "on" if BRAKE_LIGHT_ENABLED else "OFF"))
print("    Stop / start : < {} km/h for >= {} s / > {} km/h".format(
    STOP_SPEED_KMH, STOP_MIN_DUR_S, START_SPEED_KMH))
print("  Exporting to:")
print("    {}  (files are created when you arm)".format(_EXPORT_DIR))
print("")
print("  STANDBY -- set up Oxysoft / LabRecorder / OpenBCI now.")
print("  LSL streams '{}' and '{}' are already discoverable.".format(LSL_STREAM_NAME, LSL_TELEM_NAME))
print("  Press {} to start the clock and begin sending markers. M = manual sync. Ctrl+C stops and saves.".format(ARM_KEY_NAME))
print("  " + "-" * 50)

#States monitoring
speed_was_high      = False
last_speed_marker_t = -1e9
last_display_t      = -1e9
marker_log          = deque(maxlen=MARKER_LOG_SIZE)
marker_counter      = Counter()

#Turn window tracking
turn_state         = "STRAIGHT"
prev_rotationX     = None
prev_tick_t        = None
window_start_t     = None
window_start_speed = None
window_net_heading = 0.0
window_min_speed   = None
speed_history      = deque()
steer_history      = deque()
brake_history      = deque()

#Stop / start tracking
vehicle_stopped = True
below_stop_since = None

#Pause tracking
was_paused = False

#Export state, nothing is opened or timed until the session is armed, so the LSL outlets can sit discoverable while the clock waits.
armed             = False
session_start_t   = None     # LSL clock
markers_this_tick = []
marker_count      = 0
row_count         = 0

telemetry_file   = None
telemetry_writer = None
markers_file     = None
markers_writer   = None
TELEMETRY_CSV    = None
MARKERS_CSV      = None

TELEMETRY_COLUMNS = ["elapsed_s", "wall_clock", "lsl_clock"] + EXPORT_FIELDS + \
                    ["speed_kmh", "yaw_rate_deg_s", "turn_state", "vehicle_state",
                     "shm_updated", "markers_this_tick"]
MARKER_COLUMNS = ["marker_label", "marker_code", "elapsed_s_at_push", "wall_clock_at_push",
                  "push_lsl_clock", "lsl_timestamp_sent", "backdated",
                  "true_onset_elapsed_s", "confirm_delay_ms",
                  "action_signal", "action_onset_elapsed_s", "action_onset_to_push_ms",
                  "sample_to_push_ms", "speed_kmh_at_push", "peak_value", "net_heading_deg",
                  "speed_drop_pct", "note"]

def arm_session(now, speed_kmh, paused):
    """Start the clock, open the export files and allow markers to fire. Filenames are stamped at this moment, not at script launch."""
    global armed, session_start_t, TELEMETRY_CSV, MARKERS_CSV
    global telemetry_file, telemetry_writer, markers_file, markers_writer
    global prev_rotationX, prev_tick_t, turn_state, last_speed_marker_t, speed_was_high
    global vehicle_stopped, below_stop_since, was_paused

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    TELEMETRY_CSV = os.path.join(_EXPORT_DIR, "ets2_session_{}_telemetry.csv".format(stamp))
    MARKERS_CSV   = os.path.join(_EXPORT_DIR, "ets2_session_{}_markers.csv".format(stamp))

    telemetry_file = open(TELEMETRY_CSV, "w", newline="")
    telemetry_writer = csv.DictWriter(telemetry_file, fieldnames=TELEMETRY_COLUMNS)
    telemetry_writer.writeheader()

    markers_file = open(MARKERS_CSV, "w", newline="")
    markers_writer = csv.DictWriter(markers_file, fieldnames=MARKER_COLUMNS)
    markers_writer.writeheader()

    #start every detector from a clean slate so a move already in progress at the moment of arming can't produce a half-event
    prev_rotationX = None
    prev_tick_t = None
    turn_state = "STRAIGHT"
    speed_was_high = speed_kmh > SPEED_HIGH_KMH   # already fast at arming: no enter marker until it drops and rises again
    last_speed_marker_t = -1e9
    for det in (brake_decel, brake_pedal, brake_light):
        det.reset()
    #the standstill you arm in counts as already stopped (first departure gives a start, no stop)
    vehicle_stopped = speed_kmh < START_SPEED_KMH
    below_stop_since = None
    was_paused = bool(paused)

    session_start_t = now
    armed = True

def find_action_onset(history, deadzone, before_t):
    """Walk back from before_t while the rider input stays outside the deadzone; return the earliest such time (i.e. when the rider first acted)."""
    onset = None
    for ts, value in reversed(history):
        if ts > before_t:
            continue
        if abs(value) > deadzone:
            onset = ts
        else:
            break
    return onset

def _r(x, nd):
    return round(x, nd) if x is not None else ""

#Send marker. All times are LSL clock (local_clock) seconds.
def send_marker(label, lsl_timestamp=None, onset_t=None, sample_t=None,
                speed_kmh=None, net_heading=None, speed_drop_pct=None,
                peak_value=None, action_signal=None, note=""):
    global marker_count
    if not armed:
        return                      # standby: no LSL markers, no UDP, no log
    push_wall = time.time()
    push_lsl = local_clock()
    if lsl_timestamp is None:
        outlet.push_sample([label], push_lsl)
        sent_lsl = push_lsl
        backdated = "no"
    else:
        outlet.push_sample([label], lsl_timestamp)
        sent_lsl = lsl_timestamp
        backdated = "yes"

    #OpenBCI GUI gets the numeric code over UDP. Fire-and-forget. NOTE: UDP carries no timestamp, so the GUI stamps it on arrival, back-dated markers land LATE on the EEG side by confirm_delay_ms.
    code = MARKER_CODES.get(label)
    if OPENBCI_MARKER_ENABLED and code is not None:
        try:
            if OPENBCI_ENCODING == "float32":
                payload = struct.pack("<f", code)
            else:
                payload = str(code).encode("ascii")
            udp_sock.sendto(payload, (OPENBCI_MARKER_IP, OPENBCI_MARKER_PORT))
        except Exception:
            pass

    #"rider acted" reference: steering for turns, brake input for braking, none for speed/stop
    action_onset = None
    if onset_t is not None and action_signal == "userSteer":
        action_onset = find_action_onset(steer_history, STEER_DEADZONE, onset_t)
    elif onset_t is not None and action_signal == "userBrake":
        action_onset = find_action_onset(brake_history, BRAKE_DEADZONE, onset_t)

    markers_writer.writerow({
        "marker_label": label,
        "marker_code": code if code is not None else "",
        "elapsed_s_at_push": round(push_lsl - session_start_t, 4),
        "wall_clock_at_push": time.strftime("%H:%M:%S", time.localtime(push_wall)),
        "push_lsl_clock": "{:.6f}".format(push_lsl),
        "lsl_timestamp_sent": "{:.6f}".format(sent_lsl),
        "backdated": backdated,
        "true_onset_elapsed_s": _r(onset_t - session_start_t, 4) if onset_t is not None else "",
        "confirm_delay_ms": _r((push_lsl - onset_t) * 1000, 1) if onset_t is not None else "",
        "action_signal": action_signal or "none",
        "action_onset_elapsed_s": _r(action_onset - session_start_t, 4) if action_onset is not None else "",
        "action_onset_to_push_ms": _r((push_lsl - action_onset) * 1000, 1) if action_onset is not None else "",
        "sample_to_push_ms": _r((push_lsl - sample_t) * 1000, 2) if sample_t is not None else "",
        "speed_kmh_at_push": _r(speed_kmh, 2),
        "peak_value": _r(peak_value, 3),
        "net_heading_deg": _r(net_heading, 1),
        "speed_drop_pct": _r(speed_drop_pct, 1),
        "note": note,
    })
    markers_file.flush()

    marker_count += 1
    marker_counter[label] += 1
    markers_this_tick.append(label)
    marker_log.append((time.strftime("%H:%M:%S", time.localtime(push_wall)), label))

def baseline_speed():
    if not speed_history:
        return None
    return sum(s for _, s in speed_history) / len(speed_history)

def open_turn_window(direction, now, speed_kmh):
    global turn_state, window_start_t, window_start_speed
    global window_net_heading, window_min_speed
    turn_state = direction
    window_start_t = now                 # LSL time of the sample that crossed the threshold
    window_start_speed = baseline_speed()
    window_net_heading = 0.0
    window_min_speed = speed_kmh

def close_turn_window(now, speed_kmh):
    global turn_state
    duration = now - window_start_t
    base = window_start_speed if window_start_speed else speed_kmh
    drop_pct = (base - window_min_speed) / base * 100 if base > 0.5 else 0.0

    if (duration >= MIN_TURN_DURATION_S
            and abs(window_net_heading) >= MIN_NET_HEADING_DEG
            and drop_pct >= MIN_SPEED_DROP_PCT):
        start_label = MARKER_TURN_LEFT_START if turn_state == "LEFT" else MARKER_TURN_RIGHT_START
        end_label   = MARKER_TURN_LEFT_END   if turn_state == "LEFT" else MARKER_TURN_RIGHT_END
        send_marker(start_label, lsl_timestamp=window_start_t, onset_t=window_start_t,
                    sample_t=now, speed_kmh=speed_kmh,
                    net_heading=window_net_heading, speed_drop_pct=drop_pct,
                    action_signal="userSteer")
        send_marker(end_label, onset_t=now, sample_t=now, speed_kmh=speed_kmh,
                    net_heading=window_net_heading, speed_drop_pct=drop_pct,
                    action_signal="userSteer")
        turn_feedback(True, duration, drop_pct)
    elif abs(window_net_heading) >= 30.0:
        turn_feedback(False, duration, drop_pct)
    turn_state = "STRAIGHT"

def turn_status_line(now):
    """--feedback only: one console line. During a turn: live check of the three turn criteria. Otherwise the
    result of the last turn. Reads the detector's state; changes nothing in it."""
    global feedback_ready_for
    if turn_state not in ("LEFT", "RIGHT"):
        base = baseline_speed()
        if base and base > 0.5:
            target = base * (1 - MIN_SPEED_DROP_PCT / 100.0)
            hint = "  >> Jalan lurus {:.0f} km/h. Agar belokan tercatat: turunkan ke {:.0f} km/h atau kurang saat belok, putar >= {:.0f} deg".format(
                base, target, MIN_NET_HEADING_DEG)
        else:
            hint = "  >> Motor diam."
        return (feedback_line + "\n" if feedback_line else "") + hint
    side = "KIRI" if turn_state == "LEFT" else "KANAN"
    duration = now - window_start_t
    base = window_start_speed if window_start_speed else 0.0
    drop = (base - window_min_speed) / base * 100 if base > 0.5 else 0.0
    head = abs(window_net_heading)
    ok_h, ok_d, ok_t = head >= MIN_NET_HEADING_DEG, drop >= MIN_SPEED_DROP_PCT, duration >= MIN_TURN_DURATION_S
    mark = lambda ok: "OK" if ok else "--"
    if ok_h and ok_d and ok_t and feedback_ready_for != window_start_t:
        feedback_ready_for = window_start_t
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass
    state = "SUDAH CUKUP, selesaikan belokan" if (ok_h and ok_d and ok_t) else "belum cukup"
    target = base * (1 - MIN_SPEED_DROP_PCT / 100.0) if base > 0.5 else 0.0
    speed_info = "\n  >> Kecepatan: awal {:.0f} km/h, terendah {:.0f} km/h, perlu {:.0f} km/h atau kurang  [{}]".format(
        base, window_min_speed, target, mark(ok_d))
    return "  >> SEDANG BELOK {}: arah {:.0f}/{:.0f} deg [{}]  kecepatan turun {:.0f}/{:.1f}% [{}]  {:.1f}/{:.1f} s [{}]  -> {}".format(
        side, head, MIN_NET_HEADING_DEG, mark(ok_h), drop, MIN_SPEED_DROP_PCT, mark(ok_d),
        duration, MIN_TURN_DURATION_S, mark(ok_t), state) + speed_info

def brake_status_lines(now, speed_kmh):
    """--feedback only: counts of brake/stop/start markers and what to do next in the braking run.
    Reads the detector's state; changes nothing in it."""
    global fb_stop_seen, fb_stopped_at, fb_go_beeped
    counts = "  Tercatat: rem {}  berhenti {}  jalan lagi {}   (target run03: sekitar 20 masing-masing)".format(
        marker_counter["brake_pedal_start"], marker_counter["vehicle_stop"], marker_counter["vehicle_start"])
    if marker_counter["vehicle_stop"] != fb_stop_seen:
        fb_stop_seen = marker_counter["vehicle_stop"]
        fb_stopped_at = now
        fb_go_beeped = False
    if vehicle_stopped:
        if fb_stopped_at is None:
            step = "  >> Motor diam (posisi awal). Silakan jalan."
        else:
            waited = now - fb_stopped_at
            if waited < FB_WAIT_S:
                step = "  >> BERHENTI TERCATAT. TETAP DIAM: {:.1f} / {:.0f} s".format(waited, FB_WAIT_S)
            else:
                step = "  >> BOLEH JALAN LAGI (sudah diam {:.0f} s)".format(waited)
                if not fb_go_beeped:
                    fb_go_beeped = True
                    try:
                        import winsound
                        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                    except Exception:
                        pass
    elif below_stop_since is not None:
        step = "  >> Hampir berhenti, tahan diam... {:.1f} / {:.0f} s".format(now - below_stop_since, STOP_MIN_DUR_S)
    else:
        step = "  >> Jalan {:.0f} km/h. Lalu rem sampai benar-benar berhenti (di bawah {:.0f} km/h).".format(
            speed_kmh, STOP_SPEED_KMH)
    return [counts, step]

def turn_feedback(counted, duration, drop_pct):
    """--feedback only: a sound and a console line saying whether the turn just finished was counted.
    Runs after the decision, so it cannot change what is detected. MessageBeep is asynchronous (no stall)."""
    global feedback_line
    if not FEEDBACK:
        return
    side = "KIRI" if turn_state == "LEFT" else "KANAN"
    if counted:
        feedback_counts[turn_state] += 1
    else:
        feedback_counts["MISSED"] += 1
    if counted:
        feedback_line = "  >> BELOK {} TERCATAT  (arah {:.0f} deg, kecepatan turun {:.0f}%)".format(
            side, abs(window_net_heading), drop_pct)
    else:
        why = []
        if abs(window_net_heading) < MIN_NET_HEADING_DEG:
            why.append("arah {:.0f} < {:.0f} deg".format(abs(window_net_heading), MIN_NET_HEADING_DEG))
        if drop_pct < MIN_SPEED_DROP_PCT:
            why.append("kecepatan turun {:.0f}% < {:.1f}%".format(drop_pct, MIN_SPEED_DROP_PCT))
        if duration < MIN_TURN_DURATION_S:
            why.append("durasi {:.1f} s < {:.1f} s".format(duration, MIN_TURN_DURATION_S))
        feedback_line = "  >> belok {} TIDAK tercatat: {}".format(side, ", ".join(why))
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if counted else winsound.MB_ICONHAND)
    except Exception:
        pass

def update_stop_start(speed_kmh, now):
    """vehicle_stop: speed < STOP_SPEED_KMH continuously for STOP_MIN_DUR_S, back-dated to when it fell below.
    vehicle_start: speed > START_SPEED_KMH after a stop, sent at once (not back-dated)."""
    global vehicle_stopped, below_stop_since
    if vehicle_stopped:
        if speed_kmh > START_SPEED_KMH:
            send_marker(MARKER_VEHICLE_START, onset_t=now, sample_t=now, speed_kmh=speed_kmh)
            vehicle_stopped = False
            below_stop_since = None
        return
    if speed_kmh < STOP_SPEED_KMH:
        if below_stop_since is None:
            below_stop_since = now
        elif now - below_stop_since >= STOP_MIN_DUR_S:
            send_marker(MARKER_VEHICLE_STOP, lsl_timestamp=below_stop_since,
                        onset_t=below_stop_since, sample_t=now, speed_kmh=speed_kmh)
            vehicle_stopped = True
            below_stop_since = None
    else:
        below_stop_since = None

#Brake episode detection
class BrakeEpisode(object):
    """Hysteresis + minimum-duration episode detector for one braking signal.

    Unlike the turn detector, which can't judge a window until it closes, because net heading and speed drop are only known in retrospect, these fire the start marker as soon as the minimum duration is met, back-dated to the true onset. So confirm delay stays around MIN_DUR rather than the whole episode length.

    An episode that never reaches the minimum duration produces no markers at all, which is what filters out single-tick spikes.
    """

    def __init__(self, start_label, end_label, enter, exit_, min_duration,
                 enabled=True, action_signal=None):
        self.start_label = start_label
        self.end_label = end_label
        self.enter = enter
        self.exit = exit_
        self.min_duration = min_duration
        self.enabled = enabled
        self.action_signal = action_signal
        self.count = 0
        self.reset()

    def reset(self):
        self.active = False
        self.confirmed = False
        self.onset_t = None
        self.peak = 0.0

    def abort(self, now, speed_kmh, note):
        """Close the episode early (game paused). A confirmed episode still gets its end marker so every start has an end."""
        if self.active and self.confirmed:
            send_marker(self.end_label, onset_t=now, sample_t=now,
                        speed_kmh=speed_kmh, peak_value=self.peak,
                        action_signal=self.action_signal, note=note)
            self.count += 1
        self.reset()

    def update(self, value, now, speed_kmh):
        if not self.enabled:
            return
        if not self.active:
            if value >= self.enter:
                self.active = True
                self.confirmed = False
                self.onset_t = now       # LSL time of the sample that crossed the threshold
                self.peak = value
            return

        self.peak = max(self.peak, value)

        if not self.confirmed and now - self.onset_t >= self.min_duration:
            send_marker(self.start_label, lsl_timestamp=self.onset_t,
                        onset_t=self.onset_t, sample_t=now,
                        speed_kmh=speed_kmh, peak_value=self.peak,
                        action_signal=self.action_signal)
            self.confirmed = True

        if value < self.exit:
            if self.confirmed:
                send_marker(self.end_label, onset_t=now, sample_t=now,
                            speed_kmh=speed_kmh, peak_value=self.peak,
                            action_signal=self.action_signal)
                self.count += 1
            self.reset()

brake_decel = BrakeEpisode(MARKER_BRAKE_DECEL_START, MARKER_BRAKE_DECEL_END,
                           BRAKE_DECEL_ENTER, BRAKE_DECEL_EXIT, BRAKE_DECEL_MIN_DUR_S,
                           enabled=BRAKE_DECEL_ENABLED, action_signal="userBrake")

brake_pedal = BrakeEpisode(MARKER_BRAKE_PEDAL_START, MARKER_BRAKE_PEDAL_END,
                           USER_BRAKE_ENTER, USER_BRAKE_EXIT, BRAKE_PEDAL_MIN_DUR_S,
                           enabled=BRAKE_PEDAL_ENABLED, action_signal="userBrake")

brake_light = BrakeEpisode(MARKER_BRAKE_LIGHT_ON, MARKER_BRAKE_LIGHT_OFF,
                           0.5, 0.5, BRAKE_LIGHT_MIN_DUR_S,
                           enabled=BRAKE_LIGHT_ENABLED, action_signal="userBrake")

prev_raw = None
next_tick = local_clock()

try:
    while True:
        try:
            shm.seek(0)
            raw = shm.read(SIZE)
            now = local_clock()                  # LSL time of this sample: used for every timestamp below
            t = Ets2Telemetry.from_buffer_copy(raw)
        except (ValueError, OSError):
            print("\n  Lost connection to shared memory, reconnecting...")
            try:
                shm.close()
            except Exception:
                pass
            shm = open_shared_memory()
            prev_raw = None
            next_tick = local_clock()
            continue

        shm_updated = 1 if raw != prev_raw else 0
        prev_raw = raw
        paused = bool(t.paused)
        speed_kmh = t.speed * 3.6
        rotation_x = t.rotationX

        del markers_this_tick[:]

        #Keys, verified every tick so the display keeps refreshing in standby
        sync_requested = False
        if msvcrt is not None:
            while msvcrt.kbhit():
                key = msvcrt.getch()
                if not armed and key in (ARM_KEY.encode("ascii"), b"\r", b"\n"):
                    arm_session(now, speed_kmh, paused)
                elif key in SYNC_KEYS:
                    sync_requested = True

        #History buffers are kept warm even in standby, so baseline speed and the rider-action lookback are usable from the very first armed tick.
        speed_history.append((now, speed_kmh))
        while speed_history and now - speed_history[0][0] > BASELINE_LOOKBACK_S:
            speed_history.popleft()

        steer_history.append((now, t.userSteer))
        while steer_history and now - steer_history[0][0] > ACTION_LOOKBACK_S:
            steer_history.popleft()

        brake_history.append((now, t.userBrake))
        while brake_history and now - brake_history[0][0] > ACTION_LOOKBACK_S:
            brake_history.popleft()

        #Yaw rate (computed in standby too, for the telemetry stream). Frozen while paused so resuming can't produce a spike.
        yaw_rate = 0.0
        step_heading = 0.0
        have_yaw = False
        if paused:
            prev_rotationX = None
        else:
            if prev_rotationX is not None:
                dt = max(now - prev_tick_t, 1e-3)
                step_heading = heading_delta_deg(rotation_x, prev_rotationX)
                yaw_rate = step_heading / dt
                have_yaw = True
            prev_rotationX = rotation_x
            prev_tick_t = now

        #Telemetry stream: every tick, standby included, stamped with the read time
        telem_outlet.push_sample([
            speed_kmh, t.userSteer, t.userThrottle, t.userBrake, t.userClutch,
            t.gameSteer, t.gameBrake,
            t.accelerationX, t.accelerationY, t.accelerationZ,
            rotation_x, yaw_rate, t.coordinateX, t.coordinateZ,
            float(t.lightsBrake), t.engineRpm, float(t.gear),
            float(paused), float(shm_updated), float(armed),
        ], now)

        if not armed:
            #standby: show live telemetry so the rig can be verified; no detection, no markers, no logging, the session clock hasn't started
            if now - last_display_t >= DISPLAY_REFRESH_SEC:
                redraw("\n".join([
                    "  ETS2/ATS -- STANDBY   (v{})".format(SCRIPT_VERSION),
                    "  " + "-" * 50,
                    "  LSL streams '{}' and '{}' are live and discoverable.".format(LSL_STREAM_NAME, LSL_TELEM_NAME),
                    "  Press {} to start the clock and begin markers.  Ctrl+C quits.".format(ARM_KEY_NAME),
                    render_sections(t),
                ]))
                last_display_t = now
        else:
            if sync_requested:
                send_marker(MARKER_MANUAL_SYNC, onset_t=now, sample_t=now, speed_kmh=speed_kmh)

            #Pause transitions
            if paused and not was_paused:
                send_marker(MARKER_GAME_PAUSED, onset_t=now, sample_t=now, speed_kmh=speed_kmh)
                turn_state = "STRAIGHT"                  # an open turn window is dropped, never judged
                for det in (brake_decel, brake_pedal, brake_light):
                    det.abort(now, speed_kmh, note="closed_by_pause")
                below_stop_since = None
            elif not paused and was_paused:
                send_marker(MARKER_GAME_RESUMED, onset_t=now, sample_t=now, speed_kmh=speed_kmh)
            was_paused = paused

            if not paused:
                #Speed threshold
                speed_is_high = speed_kmh > SPEED_HIGH_KMH

                if speed_is_high and not speed_was_high:
                    if now - last_speed_marker_t >= SPEED_COOLDOWN_SEC:
                        send_marker(MARKER_SPEED_ENTER, onset_t=now, sample_t=now,
                                    speed_kmh=speed_kmh)
                        last_speed_marker_t = now

                elif not speed_is_high and speed_was_high:
                    send_marker(MARKER_SPEED_EXIT, onset_t=now, sample_t=now,
                                speed_kmh=speed_kmh)
                    last_speed_marker_t = now

                speed_was_high = speed_is_high

                #Braking, three autonomous signals, all free to overlap with each other and with the speed/turn markers. accelerationZ is positive when slowing.
                brake_decel.update(t.accelerationZ, now, speed_kmh)
                brake_pedal.update(t.userBrake, now, speed_kmh)
                brake_light.update(float(t.lightsBrake), now, speed_kmh)

                #Stop / start
                update_stop_start(speed_kmh, now)

                #Turns
                if have_yaw:
                    if turn_state == "STRAIGHT":
                        if yaw_rate > TURN_ENTER_DEG_S:
                            open_turn_window("LEFT", now, speed_kmh)
                        elif yaw_rate < -TURN_ENTER_DEG_S:
                            open_turn_window("RIGHT", now, speed_kmh)
                    elif turn_state == "LEFT":
                        window_net_heading += step_heading
                        window_min_speed = min(window_min_speed, speed_kmh)
                        if yaw_rate < -TURN_ENTER_DEG_S:
                            close_turn_window(now, speed_kmh)
                            open_turn_window("RIGHT", now, speed_kmh)
                        elif yaw_rate < TURN_EXIT_DEG_S:
                            close_turn_window(now, speed_kmh)
                    elif turn_state == "RIGHT":
                        window_net_heading += step_heading
                        window_min_speed = min(window_min_speed, speed_kmh)
                        if yaw_rate > TURN_ENTER_DEG_S:
                            close_turn_window(now, speed_kmh)
                            open_turn_window("LEFT", now, speed_kmh)
                        elif yaw_rate > -TURN_EXIT_DEG_S:
                            close_turn_window(now, speed_kmh)

            #Export
            row = {"elapsed_s": round(now - session_start_t, 4),
                   "wall_clock": time.strftime("%H:%M:%S"),
                   "lsl_clock": "{:.6f}".format(now)}
            for f in EXPORT_FIELDS:
                row[f] = field_value(t, f)
            row["speed_kmh"] = speed_kmh
            row["yaw_rate_deg_s"] = yaw_rate
            row["turn_state"] = turn_state
            row["vehicle_state"] = "STOPPED" if vehicle_stopped else "MOVING"
            row["shm_updated"] = shm_updated
            row["markers_this_tick"] = "|".join(markers_this_tick)
            telemetry_writer.writerow(row)
            telemetry_file.flush()
            row_count += 1

            #Show (redrawn at once after M, so the manual_sync line appears in a screen recording on the same tick)
            if sync_requested or now - last_display_t >= DISPLAY_REFRESH_SEC:
                redraw("\n".join([
                    "  ETS2/ATS -- RECORDING v{}  (t+{:.0f}s, {} markers{})  M = sync, Ctrl+C = stop and save".format(
                        SCRIPT_VERSION, now - session_start_t, marker_count,
                        ", GAME PAUSED" if paused else ""),
                    "  " + "-" * 50,
                    render_sections(t),
                    render_marker_log(marker_log),
                ] + (["\n== BELOKAN ==",
                       "  Tercatat: kiri {}  kanan {}  total {}   |  tidak tercatat: {}".format(
                           feedback_counts["LEFT"], feedback_counts["RIGHT"],
                           feedback_counts["LEFT"] + feedback_counts["RIGHT"], feedback_counts["MISSED"]),
                       turn_status_line(now),
                       "\n== REM / BERHENTI =="] + brake_status_lines(now, speed_kmh) if FEEDBACK else []) + [
                ]))
                last_display_t = now

        #Deadline-based pacing: the next read is due 50 ms after the previous one was due, whatever this tick cost
        next_tick += POLL_INTERVAL_SEC
        delay = next_tick - local_clock()
        if delay > 0:
            time.sleep(delay)
        elif delay < -POLL_INTERVAL_SEC:
            next_tick = local_clock()        # fell more than a tick behind: resync instead of bursting

except KeyboardInterrupt:
    print("\n\n  Stopped. LSL streams closed.")
finally:
    try:
        shm.close()
    except Exception:
        pass
    udp_sock.close()
    if _timer_period_set:
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass

    if not armed:
        print("")
        print("  Never armed -- no clock started, no markers sent, nothing exported.")
        print("")

if armed:
    telemetry_file.close()
    markers_file.close()

    print("")
    print("  Exported:")
    print("    Telemetry : {}  ({} rows, {} columns)".format(
        TELEMETRY_CSV, row_count, len(TELEMETRY_COLUMNS)))
    print("    Markers   : {}  ({} markers)".format(MARKERS_CSV, marker_count))
    if marker_counter:
        print("  Markers by type:")
        for label in sorted(marker_counter):
            print("    {:20s} {}".format(label, marker_counter[label]))

    try:
        with open(MARKERS_CSV, newline="") as f:
            sent = [r for r in csv.DictReader(f)]
        backdated_delays = [float(r["confirm_delay_ms"]) for r in sent
                            if r["backdated"] == "yes" and r["confirm_delay_ms"]]
        overhead = [float(r["sample_to_push_ms"]) for r in sent if r["sample_to_push_ms"]]
        action_lat = [float(r["action_onset_to_push_ms"]) for r in sent if r["action_onset_to_push_ms"]]
        print("")
        print("  Latency:")
        if backdated_delays:
            print("    confirm delay (back-dated): mean {:.0f} ms   max {:.0f} ms".format(
                sum(backdated_delays) / len(backdated_delays), max(backdated_delays)))
        if action_lat:
            print("    rider action -> push      : mean {:.0f} ms   max {:.0f} ms".format(
                sum(action_lat) / len(action_lat), max(action_lat)))
        if overhead:
            print("    sample -> push            : mean {:.2f} ms  max {:.2f} ms".format(
                sum(overhead) / len(overhead), max(overhead)))
        print("")
    except Exception as e:
        print("  (could not summarise latency: {})".format(e))

    #Telemetry interval check (A3 gap criterion: interval > 100 ms is a gap)
    try:
        with open(TELEMETRY_CSV, newline="") as f:
            ts = [float(r["lsl_clock"]) for r in csv.DictReader(f)]
        if len(ts) > 1:
            iv = [b - a for a, b in zip(ts, ts[1:])]
            gap_time = sum(x for x in iv if x > 2 * POLL_INTERVAL_SEC)
            span = ts[-1] - ts[0]
            print("  Telemetry timing: mean interval {:.1f} ms ({:.1f} Hz), max {:.1f} ms, time in gaps >{:.0f} ms: {:.2f}%".format(
                1000 * sum(iv) / len(iv), len(iv) / span if span > 0 else 0,
                1000 * max(iv), 2000 * POLL_INTERVAL_SEC,
                100 * gap_time / span if span > 0 else 0))
            print("")
    except Exception as e:
        print("  (could not summarise telemetry timing: {})".format(e))
