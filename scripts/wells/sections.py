"""Where each township's sections lie: /wells/sections.json, for land feeds on bakkensubsurface.com.

A land feed (bakken-site worker/feeds.js, /feeds/changes.xml?t=153&r=95&s=10&miles=2) follows the wells within a few
miles of a section. The well index has every well's published surface location and legal location ("NWNW Sec 28
T153N R91W"), so each township's grid can be placed from its own wells: a least-squares affine map from the schematic
grid (x east and y south, in miles from the township's centre; a well placed in its quarter-quarter by qq_position) to
latitude and longitude. Wells more than OUTLIER_MILES from the first fit (a mistyped legal location) are dropped and
the map fitted again. A township with fewer wells is anchored on them with a plain grid, and one with none borrows
from the fitted townships in its own row (build() says how well each does).

    {"v": 1, "built": "2026-12-04", "townships": {"153N95W": [lat, lon, dlat_dx, dlat_dy, dlon_dx, dlon_dy, how], ...}}

lat, lon is the township's centre; a point x miles east and y miles south of it is at
lat + dlat_dx * x + dlat_dy * y, lon + dlon_dx * x + dlon_dy * y. how: 1 fitted, 2 anchored on few wells, 0 borrowed.
"""
from __future__ import annotations

import math
from statistics import median

from wells import townships as tws

OUTLIER_MILES = 1.0
MIN_WELLS = 6          # after outliers are dropped
MIN_SECTIONS = 3       # in different sections, so the grid is not fitted along a line
BORROW_RANGES = 2      # how many ranges east or west a township without its own fit may borrow from
MILES_PER_DEGREE_LAT = 69.05


def key(t, r, td='N', rd='W') -> str:
    return f'{t}{td}{r}{rd}'


def grid_xy(section, qq):
    """Miles east and south of the township's centre for a well in this section and quarter-quarter."""
    col, row = tws.CELL[section]
    fx, fy, _ = tws.qq_position(qq)
    return col + fx - 3.0, row + fy - 3.0


def section_xy(section):
    col, row = tws.CELL[section]
    return col + 0.5 - 3.0, row + 0.5 - 3.0


def _solve3(m, v):
    """Solve a 3x3 system by Cramer's rule; None when singular."""
    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-9:
        return None
    out = []
    for i in range(3):
        mi = [row[:] for row in m]
        for r in range(3):
            mi[r][i] = v[r]
        out.append(det(mi) / d)
    return out


def _fit(points):
    """points: [(x, y, lat, lon)] -> (lat0, a, b, lon0, c, d) by least squares, or None."""
    n = len(points)
    sx = sum(p[0] for p in points); sy = sum(p[1] for p in points)
    sxx = sum(p[0] * p[0] for p in points); syy = sum(p[1] * p[1] for p in points); sxy = sum(p[0] * p[1] for p in points)
    normal = [[n, sx, sy], [sx, sxx, sxy], [sy, sxy, syy]]
    lat = _solve3(normal, [sum(p[2] for p in points), sum(p[0] * p[2] for p in points), sum(p[1] * p[2] for p in points)])
    lon = _solve3(normal, [sum(p[3] for p in points), sum(p[0] * p[3] for p in points), sum(p[1] * p[3] for p in points)])
    if lat is None or lon is None:
        return None
    return (*lat, *lon)


def place(fit, x, y):
    lat0, a, b, lon0, c, d = fit
    return lat0 + a * x + b * y, lon0 + c * x + d * y


def miles_apart(lat1, lon1, lat2, lon2):
    dy = (lat1 - lat2) * MILES_PER_DEGREE_LAT
    dx = (lon1 - lon2) * MILES_PER_DEGREE_LAT * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _plausible(fit):
    """A mile east and a mile south should each be about a mile, at right angles."""
    lat0, a, b, lon0, c, d = fit
    k = math.cos(math.radians(lat0))
    east = math.hypot(a * MILES_PER_DEGREE_LAT, c * MILES_PER_DEGREE_LAT * k)
    south = math.hypot(b * MILES_PER_DEGREE_LAT, d * MILES_PER_DEGREE_LAT * k)
    skew = max(abs(a) * MILES_PER_DEGREE_LAT, abs(d) * MILES_PER_DEGREE_LAT * k)
    return 0.85 < east < 1.15 and 0.85 < south < 1.15 and skew < 0.15 and b < 0 and c > 0


def fit_township(tw):
    """(fit, wells used, median miles off) for one township, or None."""
    points = [(*grid_xy(w['section'], w.get('qq')), w['lat'], w['lon'])
              for w in tw['wells'] if w.get('lat') is not None and w.get('lon') is not None and w.get('section') in tws.CELL]
    if len(points) < MIN_WELLS:
        return None
    fit = _fit(points)
    if fit is None:
        return None
    kept = [p for p in points if miles_apart(*place(fit, p[0], p[1]), p[2], p[3]) <= OUTLIER_MILES]
    sections = {(round(p[0]), round(p[1])) for p in kept}
    if len(kept) < MIN_WELLS or len(sections) < MIN_SECTIONS:
        return None
    fit = _fit(kept)
    if fit is None or not _plausible(fit):
        return None
    off = median(miles_apart(*place(fit, p[0], p[1]), p[2], p[3]) for p in kept)
    return fit, len(kept), off



