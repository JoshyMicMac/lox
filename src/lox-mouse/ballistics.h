/* Windows 10/11 pointer ballistics ("Enhance pointer precision"), as measured.
 *
 * Reference model and measurements: tools/winmouse/ (model.py and the JSON files in data/).
 * Validated report-for-report against Windows 11 (122/122 recorded runs).
 *
 * Per mouse report (dx, dy in counts):
 *   speed s = max(|dx|,|dy|) + min(|dx|,|dy|)/2      (empty reports are ignored)
 *   x = s / 3.5, k = curve segment containing x (last segment extends past the end)
 *   Y = L_k(x), or (L_k(x) + L_p(x)) / 2 if the previous report's segment p < k
 *   pixels = Y * scale (0.8 = 96/120 at 100% display scale, pointer speed 10/20),
 *   split over the axes as dx*pixels/s, dy*pixels/s,
 *   plus the carried remainder, truncated toward zero; the new remainder is kept.
 */
#ifndef LOX_BALLISTICS_H
#define LOX_BALLISTICS_H

#include <math.h>
#include <stdlib.h>

#define LOX_CURVE_POINTS 5

/* Stock Windows 10/11 SmoothMouseXCurve / SmoothMouseYCurve (16.16 fixed point). */
static const double LOX_CURVE_X[LOX_CURVE_POINTS] = {
    0.0, 0x6E15 / 65536.0, 0x14000 / 65536.0, 0x3DC29 / 65536.0, 0x280000 / 65536.0};
static const double LOX_CURVE_Y[LOX_CURVE_POINTS] = {
    0.0, 0x111FD / 65536.0, 0x42400 / 65536.0, 0x12FC00 / 65536.0, 0x1BBC000 / 65536.0};

struct lox_ballistics {
    double scale;   /* 0.8 = Windows default */
    int prev_seg;   /* curve segment of the previous report (1..4) */
    double rx, ry;  /* carried sub-pixel remainders */
};

static inline void lox_ballistics_init(struct lox_ballistics *b, double scale)
{
    b->scale = scale;
    b->prev_seg = LOX_CURVE_POINTS - 1;
    b->rx = b->ry = 0.0;
}

static inline int lox_curve_segment(double x)
{
    for (int k = 1; k < LOX_CURVE_POINTS; k++)
        if (x <= LOX_CURVE_X[k])
            return k;
    return LOX_CURVE_POINTS - 1;
}

static inline double lox_curve_line(int k, double x)
{
    const double *X = LOX_CURVE_X, *Y = LOX_CURVE_Y;
    return Y[k - 1] + (Y[k] - Y[k - 1]) * (x - X[k - 1]) / (X[k] - X[k - 1]);
}

/* Windows-accelerated output for one report. */
static inline void lox_ballistics_apply(struct lox_ballistics *b, int dx, int dy, int *ox, int *oy)
{
    if (dx == 0 && dy == 0) {
        *ox = *oy = 0;
        return;
    }
    double ax = abs(dx), ay = abs(dy);
    double s = (ax > ay ? ax : ay) + (ax > ay ? ay : ax) / 2.0;
    double x = s / 3.5;
    int k = lox_curve_segment(x);
    double y = lox_curve_line(k, x);
    if (b->prev_seg < k)
        y = (y + lox_curve_line(b->prev_seg, x)) / 2.0;
    b->prev_seg = k;

    double out = y * b->scale;
    double fx = dx * out / s + b->rx;
    double fy = dy * out / s + b->ry;
    *ox = (int)trunc(fx);
    *oy = (int)trunc(fy);
    b->rx = fx - *ox;
    b->ry = fy - *oy;
}

#endif
