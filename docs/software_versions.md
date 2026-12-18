# Software versions and hashes (bench tests A1-A4)

Collected 18 Dec 2026 from the research PC. Items marked **TO FILL** could not be read from the PC.

## PC
- Windows 11 Home Single Language, 10.0.26200 (build 26200)
- Lenovo IdeaCentre AIO 3 24IAP7, Intel Core i7-13620H, 8 GB RAM
- GPU: Intel UHD Graphics, driver 32.0.101.7076
- Monitor: 1920 x 1080, 60 Hz

## Game and mod
- Euro Truck Simulator 2 1.57
- Honda Titan 2008 v2.0: https://ets2.lt/en/honda-titan-2008-v2-0/
- Telemetry plugin `ets2-telemetry-server.dll` (93,696 bytes), SHA-256 `9923e368d5e1abb19f67fbc560f6213433ebc51d664b6227785486f6bc36c160`

## Python
- Python 3.14 (64-bit), patch version: **TO FILL**
- numpy 2.4.4, pandas 3.1.2, pylsl 1.18.2, pygame-ce 2.5.8
- pyxdf: **TO FILL**

## Recording and logging
- LabRecorder 1.18.0
- OxySoft 4.0.0 x64 (from the procedure document; confirm in Help > About)
- OpenBCI GUI v6.0.0-beta.1
- PresentMon 2.6.1
- HWiNFO64 8.61 build 6140
- Logitech G Hub: **TO FILL**

## Hardware
- fNIRS: Artinis Brite Lite (A4 session 1 on a head phantom)
- EEG: OpenBCI Cyton + Daisy, 125 Hz

## Script hashes
The SHA-256 of every script is in `scripts/SHA256SUMS.txt`.

| Script | SHA-256 |
|---|---|
| `ets2_lsl_marker_v2.py` (v2.0.7) | `33a7a238328f68980e192094cd827dcad14b7e640b93347d2c32e85514e2783f` |
| `a1_loopback.py` | `cb243c543456c7f0a7c9975867a715b115ebba87769cce14fbf2d7e9d4af0059` |
| `check_xdf.py` | `1c4930f76437e930979bb9c756a4ce8bc9f4b4c3e669bc07fb7c49c732c2211a` |

## G Hub profile and handlebar sketch
- G Hub `settings.db` (live database, snapshot 18 Dec 2026): `4b309d7a3b0baf1969b9c94d6f0ae5b10df7c4dcfc24e4530ca2e931df2808f1`
- Arduino sketch flashed on the handlebar: **TO FILL** (candidates: `motor_controller`, `motor_controller_joystick`, `motor_controller_original`, `motor_controller_rxry`)
