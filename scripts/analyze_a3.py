"""A3 analysis: telemetry fidelity. Reports go to  ets2_lab_versi2_output\\A3 Output\\results\\ .

Before a run, make the two empty sheets for the video annotation (in A3 Output\\):
  python analyze_a3.py --make-templates A3_run01

After the run:
  python analyze_a3.py --telemetry ets2_session_..._telemetry.csv --markers ets2_session_..._markers.csv ^
         --speed-readings A3_run01_speed_readings.csv --events A3_run01_video_events.csv --sync-video-s 12.4 --out A3_run01

Input files are looked up as given, then in A3 Output\\, then in ets2_lab_versi2_output\\ (the session CSVs).

speed_readings csv columns:  video_s, screen_kmh      (speed read off the screen recording every 15 s)
video_events csv columns:    video_s, event            event is one of: brake, turn_left, turn_right, speed_high, stop, start
--sync-video-s : the video time (seconds) at which you pressed M (the 'manual_sync' marker). Leave it out if the
                 video times are already script times.
--brake-marker : which script marker counts as 'brake' (default brake_pedal_start; or brake_light_on, brake_decel_start)
"""
import argparse
import os

import numpy as np
import pandas as pd

from bench_common import CRITERIA as C, Report, find_input, out_path

EVENT_TO_MARKER = {"turn_left": "turn_left_start", "turn_right": "turn_right_start", "speed_high": "speed_high_enter",
                   "stop": "vehicle_stop", "start": "vehicle_start"}


def match(video, script, window):
    """One-to-one matching: each video event takes the nearest unused script event within the window."""
    used, tp = set(), 0
    for v in video:
        best, bd = None, window + 1e-9
        for i, s in enumerate(script):
            if i in used:
                continue
            d = abs(s - v)
            if d <= bd:
                best, bd = i, d
        if best is not None:
            used.add(best)
            tp += 1
    return tp, len(script) - tp, len(video) - tp     # TP, FP, FN


def event_times(mk):
    """Detected onset per marker: true_onset_elapsed_s where the script filled it, else the push time."""
    push = pd.to_numeric(mk["elapsed_s_at_push"], errors="coerce")
    if "true_onset_elapsed_s" in mk:
        return pd.to_numeric(mk["true_onset_elapsed_s"], errors="coerce").fillna(push)
    return push


def make_templates(run):
    sp = out_path("{}_speed_readings.csv".format(run), "A3")
    ev = out_path("{}_video_events.csv".format(run), "A3")
    with open(sp, "w", newline="") as f:
        f.write("video_s,screen_kmh\n")
    with open(ev, "w", newline="") as f:
        f.write("video_s,event\n")
    print("Made:\n  {}\n  {}".format(sp, ev))
    print("Fill one row per reading / event. Allowed events: brake, turn_left, turn_right, speed_high, stop, start")


