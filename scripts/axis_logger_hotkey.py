"""A2: record control readings, one reference level at a time, into  ets2_lab_versi2_output\\A2 Output\\ .

HOTKEY VERSION (axis_logger_hotkey.py, copy of axis_logger.py, 2026-12-14):
Instead of pressing Enter in this window, press a GLOBAL key (default Scroll Lock) while ETS2 stays the active
window, so the game keeps reading the handlebar. One short beep = recording started, two beeps = done.
Choose the key with  --key scrolllock | pause | f9 . Everything else (levels, order, files, columns) is unchanged.
SETTLE CHECK (readings only): after the key, recording waits until the raw axis and the game value have both
stayed within --settle-tol for --settle-window seconds (ETS2 can lag behind a large handlebar move). If that
does not happen within --settle-timeout seconds, nothing is recorded, three beeps sound, and the same setting
is asked again. Turn it off with --no-settle.
GAME CHECK (steer readings only): after recording, the game value must equal --game-sign x raw within --game-tol
(it does not when ETS2 lost window focus and froze its input). If not, or if there is no game value, the row is
NOT saved, three beeps sound, and the same setting is asked again until a good reading is taken.
Every refused attempt (settle or game check) is written to <out>_rejected.csv with its reason: report how many.
Raw is never checked against the reference angle: that is what A2 measures.
To stop: click this window and press Ctrl+C.

READINGS (Part 1 steering, Part 2 levers): the levels are asked in random order, --repeats times each.
Set the control, hold still, press Enter: the script averages the raw joystick axis over --hold seconds and,
if ets2_lsl_marker_v2.py is running, the matching game value from the 'ETS2Telemetry' stream
(userSteer / userThrottle / userBrake) over the same seconds. Rows are APPENDED to --out, so steer,
throttle and brake can be run one after another into the same a2_readings.csv.

SWEEP (Part 1 step 4, steering hysteresis): --sweep asks the levels in order up (-30 .. +30) and then
down (+30 .. -30) and writes direction, reference, raw into a2_sweep.csv.

  python joystick_input.py                                                     (find device / axis numbers)
  python axis_logger.py --control steer    --levels -30,-20,-10,0,10,20,30 --repeats 5 --device 0 --axis 0
  python axis_logger.py --control steer    --levels -30,-20,-10,0,10,20,30 --sweep     --device 0 --axis 0
  python axis_logger.py --control throttle --levels 0,25,50,75,100 --device 1 --axis 1
  python axis_logger.py --control brake    --levels 0,25,50,75,100 --device 1 --axis 2
  python axis_logger.py --control steer    --levels -30,0,30 --simulate         (no hardware, for testing)

Then:  python analyze_a2.py --readings a2_readings.csv --sweep a2_sweep.csv
"""
import argparse
import ctypes
import csv
import os
import random
import sys
import time

from pylsl import StreamInlet, resolve_byprop

from bench_common import out_path
from joystick_input import open_joystick, add_backend_arg

ap = argparse.ArgumentParser(description="A2 control readings logger")
ap.add_argument("--control", required=True, choices=["steer", "throttle", "brake", "clutch"])
ap.add_argument("--levels", required=True, help="comma-separated reference values, e.g. -30,-20,0,20,30")
ap.add_argument("--repeats", type=int, default=5)
ap.add_argument("--hold", type=float, default=5.0, help="seconds to average over (readings)")
ap.add_argument("--sweep", action="store_true", help="hysteresis sweep (up then down) instead of readings")
ap.add_argument("--sweep-hold", type=float, default=1.0, help="seconds to average over (sweep)")
ap.add_argument("--device", type=int, default=0)
ap.add_argument("--axis", type=int, default=0)
ap.add_argument("--out", default=None, help="file in A2 Output (default a2_readings.csv, or a2_sweep.csv with --sweep)")
ap.add_argument("--simulate", action="store_true")
ap.add_argument("--key", default="scrolllock", choices=["scrolllock", "pause", "f9"],
                help="global key that replaces Enter (works while ETS2 is the active window)")
ap.add_argument("--settle-tol", type=float, default=0.005,
                help="readings: recording starts only when raw AND game each move less than this over --settle-window")
ap.add_argument("--settle-window", type=float, default=1.0, help="seconds that must be still before recording")
ap.add_argument("--settle-timeout", type=float, default=10.0,
                help="give up after this many seconds, do not record, and ask for the key again")
ap.add_argument("--no-settle", action="store_true", help="record right after the key, as before")
ap.add_argument("--game-sign", type=float, default=-1.0,
                help="steer: expected game = game-sign x raw (userSteer is counter-clockwise, so -1)")
