"""Check an XDF file from LabRecorder: every stream, its sample count, rate, gaps and clock drift.

Needs no extra package (it reads the XDF format itself). The report goes to
ets2_lab_versi2_output\\<test> Output\\results\\<file>_xdf_check.csv/.txt ; the test (A1..A4) is taken from
the file name (A1_run01.xdf -> A1) or from --test.

  python check_xdf.py A1_run01.xdf --expect TestMarkers=200                     (A1 Test 1)
  python check_xdf.py A1_run04.xdf --expect TestMarkers=360                     (A1 Tests 4 and 5: EEG numbers too)
  python check_xdf.py A4_run01.xdf --test A4 --gap 1.0                          (A4: any interval > 1 s)
  python check_xdf.py --latest --test A1 --expect TestMarkers=200               (newest recording, whatever its name)

The file is looked up as given, then in <test> Output\\, then in LabRecorder's folder Documents\\CurrentStudy
(with subfolders). With LabRecorder's file name template set to A#_run## (as the document asks) the file is
CurrentStudy\\A1_run01.xdf, so the plain command above finds it.

It ends with EXPECTATIONS MET or EXPECTATIONS NOT MET when --expect is given.
Marker timestamps are sorted before checking (ets2_lsl_marker_v2 backdates turn/brake/stop onsets).
"""
import argparse
import os
import re
import struct
import xml.etree.ElementTree as ET

import numpy as np

from bench_common import LABRECORDER_DIRS, OUTPUT_ROOT, Report, find_input


def latest_xdf():
    """Newest .xdf in LabRecorder's study folder or in ets2_lab_versi2_output (and their subfolders)."""
    best = None
    for d in LABRECORDER_DIRS + [OUTPUT_ROOT]:
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith(".xdf"):
                    p = os.path.join(root, fn)
                    if best is None or os.path.getmtime(p) > os.path.getmtime(best):
                        best = p
    if best is None:
        raise SystemExit("No .xdf file found in {}".format(", ".join(LABRECORDER_DIRS + [OUTPUT_ROOT])))
    return best

FMT_SIZE = {"float32": 4, "double64": 8, "int8": 1, "int16": 2, "int32": 4, "int64": 8}


def _varlen(buf, pos):
    nb = buf[pos]
    pos += 1
    if nb == 1:
        return buf[pos], pos + 1
    if nb == 4:
        return struct.unpack_from("<I", buf, pos)[0], pos + 4
    if nb == 8:
        return struct.unpack_from("<Q", buf, pos)[0], pos + 8
    raise ValueError("bad length byte {}".format(nb))


def read_xdf(path):
    """Return ({stream_id: dict}, truncated). Each dict: info (dict), ts (np.array), values (list, strings only),
    offsets ([(collection_time, offset)]), footer (dict)."""
    with open(path, "rb") as f:
        buf = f.read()
    if buf[:4] != b"XDF:":
        raise SystemExit("{} is not an XDF file".format(path))
    streams, pos, truncated = {}, 4, False
    n = len(buf)
    while pos < n:
        try:
            length, pos = _varlen(buf, pos)
            end = pos + length
            if end > n:
                truncated = True
                break
            tag = struct.unpack_from("<H", buf, pos)[0]
            p = pos + 2
            if tag in (2, 3, 4, 6):
                sid = struct.unpack_from("<I", buf, p)[0]
                p += 4
            if tag == 2:                                   # stream header
                root = ET.fromstring(buf[p:end].decode("utf-8", "replace"))
                info = {c.tag: (c.text or "") for c in root}
                st = streams.setdefault(sid, {"ts": [], "values": [], "offsets": [], "footer": {}})
                st["info"] = info
                st["fmt"] = info.get("channel_format", "float32")
                st["nch"] = int(info.get("channel_count", "1") or 1)
                sr = float(info.get("nominal_srate", "0") or 0)
                st["srate"] = sr
                st["last_ts"] = 0.0
            elif tag == 3:                                 # samples
                st = streams[sid]
                ns, p = _varlen(buf, p)
                fmt, nch, sr = st["fmt"], st["nch"], st["srate"]
                step = 1.0 / sr if sr > 0 else 0.0
                last = st["last_ts"]
                ts = st["ts"]
                for _ in range(ns):
                    tb = buf[p]
                    p += 1
                    if tb == 8:
                        last = struct.unpack_from("<d", buf, p)[0]
                        p += 8
                    else:
                        last = last + step
                    ts.append(last)
                    if fmt == "string":
                        vals = []
                        for _c in range(nch):
                            ln, p = _varlen(buf, p)
                            vals.append(buf[p:p + ln].decode("utf-8", "replace"))
                            p += ln
                        st["values"].append(vals[0] if nch == 1 else vals)
                    else:
                        p += nch * FMT_SIZE[fmt]
                st["last_ts"] = last
            elif tag == 4:                                 # clock offset
                ct, off = struct.unpack_from("<dd", buf, p)
                streams[sid]["offsets"].append((ct, off))
            elif tag == 6:                                 # stream footer
                root = ET.fromstring(buf[p:end].decode("utf-8", "replace"))
                streams[sid]["footer"] = {c.tag: (c.text or "") for c in root}
            pos = end
        except (struct.error, IndexError, ValueError, KeyError, ET.ParseError):
            truncated = True
            break
    for st in streams.values():
        st["ts"] = np.asarray(st["ts"], float)
    return streams, truncated


