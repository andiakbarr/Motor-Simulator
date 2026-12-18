# A1: marker timing

Scripts for A1 live in the parent `scripts/` folder. Run them from there (a Command Prompt in `scripts`).
They were not moved, so file hashes and the shared output folder stay the same.

| Script | Used for |
|---|---|
| `a1_loopback.py` | Sends numbered LSL markers (Test 1 loopback; Tests 2 and 4 send times) |
| `oxysoft_events.py` | Turns the OxySoft event-list export into the `seq,sample` CSV (Tests 2 and 4) |
| `brake_logger.py` | Logs the physical brake-lever axis on the LSL clock (Test 3) |
| `joystick_input.py` | Joystick reader used by `brake_logger.py` |
| `check_xdf.py` | Checks a LabRecorder XDF file (`--test A1`, `--expect TestMarkers=N`) |
| `analyze_a1.py` | Analysis: `loopback` (Test 1), `oxysoft` (Tests 2 and 4), `brake` (Test 3) |

Typical commands (see each script header for all options):

    python a1_loopback.py --n 200 --min 1 --max 3 --out a1_loopback.csv
    python analyze_a1.py loopback --csv a1_loopback.csv
    python oxysoft_events.py --in oxysoft_export.txt --fs 150 --sent a1_sent.csv
    python analyze_a1.py oxysoft --sent a1_sent.csv --events oxysoft_events.csv --fs 10
    python brake_logger.py
    python analyze_a1.py brake --brake brake_input.csv --telemetry ets2_session_..._telemetry.csv
    python check_xdf.py A1_run01.xdf --expect TestMarkers=200

Output goes to `ets2_lab_versi2_output\A1 Output\` and reports to `...\A1 Output\results\`.
