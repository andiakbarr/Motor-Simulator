"""Shared helpers for the A1-A4 bench-test scripts: acceptance criteria, output folders and the result report.

Folder layout (every test writes only into its own folder, so the runs never mix):

  LSL Simulator\\ets2_lab_versi2_output\\              <- ets2_lsl_marker_v2.py writes its session CSVs here
      A1 Output\\                                      <- a1_loopback.py, brake_logger.py, check_xdf.py --test A1
          results\\                                    <- analyze_a1.py reports
      A2 Output\\   (a2_readings.csv, a2_sweep.csv)     results\\  <- analyze_a2.py
      A3 Output\\   (speed_readings, video_events)      results\\  <- analyze_a3.py
      A4 Output\\   (a4_sessions.csv, frame-time logs)  results\\  <- analyze_a4.py

Criteria are the team's own a priori limits (see 'Basis for the acceptance criteria' in Bench procedures.pdf).
Change them HERE, in one place, before the validation starts, not after you have seen the data.
"""
import csv
import os
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_ROOT = os.path.join(SCRIPT_DIR, "ets2_lab_versi2_output")      # same folder ets2_lsl_marker_v2.py uses
TESTS = ("A1", "A2", "A3", "A4")

CRITERIA = {
    "a1_mean_ms": 200.0,        # mean latency below this
    "a1_jitter_ms": 200.0,      # jitter (SD of latency) below this
    "a1_lost": 0,               # lost markers allowed
    "a2_r2": 0.98,              # R^2 at least this
    "a2_steer_err_deg": 2.0,    # largest steering error at most this (degrees)
    "a2_cv_pct": 5.0,           # CV at most this (percent)
    "a3_gap_pct": 1.0,          # share of session time inside gaps, below this
    "a3_speed_err_kmh": 1.0,    # mean absolute speed error at most this
    "a3_prec_recall": 0.95,     # precision and recall at least this
    "a3_match_window_s": 0.5,   # event matching window (+/- seconds)
    "a4_fps": 30.0,             # frame rate to hold ...
    "a4_fps_share": 0.99,       # ... for at least this share of the time
    "a4_crashes": 0,            # crashes allowed
    "a4_dropout_s": 1.0,        # a telemetry interval longer than this counts as a dropout
    "telemetry_nominal_s": 0.05,  # POLL_INTERVAL_SEC of ets2_lsl_marker_v2
}


# ---------------------------------------------------------------- folders
def test_dir(test, sub=None):
    """<OUTPUT_ROOT>\\<test> Output[\\sub], created if missing."""
    test = test.upper()
    if test not in TESTS:
        raise ValueError("test must be one of {}".format(TESTS))
    d = os.path.join(OUTPUT_ROOT, "{} Output".format(test))
    if sub:
        d = os.path.join(d, sub)
    os.makedirs(d, exist_ok=True)
    return d


def unique_path(path):
    """Return path, or path with a time stamp added if a file of that name already exists (never overwrite)."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cand = "{}_{}{}".format(base, stamp, ext)
    n = 2
    while os.path.exists(cand):
        cand = "{}_{}_{}{}".format(base, stamp, n, ext)
        n += 1
    return cand


def out_path(name, test, sub=None, unique=True):
    """Where an output file goes: absolute names are kept, relative names go into the test's folder."""
    p = name if os.path.isabs(name) else os.path.join(test_dir(test, sub), name)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    return unique_path(p) if unique else p


#LabRecorder's default save folder (Documents\CurrentStudy\sub-...\ses-...\eeg\*.xdf); searched for XDF files
LABRECORDER_DIRS = [os.path.join(os.path.expanduser("~"), "Documents", "CurrentStudy")]


