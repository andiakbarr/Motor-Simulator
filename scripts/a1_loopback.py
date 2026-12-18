"""A1 Tests 1, 2 and 4: send test markers on LSL and log their send and receive times.

Sends N markers on an LSL stream 'TestMarkers' at random intervals, receives them back through its own
inlet, and writes a CSV with the send and receive time of every marker (both on the PC's LSL clock).
The CSV columns (seq, send_lsl, recv_lsl) are the ones analyze_a1.py expects.

Output goes to  <this script's folder>\\ets2_lab_versi2_output\\A1 Output\\  unless --outdir says otherwise.
An existing file is never overwritten: a time stamp is added to the new file name instead.

  Test 1 : python a1_loopback.py --n 200 --min 1 --max 3 --out a1_loopback.csv
  Test 2 : python a1_loopback.py --n 200 --min 1 --max 3 --out a1_sent.csv
  Test 4 : python a1_loopback.py --n 360 --min 10 --max 10 --out a1_drift_sent.csv   (60 min, one marker every 10 s)

The script creates the stream, then waits for Enter. Tick 'TestMarkers' in LabRecorder (and start OxySoft
for Tests 2 and 4) and press Start there first, then press Enter in this window.
Ctrl+C stops early and still saves what was sent so far.
"""
import argparse
import csv
import os
import random
import threading
import time
import uuid
from datetime import datetime

from pylsl import StreamInfo, StreamOutlet, StreamInlet, resolve_byprop, local_clock

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUTDIR = os.path.join(SCRIPT_DIR, "ets2_lab_versi2_output", "A1 Output")
SCRIPT_VERSION = "a1_loopback (LSL Simulator build)"

ap = argparse.ArgumentParser(description="A1 marker loopback test")
ap.add_argument("--n", type=int, default=200, help="number of markers to send")
ap.add_argument("--min", type=float, default=1.0, help="shortest gap between markers, s")
ap.add_argument("--max", type=float, default=3.0, help="longest gap between markers, s")
ap.add_argument("--out", default="a1_loopback.csv", help="CSV file name (placed in --outdir unless it is an absolute path)")
ap.add_argument("--outdir", default=DEFAULT_OUTDIR, help="output folder (default: %(default)s)")
ap.add_argument("--name", default="TestMarkers", help="LSL stream name")
ap.add_argument("--wait", type=float, default=5.0, help="seconds to wait for the last markers to arrive")
ap.add_argument("--no-prompt", action="store_true", help="start sending at once, without waiting for Enter")
args = ap.parse_args()

if args.n < 1 or args.min < 0 or args.max < args.min:
    ap.error("need --n >= 1 and 0 <= --min <= --max")

#Output path: relative names go into the A1 output folder; never overwrite an earlier run
os.makedirs(args.outdir, exist_ok=True)
out_path = args.out if os.path.isabs(args.out) else os.path.join(args.outdir, args.out)
if os.path.exists(out_path):
    base, ext = os.path.splitext(out_path)
    out_path = "{}_{}{}".format(base, datetime.now().strftime("%Y%m%d_%H%M%S"), ext or ".csv")

#Outlet with a source_id unique to this run, so the inlet can never pick up a stale TestMarkers stream
source_id = "a1_loopback_" + uuid.uuid4().hex[:8]
info = StreamInfo(args.name, "Markers", 1, 0, "string", source_id)
info.desc().append_child_value("script_version", SCRIPT_VERSION)
outlet = StreamOutlet(info)

found = resolve_byprop("source_id", source_id, timeout=10)
if not found:
    raise SystemExit("Could not resolve our own stream '{}' on the network. Check the firewall / LSL config.".format(args.name))
inlet = StreamInlet(found[0])
inlet.open_stream(timeout=10)

recv = {}                       # seq -> local_clock() at receipt
lock = threading.Lock()
done = threading.Event()

def receiver():
    while not done.is_set():
        sample, _ts = inlet.pull_sample(timeout=0.1)
        if sample is not None:
            t_recv = local_clock()      # receipt time on the local LSL clock (_ts is the SEND time, so not used)
            try:
                seq = int(sample[0])
            except ValueError:
                continue
            with lock:
                recv.setdefault(seq, t_recv)

rx = threading.Thread(target=receiver, daemon=True)
rx.start()

print("")
print("  Stream '{}' is live (source_id {}).".format(args.name, source_id))
print("  Plan   : {} markers, {}-{} s apart (about {:.1f} min)".format(
    args.n, args.min, args.max, args.n * (args.min + args.max) / 2.0 / 60.0))
print("  Output : {}".format(out_path))
print("")
if not args.no_prompt:
    print("  In LabRecorder: Update, tick '{}', press Start (and start OxySoft if this test needs it).".format(args.name))
    try:
        input("  Then press Enter here to start sending... ")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\n  Cancelled before sending. Nothing saved.")

sent = {}
stopped_early = False
try:
    for seq in range(1, args.n + 1):
        t_send = local_clock()
        outlet.push_sample([str(seq)], t_send)
        sent[seq] = t_send
        if seq % 20 == 0 or seq == args.n:
            with lock:
                n_recv = len(recv)
            print("  {} / {} sent, {} received".format(seq, args.n, n_recv))
        if seq < args.n:
            time.sleep(random.uniform(args.min, args.max))
except KeyboardInterrupt:
    stopped_early = True
    print("\n  Stopped early after {} markers. Saving what was sent.".format(len(sent)))

#Wait until every sent marker is back, or --wait seconds pass
deadline = time.time() + args.wait
while time.time() < deadline:
    with lock:
        if all(s in recv for s in sent):
            break
    time.sleep(0.05)
done.set()
rx.join(timeout=1.0)
#close the inlet before the outlet goes away, so liblsl does not log a harmless "transmission broke off" error
inlet.close_stream()
del inlet

with lock:
    recv_copy = dict(recv)

with open(out_path, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["seq", "send_lsl", "recv_lsl"])
    for seq in sorted(sent):
        w.writerow([seq, repr(sent[seq]), repr(recv_copy[seq]) if seq in recv_copy else ""])

n_recv = sum(1 for s in sent if s in recv_copy)
print("")
print("  Saved {} (sent {}, received {})".format(os.path.basename(out_path), len(sent), n_recv))
print("  Folder: {}".format(os.path.dirname(out_path)))
if n_recv < len(sent):
    print("  WARNING: {} marker(s) not received back.".format(len(sent) - n_recv))
if stopped_early:
    print("  NOTE: run stopped early; do not count it as a full A1 run.")
print("  You can now press Stop in LabRecorder.")
print("")
