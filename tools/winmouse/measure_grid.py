"""Third measurement: first-packet output after a previous packet (px, py).

For each previous packet P, send 3 x P, then 3 x C=(80,0); record the output of
the C packets. Repeated twice per P to see remainder noise.

    python measure_grid.py [out.json]
"""

from __future__ import annotations

import json
import sys
import time

from measure import move, pos, primary_info, user32

DELAY = 0.004


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else "windows-mouse-grid.json"
    l, t, r, b = primary_info()["rect"]
    cx, cy = (l + r) // 2, (t + b) // 2
    prevs = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (6, 0), (8, 0), (12, 0), (16, 0), (24, 0), (32, 0),
             (48, 0), (64, 0), (80, 0), (120, 0),
             (-1, 0), (-4, 0), (-10, 0), (-16, 0), (-32, 0), (-80, 0),
             (0, 10), (0, -10), (0, 32), (10, 10), (20, 0)]
    res = []
    for c in (80, 40):
        for p in prevs:
            for rep in range(2):
                user32.SetCursorPos(l + 300, cy - 200 if p[1] > 0 else cy + 200 if p[1] < 0 else cy)
                time.sleep(0.04)
                for _ in range(3):
                    move(*p)
                    time.sleep(DELAY)
                steps, last = [], pos()[0]
                for _ in range(3):
                    move(c, 0)
                    time.sleep(DELAY)
                    now = pos()[0]
                    steps.append(now - last)
                    last = now
                res.append({"c": c, "prev": p, "rep": rep, "steps": steps})
                print(c, p, rep, steps)
    user32.SetCursorPos(cx, cy)
    with open(out_path, "w") as f:
        json.dump(res, f, indent=1)
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
