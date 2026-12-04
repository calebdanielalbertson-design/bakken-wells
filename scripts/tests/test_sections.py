"""Section locator (scripts/wells/sections.py): townships placed from their wells for land feeds."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wells import build_well_pages as bwp  # noqa: E402
from wells import fixture  # noqa: E402
from wells import sections as secs  # noqa: E402
from wells import townships as tws  # noqa: E402

# A true grid: T153N R95W centred here, slightly rotated, and its row neighbours six miles a range west or east.
CENTRE = (47.95, -102.95)
K = math.cos(math.radians(CENTRE[0]))
TRUE = (CENTRE[0], 0.004 / secs.MILES_PER_DEGREE_LAT, -1 / secs.MILES_PER_DEGREE_LAT,
        CENTRE[1], 1 / (secs.MILES_PER_DEGREE_LAT * K), 0.004 / (secs.MILES_PER_DEGREE_LAT * K))
QQ = ['NWNW', 'NENE', 'SWSW', 'SESE', 'NESW', 'SWNE']


def truth(t, r, x, y):
    """Where a point x miles east and y south of township (t, r)'s centre really is, on the one true grid."""
    return secs.place(TRUE, x - 6.0 * (r - 95), y - 6.0 * (t - 153))


def well(t, r, section, qq, n, *, shift=0.0):
    x, y = secs.grid_xy(section, qq)
    lat, lon = truth(t, r, x + shift, y)
    return {'legal': f'{qq} Sec {section} T{t}N R{r}W', 'lat': lat, 'lon': lon, 'state': 'ND', 'county': 'McKenzie',
            'operator': 'Example', 'display_name': f'W{n}', 'file': str(n)}


def wells_in(t, r, sections, start=0):
    return [well(t, r, s, QQ[i % len(QQ)], start + i) for i, s in enumerate(sections)]


class SectionTests(unittest.TestCase):
    def test_a_township_with_its_own_wells_is_fitted_and_a_mistyped_well_dropped(self):
        wells = wells_in(153, 95, [1, 6, 10, 16, 22, 31, 36, 28])
        wells.append(well(153, 95, 12, 'NWNW', 99, shift=3.0))          # three miles from where its legal location says
        data, report = secs.build(tws.attach(wells, []), built='2026-12-04')
        self.assertEqual(report['fitted'], 1)
        for s in (1, 10, 36):
            lat, lon, how = secs.section_centre(data, 153, 95, s)
            self.assertEqual(how, 1)
            self.assertLess(secs.miles_apart(lat, lon, *truth(153, 95, *secs.section_xy(s))), 0.01, s)

    def test_few_wells_anchor_a_plain_grid(self):
        wells = wells_in(153, 95, [10, 11])
        data, report = secs.build(tws.attach(wells, []), built='2026-12-04')
        self.assertEqual((report['fitted'], report['anchored']), (0, 1))
        lat, lon, how = secs.section_centre(data, 153, 95, 22)
        self.assertEqual(how, 2)
        self.assertLess(secs.miles_apart(lat, lon, *truth(153, 95, *secs.section_xy(22))), 0.1)

    def test_a_township_without_wells_borrows_from_its_row_only(self):
        many = [1, 6, 10, 16, 22, 31, 36, 28]
        wells = wells_in(153, 94, many) + wells_in(153, 96, many, 100) + wells_in(154, 97, many, 200)
        units = [{'id': 'u1', 'lands': ['T153N R95W sections 10, 15']}, {'id': 'u2', 'lands': ['T153N R97W sections 3']}]
        data, report = secs.build(tws.attach(wells, units), built='2026-12-04')
        lat, lon, how = secs.section_centre(data, 153, 95, 15)
        self.assertEqual(how, 0)
        self.assertLess(secs.miles_apart(lat, lon, *truth(153, 95, *secs.section_xy(15))), 0.01)
        # R97W has a fitted neighbour to the north (154N 97W) and one range east (153N 96W): it takes the row's
        self.assertEqual(secs.section_centre(data, 153, 97, 3)[2], 0)
        units = [{'id': 'u3', 'lands': ['T153N R99W sections 3']}]          # only a north-south neighbour: not placed
        data, report = secs.build(tws.attach(wells_in(154, 99, many), units), built='2026-12-04')
        self.assertIsNone(secs.section_centre(data, 153, 99, 3))
        self.assertEqual(report['unplaced'], 1)

    def test_unknown_township_or_section(self):
        data, _ = secs.build(tws.attach(wells_in(153, 95, [10, 11]), []), built='2026-12-04')
        self.assertIsNone(secs.section_centre(data, 150, 95, 10))
        self.assertIsNone(secs.section_centre(data, 153, 95, 37))

    def test_the_site_build_writes_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture.write_fixture(root / 'dmr', wells=120, permits=True)
            report = bwp.build(root / 'dmr', root / 'site', 'https://bakkensubsurface.com/wells', layout='site')
            data = json.loads((root / 'site' / 'sections.json').read_text(encoding='utf-8'))
            self.assertEqual(data['v'], 1)
            self.assertTrue(data['townships'])
            self.assertTrue(all(len(row) == 7 for row in data['townships'].values()))
            self.assertIn('fitted', report['sections'])


if __name__ == '__main__':
    unittest.main()