def main(a):
    def test_from_name(p):
        m = re.match(r"(A[1-4])", os.path.basename(p or ""), re.I)
        return m.group(1).upper() if m else None

    test = a.test or test_from_name(a.xdf)
    if a.latest:
        path = latest_xdf()
        print("Newest XDF: {}".format(path))
    elif a.xdf:
        path = find_input(a.xdf, test, extra_dirs=LABRECORDER_DIRS)
    else:
        raise SystemExit("Give an XDF file name, or --latest for the newest recording.")
    test = test or test_from_name(path) or "A1"
    streams, truncated = read_xdf(path)
    r = Report("XDF check: {}".format(os.path.basename(path)))
    r.add("streams in file", len(streams))
    if truncated:
        r.note("The file ends in the middle of a chunk (recording not stopped cleanly?). Data up to that point was read.")

    by_name = {}
    for sid, st in sorted(streams.items()):
        info = st.get("info", {})
        name = info.get("name", "stream{}".format(sid))
        by_name.setdefault(name, []).append(st)
        ts = np.sort(st["ts"])
        nsamp = len(ts)
        sr = st.get("srate", 0.0)
        tag = "{} ({})".format(name, info.get("type", "?"))
        r.add(tag + ": samples", nsamp)
        if st.get("fmt") == "string" or sr == 0:
            ooo = int((np.diff(st["ts"]) < 0).sum()) if nsamp > 1 else 0
            if ooo:
                r.add(tag + ": out-of-order timestamps (backdated, sorted for analysis)", ooo)
            if st["values"]:
                labels, counts = np.unique(np.asarray(st["values"], dtype=object).astype(str), return_counts=True)
                if len(labels) <= 25:
                    for lab, c in zip(labels, counts):
                        r.add("{}:   '{}'".format(name, lab), int(c))
                else:
                    r.add(tag + ": distinct labels", len(labels))
        if nsamp >= 2:
            dur = ts[-1] - ts[0]
            dt = np.diff(ts)
            r.add(tag + ": duration (s)", float(dur))
            if sr > 0:
                eff = (nsamp - 1) / dur if dur > 0 else float("nan")
                r.add(tag + ": nominal rate (Hz)", sr)
                r.add(tag + ": effective rate (Hz)", float(eff))
                r.add(tag + ": rate deviation (%)", float((eff - sr) / sr * 100.0))
                r.add(tag + ": largest gap (s)", float(dt.max()))
                ngap = int((dt > a.gap).sum())
                r.add(tag + ": intervals > {:g} s".format(a.gap), ngap)
                expected = int(round(dur * sr)) + 1
                r.add(tag + ": samples missing vs nominal", max(0, expected - nsamp))
        offs = st["offsets"]
        if len(offs) >= 3:
            ct = np.array([o[0] for o in offs])
            ov = np.array([o[1] for o in offs])
            slope = np.polyfit((ct - ct[0]) / 60.0, ov * 1000.0, 1)[0]
            r.add(tag + ": clock offset mean (ms)", float(ov.mean() * 1000.0))
            r.add(tag + ": clock drift (ms per minute)", float(slope))

    ok_all = True
    for exp in a.expect or []:
        if "=" not in exp:
            raise SystemExit("--expect needs NAME=COUNT, got {}".format(exp))
        nm, cnt = exp.split("=", 1)
        cnt = int(cnt)
        if nm not in by_name:
            r.add("expect {} = {}".format(nm, cnt), "missing", "= {}".format(cnt), False)
            r.note("Stream '{}' is not in the file: was it ticked in LabRecorder? Repeat the run.".format(nm))
            ok_all = False
            continue
        got = sum(len(s["ts"]) for s in by_name[nm])
        good = got == cnt
        ok_all &= good
        r.add("expect {} = {}".format(nm, cnt), got, "= {}".format(cnt), good)
    base = os.path.splitext(os.path.basename(path))[0] + "_xdf_check"
    r.save(a.out or base, test)
    if a.expect:
        print("\nEXPECTATIONS MET" if ok_all else "\nEXPECTATIONS NOT MET")
    return 0 if ok_all else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Check streams in a LabRecorder XDF file")
    ap.add_argument("xdf", nargs="?", help="file name (looked up here, in <test> Output, and in Documents\\CurrentStudy)")
    ap.add_argument("--latest", action="store_true", help="check the newest .xdf instead of naming one")
    ap.add_argument("--expect", nargs="*", help="NAME=COUNT, e.g. TestMarkers=200")
    ap.add_argument("--test", choices=["A1", "A2", "A3", "A4"], help="which test folder the report goes to")
    ap.add_argument("--gap", type=float, default=1.0, help="report intervals longer than this (s) in regular streams")
    ap.add_argument("--out", help="report name inside <test> Output\\results")
    raise SystemExit(main(ap.parse_args()))
