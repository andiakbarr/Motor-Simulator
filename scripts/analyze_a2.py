"""A2 analysis: controls (steering, throttle, brake). Reports go to  ets2_lab_versi2_output\\A2 Output\\results\\ .

  python analyze_a2.py --readings a2_readings.csv [--sweep a2_sweep.csv]

Input files are looked up as given, then in A2 Output\\.

a2_readings.csv columns:  control, reference, repeat, raw, game   (written by axis_logger.py)
  reference : the true value you set (steering: degrees from the angle finder; levers: percent of travel)
  raw       : the axis value the controller sends;  game : userSteer / userThrottle / userBrake from the telemetry
a2_sweep.csv (steering hysteresis) columns:  direction (up|down), reference, raw   (axis_logger.py --sweep)

Method: for each control and signal (raw, game) fit  signal = a * reference + b.  R^2 is that fit.
Error in reference units = (signal - b) / a - reference  (steering: degrees).
CV at each non-zero reference = SD / |reference| of the calibrated reading, in percent.
"""
import argparse

import numpy as np
import pandas as pd

from bench_common import CRITERIA as C, Report, find_input


def fit(ref, sig):
    a, b = np.polyfit(ref, sig, 1)
    pred = a * ref + b
    ss_res = float(((sig - pred) ** 2).sum())
    ss_tot = float(((sig - sig.mean()) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return a, b, r2


def main(a_):
    d = pd.read_csv(find_input(a_.readings, "A2"))
    r = Report("A2: controls")
    fits = {}
    for ctrl, g in d.groupby("control", sort=False):
        ref = g["reference"].to_numpy(float)
        if len(np.unique(ref)) < 2:
            r.note("{}: fewer than two reference levels, skipped".format(ctrl))
            continue
        for sig_name in ("raw", "game"):
            if sig_name not in g or g[sig_name].isna().all():
                continue
            gg_ok = g[g[sig_name].notna()]
            ref_s = gg_ok["reference"].to_numpy(float)
            sig = gg_ok[sig_name].to_numpy(float)
            a, b, r2 = fit(ref_s, sig)
            if abs(a) < 1e-12:
                r.note("{} {}: signal does not change with the reference (wrong axis?)".format(ctrl, sig_name))
                continue
            fits[(ctrl, sig_name)] = (a, b)
            est = (sig - b) / a
            err = est - ref_s
            unit = "deg" if ctrl == "steer" else "% travel"
            tag = "{} {}".format(ctrl, sig_name)
            r.add(tag + ": R2", r2, ">= {}".format(C["a2_r2"]), r2 >= C["a2_r2"])
            if ctrl == "steer":
                r.add(tag + ": largest error (deg)", float(np.abs(err).max()),
                      "<= {}".format(C["a2_steer_err_deg"]), np.abs(err).max() <= C["a2_steer_err_deg"])
            else:
                r.add(tag + ": largest error (% travel)", float(np.abs(err).max()))
            cvs, sd_zero = [], None
            for level, gg in pd.DataFrame({"ref": ref_s, "est": est}).groupby("ref"):
                if len(gg) < 2:
                    continue
                sd = gg["est"].std(ddof=1)
                if abs(level) > 1e-9:
                    cvs.append(sd / abs(level) * 100.0)
                else:
                    sd_zero = sd
            if cvs:
                r.add(tag + ": worst CV (%)", float(max(cvs)), "<= {}".format(C["a2_cv_pct"]), max(cvs) <= C["a2_cv_pct"])
            if sd_zero is not None:
                r.add(tag + ": SD at zero ({})".format(unit), float(sd_zero))
    if a_.sweep:
        s = pd.read_csv(find_input(a_.sweep, "A2"))
        a, b = fits.get(("steer", "raw"), (None, None))
        if a is None:
            r.note("sweep file given but no steer/raw readings to calibrate it")
        else:
            piv = s.groupby(["reference", "direction"])["raw"].mean().unstack()
            if "up" in piv and "down" in piv:
                gap = ((piv["up"] - piv["down"]).abs() / abs(a)).max()
                r.add("steer hysteresis, largest up/down gap (deg)", float(gap))
            else:
                r.note("sweep file needs both 'up' and 'down' rows")
    r.note("Pass limits are in bench_common.py. R2 and CV are judged on every control and signal listed.")
    r.save(a_.out, "A2")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="A2 controls analysis")
    ap.add_argument("--readings", required=True)
    ap.add_argument("--sweep")
    ap.add_argument("--out", default="A2", help="report name inside A2 Output\\results")
    main(ap.parse_args())
