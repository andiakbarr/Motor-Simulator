"""Read joystick axes on Windows without extra packages (winmm joyGetPosEx), with pygame as an optional backend.

Used by brake_logger.py and axis_logger.py. To find the right --device and --axis numbers, run

    python joystick_input.py            (lists every controller and shows its axes live; move the lever, Ctrl+C stops)

Axis numbers (winmm backend): 0 = X, 1 = Y, 2 = Z, 3 = R (Rz), 4 = U, 5 = V. Values are scaled to -1 .. +1.
The numbering can differ from the Windows game controller panel and from pygame, so always check it here.
"""
import ctypes
import sys
import time
from ctypes import wintypes

AXIS_NAMES = ["X", "Y", "Z", "R", "U", "V"]
JOY_RETURNALL = 0xFF
JOYERR_NOERROR = 0


class JOYINFOEX(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("dwXpos", wintypes.DWORD), ("dwYpos", wintypes.DWORD), ("dwZpos", wintypes.DWORD),
                ("dwRpos", wintypes.DWORD), ("dwUpos", wintypes.DWORD), ("dwVpos", wintypes.DWORD),
                ("dwButtons", wintypes.DWORD), ("dwButtonNumber", wintypes.DWORD), ("dwPOV", wintypes.DWORD),
                ("dwReserved1", wintypes.DWORD), ("dwReserved2", wintypes.DWORD)]


class JOYCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("szPname", wintypes.WCHAR * 32),
                ("wXmin", wintypes.UINT), ("wXmax", wintypes.UINT), ("wYmin", wintypes.UINT), ("wYmax", wintypes.UINT),
                ("wZmin", wintypes.UINT), ("wZmax", wintypes.UINT), ("wNumButtons", wintypes.UINT),
                ("wPeriodMin", wintypes.UINT), ("wPeriodMax", wintypes.UINT),
                ("wRmin", wintypes.UINT), ("wRmax", wintypes.UINT), ("wUmin", wintypes.UINT), ("wUmax", wintypes.UINT),
                ("wVmin", wintypes.UINT), ("wVmax", wintypes.UINT), ("wCaps", wintypes.UINT),
                ("wMaxAxes", wintypes.UINT), ("wNumAxes", wintypes.UINT), ("wMaxButtons", wintypes.UINT),
                ("szRegKey", wintypes.WCHAR * 32), ("szOEMVxD", wintypes.WCHAR * 260)]


def _winmm():
    if not sys.platform.startswith("win"):
        raise SystemExit("The winmm joystick backend needs Windows; use --backend pygame elsewhere.")
    return ctypes.WinDLL("winmm")


def list_winmm():
    """[(device_id, name, num_axes, num_buttons)] for every controller that answers."""
    mm = _winmm()
    out = []
    for i in range(mm.joyGetNumDevs()):
        caps = JOYCAPSW()
        if mm.joyGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) != JOYERR_NOERROR:
            continue
        info = JOYINFOEX(dwSize=ctypes.sizeof(JOYINFOEX), dwFlags=JOY_RETURNALL)
        if mm.joyGetPosEx(i, ctypes.byref(info)) != JOYERR_NOERROR:
            continue        # listed in the registry but not plugged in
        out.append((i, caps.szPname, caps.wNumAxes, caps.wNumButtons))
    return out


class WinmmJoystick(object):
    def __init__(self, device):
        self.mm = _winmm()
        self.device = device
        caps = JOYCAPSW()
        if self.mm.joyGetDevCapsW(device, ctypes.byref(caps), ctypes.sizeof(caps)) != JOYERR_NOERROR:
            raise SystemExit("No controller with device id {}. Run: python joystick_input.py".format(device))
        self.name = caps.szPname
        self.ranges = [(caps.wXmin, caps.wXmax), (caps.wYmin, caps.wYmax), (caps.wZmin, caps.wZmax),
                       (caps.wRmin, caps.wRmax), (caps.wUmin, caps.wUmax), (caps.wVmin, caps.wVmax)]
        self.info = JOYINFOEX(dwSize=ctypes.sizeof(JOYINFOEX), dwFlags=JOY_RETURNALL)
        if self.read_all() is None:
            raise SystemExit("Controller {} ({}) does not answer. Is it plugged in?".format(device, self.name))

    def read_all(self):
        """All six axes scaled to -1..+1, plus the button bit mask; None if the read fails."""
        if self.mm.joyGetPosEx(self.device, ctypes.byref(self.info)) != JOYERR_NOERROR:
            return None
        raw = (self.info.dwXpos, self.info.dwYpos, self.info.dwZpos,
               self.info.dwRpos, self.info.dwUpos, self.info.dwVpos)
        axes = []
        for v, (lo, hi) in zip(raw, self.ranges):
            axes.append(2.0 * (v - lo) / (hi - lo) - 1.0 if hi > lo else 0.0)
        return axes, self.info.dwButtons

    def get_axis(self, axis):
        r = self.read_all()
        return float("nan") if r is None else r[0][axis]


