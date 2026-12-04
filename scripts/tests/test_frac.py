"""Tests for scripts/wells/fracfocus.py: frac jobs from the FracFocus CSV download onto the well pages."""
import gzip
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wells import fracfocus as ff  # noqa: E402
from wells import changed  # noqa: E402

HEADER = ('DisclosureId,JobStartDate,JobEndDate,APINumber,StateName,CountyName,OperatorName,WellName,Latitude,Longitude,'
          'Projection,TVD,TotalBaseWaterVolume,TotalBaseNonWaterVolume,FFVersion,FederalWell,IndianWell\n')
ROWS = [
    'a1,12/11/2017 12:00:00 AM,12/17/2017 12:00:00 AM,33061040540000,North Dakota,Mountrail,Liberty Resources,ALBERTSON,48.48,-102.69,NAD83,10000.2,6696703,0,3,False,False\n',
    'a2,3/2/2024 8:15:00 AM,3/9/2024 5:00:00 PM,33061040540000,North Dakota,Mountrail,Silver Hill Energy,ALBERTSON,48.48,-102.69,NAD83,10011,9100000,1250.5,4,False,False\n',
    'b1,6/1/2020 12:00:00 AM,6/5/2020 12:00:00 AM,25083230010000,Montana,Richland,Kraken,MT WELL,47.8,-104.1,NAD83,10500,7000000,,3,False,False\n',
    'c1,1/1/2021 12:00:00 AM,1/2/2021 12:00:00 AM,42123456780000,Texas,Reeves,Someone,TX WELL,31.4,-103.5,NAD83,9000,1,0,3,False,False\n',
]


def fixture_zip(folder: Path) -> Path:
    path = folder / 'FracFocusCSV_2026-11-14.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('DisclosureList_1.csv', HEADER + ''.join(ROWS))
        archive.writestr('readme csv.txt', 'volumes in gallons')
        archive.writestr('FracFocusRegistry_1.csv', 'not read\n')
    return path


class ExtractTests(unittest.TestCase):
    def test_keeps_north_dakota_and_montana_as_disclosed(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = ff.extract(fixture_zip(Path(tmp)))
        self.assertEqual(sorted(data['wells']), ['2508323001', '3306104054'])          # Texas left out
        jobs = data['wells']['3306104054']
        self.assertEqual([j['start'] for j in jobs], ['2017-12-11', '2024-03-02'])        # oldest first
        self.assertEqual(jobs[0]['tvd'], 10000.2)                                         # not rounded
        self.assertEqual(jobs[0]['water'], 6696703)
        self.assertEqual(jobs[1]['nonWater'], 1250.5)
        self.assertIsNone(data['wells']['2508323001'][0]['nonWater'])                     # blank stays blank
        self.assertEqual(data['source']['downloaded'], '2026-11-14')
        self.assertEqual(data['counts']['disclosures'], 3)
        self.assertEqual(data['counts']['latestJobEnd'], '2024-03-09')

    def test_dates(self):
        self.assertEqual(ff.iso_date('10/25/2010 2:00:43 PM'), '2010-10-25')
        self.assertEqual(ff.iso_date('2024-03-09T00:00:00'), '2024-03-09')
        self.assertIsNone(ff.iso_date('2/30/2024 12:00:00 AM'))
        self.assertIsNone(ff.iso_date(''))


class PageTests(unittest.TestCase):
    def test_attach_and_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = ff.extract(fixture_zip(Path(tmp)))
            out = Path(tmp) / 'well-frac.json.gz'
            with gzip.open(out, 'wt', encoding='utf-8') as handle:
                json.dump(data, handle)
            loaded = ff.load_frac(out)
        wells = [{'file': '33552', 'api_full': '33061040540000'}, {'file': '9', 'api': '33053000010000'}]
        stats = ff.attach(wells, loaded)
        self.assertEqual(stats['wellsWithFrac'], 1)
        self.assertEqual(stats['notInLayer'], 1)                                          # the Montana well is not in this list
        html = ff.frac_panel({'frac': {'downloaded': '2026-11-14'}, 'format_date': lambda d: d}, wells[0])
        self.assertIn('<h2>Frac jobs</h2>', html)
        self.assertIn('6,696,703', html)
        self.assertIn('10,000.2', html)
        self.assertIn('Non-water base (gal)', html)                                       # shown because one job has some
        self.assertIn('download of 2026-11-14', html)
        self.assertIn('more than one disclosure', html)
        self.assertEqual(ff.frac_panel({}, wells[1]), '')                                 # no disclosure, no panel


class ChangedTests(unittest.TestCase):
    def test_a_new_frac_file_is_a_change(self):
        live = {'archives': [{'kind': 'wells', 'sha256': 'a' * 64}], 'data': {'generated': 'g'}, 'frac': {'generated': 'old'}}
        provenance = {'archives': [{'kind': 'wells', 'sha256': 'a' * 64}]}
        self.assertTrue(changed.compare(live, provenance, 'g', None, None, None, 'old')[0])
        self.assertFalse(changed.compare(live, provenance, 'g', None, None, None, 'new')[0])


if __name__ == '__main__':
    unittest.main()
