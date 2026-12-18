"""Self-test: makes synthetic data with a known truth, runs every analysis, and checks the answers.
Everything happens in a temporary folder: it does not touch ets2_lab_versi2_output or any real data.

    python run_selftest.py            (must end with SELF-TEST PASSED)
"""
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

here = os.path.dirname(os.path.abspath(__file__))
work = tempfile.mkdtemp(prefix="bench_selftest_")
syn = os.path.join(work, "synth")
res = os.path.join(work, "results")
os.makedirs(syn)
os.makedirs(res)
rng = np.random.default_rng(7)
S = lambda f: os.path.join(syn, f)
R = lambda f: os.path.join(res, f)


# ------------------------------------------------------------------ synthetic data (known truth)
def telemetry(path, secs, gaps):
    t = np.arange(0, secs, 0.05)
    for g0, gl in gaps:
        t = t[~((t >= g0) & (t < g0 + gl))]
    pd.DataFrame({"elapsed_s": t, "speed_kmh": 40 + 15 * np.sin(t / 20.0)}).to_csv(path, index=False)


def make_synthetic():
    # A1 Test 1: 200 markers, latency about 25 ms, 2 lost
    n = 200
    send = np.cumsum(rng.uniform(1, 3, n)) + 1000.0
    df = pd.DataFrame({"seq": np.arange(1, n + 1), "send_lsl": send,
                       "recv_lsl": send + rng.lognormal(np.log(0.025), 0.3, n)})
    df.loc[[17, 120], "recv_lsl"] = np.nan
    df.to_csv(S("a1_loopback.csv"), index=False)
    # A1 Tests 2/4: 360 markers 10 s apart, OxySoft 10 Hz, drift 100 ppm = 6 ms/min
    n = 360
    send = 5000.0 + np.arange(n) * 10.0
    pd.DataFrame({"seq": np.arange(1, n + 1), "send_lsl": send, "recv_lsl": send + 0.01}).to_csv(S("a1_sent.csv"), index=False)
    t_ox = 0.12 + (send - send[0]) * (1 + 100e-6)
    pd.DataFrame({"seq": np.arange(1, n + 1), "sample": np.round(t_ox * 10).astype(int)}).to_csv(S("a1_ox.csv"), index=False)
    # A1 Test 3: 50 pulls, game sees them 60 ms later, read at 20 Hz
    t = np.arange(0, 110, 0.005) + 2000.0
    v = np.zeros_like(t)
    for k in range(50):
        t0 = 2002.0 + 2.0 * k + rng.uniform(0, 0.05)
        v[(t >= t0) & (t < t0 + 0.4)] = 0.8
    pd.DataFrame({"t_lsl": t, "value": v}).to_csv(S("brake_input.csv"), index=False)
    tg = np.arange(0, 110, 0.05) + 2000.0 + rng.uniform(0, 0.002, 2200)
    pd.DataFrame({"lsl_clock": tg, "userBrake": np.interp(tg - 0.060, t, v)}).to_csv(S("brake_tel.csv"), index=False)
    # A2
    rows = []
    for ref in (-30, -20, -10, 0, 10, 20, 30):
        for rep in range(1, 6):
            rows.append(("steer", ref, rep, ref / 30 * 0.95 + rng.normal(0, 0.002), ref / 30 + rng.normal(0, 0.004)))
    for ref in (0, 25, 50, 75, 100):
        for rep in range(1, 6):
            rows.append(("brake", ref, rep, ref / 100 + rng.normal(0, 0.004), min(ref, 70) / 100 + rng.normal(0, 0.004)))
    pd.DataFrame(rows, columns=["control", "reference", "repeat", "raw", "game"]).to_csv(S("a2_readings.csv"), index=False)
    sw = []
    for ref in (-30, -20, -10, 0, 10, 20, 30):
        sw.append(("up", ref, ref / 30 * 0.95 + 0.9 / 30 * 0.95 * 0.5))
        sw.append(("down", ref, ref / 30 * 0.95 - 0.9 / 30 * 0.95 * 0.5))
    pd.DataFrame(sw, columns=["direction", "reference", "raw"]).to_csv(S("a2_sweep.csv"), index=False)
    # A3
    telemetry(S("a3_tel.csv"), 300, [(50, 0.3), (120, 0.3), (200, 0.3)])
    vt = np.arange(15, 295, 15.0)
    true = 40 + 15 * np.sin((vt + 2.5) / 20.0)
    pd.DataFrame({"video_s": vt, "screen_kmh": np.round(true + rng.uniform(-0.3, 0.3, len(vt)))}).to_csv(S("a3_speed.csv"), index=False)
    brake = np.sort(rng.uniform(20, 290, 60))
    left = np.sort(rng.uniform(20, 290, 20))
    high = np.sort(rng.uniform(20, 290, 10))
    stops = np.sort(rng.uniform(20, 290, 20))
    starts = stops + rng.uniform(3, 8, 20)
    ev = [("brake", x - 2.5) for x in brake] + [("turn_left", x - 2.5) for x in left] + [("speed_high", x - 2.5) for x in high]
    ev += [("stop", x - 2.5) for x in stops] + [("start", x - 2.5) for x in starts]
    pd.DataFrame(ev, columns=["event", "video_s"])[["video_s", "event"]].to_csv(S("a3_events.csv"), index=False)
    mk = [("manual_sync", 10.0)]
    mk += [("brake_pedal_start", x + rng.normal(0, 0.05)) for i, x in enumerate(brake) if i not in (7, 33)]
    mk += [("brake_pedal_start", 150.0)]
    mk += [("turn_left_start", x + rng.normal(0, 0.05)) for i, x in enumerate(left) if i not in (2, 9, 15)]
    mk += [("speed_high_enter", x + rng.normal(0, 0.05)) for x in high]
    mk += [("vehicle_stop", x + rng.normal(0, 0.1)) for x in stops]
    mk += [("vehicle_start", x + rng.normal(0, 0.1)) for i, x in enumerate(starts) if i != 4]
    m = pd.DataFrame(mk, columns=["marker_label", "true_onset_elapsed_s"])
    m["elapsed_s_at_push"] = m["true_onset_elapsed_s"] + 0.1
    m.to_csv(S("a3_markers.csv"), index=False)
    # A4
    rows = []
    for name, frac, spike, crashes, holes in (("S1", 0.003, 40.0, 0, []), ("S2", 0.003, 40.0, 0, [(100, 3.0)]),
                                              ("S3", 0.02, 60.0, 1, [])):
        ft = rng.normal(16.7, 0.6, 36000).clip(10)
        ft[rng.choice(36000, int(36000 * frac), replace=False)] = spike
        pd.DataFrame({"MsBetweenPresents": ft}).to_csv(S("a4_ft_%s.csv" % name), index=False)
        telemetry(S("a4_tel_%s.csv" % name), 600, holes)
        rows.append((name, "a4_tel_%s.csv" % name, "a4_ft_%s.csv" % name, crashes))
    pd.DataFrame(rows, columns=["session", "telemetry", "frametime", "crashes"]).to_csv(S("a4_sessions.csv"), index=False)


