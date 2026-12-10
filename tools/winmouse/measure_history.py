"""Second measurement: how Windows' acceleration depends on the previous packets.

Warm up with packets of size A, optionally pause, then switch to size B and
record the exact pixel output of each packet after the switch.

    python measure_history.py [out.json]
"""

from __future__ import annotations

import json
import sys
import time

from measure import move, pos, primary_info, user32  # same SendInput helpers

DELAY = 0.004


def run(a: int, n_a: int, gap: float, b: int, n_b: int, start_x: int, cy: int) -> list[int]:
    user32.SetCursorPos(start_x, cy)
    time.sleep(0.05)
    for _ in range(n_a):
        move(a, 0)
        time.sleep(DELAY)
    time.sleep(gap)
    steps, last = [], pos()[0]
    for _ in range(n_b):
        move(b, 0)
        time.sleep(DELAY)
        now = pos()[0]
        steps.append(now - last)
        last = now
    return steps


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else "windows-mouse-history.json"
    l, t, r, b_ = primary_info()["rect"]
    cy = (t + b_) // 2
    res = []
    cases = [
        # (A, packets of A, gap seconds, B, packets of B)
        (10, 15, 0.0, 30, 8),
        (30, 8, 0.0, 10, 12),
        (3, 30, 0.0, 30, 8),
        (30, 8, 0.0, 3, 20),
        (20, 10, 0.0, 20, 8),     # control: no change
        (10, 15, 0.02, 30, 8),
        (10, 15, 0.1, 30, 8),
        (10, 15, 0.5, 30, 8),
        (10, 15, 2.0, 30, 8),
        (30, 8, 0.5, 10, 12),
        (1, 1, 1.0, 30, 8),       # from (almost) rest
        (20, 10, 0.0, -20, 8),    # direction reversal
        (-10, 15, 0.0, 30, 8),
    ]
    for a, na, gap, bb, nb in cases:
        # start far enough left (or right for leftward runs) to stay on screen
        start_x = l + 60 if (a > 0 or bb > 0) and bb > 0 else r - 60
        if a < 0:
            start_x = (l + r) // 2 + 300
        if bb < 0:
            start_x = (l + r) // 2 - 200
        steps = run(a, na, gap, bb, nb, start_x, cy)
        res.append({"a": a, "n_a": na, "gap": gap, "b": bb, "steps": steps})
        print(a, na, gap, bb, steps)
    with open(out_path, "w") as f:
        json.dump(res, f, indent=1)
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
