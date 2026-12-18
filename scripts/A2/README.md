# A2: controls (steering, throttle, brake)

Scripts for A2 live in the parent `scripts/` folder. Run them from there.

| Script | Used for |
|---|---|
| `axis_logger_hotkey.py` | Records control readings, one reference level at a time, with a global hotkey (default Scroll Lock) so ETS2 keeps focus |
| `joystick_input.py` | Joystick reader used by the logger |
| `analyze_a2.py` | Linear fit (R^2), error in reference units, CV per level, steering hysteresis |

Typical commands (see the script headers for all options):

    python axis_logger_hotkey.py --key scrolllock
    python analyze_a2.py --readings a2_readings.csv --sweep a2_sweep.csv

Output goes to `ets2_lab_versi2_output\A2 Output\` and reports to `...\A2 Output\results\`.
