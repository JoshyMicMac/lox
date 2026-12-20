"""Generate golden vectors for src/lox-mouse/test_ballistics.c from model.py.

    python make_golden.py ../../src/lox-mouse/golden.txt
"""

import random
import sys

from model import WindowsPointer


def main() -> int:
    rng = random.Random(1234)
    lines = []
    # 1. Steady packets of every size, both directions and diagonals.
    for c in list(range(1, 60)) + [80, 100, 127, 160, 255]:
        for d in ((1, 0), (-1, 0), (0, 1), (1, 1), (2, -1)):
            lines.append("# reset")
            m = WindowsPointer()
            for _ in range(20):
                dx, dy = c * d[0], c * d[1]
                ox, oy = m.report(dx, dy)
                lines.append(f"{dx} {dy} {ox} {oy}")
    # 2. Random hand-like movement (speed changes exercise the segment averaging).
    for _ in range(200):
        lines.append("# reset")
        m = WindowsPointer()
        vx, vy = 0.0, 0.0
        for _ in range(100):
            vx = vx * 0.8 + rng.gauss(0, 6)
            vy = vy * 0.8 + rng.gauss(0, 6)
            dx, dy = int(round(vx)), int(round(vy))
            if rng.random() < 0.05:
                dx, dy = rng.randint(-120, 120), rng.randint(-120, 120)
            ox, oy = m.report(dx, dy)
            lines.append(f"{dx} {dy} {ox} {oy}")
    with open(sys.argv[1], "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {sum(1 for l in lines if not l.startswith('#'))} reports")
    return 0


if __name__ == "__main__":
    sys.exit(main())
