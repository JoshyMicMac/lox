"""Measure Windows' real pointer ballistics ("Enhance pointer precision").

Run on Windows with the settings you want to copy. Do not touch the mouse
while it runs (about a minute). It moves the pointer with SendInput relative
moves, which Windows sends through the same acceleration as a real mouse, and
records where the pointer lands. No settings are changed.

    python measure.py [out.json]

Output: JSON with the current mouse settings, display DPI, and
  - "gain":     average pixels per packet for packet sizes 1..N (remainders averaged out)
  - "sequence": exact per-packet pixel output for small packets (shows remainder carry)
  - "diag":     diagonal packets (how dx and dy combine into one speed)
  - "timing":   same packet at different intervals (is it time based?)
  - "sign":     negative direction (symmetry / rounding direction)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import sys
import time
import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
shcore = ctypes.WinDLL("shcore")

# Physical pixels everywhere (otherwise Windows virtualizes coordinates).
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("_pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def move(dx: int, dy: int) -> None:
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx, dy, 0, MOUSEEVENTF_MOVE, 0, 0)
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(ctypes.get_last_error(), "SendInput failed")


def pos() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def settle(delay: float) -> None:
    time.sleep(delay)


def primary_info() -> dict:
    mon = user32.MonitorFromPoint(wt.POINT(0, 0), 1)
    mi = (ctypes.c_uint * 10)()
    mi[0] = 40
    user32.GetMonitorInfoW(mon, mi)
    left, top, right, bottom = mi[1], mi[2], mi[3], mi[4]
    dx, dy = ctypes.c_uint(), ctypes.c_uint()
    shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dx), ctypes.byref(dy))
    return {"rect": [left, top, right, bottom], "dpi": dx.value, "scale_percent": round(dx.value * 100 / 96)}


def mouse_settings() -> dict:
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Mouse") as k:
        for name in ("MouseSpeed", "MouseThreshold1", "MouseThreshold2", "MouseSensitivity"):
            out[name] = winreg.QueryValueEx(k, name)[0]
        for name in ("SmoothMouseXCurve", "SmoothMouseYCurve"):
            raw = winreg.QueryValueEx(k, name)[0]
            out[name] = [int.from_bytes(raw[i:i + 4], "little", signed=True) / 65536 for i in range(0, len(raw), 8)]
    spi_speed = ctypes.c_int()
    user32.SystemParametersInfoW(0x0070, 0, ctypes.byref(spi_speed), 0)  # SPI_GETMOUSESPEED
    out["SPI_GETMOUSESPEED"] = spi_speed.value
    return out


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else "windows-mouse.json"
    mon = primary_info()
    l, t, r, b = mon["rect"]
    cx, cy = (l + r) // 2, (t + b) // 2
    room = min(r - l, b - t) // 2 - 40  # stay away from the edges
    start = pos()
    delay = 0.004  # ~250 Hz packets

    def reset() -> None:
        user32.SetCursorPos(cx, cy)
        settle(0.05)

    result: dict = {"settings": mouse_settings(), "monitor": mon, "packet_interval_s": delay}

    # 1. Average gain per packet size. Many packets so remainders average out.
    gain = {}
    for c in list(range(1, 41)) + [44, 48, 56, 64, 80, 96, 112, 127]:
        reset()
        x0 = pos()[0]
        n = 0
        while n < 400:
            move(c, 0)
            settle(delay)
            n += 1
            if pos()[0] - x0 > room * 2 - 200 or (n >= 40 and pos()[0] - x0 > 600):
                break
        total = pos()[0] - x0
        # going right from the centre: allow most of the half width plus wrap-around protection
        gain[c] = {"packets": n, "pixels": total, "per_packet": total / n}
        if pos()[0] >= r - 5:
            gain[c]["clipped"] = True
    result["gain"] = gain

    # 2. Exact per-packet outputs for small packets (remainder carry behaviour).
    seq = {}
    for c in (1, 2, 3, 5, 8):
        reset()
        steps = []
        last = pos()[0]
        for _ in range(60):
            move(c, 0)
            settle(delay)
            now = pos()[0]
            steps.append(now - last)
            last = now
        seq[c] = steps
    result["sequence"] = seq

    # 3. Diagonals: how dx and dy combine.
    diag = {}
    for dx, dy in ((4, 4), (8, 8), (8, 4), (16, 8), (16, 16), (12, 3), (20, 10), (30, 30)):
        reset()
        x0, y0 = pos()
        n = 0
        for _ in range(80):
            move(dx, dy)
            settle(delay)
            n += 1
            x, y = pos()
            if x - x0 > 500 or y - y0 > 350:
                break
        x, y = pos()
        diag[f"{dx},{dy}"] = {"packets": n, "px": x - x0, "py": y - y0}
    result["diag"] = diag

    # 4. Timing: same packet size at different intervals.
    timing = {}
    for c in (3, 10):
        for d in (0.001, 0.004, 0.016, 0.05):
            reset()
            x0 = pos()[0]
            n = 60 if d < 0.05 else 25
            for _ in range(n):
                move(c, 0)
                settle(d)
            timing[f"{c}@{d}"] = {"packets": n, "per_packet": (pos()[0] - x0) / n}
    result["timing"] = timing

    # 5. Negative direction.
    sign = {}
    for c in (1, 3, 10, 30):
        reset()
        x0 = pos()[0]
        n = 60 if c < 30 else 20
        steps = []
        last = x0
        for _ in range(n):
            move(-c, 0)
            settle(delay)
            now = pos()[0]
            steps.append(now - last)
            last = now
        sign[-c] = {"per_packet": (pos()[0] - x0) / n, "steps": steps}
    result["sign"] = sign

    user32.SetCursorPos(*start)
    with open(out_path, "w") as f:
        json.dump(result, f, indent=1)
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
