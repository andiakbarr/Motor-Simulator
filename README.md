# Motor-Simulator

Scripts for a motorcycle simulator built on Euro Truck Simulator 2 (ETS2), with
LabStreamingLayer (LSL) streams for fNIRS and EEG recording. The repository holds
the scripts that were actually used for the A1 to A4 bench tests (December 2026).

## Contents
- `scripts/ets2_lsl_marker_v2.py`: reads ETS2 telemetry, streams it over LSL and sends event markers (version 2.0.7).
- `scripts/a1_loopback.py`, `scripts/check_xdf.py`, `scripts/brake_logger.py`, `scripts/oxysoft_events.py`: A1 marker timing and XDF checks.
- `scripts/axis_logger_hotkey.py`, `scripts/joystick_input.py`: A2 controls (steering, throttle, buttons).
- `scripts/analyze_a1.py` to `analyze_a4.py`, `scripts/bench_common.py`: analysis of A1 to A4.
- `scripts/run_selftest.py`: self-test, must end with `SELF-TEST PASSED`.
- `scripts/A1/` to `scripts/A4/`: one README per bench test (which scripts, which commands). The scripts themselves stay in `scripts/` so imports, hashes and the shared output folder are unchanged.
- `scripts/SHA256SUMS.txt`: SHA-256 of every script.
- `docs/software_versions.md`: software versions and hashes.

## Notes
- These scripts derive from the package named in the bench-test procedure document and were modified during the work, so their hashes differ from that package.
- Python 3 with `numpy`, `pandas`, `pylsl`, `pygame` and `pyxdf`. Run scripts from a Command Prompt in the `scripts` folder.
- Raw data (XDF, video, EEG, OxySoft files) is not in this repository.

## Citation
See `CITATION.cff`. License: MIT.