ap.add_argument("--game-tol", type=float, default=0.08,
                help="steer: largest allowed |game - game-sign x raw| (0.08 is about 7 deg at 180 deg range). "
                     "Set a priori to catch ETS2 losing window focus (frozen input), not small real differences, "
                     "which A2 itself must judge.")
ap.add_argument("--no-game-check", action="store_true", help="do not check that the game follows the handlebar")
ap.add_argument("--live", action="store_true",
                help="steer: show the handlebar angle live (from the raw axis) while waiting for the key. "
                     "NOTE: this is the G29's own sensor, not an external reference; see the _runinfo.txt file")
ap.add_argument("--guide", action="store_true",
                help="steer: show a COARSE position guide (angle rounded to 5 deg, no PAS) while waiting for the key. "
                     "Too coarse to serve as the reference: the final position is set with the external protractor.")
ap.add_argument("--range", type=float, default=180.0, help="G HUB operating range in degrees, for --live (default 180)")
ap.add_argument("--live-tol", type=float, default=0.3, help="--live shows PAS within this many degrees")
ap.add_argument("--live-tol-pct", type=float, default=1.0, help="throttle/brake: --live shows PAS within this many percent of travel")
add_backend_arg(ap)
argv = sys.argv[1:]
for _i, _a in enumerate(argv):                      # allow --levels -30,-20,0 (a leading minus confuses argparse)
    if _a == "--levels" and _i + 1 < len(argv):
        argv[_i:_i + 2] = ["--levels=" + argv[_i + 1]]
        break
args = ap.parse_args(argv)
if args.out is None:
    args.out = "a2_sweep.csv" if args.sweep else "a2_readings.csv"

CHANNEL = {"steer": "userSteer", "throttle": "userThrottle", "brake": "userBrake", "clutch": "userClutch"}[args.control]
levels = [float(x) for x in args.levels.split(",")]

# ------------------------------------------------------------------ inputs
cur = {"ref": 0.0}
if args.simulate:
    span = max(abs(x) for x in levels) or 1.0

    def read_raw():
        return cur["ref"] / span + random.gauss(0, 0.002)
    inlet, chan_idx = None, None
else:
    joy = open_joystick(args.device, args.backend)
    print("Controller: device {} '{}', axis {}".format(args.device, joy.name, args.axis))

    def read_raw():
        return joy.get_axis(args.axis)

    inlet, chan_idx = None, None
    if not args.sweep:
        found = resolve_byprop("name", "ETS2Telemetry", timeout=3)
        if found:
            inlet = StreamInlet(found[0])
            ch = inlet.info().desc().child("channels").child("channel")
            i = 0
            while not ch.empty():
                if ch.child_value("label") == CHANNEL:
                    chan_idx = i
                ch = ch.next_sibling()
                i += 1
            if chan_idx is None:
                print("ETS2Telemetry has no channel '{}': game values will be left empty".format(CHANNEL))
                inlet = None
            else:
                inlet.open_stream(timeout=5)
        else:
            print("No ETS2Telemetry stream found (is ets2_lsl_marker_v2.py running?): game values will be left empty")


def settle():
    """True once raw and game have both been still for --settle-window s; False after --settle-timeout s."""
    if args.simulate or args.no_settle:
        return True
    raws, games = [], []                     # (time, value)
    t0 = time.time()
    while time.time() - t0 < args.settle_timeout:
        now = time.time()
        raws.append((now, read_raw()))
        if inlet is not None:
            chunk, _ = inlet.pull_chunk(timeout=0.0)
            games.extend((now, s[chan_idx]) for s in chunk)
        raws = [(t, v) for t, v in raws if now - t <= args.settle_window]
        games = [(t, v) for t, v in games if now - t <= args.settle_window]
        if now - t0 >= args.settle_window:
            raw_ok = max(v for _, v in raws) - min(v for _, v in raws) < args.settle_tol
            game_ok = inlet is None or (len(games) >= 3 and
                                        max(v for _, v in games) - min(v for _, v in games) < args.settle_tol)
            if raw_ok and game_ok:
                return True
        time.sleep(0.01)
    return False


def game_problem(raw, game):
    """None if the game follows the handlebar; otherwise a short reason. Steer readings only."""
    if args.simulate or args.no_game_check or args.sweep or args.control != "steer":
        return None
    if game is None:
        return "no game value (is ets2_lsl_marker_v2.py running and the game not paused?)"
    expected = args.game_sign * raw
    if abs(game - expected) > args.game_tol:
        return "game {:+.4f} does not follow the handlebar (expected about {:+.4f}; ETS2 lost focus?)".format(
            game, expected)
    return None


