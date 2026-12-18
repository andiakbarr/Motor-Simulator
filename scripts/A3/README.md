# A3: telemetry fidelity

Scripts for A3 live in the parent `scripts/` folder. Run them from there.

| Script | Used for |
|---|---|
| `ets2_lsl_marker_v2.py` | ETS2 telemetry and marker bridge (version 2.0.7); `--feedback` is for bench tests |
| `analyze_a3.py` | Compares the video annotation (speed readings, events) with the telemetry and markers |

Typical commands (see the script headers for all options):

    python analyze_a3.py --make-templates A3_run01
    python analyze_a3.py --telemetry ets2_session_..._telemetry.csv --markers ets2_session_..._markers.csv ^
           --speed-readings A3_run01_speed_readings.csv --events A3_run01_video_events.csv --sync-video-s 12.4 --out A3_run01

Output goes to `ets2_lab_versi2_output\A3 Output\` and reports to `...\A3 Output\results\`.