def main(a):
    tel = pd.read_csv(find_input(a.telemetry, "A3"), usecols=["elapsed_s", "speed_kmh"])
    mk = pd.read_csv(find_input(a.markers, "A3"))
    mk["_t"] = event_times(mk)
    r = Report("A3: telemetry fidelity ({})".format(os.path.basename(a.telemetry)))

    # gaps
    t = tel["elapsed_s"].to_numpy(float)
    dt = np.diff(t)
    nominal = C["telemetry_nominal_s"]
    gap = dt > 2 * nominal
    share = float(dt[gap].sum() / (t[-1] - t[0]) * 100.0)
    r.add("telemetry rows", len(tel))
    r.add("session length (s)", float(t[-1] - t[0]))
    r.add("mean interval (ms)", float(dt.mean() * 1000), "nominal {:.0f}".format(nominal * 1000))
    r.add("gaps (interval > 2x nominal)", int(gap.sum()))
    r.add("longest interval (ms)", float(dt.max() * 1000))
    r.add("time inside gaps (%)", share, "< {}".format(C["a3_gap_pct"]), share < C["a3_gap_pct"])

    # offset between video time and script time
    offset = 0.0
    if a.sync_video_s is not None:
        s = mk[mk["marker_label"] == "manual_sync"]
        if s.empty:
            raise SystemExit("--sync-video-s given but there is no manual_sync marker in the markers file")
        offset = float(s["_t"].iloc[0]) - a.sync_video_s
        if len(s) > 1:
            r.note("{} manual_sync markers found; the first one was used.".format(len(s)))

    # speed
    if a.speed_readings:
        sp = pd.read_csv(find_input(a.speed_readings, "A3")).dropna()
        te = sp["video_s"].to_numpy(float) + offset
        ok = (te >= t[0]) & (te <= t[-1])
        if ok.sum() == 0:
            r.note("No speed reading falls inside the telemetry: check --sync-video-s.")
        else:
            est = np.interp(te[ok], t, tel["speed_kmh"].to_numpy(float))
            err = np.abs(est - sp["screen_kmh"].to_numpy(float)[ok])
            r.add("speed readings compared", int(ok.sum()))
            r.add("speed error, mean absolute (km/h)", float(err.mean()), "<= {}".format(C["a3_speed_err_kmh"]), err.mean() <= C["a3_speed_err_kmh"])
            r.add("speed error, 95th percentile (km/h)", float(np.percentile(err, 95)))
            r.add("speed error, max (km/h)", float(err.max()))
            r.note("The on-screen speed is rounded: about +/-0.5 km/h is reading uncertainty.")

    # events
    if a.events:
        ev = pd.read_csv(find_input(a.events, "A3")).dropna()
        unknown = sorted(set(ev["event"]) - set(EVENT_TO_MARKER) - {"brake"})
        if unknown:
            r.note("Unknown event names ignored: {}".format(", ".join(unknown)))
        mapping = dict(EVENT_TO_MARKER)
        mapping["brake"] = a.brake_marker
        tot = np.zeros(3, int)
        for name, label in mapping.items():
            v = np.sort(ev.loc[ev["event"] == name, "video_s"].to_numpy(float) + offset)
            sc = np.sort(mk.loc[mk["marker_label"] == label, "_t"].dropna().to_numpy(float))
            if len(v) == 0 and len(sc) == 0:
                continue
            tp, fp, fn = match(v, sc, C["a3_match_window_s"])
            tot += (tp, fp, fn)
            prec = tp / (tp + fp) if tp + fp else float("nan")
            rec = tp / (tp + fn) if tp + fn else float("nan")
            r.add("{}: video / script events".format(name), "{} / {}".format(len(v), len(sc)))
            r.add("{}: precision".format(name), prec, ">= {}".format(C["a3_prec_recall"]), prec >= C["a3_prec_recall"])
            r.add("{}: recall".format(name), rec, ">= {}".format(C["a3_prec_recall"]), rec >= C["a3_prec_recall"])
        tp, fp, fn = tot
        r.add("all events: precision", tp / (tp + fp) if tp + fp else float("nan"))
        r.add("all events: recall", tp / (tp + fn) if tp + fn else float("nan"))
        r.note("{} true events in total. With fewer than 20 events of one type, a single miss already puts recall "
               "below 95%: report the counts next to the percentages.".format(tp + fn))
    r.note("Video aligned to script time with offset {:+.3f} s. Event times use the detected onset, not the push time.".format(offset))
    r.save(a.out, "A3")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="A3 telemetry fidelity analysis")
    ap.add_argument("--make-templates", metavar="RUN", help="only make empty speed/event sheets for this run, e.g. A3_run01")
    ap.add_argument("--telemetry")
    ap.add_argument("--markers")
    ap.add_argument("--speed-readings", dest="speed_readings")
    ap.add_argument("--events")
    ap.add_argument("--sync-video-s", dest="sync_video_s", type=float)
    ap.add_argument("--brake-marker", default="brake_pedal_start")
    ap.add_argument("--out", default="A3", help="report name inside A3 Output\\results")
    a = ap.parse_args()
    if a.make_templates:
        make_templates(a.make_templates)
    elif not (a.telemetry and a.markers):
        ap.error("--telemetry and --markers are required (or use --make-templates RUN)")
    else:
        main(a)
