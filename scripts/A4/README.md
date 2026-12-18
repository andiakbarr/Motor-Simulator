# A4: system stability over full sessions

Scripts for A4 live in the parent `scripts/` folder. Run them from there.

| Script | Used for |
|---|---|
| `ets2_lsl_marker_v2.py` | Writes the session telemetry and marker CSVs during the run (version 2.0.7) |
| `check_xdf.py` | Checks the LabRecorder XDF (`--test A4 --gap 1.0`: any interval longer than 1 s) |
| `analyze_a4.py` | Frame rate (PresentMon log), telemetry dropouts and crashes per session |

Typical commands (see the script headers for all options):

    python analyze_a4.py --make-template
    python analyze_a4.py --sessions a4_sessions_run01.csv --out A4-01
    python check_xdf.py A4_run01.xdf --test A4 --gap 1.0

`a4_sessions_*.csv` has the columns `session, telemetry, frametime, crashes`. The frame-time log comes from PresentMon
(`--process_name eurotrucks2.exe`, run as administrator). Output goes to `ets2_lab_versi2_output\A4 Output\`.