def run(*a):
    subprocess.check_call([sys.executable] + list(a), cwd=here, stdout=subprocess.DEVNULL)


def val(name, measure):
    d = pd.read_csv(R(name + ".csv"))
    return d.loc[d["measure"] == measure].iloc[0]


def check(label, cond):
    print(("ok   " if cond else "FAIL ") + label)
    return bool(cond)


ok = False
try:
    make_synthetic()
    run("analyze_a1.py", "loopback", "--csv", S("a1_loopback.csv"), "--out", R("t1"))
    run("analyze_a1.py", "oxysoft", "--sent", S("a1_sent.csv"), "--events", S("a1_ox.csv"), "--out", R("t2"))
    run("analyze_a1.py", "brake", "--brake", S("brake_input.csv"), "--telemetry", S("brake_tel.csv"), "--out", R("t3"))
    run("analyze_a2.py", "--readings", S("a2_readings.csv"), "--sweep", S("a2_sweep.csv"), "--out", R("a2"))
    run("analyze_a3.py", "--telemetry", S("a3_tel.csv"), "--markers", S("a3_markers.csv"), "--speed-readings", S("a3_speed.csv"),
        "--events", S("a3_events.csv"), "--sync-video-s", "7.5", "--out", R("a3"))
    run("analyze_a4.py", "--sessions", S("a4_sessions.csv"), "--out", R("a4"))

    ok = True
    ok &= check("A1 test 1 finds the 2 lost markers", int(val("t1", "lost markers")["value"]) == 2)
    ok &= check("A1 test 1 mean latency about 25 ms", abs(float(val("t1", "latency mean (ms)")["value"]) - 25.6) < 3)
    ok &= check("A1 test 2 drift about 6 ms/min", abs(float(val("t2", "drift (ms per minute)")["value"]) - 6.0) < 1.0)
    ok &= check("A1 test 3 mean latency about 80 ms (60 ms delay + polling)", 70 < float(val("t3", "latency mean (ms)")["value"]) < 95)
    ok &= check("A2 steering error under 0.5 deg", float(val("a2", "steer game: largest error (deg)")["value"]) < 0.5)
    ok &= check("A2 flags the saturating brake (game R2 FAIL)", val("a2", "brake game: R2")["result"] == "FAIL")
    ok &= check("A2 hysteresis about 0.9 deg", abs(float(val("a2", "steer hysteresis, largest up/down gap (deg)")["value"]) - 0.9) < 0.1)
    ok &= check("A3 gaps about 0.35 %", abs(float(val("a3", "time inside gaps (%)")["value"]) - 0.35) < 0.05)
    ok &= check("A3 turn_left recall 0.85 flagged FAIL", val("a3", "turn_left: recall")["result"] == "FAIL")
    ok &= check("A3 brake recall 0.967", abs(float(val("a3", "brake: recall")["value"]) - 0.9667) < 0.001)
    ok &= check("A3 stop recall 1.0", abs(float(val("a3", "stop: recall")["value"]) - 1.0) < 1e-9)
    ok &= check("A3 start recall 0.95 (1 of 20 missed)", abs(float(val("a3", "start: recall")["value"]) - 0.95) < 1e-9)
    ok &= check("A4 session S2 dropout flagged", val("a4", "S2: telemetry dropouts (> 1 s)")["result"] == "FAIL")
    ok &= check("A4 session S3 low fps flagged", val("a4", "S3: time at >= 30 fps (%)")["result"] == "FAIL")
    ok &= check("A4 session S1 passes frame rate", val("a4", "S1: time at >= 30 fps (%)")["result"] == "PASS")
finally:
    shutil.rmtree(work, ignore_errors=True)
print("\nSELF-TEST " + ("PASSED" if ok else "FAILED"))
sys.exit(0 if ok else 1)
