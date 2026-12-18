"""A4 analysis: system stability over full sessions. Reports go to  ets2_lab_versi2_output\\A4 Output\\results\\ .

Make the session sheet once (in A4 Output\\), then fill one row per session:
  python analyze_a4.py --make-template
  python analyze_a4.py --sessions a4_sessions.csv

a4_sessions.csv columns:  session, telemetry, frametime, crashes
  session   : a label (S1, S2, S3)
  telemetry : the ets2_lsl_marker_v2 telemetry CSV of that session (file name is enough: it is looked up in
              A4 Output\\ and in ets2_lab_versi2_output\\)
  frametime : the frame-time log (PresentMon / CapFrameX CSV, put it in A4 Output\\). The column is found
              automatically (MsBetweenPresents, FrameTime, ...) or given with --frame-col
  crashes   : crashes written in the run log for that session (game closed, Python exception,
              LabRecorder or OxySoft stopped, blue screen)
"""
import argparse
import os

import numpy as np
import pandas as pd

from bench_common import CRITERIA as C, Report, find_input, out_path

FRAME_COLS = ["MsBetweenPresents", "msBetweenPresents", "FrameTime", "frametime_ms", "ms_between_presents",
              "MsBetweenDisplayChange", "msBetweenDisplayChange"]


def locate(name, sessions_file):
    p = os.path.join(os.path.dirname(sessions_file), name)
    return p if (not os.path.isabs(name) and os.path.isfile(p)) else find_input(name, "A4")


def main(a):
    sessions_file = find_input(a.sessions, "A4")
    s = pd.read_csv(sessions_file)
    r = Report("A4: system stability")
    limit_ms = 1000.0 / C["a4_fps"]
    for _, row in s.iterrows():
        tag = str(row["session"])
        tel = pd.read_csv(locate(str(row["telemetry"]), sessions_file), usecols=["elapsed_s"])
        t = tel["elapsed_s"].to_numpy(float)
        dt = np.diff(t)
        drop = int((dt > C["a4_dropout_s"]).sum())
        crashes = int(row["crashes"])
        r.add(tag + ": duration (min)", float((t[-1] - t[0]) / 60.0))
        r.add(tag + ": crashes", crashes, "= {}".format(C["a4_crashes"]), crashes <= C["a4_crashes"])
        ft_name = row.get("frametime")
        if isinstance(ft_name, str) and ft_name.strip():
            ft_df = pd.read_csv(locate(ft_name.strip(), sessions_file))
            col = a.frame_col or next((c for c in FRAME_COLS if c in ft_df.columns), None)
            if col is None:
                raise SystemExit("no frame-time column found in {}; use --frame-col (columns: {})".format(ft_name, list(ft_df.columns)))
            ft = pd.to_numeric(ft_df[col], errors="coerce").to_numpy(float)
            ft = ft[np.isfinite(ft) & (ft > 0)]
            share = float(ft[ft <= limit_ms].sum() / ft.sum())
            r.add(tag + ": time at >= {:.0f} fps (%)".format(C["a4_fps"]), share * 100.0,
                  ">= {:.0f}".format(C["a4_fps_share"] * 100), share >= C["a4_fps_share"])
            r.add(tag + ": 1st percentile frame rate (fps)", float(1000.0 / np.percentile(ft, 99)))
            r.add(tag + ": lowest frame rate (fps)", float(1000.0 / ft.max()))
            r.add(tag + ": longest stall (ms)", float(ft.max()))
        else:
            r.note("{}: no frame-time log given, frame rate not judged".format(tag))
        r.add(tag + ": telemetry dropouts (> {:g} s)".format(C["a4_dropout_s"]), drop, "= 0", drop == 0)
        r.add(tag + ": longest telemetry interval (s)", float(dt.max()) if len(dt) else 0.0)
    r.note("Dropouts of the fNIRS device are not in this table: check the OxySoft recording for each session by hand.")
    r.save(a.out, "A4")


def make_template():
    p = out_path("a4_sessions.csv", "A4")
    with open(p, "w", newline="") as f:
        f.write("session,telemetry,frametime,crashes\n")
        for sname in ("S1", "S2", "S3"):
            f.write("{},ets2_session_YYYYMMDD_HHMMSS_telemetry.csv,frametime_{}.csv,0\n".format(sname, sname))
    print("Made {}\nReplace the file names with the real ones after each session.".format(p))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="A4 system stability analysis")
    ap.add_argument("--make-template", action="store_true", help="only make an a4_sessions.csv to fill in")
    ap.add_argument("--sessions")
    ap.add_argument("--frame-col", dest="frame_col")
    ap.add_argument("--out", default="A4", help="report name inside A4 Output\\results")
    a = ap.parse_args()
    if a.make_template:
        make_template()
    elif not a.sessions:
        ap.error("--sessions is required (or use --make-template)")
    else:
        main(a)
