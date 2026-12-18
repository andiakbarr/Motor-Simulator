"""A1 Test 3: log the physical brake-lever axis (Arduino joystick) on the LSL clock.

Writes a CSV (t_lsl, value 0..1, raw axis) into  ets2_lab_versi2_output\\A1 Output\\  and pushes the lever
value to an LSL stream 'BrakeInput'. Run it next to ets2_lsl_marker_v2.py (SPACE pressed), then pull the
brake lever 50 times at an irregular rhythm, about 2 s apart. Ctrl+C stops and saves.

value is 0 with the lever released and 1 at full pull, WHICHEVER WAY the axis runs: the rest and full
positions are measured first, so an axis that goes 0 -> -1 when pulled is handled the same as -1 -> +1.

  python brake_logger.py                                   (finds the lever itself: rest, then full pull, Enter each)
  python brake_logger.py --device 0 --axis 1 --calibrate   (known axis, measure rest/full)
  python brake_logger.py --device 0 --axis 1 --rest 0 --full -1      (no Enter at all: values from an earlier calibration)
  python brake_logger.py --simulate --duration 20          (no joystick: fake lever pulls, for testing)

Then:  python analyze_a1.py brake --brake brake_input.csv --telemetry ets2_session_..._telemetry.csv
"""
import argparse
import csv
import time

from pylsl import StreamInfo, StreamOutlet, local_clock

from bench_common import out_path
from joystick_input import AXIS_NAMES, add_backend_arg, calibrate_auto, open_joystick

ap = argparse.ArgumentParser(description="A1 Test 3 brake lever logger")
ap.add_argument("--device", type=int, help="controller number (python joystick_input.py lists them); "
                                           "leave out to find the lever automatically")
ap.add_argument("--axis", type=int, help="axis number 0..5 = X,Y,Z,R,U,V; leave out to find it automatically")
ap.add_argument("--rest", type=float, help="axis value with the lever released (-1..1)")
ap.add_argument("--full", type=float, help="axis value at full pull (-1..1)")
ap.add_argument("--min", type=float, dest="rest", help=argparse.SUPPRESS)     # old names, same meaning
ap.add_argument("--max", type=float, dest="full", help=argparse.SUPPRESS)
ap.add_argument("--calibrate", action="store_true", help="measure --rest and --full now")
ap.add_argument("--rate", type=float, default=200.0, help="samples per second")
ap.add_argument("--out", default="brake_input.csv", help="file name inside A1 Output (or an absolute path)")
ap.add_argument("--duration", type=float, default=0.0, help="stop after this many seconds (0 = until Ctrl+C)")
ap.add_argument("--simulate", action="store_true")
add_backend_arg(ap)
args = ap.parse_args()


def mean_axis(read, secs=1.0):
    vals, t_end = [], time.time() + secs
    while time.time() < t_end:
        vals.append(read())
        time.sleep(0.01)
    return sum(vals) / len(vals)


if args.simulate:
    t_start = time.time()
    rest = 0.0 if args.rest is None else args.rest
    full = -1.0 if args.full is None else args.full      # simulate an axis that runs 0 -> -1, like the rig

    def read_axis():
        ph = (time.time() - t_start) % 2.0              # a pull every 2 s: 0.4 s ramp, 0.5 s hold, 0.2 s release
        v = 0.0
        if 0.2 <= ph < 0.6:
            v = (ph - 0.2) / 0.4
        elif 0.6 <= ph < 1.1:
            v = 1.0
        elif 1.1 <= ph < 1.3:
            v = 1.0 - (ph - 1.1) / 0.2
        return rest + v * (full - rest)
    dev_name, device, axis = "simulated lever", -1, -1
else:
    device, axis = args.device, args.axis
    rest, full = args.rest, args.full
    found = False
    if device is None or axis is None:
        # find the lever: the axis that moves most between rest and full pull (this also measures rest/full)
        device, axis, rest, full = calibrate_auto(args.backend, "brake lever")
        found = True
    joy = open_joystick(device, args.backend)
    dev_name = joy.name

    def read_axis():
        return joy.get_axis(axis)

    if not found and (args.calibrate or rest is None or full is None):
        input("Calibrate device {} axis {}: leave the brake lever at REST, then press Enter ".format(device, axis))
        rest = mean_axis(read_axis)
        input("Now HOLD the brake lever at FULL PULL, keep holding, and press Enter ")
        full = mean_axis(read_axis)
        print("  You can let go now.")

if abs(full - rest) < 0.1:
    raise SystemExit("Rest ({:+.3f}) and full ({:+.3f}) are (almost) the same: this axis does not follow the lever.\n"
                     "  Run  python brake_logger.py  without --device/--axis to find the right one,\n"
                     "  or  python joystick_input.py  to watch all axes.".format(rest, full))

axis_name = AXIS_NAMES[axis] if 0 <= axis < len(AXIS_NAMES) and args.backend == "winmm" else str(axis)
print("Lever: device {} '{}', axis {} ({}). Released = {:+.3f}, full pull = {:+.3f}{}".format(
    device, dev_name, axis, axis_name, rest, full, "  (axis runs backwards: handled)" if full < rest else ""))
if not args.simulate:
    print("Re-use without Enter next time:  python brake_logger.py --device {} --axis {} --rest {:.3f} --full {:.3f}".format(
        device, axis, rest, full))

path = out_path(args.out, "A1")
info = StreamInfo("BrakeInput", "Brake", 1, args.rate, "float32", "brake_input_001")
d = info.desc()
d.append_child_value("device", str(dev_name))
d.append_child_value("device_index", str(device))
d.append_child_value("axis", str(axis))
d.append_child_value("rest_value", "{:.5f}".format(rest))
d.append_child_value("full_value", "{:.5f}".format(full))
outlet = StreamOutlet(info)

span = full - rest
period = 1.0 / args.rate
n = 0
n_pulled = 0
v_max = 0.0
print("Output: {}".format(path))
print("Recording. Switch to the game and pull the lever about 50 times, ~2 s apart. Ctrl+C here to stop and save.")
with open(path, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t_lsl", "value", "raw"])
    t_begin = local_clock()
    next_t = t_begin
    try:
        while True:
            ts = local_clock()
            raw = read_axis()
            v = min(1.0, max(-1.0, 2.0 * (raw - rest) / span - 1.0))
            outlet.push_sample([v], ts)
            w.writerow(["{:.6f}".format(ts), round(v, 5), round(raw, 5)])
            n += 1
            n_pulled += v >= -0.40
            v_max = max(v_max, v)
            if n % int(args.rate) == 0:
                f.flush()
            if args.duration and ts - t_begin >= args.duration:
                break
            next_t += period
            dly = next_t - local_clock()
            if dly > 0:
                time.sleep(dly)
            else:
                next_t = local_clock()      # overran: resync instead of bursting
    except KeyboardInterrupt:
        pass

print("\nSaved {} ({} samples)".format(path, n))
if n:
    share = n_pulled / float(n)
    print("  lever above -0.40 (i.e. game-scale 0.30) for {:.0f}% of the time, highest value {:.2f}".format(share * 100, v_max))
    if v_max < -0.40:
        print("  WARNING: the lever never reached -0.40 (game-scale 0.30). Wrong axis, or rest/full mixed up?")
    elif share > 0.5:
        print("  WARNING: the lever reads 'pulled' most of the time. Rest and full are probably swapped:"
              " calibrate again (lever untouched at the first Enter).")