def reject(level, rep, attempt, raw, game, reason):
    """Tell the operator, beep three times, and log the refused attempt; nothing goes into the readings file."""
    print("     !! {}.\n     !! NOT saved. Take this setting again ({} {:g}).".format(reason, args.control, level),
          flush=True)
    beep(3)
    new_r = not os.path.exists(rej_path) or os.path.getsize(rej_path) == 0
    with open(rej_path, "a", newline="") as rf:
        rw = csv.writer(rf)
        if new_r:
            rw.writerow(["time", "control", "reference", "repeat", "attempt", "raw", "game", "reason"])
        rw.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), args.control, level, rep, attempt,
                     "" if raw is None else round(raw, 6), "" if game is None else round(game, 6), reason])


def average(secs):
    """Mean raw axis and mean game value over secs seconds."""
    raws, games = [], []
    if inlet is not None:
        inlet.pull_chunk(timeout=0.0, max_samples=100000)      # drop samples from before Enter
    t_end = time.time() + secs
    while time.time() < t_end:
        raws.append(read_raw())
        if args.simulate:
            span = max(abs(x) for x in levels) or 1.0
            games.append(cur["ref"] / span * 0.98 + random.gauss(0, 0.004))
        elif inlet is not None:
            chunk, _ = inlet.pull_chunk(timeout=0.0)
            games.extend(s[chan_idx] for s in chunk)
        time.sleep(0.01)
    raw = sum(raws) / len(raws)
    game = sum(games) / len(games) if games else None
    return raw, game


VK_CODES = {"scrolllock": 0x91, "pause": 0x13, "f9": 0x78}
KEY_LABEL = {"scrolllock": "SCROLL LOCK", "pause": "PAUSE", "f9": "F9"}


def _key_down(vk):
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


def beep(times):
    if args.simulate:
        return
    try:
        import winsound
        for _ in range(times):
            winsound.Beep(1200, 120)
            time.sleep(0.08)
    except Exception:
        pass


def show_guide():
    """One updating line with the angle rounded to 5 deg: enough to get near the target, not to set it."""
    try:
        angle = read_raw() * args.range / 2.0
    except Exception:
        return
    coarse = 5 * round(angle / 5.0)
    line = "     kira-kira {:+4d} deg (dibulatkan 5 deg) | target {:+g} deg | posisi akhir: BACA BUSUR".format(
        int(coarse), cur["ref"])
    print("\r" + line.ljust(78), end="", flush=True)


lever_cal = {}                     # --live for throttle/brake/clutch: raw at released and at fully pressed


def show_live():
    """One updating line: position from the raw axis, the target, and which way to move."""
    try:
        raw = read_raw()
    except Exception:
        return
    if args.control == "steer":
        pos, unit = raw * args.range / 2.0, "deg"
        tol = args.live_tol
    else:
        if not lever_cal:
            return
        pos, unit = (raw - lever_cal["rest"]) / (lever_cal["full"] - lever_cal["rest"]) * 100.0, "%"
        tol = args.live_tol_pct
    diff = cur["ref"] - pos
    if abs(diff) <= tol:
        hint = "  PAS - tahan diam, tekan " + KEY_LABEL[args.key]
    elif args.control == "steer":
        hint = "  putar {:.1f} deg ke KANAN ->".format(diff) if diff > 0 else "  <- putar {:.1f} deg ke KIRI".format(-diff)
    else:
        hint = "  TARIK {:.1f}% lagi".format(diff) if diff > 0 else "  KENDURKAN {:.1f}%".format(-diff)
    line = "     sekarang {:+7.1f} {} | target {:+6.1f} {} |{}".format(pos, unit, cur["ref"], unit, hint)
    print("\r" + line.ljust(78), end="", flush=True)


def live_on():
    if args.control == "steer":
        return args.live or args.guide
    return args.live and bool(lever_cal)


def ask(prompt):
    """Wait for the global key (pressed and released), whichever window is active."""
    if args.simulate:
        return
    vk = VK_CODES[args.key]
    print(prompt.replace("press Enter", "press " + KEY_LABEL[args.key]), flush=True)
    while _key_down(vk):                 # a key still held from the previous step does not count
        time.sleep(0.01)
    last_show = 0.0
    while not _key_down(vk):
        if live_on() and time.time() - last_show >= 0.1:
            last_show = time.time()
            show_live() if args.live else show_guide()
        time.sleep(0.01)
    if live_on():
        print("", flush=True)
    while _key_down(vk):                 # start only after release, so the press itself does not shake the reading
        time.sleep(0.01)
    beep(1)


