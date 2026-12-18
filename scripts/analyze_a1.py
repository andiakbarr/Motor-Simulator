"""A1 analysis: marker timing. Reports go to  ets2_lab_versi2_output\\A1 Output\\results\\ .

  python analyze_a1.py loopback --csv a1_loopback.csv                                   (Test 1)
  python analyze_a1.py oxysoft  --sent a1_sent.csv --events oxysoft_events.csv --fs 10  (Tests 2 and 4)
  python analyze_a1.py brake    --brake brake_input.csv --telemetry ets2_session_..._telemetry.csv   (Test 3)

Input files are looked up as given, then in A1 Output\\, then in ets2_lab_versi2_output\\ (the session CSVs).

loopback : Test 1, script -> LabRecorder path (latency, jitter, lost markers)
oxysoft  : Tests 2 and 4, OxySoft event times against the send times (offset, jitter, drift in ms/min, lost markers)
           --events needs a CSV with columns  seq,sample  (OxySoft event list; 'sample' = sample index of the event)
           and --fs (the real fNIRS sampling rate shown in OxySoft). Without a seq column, events are matched in order.
brake    : Test 3, lever pulled (brake_logger) -> game telemetry (userBrake in the telemetry CSV)
"""
import argparse

import numpy as np
import pandas as pd

from bench_common import CRITERIA as C, Report, find_input

MAX_LIST = 10        # how many items a WHY line names before it says "..."; --detail lists them all


# ------------------------------------------------------------------ FAIL explanations
def _ranges(nums):
    """[1,2,3,7,9,10] -> '1-3, 7, 9-10'"""
    nums = sorted(int(n) for n in nums)
    out, start, prev = [], None, None
    for n in nums:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(str(start) if start == prev else "{}-{}".format(start, prev))
            start = prev = n
    if start is not None:
        out.append(str(start) if start == prev else "{}-{}".format(start, prev))
    return ", ".join(out)


def explain_lost(missing, sent_seq, receiver):
    """Why markers are missing, judged from WHICH sequence numbers are missing."""
    missing = sorted(int(m) for m in missing)
    sent_seq = sorted(int(s) for s in sent_seq)
    n, k = len(sent_seq), len(missing)
    first, last = sent_seq[0], sent_seq[-1]
    lines = ["{} dari {} marker tidak sampai ke {}: seq {}.".format(k, n, receiver, _ranges(missing))]
    if missing == sent_seq[:k]:
        lines.append("Yang hilang adalah marker PERTAMA: {} baru mulai merekam/tersambung setelah Enter ditekan "
                     "di a1_loopback.py. Ini kesalahan urutan langkah, bukan marker hilang di jalur LSL.".format(receiver))
        lines.append("Perbaikan: jalankan script, sambungkan dan MULAI rekaman {}, baru tekan Enter.".format(receiver))
    elif missing == sent_seq[-k:]:
        lines.append("Yang hilang adalah marker TERAKHIR: rekaman {} dihentikan sebelum script selesai "
                     "(tunggu tulisan 'Saved ... (sent N, received N)').".format(receiver))
    elif missing[-1] - missing[0] + 1 == k:
        lines.append("Satu blok berurutan hilang di tengah run: {} sempat terputus atau berhenti merekam "
                     "selama itu (koneksi LSL putus, PC tersendat, atau rekaman di-pause).".format(receiver))
    else:
        lines.append("Marker hilang tersebar acak: kemungkinan jalur LSL/jaringan tidak stabil atau {} "
                     "melewatkan event saat sibuk. Cek firewall, beban PC, dan apakah {} di PC yang sama.".format(receiver, receiver))
    return "\n".join(lines)


def explain_slow(seq, values, limit, what):
    bad = [(s, v) for s, v in zip(seq, values) if v >= limit]
    if not bad:
        return "{} melewati batas karena banyak nilai mendekati batas, bukan karena satu-dua lonjakan.".format(what)
    shown = ", ".join("seq {} ({:.0f} ms)".format(s, v) for s, v in bad[:MAX_LIST])
    more = " ..." if len(bad) > MAX_LIST else ""
    return ("{} marker punya {} >= {:.0f} ms: {}{}.\n"
            "Lonjakan seperti ini biasanya karena PC sibuk (update Windows, antivirus, power plan bukan "
            "High performance) atau PC sempat sleep.".format(len(bad), what, limit, shown, more))