class PygameJoystick(object):
    def __init__(self, device):
        try:
            import pygame
        except ImportError:
            raise SystemExit("pygame is not installed (python -m pip install pygame), or use --backend winmm")
        self.pg = pygame
        pygame.init()
        pygame.joystick.init()
        if device >= pygame.joystick.get_count():
            raise SystemExit("pygame sees {} controller(s); device {} does not exist".format(pygame.joystick.get_count(), device))
        self.joy = pygame.joystick.Joystick(device)
        self.joy.init()
        self.name = self.joy.get_name()

    def get_axis(self, axis):
        self.pg.event.pump()
        return self.joy.get_axis(axis)


def snapshot_all(backend="winmm"):
    """{(device, axis): value} for every axis of every controller that answers."""
    out = {}
    if backend == "pygame":
        try:
            import pygame
        except ImportError:
            raise SystemExit("pygame is not installed (python -m pip install pygame)")
        pygame.init()
        pygame.joystick.init()
        pygame.event.pump()
        for d in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(d)
            j.init()
            for ax in range(j.get_numaxes()):
                out[(d, ax)] = j.get_axis(ax)
        return out
    for d, _name, _na, _nb in list_winmm():
        r = WinmmJoystick(d).read_all()
        if r is not None:
            for ax, v in enumerate(r[0]):
                out[(d, ax)] = v
    return out


def mean_snapshot(backend="winmm", secs=1.0):
    acc, n = {}, 0
    t_end = time.time() + secs
    while time.time() < t_end:
        for k, v in snapshot_all(backend).items():
            acc[k] = acc.get(k, 0.0) + v
        n += 1
        time.sleep(0.02)
    return {k: v / n for k, v in acc.items()}


def calibrate_auto(backend="winmm", what="brake lever", min_change=0.2):
    """Ask for rest and full position, find the axis that moved most. Returns (device, axis, rest, full)."""
    input("Calibrate: leave the {} at REST (do not touch it), then press Enter ".format(what))
    rest = mean_snapshot(backend)
    input("Now HOLD the {} at FULL position, keep holding, and press Enter ".format(what))
    full = mean_snapshot(backend)
    print("  You can let go now.")
    if not rest:
        raise SystemExit("No controller with axes found. Is the Arduino / handlebar plugged in? "
                         "If it is, try: python -m pip install pygame   and add  --backend pygame")
    changes = sorted(((abs(full[k] - rest[k]), k) for k in rest if k in full), reverse=True)
    best_change, (dev, ax) = changes[0]
    for ch, (d, a) in changes[:3]:
        print("  device {} axis {} ({}) moved {:.2f}".format(d, a, AXIS_NAMES[a] if backend == "winmm" and a < 6 else a, ch))
    if best_change < min_change:
        raise SystemExit("No axis moved when you pulled the {} (largest change {:.2f}).\n"
                         "  Windows may not show that controller to this reader. Try:\n"
                         "    python -m pip install pygame\n"
                         "  and run again with  --backend pygame".format(what, best_change))
    print("  -> using device {}, axis {}: rest {:+.3f}, full {:+.3f}".format(dev, ax, rest[(dev, ax)], full[(dev, ax)]))
    return dev, ax, rest[(dev, ax)], full[(dev, ax)]


def open_joystick(device, backend="winmm"):
    return PygameJoystick(device) if backend == "pygame" else WinmmJoystick(device)


def add_backend_arg(ap):
    ap.add_argument("--backend", choices=["winmm", "pygame"], default="winmm",
                    help="joystick reader: winmm (built into Windows, default) or pygame")


if __name__ == "__main__":
    devs = list_winmm()
    if not devs:
        raise SystemExit("No controller found. Plug in the handlebar / Arduino and try again.")
    print("Controllers found (winmm backend):")
    for i, name, na, nb in devs:
        print("  device {}: {}  ({} axes, {} buttons)".format(i, name, na, nb))
    print("\nLive axis values (-1..+1). Move one control at a time to see which axis changes. Ctrl+C stops.\n")
    joys = [WinmmJoystick(i) for i, _, _, _ in devs]
    try:
        while True:
            parts = []
            for j in joys:
                r = j.read_all()
                if r is None:
                    parts.append("dev{}: --".format(j.device))
                    continue
                axes, btn = r
                parts.append("dev{}: ".format(j.device) + " ".join(
                    "{}{}={:+.2f}".format(k, AXIS_NAMES[k], a) for k, a in enumerate(axes)) + " btn={:#06x}".format(btn))
            print("\r" + " | ".join(parts) + "   ", end="")
            sys.stdout.flush()
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("")