# ------------------------------------------------------------------ run
path = out_path(args.out, "A2", unique=False)        # append on purpose: one file collects all controls
new = not os.path.exists(path) or os.path.getsize(path) == 0
rej_path = os.path.splitext(path)[0] + "_rejected.csv"
print("Output: {}".format(path))
info_path = os.path.splitext(path)[0] + "_runinfo.txt"
with open(info_path, "a") as inf:
    inf.write("{}  {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(sys.argv)))
    if args.live and args.control == "steer":
        inf.write("  REFERENCE: positions set with the --live display = the G29's own sensor (raw axis x {:g}/2),\n"
                  "  not an external instrument. 'steer raw' results are therefore not an independent accuracy test;\n"
                  "  'steer game' results test whether ETS2 receives the handlebar input faithfully.\n".format(args.range))
    elif args.guide and args.control == "steer":
        inf.write("  REFERENCE: external instrument (protractor / angle finder). A coarse guide (G29 sensor rounded\n"
                  "  to 5 deg, no on-target signal) was shown only to get near each angle; the final position was set\n"
                  "  with the external instrument.\n")
    elif args.live:
        inf.write("  REFERENCE: positions set with the --live display = the controller's own sensor, in percent of the\n"
                  "  travel calibrated at the start (released = 0%, fully pressed = 100%), not an external ruler.\n"
                  "  '{0} raw' results are therefore not an independent accuracy test; '{0} game' results test\n"
                  "  whether ETS2 receives the lever input faithfully.\n".format(args.control))
    else:
        inf.write("  REFERENCE: external instrument (protractor / angle finder / ruler), as recorded in the run log.\n")
if args.live and args.control != "steer" and not args.simulate:
    ask("Calibrate 1/2: leave the {} RELEASED, then press Enter".format(args.control))
    rest, _ = average(1.0)
    ask("Calibrate 2/2: HOLD the {} FULLY pressed, keep holding, then press Enter".format(args.control))
    full, _ = average(1.0)
    beep(2)
    print("  released {:+.4f}   fully pressed {:+.4f}   (you can release it now)".format(rest, full))
    if abs(full - rest) < 0.2:
        raise SystemExit("The axis hardly changed: wrong --device / --axis? Check with cek_axis_pygame.py")
    lever_cal.update(rest=rest, full=full)
    with open(info_path, "a") as inf:
        inf.write("  calibration: released raw {:+.4f}, fully pressed raw {:+.4f}\n".format(rest, full))
if args.live and args.control == "steer":
    print("LIVE display on (G29 sensor, range {:g} deg). Reference note written to {}".format(args.range, info_path))
if not args.sweep and args.control == "steer" and not args.no_game_check:
    print("Game check on: game must equal {:+g} x raw within {:g}. Refused attempts -> {}".format(
        args.game_sign, args.game_tol, rej_path))

with open(path, "a", newline="") as f:
    w = csv.writer(f)
    if args.sweep:
        if new:
            w.writerow(["direction", "reference", "raw"])
        plan = [("up", lv) for lv in sorted(levels)] + [("down", lv) for lv in sorted(levels, reverse=True)]
        print("Sweep slowly; stop at each angle, coming from the direction shown. Do not overshoot and come back.")
        for n, (direction, lv) in enumerate(plan, 1):
            cur["ref"] = lv + (0.3 if direction == "down" else -0.3) * (args.simulate)
            ask("[{}/{}] sweeping {}: stop at {:g}, then press Enter ".format(n, len(plan), direction.upper(), lv))
            raw, _ = average(0.2 if args.simulate else args.sweep_hold)
            w.writerow([direction, lv, round(raw, 6)])
            f.flush()
            beep(2)
    else:
        if new:
            w.writerow(["control", "reference", "repeat", "raw", "game"])
        plan = [(lv, rep) for lv in levels for rep in range(1, args.repeats + 1)]
        random.shuffle(plan)
        print("{} settings in random order. Approach every level from the same direction.".format(len(plan)))
        for n, (lv, rep) in enumerate(plan, 1):
            cur["ref"] = lv
            attempt = 0
            while True:
                attempt += 1
                ask("[{}/{}] Set {} to {:g}, hold still, then press Enter ".format(n, len(plan), args.control, lv))
                if not args.simulate and not args.no_settle:
                    print("     waiting until handlebar and game are still...", flush=True)
                if not settle():
                    reject(lv, rep, attempt, None, None,
                           "not still within {:g} s (game or {} still moving)".format(args.settle_timeout, args.control))
                    continue
                raw, game = average(0.2 if args.simulate else args.hold)
                problem = game_problem(raw, game)
                if problem is None:
                    break
                reject(lv, rep, attempt, raw, game, problem)
            w.writerow([args.control, lv, rep, round(raw, 6), "" if game is None else round(game, 6)])
            f.flush()
            beep(2)
            if not args.simulate:
                print("     raw {:+.4f}   game {}".format(raw, "-" if game is None else "{:+.4f}".format(game)))
print("Saved {}".format(path))