# ------------------------------------------------------------------ Test 1
def loopback(a):
    d = pd.read_csv(find_input(a.csv, "A1"))
    got = d.dropna(subset=["recv_lsl"])
    lost = len(d) - len(got)
    missing = d.loc[d["recv_lsl"].isna(), "seq"].tolist()
    r = Report("A1 Test 1: script to LabRecorder path (software loopback)")
    r.add("markers sent", len(d))
    r.add("markers received", len(got))
    def why_lost_loopback():
        ms = sorted(int(x) for x in missing)
        sq = sorted(int(x) for x in d["seq"])
        head = "{} dari {} marker tidak kembali ke script: seq {}.".format(len(ms), len(sq), _ranges(ms))
        if ms == sq[-len(ms):]:
            return head + ("\nYang hilang marker TERAKHIR: script dihentikan (Ctrl+C) sebelum semua marker kembali, "
                           "atau PC sangat sibuk di akhir run. Tunggu sampai tulisan 'Saved ... (sent N, received N)'.")
        return head + ("\nDi Test 1 pengirim dan penerima ada di script yang sama di PC yang sama, jadi ini seharusnya "
                       "tidak terjadi: kemungkinan PC tersendat/sleep, atau firewall memutus koneksi LSL lokal. "
                       "Ulangi run dan cek power plan serta firewall untuk Python.")
    r.add("lost markers", lost, "= {}".format(C["a1_lost"]), lost <= C["a1_lost"], why=why_lost_loopback)
    if len(got) >= 2:
        lat = (got["recv_lsl"] - got["send_lsl"]).to_numpy() * 1000.0
        seqs = got["seq"].to_numpy()
        r.add("latency mean (ms)", float(lat.mean()), "< {}".format(C["a1_mean_ms"]), lat.mean() < C["a1_mean_ms"],
              why=lambda: explain_slow(seqs, lat, C["a1_mean_ms"], "latensi"))
        r.add("jitter, SD of latency (ms)", float(lat.std(ddof=1)), "< {}".format(C["a1_jitter_ms"]), lat.std(ddof=1) < C["a1_jitter_ms"],
              why=lambda: "Latensi sangat tidak rata. " + explain_slow(seqs, lat, np.median(lat) + C["a1_jitter_ms"], "latensi"))
        r.add("latency 95th percentile (ms)", float(np.percentile(lat, 95)))
        r.add("latency max (ms)", float(lat.max()))
        r.add("out-of-order arrivals", int((np.diff(got.sort_values("recv_lsl")["seq"].to_numpy()) < 0).sum()))
    if a.detail and missing:
        r.detail("Lost markers (seq):", [_ranges(missing)])
    r.note("This is the software path inside the script; values around 1 ms or less are normal.")
    r.save(a.out, "A1")


