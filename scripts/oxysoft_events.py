"""A1 Tests 2 and 4: turn OxySoft's event list export into the seq,sample CSV that analyze_a1.py oxysoft reads.

OxySoft's event list looks like this (tab separated):

    Events of 'NEW'

    Time (sec)   Created                    Label   Event text
      0.427      Fri Dec 11 14:59:23 2026   A1      6
      1.767      Fri Dec 11 14:59:25 2026   A2      7

'Event text' is the LSL marker that a1_loopback.py sent (its sequence number) -> seq.
'Time (sec)' times the sampling rate -> sample.  The output also keeps time_s and label.

  python oxysoft_events.py --in oxysoft_export.txt --fs 150 --out oxysoft_events.csv
  python oxysoft_events.py --in oxysoft_export.txt --fs 150 --sent a1_sent.csv      (also reports missing markers)

Files are read from / written to  ets2_lab_versi2_output\\A1 Output\\  unless a full path is given.
--fs must be the real OxySoft sampling rate. The script checks that the event times fall on that sample grid
and warns if they do not (a wrong --fs scales every time and breaks the drift result).
"""
import argparse
import csv
import re

import numpy as np

from bench_common import find_input, out_path

ROW = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s+"                      # time (sec)
                 r"(\w{3}\s+\w{3}\s+\d+\s+\d+:\d+:\d+\s+\d{4})\s+"  # created
                 r"(\S+)\s*(.*?)\s*$")                               # label, event text


def parse(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "\t" in line:
                parts = [p.strip() for p in line.rstrip("\r\n").split("\t")]
                try:
                    t = float(parts[0])
                except (ValueError, IndexError):
                    continue
                created = parts[1] if len(parts) > 1 else ""
                label = parts[2] if len(parts) > 2 else ""
                text = parts[3] if len(parts) > 3 else ""
            else:
                m = ROW.match(line)
                if not m:
                    continue
                t, created, label, text = float(m.group(1)), m.group(2), m.group(3), m.group(4)
            rows.append((t, created, label, text))
    if not rows:
        raise SystemExit("No event rows found in {}. Is it OxySoft's event list export?".format(path))
    return rows


def grid_check(times, fs):
    """Largest distance (in samples) of an event time from the fs sample grid, allowing for the 3-decimal rounding."""
    x = np.asarray(times) * fs
    return float(np.max(np.abs(x - np.round(x)))), 0.0005 * fs + 1e-6


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="OxySoft event list -> seq,sample CSV")
    ap.add_argument("--in", dest="inp", required=True, help="OxySoft event list export (.txt)")
    ap.add_argument("--fs", type=float, required=True, help="OxySoft sampling rate (Hz), e.g. 150")
    ap.add_argument("--out", default="oxysoft_events.csv")
    ap.add_argument("--sent", help="optional: a1_sent.csv of the same run, to list which markers are missing")
    a = ap.parse_args()

    src = find_input(a.inp, "A1")
    rows = parse(src)
    times = [r[0] for r in rows]

    worst, tol = grid_check(times, a.fs)
    print("Read {} events from {}".format(len(rows), src))
    if worst > tol:
        print("WARNING: event times are not on a {:g} Hz grid (off by up to {:.2f} samples). Check --fs.".format(a.fs, worst))
        for cand in (10, 25, 50, 100, 150, 200, 250, 300):
            w, t_ = grid_check(times, cand)
            if w <= t_:
                print("         The times do fit {} Hz.".format(cand))
                break
    else:
        print("Event times fit the {:g} Hz sample grid.".format(a.fs))

    path = out_path(a.out, "A1")
    n_seq = 0
    seqs = []
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["seq", "sample", "time_s", "label"])
        for t, _created, label, text in rows:
            try:
                seq = int(float(text))
                n_seq += 1
            except ValueError:
                seq = ""
            seqs.append(seq)
            w.writerow([seq, int(round(t * a.fs)), "{:.3f}".format(t), label])
    print("Saved {} ({} events, {} with a marker number)".format(path, len(rows), n_seq))
    if n_seq < len(rows):
        print("NOTE: some events carry no number in 'Event text'; analyze_a1.py will then match events in order.")

    if a.sent:
        import pandas as pd
        s = pd.read_csv(find_input(a.sent, "A1"))
        got = {x for x in seqs if x != ""}
        missing = [int(q) for q in s["seq"] if int(q) not in got]
        print("Markers sent: {}, found in OxySoft: {}, missing: {}".format(len(s), len(got & set(s["seq"])), len(missing)))
        if missing:
            shown = ", ".join(str(m) for m in missing[:30]) + (" ..." if len(missing) > 30 else "")
            print("  missing seq: {}".format(shown))
            if missing == list(range(1, len(missing) + 1)):
                print("  These are the FIRST markers: the OxySoft recording most likely started after you pressed Enter.")
