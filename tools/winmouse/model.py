"""Reference model of Windows 10/11 pointer ballistics ("Enhance pointer precision").

Derived from measurements on Windows 11 (data/*.json), default settings:
MouseSensitivity 10, 100% display scale, stock SmoothMouseX/YCurve.

Per mouse report (dx, dy in counts):
  1. speed  s = max(|dx|,|dy|) + min(|dx|,|dy|)/2          (reports with dx=dy=0 are ignored)
  2. curve  x = s / 3.5; find the curve segment k that contains x
            (segment k spans X[k-1]..X[k], last segment extends past the end)
  3. line   L_k(x) = Y[k-1] + (Y[k]-Y[k-1]) * (x-X[k-1]) / (X[k]-X[k-1])
            if the previous report's segment p < k:  Y = (L_k(x) + L_p(x)) / 2
            else:                                    Y = L_k(x)
  4. pixels out = Y * 0.8 (= 96/120 at 100% scale, slider 10), split over the
            axes in proportion: ox = dx * out / s, oy = dy * out / s
  5. add the carried remainder per axis, truncate toward zero, keep the remainder.
"""

from __future__ import annotations

import math

DEFAULT_X = [0.0, 0.4300079345703125, 1.25, 3.8600006103515625, 40.0]
DEFAULT_Y = [0.0, 1.0702667236328125, 4.140625, 18.984375, 443.75]


class WindowsPointer:
    def __init__(self, xs=DEFAULT_X, ys=DEFAULT_Y, scale=0.8):
        self.X, self.Y, self.scale = xs, ys, scale
        self.prev_seg = len(xs) - 1  # assume "fast" history: no averaging on first use
        self.rx = 0.0
        self.ry = 0.0

    def seg(self, x: float) -> int:
        for k in range(1, len(self.X)):
            if x <= self.X[k]:
                return k
        return len(self.X) - 1

    def line(self, k: int, x: float) -> float:
        X, Y = self.X, self.Y
        return Y[k - 1] + (Y[k] - Y[k - 1]) * (x - X[k - 1]) / (X[k] - X[k - 1])

    def gain_pixels(self, s: float) -> float:
        x = s / 3.5
        k = self.seg(x)
        y = self.line(k, x)
        if self.prev_seg < k:
            y = (y + self.line(self.prev_seg, x)) / 2
        self.prev_seg = k
        return y * self.scale

    def report(self, dx: int, dy: int) -> tuple[int, int]:
        if dx == 0 and dy == 0:
            return 0, 0
        ax, ay = abs(dx), abs(dy)
        s = max(ax, ay) + min(ax, ay) / 2
        out = self.gain_pixels(s)
        fx = dx * out / s + self.rx
        fy = dy * out / s + self.ry
        ox, oy = math.trunc(fx), math.trunc(fy)
        self.rx, self.ry = fx - ox, fy - oy
        return ox, oy