def oxysoft(a):
    s = pd.read_csv(find_input(a.sent, "A1"))
    e = pd.read_csv(find_input(a.events, "A1"))
    if "sample" not in e.columns:
        raise SystemExit("The OxySoft export needs a 'sample' column (columns found: {})".format(list(e.columns)))
    if "seq" in e.columns:
        m = s.merge(e[["seq", "sample"]], on="seq", how="left")
    else:
        e = e.reset_index(drop=True)
        m = s.copy()
        m["sample"] = np.nan
        k = min(len(m), len(e))
        m.loc[:k - 1, "sample"] = e["sample"].iloc[:k].to_numpy()
    got = m.dropna(subset=["sample"])
    lost = len(m) - len(got)
    by_seq = "seq" in e.columns
    missing = m.loc[m["sample"].isna(), "seq"].tolist()
    extra = sorted(set(pd.to_numeric(e["seq"], errors="coerce").dropna().astype(int)) - set(s["seq"].astype(int))) if by_seq else []
    r = Report("A1 Tests 2 and 4: OxySoft events against the send times")
    r.add("markers sent", len(m))
    r.add("events found in OxySoft", len(got))

    def why_lost():
        if by_seq:
            return explain_lost(missing, s["seq"], "OxySoft")
        return ("{} event lebih sedikit dari marker yang dikirim. Export tidak punya kolom seq, jadi tidak bisa "
                "dilihat marker mana yang hilang; event dicocokkan berdasarkan urutan, sehingga semua event setelah "
                "marker yang hilang ikut bergeser. Pakai oxysoft_events.py supaya kolom seq terisi.".format(lost))
    r.add("lost markers", lost, "= {}".format(C["a1_lost"]), lost <= C["a1_lost"], why=why_lost)
    if extra:
        r.add("OxySoft events not in this a1_sent file", len(extra))
        r.note("OxySoft has events with seq {} that this run did not send: the export probably also holds another "
               "run. Use the a1_sent file of the same run, or cut the export to this run.".format(_ranges(extra)))
    if len(got) >= 3:
        t_send = got["send_lsl"].to_numpy()
        t_ox = got["sample"].to_numpy() / a.fs
        seqs = got["seq"].to_numpy()
        diff = ((t_ox - t_ox[0]) - (t_send - t_send[0])) * 1000.0      # aligned on the first marker
        el_min = (t_send - t_send[0]) / 60.0
        if el_min[-1] > 0:
            coef = np.polyfit(el_min, diff, 1)
            slope = float(coef[0])
            resid = diff - np.polyval(coef, el_min)
        else:
            slope, resid = float("nan"), diff - diff.mean()
        jitter = float(np.std(resid, ddof=1))
        span_ratio = (t_ox[-1] - t_ox[0]) / (t_send[-1] - t_send[0]) if t_send[-1] > t_send[0] else 1.0

        def why_timing():
            if abs(span_ratio - 1.0) > 0.01:
                guess = a.fs * span_ratio
                return ("Waktu OxySoft berjalan {:.2f}x lebih {} dari waktu kirim: --fs {:g} hampir pasti salah. "
                        "Rate yang cocok dengan data ini sekitar {:.0f} Hz (cek di OxySoft; untuk rig ini 150 Hz)."
                        .format(span_ratio if span_ratio > 1 else 1 / span_ratio, "lambat" if span_ratio > 1 else "cepat",
                                a.fs, guess))
            if not by_seq and lost:
                return ("Event dicocokkan berdasarkan urutan dan ada {} marker hilang: setelah marker yang hilang, "
                        "event dipasangkan dengan marker yang salah sehingga selisihnya melompat. Buat ulang CSV "
                        "dengan kolom seq (oxysoft_events.py).".format(lost))
            step = np.abs(np.diff(diff))
            i = int(np.argmax(step))
            if step[i] > C["a1_jitter_ms"] / 2:
                return ("Selisih waktu melompat {:.0f} ms antara seq {} dan seq {}: OxySoft/PC tersendat atau rekaman "
                        "sempat terhenti di titik itu. Lihat catatan run log di jam tersebut."
                        .format(step[i], int(seqs[i]), int(seqs[i + 1])))
            return explain_slow(seqs, np.abs(diff), C["a1_mean_ms"], "selisih waktu")
        r.add("jitter after removing drift, SD (ms)", jitter, "< {}".format(C["a1_jitter_ms"]), jitter < C["a1_jitter_ms"],
              why=why_timing)
        r.add("largest disagreement (ms)", float(np.abs(diff).max()), "< {}".format(C["a1_mean_ms"]), np.abs(diff).max() < C["a1_mean_ms"],
              why=why_timing)
        r.add("drift (ms per minute)", slope)
        r.add("total drift over the run (ms)", float(slope * el_min[-1]) if el_min[-1] > 0 else 0.0)
        if a.detail:
            worst = np.argsort(-np.abs(diff))[:MAX_LIST]
            r.detail("Largest disagreements (seq: ms):", ["seq {}: {:+.1f} ms".format(int(seqs[i]), diff[i]) for i in worst])
    if a.detail and missing and by_seq:
        r.detail("Markers missing in OxySoft (seq):", [_ranges(missing)])
    r.note("Offsets are relative to the first marker, so a constant delay is not measured here. "
           "The sample grid alone (1/fs = {:.0f} ms) can spread values by up to that much.".format(1000.0 / a.fs))
    r.save(a.out, "A1")


def onsets(t, v, thr, low=None, min_gap=0.0):
    """Times where v rises to >= thr after having been below `low` (hysteresis: a lever that hovers around thr,
    or noise, gives one onset per pull instead of several). min_gap (s): an onset closer than this to the
    previous one is a bounce of the same pull and is not counted."""
    low = thr / 2.0 if low is None else low
    out, armed, last = [], True, -np.inf
    for ti, vi in zip(t, v):
        if armed and vi >= thr:
            if ti - last >= min_gap:
                out.append(ti)
            last = ti
            armed = False
        elif not armed and vi < low:
            armed = True
    return np.asarray(out, float)