def find_input(name, test=None, extra_dirs=None):
    """Find an input file: as given (absolute or relative to the current folder), then in the test's folder,
    then in OUTPUT_ROOT (where the ets2_lsl_marker_v2 session CSVs are), then (recursively) in extra_dirs.
    Exits with a clear message if missing."""
    cands = [name]
    if not os.path.isabs(name):
        if test:
            cands.append(os.path.join(OUTPUT_ROOT, "{} Output".format(test.upper()), name))
        cands.append(os.path.join(OUTPUT_ROOT, name))
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    hits = []
    if not os.path.isabs(name):
        for d in extra_dirs or []:
            for root, _dirs, files in os.walk(d):
                if os.path.basename(name) in files:
                    hits.append(os.path.join(root, os.path.basename(name)))
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise SystemExit("More than one file named {} found; give the full path:\n  {}".format(name, "\n  ".join(hits)))
    looked = [os.path.abspath(c) for c in cands] + ["{} (and subfolders)".format(d) for d in extra_dirs or []]
    raise SystemExit("Input file not found: {}\n  looked in: {}".format(name, "\n             ".join(looked)))


# ---------------------------------------------------------------- report
def verdict(ok):
    return "PASS" if ok else "FAIL"


class Report(object):
    """Collects result rows, prints them, and writes <prefix>.csv and <prefix>.txt (never overwriting)."""

    def __init__(self, title):
        self.title = title
        self.rows = []      # (measure, value, criterion, result, reason)
        self.notes = []
        self.details = []   # (heading, [lines])

    def add(self, measure, value, criterion="", ok=None, why=None):
        """why: explanation shown (and written to the CSV 'reason' column) when the row FAILs.
        It may be a string or a function returning a string; the function is only called on FAIL."""
        if isinstance(value, float):
            value = round(value, 4)
        res = "" if ok is None else verdict(bool(ok))
        reason = ""
        if res == "FAIL" and why is not None:
            reason = why() if callable(why) else str(why)
        self.rows.append((measure, value, criterion, res, reason))

    def note(self, text):
        self.notes.append(text)

    def detail(self, heading, lines):
        """A list (e.g. every lost marker) printed after the table and saved in the .txt."""
        if lines:
            self.details.append((heading, list(lines)))

    def overall(self):
        res = [r[3] for r in self.rows if r[3]]
        return None if not res else all(r == "PASS" for r in res)

    def text(self):
        w = max([len(r[0]) for r in self.rows] + [10])
        lines = [self.title, "=" * len(self.title)]
        for m, v, c, r, why in self.rows:
            lines.append("{:<{w}}  {:>12}  {:<22} {}".format(m, str(v), c, r, w=w))
            if why:
                for k, part in enumerate(why.split("\n")):
                    lines.append("{}{} {}".format(" " * 4, "WHY:" if k == 0 else "    ", part))
        ov = self.overall()
        if ov is not None:
            lines.append("-" * 60)
            lines.append("OVERALL: " + verdict(ov))
            fails = [r for r in self.rows if r[3] == "FAIL"]
            if fails:
                lines.append("  {} criterion/criteria failed: {}".format(len(fails), "; ".join(r[0] for r in fails)))
        for heading, items in self.details:
            lines.append("")
            lines.append(heading)
            lines.extend("  " + it for it in items)
        if self.notes:
            lines.append("")
        for n in self.notes:
            lines.append("note: " + n)
        return "\n".join(lines)

    def save(self, prefix, test):
        """prefix: a name such as 'A1_test1' (goes to <test> Output\\results\\) or an absolute path prefix."""
        if os.path.isabs(prefix):
            base = prefix
        else:
            #the commands in Bench procedures.pdf say --out results/A1_test1: drop that leading 'results/' so the
            #report lands in <test> Output\results\, not in results\results\
            rel = prefix.replace("\\", "/")
            while rel.lower().startswith("results/"):
                rel = rel[len("results/"):]
            base = os.path.join(test_dir(test, "results"), *rel.split("/"))
        os.makedirs(os.path.dirname(os.path.abspath(base)), exist_ok=True)
        csv_p = unique_path(base + ".csv")
        txt_p = os.path.splitext(csv_p)[0] + ".txt"
        with open(csv_p, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["measure", "value", "criterion", "result", "reason"])
            w.writerows([(m, v, c, r, why.replace("\n", " | ")) for m, v, c, r, why in self.rows])
        with open(txt_p, "w", encoding="utf-8") as f:
            f.write(self.text() + "\n")
        print(self.text())
        print("\nsaved: {}\n       {}".format(csv_p, txt_p))
        return csv_p
