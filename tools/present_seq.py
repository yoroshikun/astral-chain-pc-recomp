"""Reads an AC_PRESENT_SEQ recording (runtime/gfx_present.c: s<n>.png per blit and seq.tsv) of frame generation and
reports, for the pictures the display showed:

- the cadence: the display's interval from each frame made to the game frame after it and from that to the next frame
  made, which should both be the step between pictures (half the game's frame period at 2x);
- the latency: when each was on screen after the set's first blit (the same point of the present thread in any scheme);
- the order of the content: where each frame made sits between the game frames around it, as t = shift(G0 -> M) /
  shift(G0 -> G1) of a vertical strip of the picture (phase correlation, sub-pixel). 0.5: halfway; below 0 or above 1:
  outside the pair, out of order. Needs a camera pan to measure (sets with less than a pixel of motion are skipped).

    python tools/present_seq.py <recording dir> [left|right|middle]

docs/macos.md has the run that made the recordings."""
import csv
import statistics
import sys
from collections import Counter

import numpy as np
from PIL import Image


def load(d, i, strip):
    a = np.asarray(Image.open('%s/s%04d.png' % (d, i)).convert('L'), dtype=np.float32)
    h, w = a.shape
    cols = {'left': slice(0, w * 3 // 10), 'right': slice(w * 7 // 10, w), 'middle': slice(w // 10, w * 9 // 10)}[strip]
    return a[h // 8: h * 7 // 8, cols]


def sub(c, i):   # the peak's sub-pixel offset from a parabola through it and its neighbours
    l, m, r = c[i - 1], c[i], c[(i + 1) % len(c)]
    den = l - 2 * m + r
    return 0.0 if den == 0 else 0.5 * (l - r) / den


def shift_x(a, b):   # how far b's content moved right of a's
    win = np.hanning(a.shape[1])[None, :] * np.hanning(a.shape[0])[:, None]
    x = np.fft.fft2((b - b.mean()) * win) * np.conj(np.fft.fft2((a - a.mean()) * win))
    r = np.fft.ifft2(x / (np.abs(x) + 1e-6)).real
    py, px = np.unravel_index(np.argmax(r), r.shape)
    fx = px + sub(r[py, :], px)
    return fx - r.shape[1] if fx > r.shape[1] / 2 else fx


def main():
    d = sys.argv[1].rstrip('/')
    strip = sys.argv[2] if len(sys.argv) > 2 else 'left'
    rows = list(csv.DictReader(open(d + '/seq.tsv'), delimiter='\t'))
    shown = [r for r in rows if float(r['shown_ms']) >= 0]
    mg, gm = Counter(), Counter()
    for a, b in zip(shown, shown[1:]):
        dt = round(float(b['shown_ms']) - float(a['shown_ms']), 1)
        if a['showed'] == 'made' and b['showed'] == 'game-after': mg[dt] += 1
        if a['showed'] == 'game-after' and b['showed'] == 'made': gm[dt] += 1
    gg = sorted(float(b['shown_ms']) - float(a['shown_ms']) for a, b in zip(shown, shown[2:])
                if a['showed'] == b['showed'] == 'game-after')
    step = gg[len(gg) // 2] / 2 if gg else 0
    even = sum(v for k, v in list(mg.items()) + list(gm.items()) if abs(k - step) < 1)
    fmt = lambda c: ', '.join('%.1f ms x%d' % kv for kv in sorted(c.items()))
    print('made -> game: %s\ngame -> made: %s' % (fmt(mg), fmt(gm)))
    print('even (%.1f ms) intervals: %d of %d' % (step, even, sum(mg.values()) + sum(gm.values())))

    m, g = [], []
    for a, b in zip(rows, rows[1:]):
        if a['showed'] == 'made' and b['showed'] == 'game-after' and float(a['lag_ms']) >= 0 <= float(b['lag_ms']):
            t0 = float(a['blit_ms'])
            m.append(float(a['flip_ms']) + float(a['lag_ms']) - t0)
            g.append(float(b['flip_ms']) + float(b['lag_ms']) - t0)
    span = (float(rows[-1]['blit_ms']) - float(rows[0]['blit_ms'])) / 1000
    if m:
        print('on screen after the set\'s first blit: frame made %.1f ms, game frame %.1f ms (medians); %.1f game frames/s'
              % (statistics.median(m), statistics.median(g), sum(r['showed'] == 'game-after' for r in rows) / span))

    ts = []
    for i in range(1, len(rows) - 1):
        if (rows[i]['showed'], rows[i - 1]['showed'], rows[i + 1]['showed']) != ('made', 'game-after', 'game-after'):
            continue
        g0, mm, g1 = load(d, i - 1, strip), load(d, i, strip), load(d, i + 1, strip)
        whole = shift_x(g0, g1)
        if abs(whole) >= 1.0: ts.append(shift_x(g0, mm) / whole)
    if ts:
        ts = np.array(ts)
        print('frames made between their game frames (%s strip): %d measured, t median %.2f; outside 0..1: %d'
              % (strip, len(ts), np.median(ts), int(((ts < -0.1) | (ts > 1.1)).sum())))


if __name__ == '__main__':
    main()