def lever_scale(x):
    """Map the logged lever to 0 (released) .. 1 (full pull) from the data itself.
    Released = the median (the lever rests most of the time); full = the extreme farthest from it.
    This makes the result independent of how brake_logger was calibrated, including a reversed axis."""
    rest = float(np.median(x))
    lo, hi = np.percentile(x, [0.5, 99.5])
    full = float(lo if abs(lo - rest) > abs(hi - rest) else hi)
    if abs(full - rest) < 1e-6:
        return np.zeros_like(x), rest, full
    return np.clip((x - rest) / (full - rest), 0.0, 1.0), rest, full


def brake(a):
    b = pd.read_csv(find_input(a.brake, "A1"))
    tel = pd.read_csv(find_input(a.telemetry, "A1"),
                      usecols=lambda c: c in ("lsl_clock", "userBrake", "paused")).sort_values("lsl_clock")
    t_in_all = b["t_lsl"].to_numpy(float)
    col = "raw" if "raw" in b.columns else "value"
    x = b[col].to_numpy(float)
    if a.no_autoscale:
        raw_v = b["value"].to_numpy(float)
        lever = (raw_v + 1.0) / 2.0      # value sekarang -1 (lepas) .. 1 (full pull); direskala ke 0..1 agar sebanding dengan --thr
        rest, full = -1.0, 1.0
    else:
        lever, rest, full = lever_scale(x)  
    t_tel = tel["lsl_clock"].to_numpy(float)
    on_in = onsets(t_in_all, lever, a.thr, min_gap=a.min_gap)
    on_game = onsets(t_tel, tel["userBrake"].to_numpy(float), a.thr)
    # pulls made while the telemetry was not recording cannot be found in it: count them apart
    inside = (on_in >= t_tel[0]) & (on_in <= t_tel[-1] - 1.0)
    outside = int((~inside).sum())
    on_in = on_in[inside]
    lat, lat_t, missed, used = [], [], [], set()
    for t_in in on_in:
        cand = np.where((on_game >= t_in - 0.05) & (on_game <= t_in + 1.0))[0]
        cand = [i for i in cand if i not in used]
        if cand:
            used.add(cand[0])
            lat.append((on_game[cand[0]] - t_in) * 1000.0)
            lat_t.append(t_in)
        else:
            missed.append(t_in)
    lat = np.array(lat)
    unmatched = len(missed)
    t0 = t_tel[0]
    ub = tel["userBrake"].to_numpy(float)
    paused = tel["paused"].to_numpy(float) if "paused" in tel.columns else np.zeros_like(ub)

    def classify(t_in):
        """Why the game shows no new brake for this lever pull."""
        i = int(np.searchsorted(t_tel, t_in))
        i = min(i, len(t_tel) - 1)
        m = (t_in_all >= t_in) & (t_in_all < t_in + 3.0)
        above = lever[m] >= a.thr
        held = float(np.argmin(above) if not above.all() else above.size) / max(a_rate, 1.0)
        nxt = on_in[on_in > t_in]
        horizon = min(t_in + 3.0, nxt[0]) if len(nxt) else t_in + 3.0      # never borrow the next pull's response
        later = on_game[(on_game > t_in + 1.0) & (on_game <= horizon)]
        if paused[max(i - 1, 0):i + 20].any():
            return "game ter-pause"
        if ub[max(i - 1, 0)] >= a.thr:
            return "rem game masih aktif dari tarikan sebelumnya (tidak ada onset baru)"
        if held < C["telemetry_nominal_s"]:
            return "tarikan terlalu singkat ({:.0f} ms, lebih pendek dari polling 50 ms)".format(held * 1000)
        if len(later):
            return "game baru merespons {:.0f} ms kemudian (di luar jendela 1 s)".format((later[0] - t_in) * 1000)
        return "game sama sekali tidak menerima rem (jendela game tidak aktif? mapping tuas di G HUB/ETS2?)"

    a_rate = 1.0 / np.median(np.diff(t_in_all)) if len(t_in_all) > 1 else 200.0
    causes = [(t, classify(t)) for t in missed]

    def why_missed():
        groups = {}
        for t, c in causes:
            key = c.split(" (")[0] if c.startswith("tarikan terlalu") or c.startswith("game baru") else c
            groups.setdefault(key, []).append(t)
        lines = ["{} tarikan tuas tidak punya pasangan rem di game (dicari -50 ms s/d +1 s setelah tarikan):".format(unmatched)]
        for key, ts in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            when = ", ".join("{:.1f}s".format(t - t0) for t in ts[:MAX_LIST]) + (" ..." if len(ts) > MAX_LIST else "")
            lines.append("- {}x {}  [detik ke: {}]".format(len(ts), key, when))
        return "\n".join(lines)

    r = Report("A1 Test 3: brake lever to game telemetry")
    r.add("lever: released / full pull ({})".format(col), "{:+.3f} / {:+.3f}".format(rest, full))
    r.add("lever pulls detected", len(on_in))
    if outside:
        r.add("lever pulls outside the telemetry recording (ignored)", outside)
    r.add("brake onsets in game telemetry", len(on_game))
    r.add("matched in game telemetry", len(lat))
    r.add("not found in game", unmatched, "= {}".format(C["a1_lost"]), unmatched <= C["a1_lost"], why=why_missed)
    r.add("game brakes with no lever pull", len(on_game) - len(used))
    if len(lat) > 1:
        slow = lambda: explain_slow(["{:.1f}s".format(t - t0) for t in lat_t], lat, C["a1_mean_ms"], "latensi").replace(
            "seq ", "tarikan di detik ").replace("PC sempat sleep.", "PC sempat sleep, atau game tersendat (fps turun).")
        r.add("latency mean (ms)", float(lat.mean()), "< {}".format(C["a1_mean_ms"]), lat.mean() < C["a1_mean_ms"], why=slow)
        r.add("jitter, SD (ms)", float(lat.std(ddof=1)), "< {}".format(C["a1_jitter_ms"]), lat.std(ddof=1) < C["a1_jitter_ms"], why=slow)
        r.add("latency min / max (ms)", "{:.0f} / {:.0f}".format(lat.min(), lat.max()))
    if a.detail:
        r.detail("Lever pulls not found in game (seconds from telemetry start):",
                 ["{:7.1f}s  {}".format(t - t0, c) for t, c in causes])
        r.detail("Matched pulls (seconds from telemetry start: latency):",
                 ["{:7.1f}s  {:5.0f} ms".format(t - t0, l) for t, l in zip(lat_t, lat)])
    if len(on_in) == 0:
        r.note("No lever pull crossed {:.2f}: wrong axis in brake_logger.py? Run it without --device/--axis to find the lever.".format(a.thr))
    if not a.no_autoscale and float((lever >= a.thr).mean()) > 0.5:
        r.note("The lever reads 'pulled' more than half the time, so the released position may be misjudged.")
    u = np.unique(np.round(tel["userBrake"].to_numpy(float), 2))
    if len(u) <= 2:
        r.note("userBrake in the game only takes the values {}: the game sees the brake as on/off, not analog.".format(
            ", ".join("{:g}".format(v) for v in u)))
    r.note("Lever scaled from the data: released = median, full = the extreme farthest from it"
           "{}. Re-pulls within {:g} s count as one pull (lever bounce).".format(
               " (off: --no-autoscale)" if a.no_autoscale else "", a.min_gap))
    r.note("Telemetry is read every {:.0f} ms, so up to that much of the latency is polling. "
           "Delay between the game and the screen (rendering, display) is not measured here.".format(C["telemetry_nominal_s"] * 1000))
    r.save(a.out, "A1")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="A1 marker timing analysis")
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("loopback")
    p.add_argument("--csv", required=True)
    p.add_argument("--out", default="A1_test1", help="report name inside A1 Output\\results")
    p = sub.add_parser("oxysoft")
    p.add_argument("--sent", required=True)
    p.add_argument("--events", required=True)
    p.add_argument("--fs", type=float, default=10.0, help="fNIRS sampling rate in OxySoft (Hz)")
    p.add_argument("--out", default="A1_test2")
    p = sub.add_parser("brake")
    p.add_argument("--brake", required=True)
    p.add_argument("--telemetry", required=True)
    p.add_argument("--thr", type=float, default=0.30, help="level that counts as a pull (same as USER_BRAKE_ENTER)")
    p.add_argument("--min-gap", dest="min_gap", type=float, default=0.5,
                   help="a lever pull closer than this (s) to the previous one is a bounce of the same pull")
    p.add_argument("--no-autoscale", dest="no_autoscale", action="store_true",
                   help="use brake_logger's 'value' column as it is instead of scaling the lever from the data")
    p.add_argument("--out", default="A1_test3")
    for sp in sub.choices.values():
        sp.add_argument("--detail", action="store_true",
                        help="also list every lost marker / missed pull / worst value under the table")
    a = ap.parse_args()
    {"loopback": loopback, "oxysoft": oxysoft, "brake": brake}[a.mode](a)