def _row(fit, flag):
    """The file's row: [lat, lon, dlat_dx, dlat_dy, dlon_dx, dlon_dy, how]."""
    lat0, a, b, lon0, c, d = fit
    return [round(lat0, 6), round(lon0, 6), round(a, 7), round(b, 7), round(c, 7), round(d, 7), flag]


def _located(tw):
    return [w for w in tw['wells'] if w.get('lat') is not None and w.get('lon') is not None and w.get('section') in tws.CELL]


def plain_grid(lat):
    """Mile sections, north up, at this latitude: the slopes of a grid with no fit of its own."""
    return (lat, 0.0, -1 / MILES_PER_DEGREE_LAT, 0.0, 1 / (MILES_PER_DEGREE_LAT * math.cos(math.radians(lat))), 0.0)


def anchor(slopes, wells):
    """A township placed on its own few wells with the given grid direction and scale.

    The centre is the median of what each well says it is; with three or more wells, those more than OUTLIER_MILES from
    that are dropped first. Held out on 300 fitted North Dakota townships with a plain grid, one well put every section
    of the township within 0.37 mile of the full fit 90% of the time (three wells, 0.35); a neighbour's fitted
    direction and scale did no better."""
    _, a, b, _, c, d = slopes
    says = [(w['lat'] - a * x - b * y, w['lon'] - c * x - d * y) for w in wells for x, y in [grid_xy(w['section'], w.get('qq'))]]
    if not says:
        return None
    lat0, lon0 = median(p[0] for p in says), median(p[1] for p in says)
    if len(says) >= 3:
        kept = [p for p in says if miles_apart(p[0], p[1], lat0, lon0) <= OUTLIER_MILES]
        if kept:
            lat0, lon0 = median(p[0] for p in kept), median(p[1] for p in kept)
    return lat0, a, b, lon0, c, d


def build(townships, *, built: str):
    """townships: tws.attach's result. Returns (the file's dict, a report).

    Three ways to place a township, best first (the row's last value):
      1  fitted to its own wells (six or more located wells in three or more sections)
      2  anchored on its own one to five wells, on a plain north-up grid of mile sections
      0  no located wells: borrowed from the fitted townships beside it in the same row, six miles a range, averaged
         when there is one on each side. Only east and west: north or south crosses the survey's correction lines,
         where the grid jogs by up to three miles (held out on 926 pairs: 90% within 0.25 mile east-west, 2.7 miles
         north-south).
    """
    fitted, offs = {}, []
    for tw in townships.values():
        found = fit_township(tw)
        if found:
            fitted[key(tw['t'], tw['r'], tw['td'], tw['rd'])] = (tw, found[0])
            offs.append(found[2])
    out = {k: _row(fit, 1) for k, (tw, fit) in fitted.items()}
    by_row = {}
    for other, fit in fitted.values():
        by_row.setdefault((other['state'], other['td'], other['t'], other['rd']), {})[other['r']] = fit
    anchored = borrowed = 0
    for tw in townships.values():
        k = key(tw['t'], tw['r'], tw['td'], tw['rd'])
        if k in out:
            continue
        wells = _located(tw)
        if wells:
            out[k] = _row(anchor(plain_grid(median(w['lat'] for w in wells)), wells), 2)
            anchored += 1
            continue
        row = by_row.get((tw['state'], tw['td'], tw['t'], tw['rd']), {})
        east_sign = -1.0 if tw['rd'] == 'W' else 1.0           # a range further west is six miles west
        for gap in range(1, BORROW_RANGES + 1):
            near = [(tw['r'] - r, row[r]) for r in (tw['r'] - gap, tw['r'] + gap) if r in row]
            if near:
                points = [place(fit, east_sign * 6.0 * dr, 0.0) for dr, fit in near]
                _, a, b, _, c, d = near[0][1]
                out[k] = _row((sum(p[0] for p in points) / len(points), a, b, sum(p[1] for p in points) / len(points), c, d), 0)
                borrowed += 1
                break
    data = {'v': 1, 'built': built, 'townships': dict(sorted(out.items()))}
    report = {'fitted': len(fitted), 'anchored': anchored, 'borrowed': borrowed, 'unplaced': len(townships) - len(out),
              'medianMilesOff': round(median(offs), 3) if offs else None}
    return data, report

def section_centre(data, t, r, s, td='N', rd='W'):
    """(lat, lon, how) of a section's centre from the file, or None. The Worker does the same in JavaScript."""
    row = data['townships'].get(key(t, r, td, rd))
    if not row or s not in tws.CELL:
        return None
    lat, lon, a, b, c, d, fitted = row
    x, y = section_xy(s)
    return lat + a * x + b * y, lon + c * x + d * y, fitted
