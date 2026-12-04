"""Offline tests for Montana wells on bakkensubsurface.com/wells/ (scripts/wells/montana.py, build --layout site --montana)."""
from __future__ import annotations

import gzip
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wells import build_well_pages as bwp  # noqa: E402
from wells import fixture  # noqa: E402
from wells import montana as mtw  # noqa: E402

MONTHS = 4


def montana_fixture(path: Path):
    """Three wells: a producing Bakken horizontal with a completion report and FracFocus water, a plugged dry hole south
    of the baseline, and a permit with no township."""
    data = {
        'version': 1, 'kind': 'montana-well-index', 'state': 'MT', 'built': '2026-11-25', 'generated': '2026-11-25T12:00:00Z',
        'source': {'title': 'Montana Board of Oil and Gas Conservation, public files', 'retrieved': '2026-11-19'},
        'production': {'firstMonth': '2026-05', 'lastMonth': '2026-08', 'months': MONTHS, 'note': 'test'},
        'completions': {'note': 'Read by machine from the completion report.', 'kindNote': 'String names follow North Dakota\'s rule.',
                        'fracfocusNote': 'Frac water as the operator disclosed it.'},
        'counts': {'wells': 3},
        'wells': [
            {'api': '2508322812', 'api14': '25083228120000', 'name': 'Vandal 1-16H', 'operator': 'Swanson Oil & Gas LLC', 'status': 'Producing',
             'type': 'Oil', 'slant': 'Horizontal', 'county': 'Richland', 'twp': 23, 'twpDir': 'N', 'rng': 53, 'rngDir': 'E', 'sec': 16,
             'qtr': 'NE NW', 'field': 'Elm Coulee', 'spudded': '2010-01-11', 'td': 14310, 'lat': 47.6, 'lon': -104.4,
             'wellFile': 'https://bogfiles.dnrc.mt.gov/Well_Data/2508322812/2508322812.pdf',
             'production': {'api': '2508322812', 'pools': ['Bakken'], 'first': '2026-05', 'last': '2026-08', 'reported': 3,
                            'v': {'oil': [900, None, 800, 0], 'water': [300, None, 280, 0], 'gas': [500, None, 450, 0], 'days': [31, None, 31, 0]}},
             'completion': {'page': 2, 'reports': 1, 'completed': '2010-04-15',
                            'casing': [{'kind': 'surface', 'size': 9.625, 'top': None, 'bottom': 1454, 'weight': 36.0, 'grade': 'K-55'}],
                            'intervals': [{'top': 10671, 'bottom': 14308, 'openHole': False}],
                            'treatments': [{'top': 10671, 'bottom': 14308, 'kind': 'acid and frac'}], 'stages': None, 'sand': 30000, 'water': None,
                            'test': {'oil': 93.0, 'gas': 50.0, 'water': 2.0, 'hours': 24.0}},
             'fracfocus': {'waterGallons': 618510, 'jobStart': '2012-03-09', 'disclosures': 1}},
            {'api': '2500105000', 'api14': '25001050000000', 'name': 'Benj. C. Crowley 1', 'operator': 'Hagenbarth', 'status': 'P&A - Approved',
             'type': 'Dry Hole', 'slant': 'Vertical', 'county': 'Beaverhead', 'twp': 7, 'twpDir': 'S', 'rng': 10, 'rngDir': 'W', 'sec': 2,
             'qtr': 'SE NW NW', 'td': 812, 'lat': 45.25851, 'lon': -112.7998},
            {'api': '2508399999', 'api14': '25083999990000', 'name': 'New Permit 1H', 'operator': 'Swanson Oil & Gas LLC', 'status': 'Permit to Drill',
             'type': 'Oil', 'county': 'Richland'},
        ],
    }
    with gzip.open(path, 'wt', encoding='utf-8') as handle:
        json.dump(data, handle)


class MontanaPagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        fixture.write_fixture(root / 'dmr', wells=60)
        montana_fixture(root / 'mt.json.gz')
        cls.out = root / 'site'
        cls.report = bwp.build(root / 'dmr', cls.out, 'https://bakkensubsurface.com/wells', layout='site', montana=root / 'mt.json.gz',
                               data=root / 'dmr' / 'well-index-data.json.gz', production=root / 'dmr' / 'well-production.json.gz')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def page(self, rel):
        return (self.out / rel / 'index.html').read_text(encoding='utf-8')

    def test_a_montana_well_page(self):
        html = self.page('25-083-22812')
        self.assertIn('<link rel="canonical" href="https://bakkensubsurface.com/wells/25-083-22812/">', html)
        self.assertIn('Montana · API 25-083-22812-00-00', html)
        self.assertIn('href="/wells/counties/mt-richland/"', html)
        self.assertIn('href="/wells/townships/mt-23n-53e/#section-16"', html)
        self.assertIn('Montana Board of Oil and Gas Conservation production file', html)
        self.assertIn('The file carries amended figures', html)
        self.assertNotIn('NDIC Monthly Production Reports', html)
        tile = '<span class="l">Cumulative gas</span>'
        self.assertIn(tile, html)                                   # the Board's file has no gas sold: no empty share tile
        self.assertNotIn('Gas sold, last 12 months', html)
        self.assertIn('<small>Oil, water, gas, days, and the rate and ratios</small>', html)
        nd = self.page(next(p.name for p in self.out.iterdir() if p.name.startswith('33-') and 'Gas sold, last 12 months' in self.page(p.name)))
        self.assertNotIn(tile, nd)
        self.assertIn('<h2>Completion report</h2>', html)
        self.assertIn('href="https://bogfiles.dnrc.mt.gov/Well_Data/2508322812/2508322812.pdf#page=2"', html)   # opens the cited page
        self.assertIn('9⅝ in, 36.0 lb/ft, K-55', html)
        self.assertIn('10,671 – 14,308 ft', html)
        self.assertIn('<h3>Treated intervals</h3><ul class="plain"><li>10,671 – 14,308 ft · acid and frac</li></ul>', html)
        self.assertIn('618,510 gal', html)
        self.assertIn('/viewer/?dataset=full&amp;well=2508322812', html)
        self.assertIn('Board\'s scanned well file (PDF)', html)
        self.assertNotIn('NDIC file', html)
        self.assertEqual(html.count('<!--site-header-->'), 1)
        # the viewer card says how Montana's wells are drawn there: surveyed where read, else the state's line
        self.assertIn('a surveyed path where the well file has been read by machine (not checked by a person), otherwise the state\'s simplified line', html)
        self.assertNotIn('drawn on the state\'s simplified lines beside', html)

    def test_pages_name_the_boards_online_database_where_the_file_follows_it(self):
        # the fixture is built on the Board's files alone: one retrieval day, the old wording
        well = self.page('25-083-22812')
        self.assertIn('Well records and production: Montana Board of Oil and Gas Conservation, free public files retrieved <!--wells:mt-files-->.', well)
        self.assertIn('<b>2026-11-19</b><span>Montana Board files</span>', self.page('.').replace('\n', ''))
        source = {'retrieved': '2026-11-19', 'wellRecords': {'retrieved': '2026-11-30'},
                  'inputs': [{'file': 'MT_CompleteWellList.zip', 'issued': '2026-10-16'}, {'file': 'MT_Historical_Production.zip', 'issued': '2026-11-16'}]}
        text = mtw.montana_sources({'montana_source': source})
        self.assertIn('Status, operator, well name and well type are as its online database had them on <!--wells:mt-records-->.', text)
        self.assertIn('come from its well list of <!--wells:mt-list-->, and from the database for wells permitted or finished since.', text)
        self.assertIn('Production: the Board\'s free public files retrieved <!--wells:mt-files-->.', text)
        self.assertFalse(re.search(r'20\d\d-\d\d-\d\d', text))                            # no day is written into the page itself
        self.assertEqual(bwp.montana_tile(source), ('2026-11-30', 'Montana Board records'))
        self.assertEqual(bwp.montana_tile({'retrieved': '2026-11-19'}), ('2026-11-19', 'Montana Board files'))
        self.assertEqual((mtw.records_day(source), mtw.list_issued(source), mtw.records_day({}), mtw.list_issued({})), ('2026-11-30', '2026-10-16', None, None))

    def test_a_well_title_names_the_operator_and_the_api_number_as_people_type_it(self):
        self.assertEqual(mtw.well_title('ALBERT NORTH 27-28-29 1H', 'DEVON ENERGY WILLISTON, L.L.C.', 'McKenzie County, ND', '33-053-10793-00-00'),
                         'ALBERT NORTH 27-28-29 1H · DEVON ENERGY WILLISTON, L.L.C. · McKenzie County, ND · API 33-053-10793')
        self.assertEqual(mtw.well_title('Old Well 1', None, 'North Dakota', '—'), 'Old Well 1 · North Dakota')      # no operator, no API number
        self.assertEqual(mtw.well_title('No Api 2', 'Someone', 'Hill County, MT', None), 'No Api 2 · Someone · Hill County, MT')
        self.assertIn('<title>Vandal 1-16H · Swanson Oil &amp; Gas LLC · Richland County, MT · API 25-083-22812</title>', self.page('25-083-22812'))

    def test_a_montana_township_states_no_unit_count(self):
        # The unit and order data is North Dakota's: "0 spacing units" on a Montana township contradicted its land page.
        township = self.page('townships/mt-23n-53e')
        self.assertNotIn('spacing units,', township.split('<p class="lede">')[1].split('</p>')[0])
        self.assertNotIn('<span>spacing units</span>', township)
        nd = next(p for p in (self.out / 'townships').iterdir() if p.name.startswith('nd-'))
        self.assertIn(' spacing units, ', (nd / 'index.html').read_text(encoding='utf-8').split('<p class="lede">')[1].split('</p>')[0])
        # a North Dakota well page says what the bracketed letters are; the unit pages' county link is a real county page
        well = self.page(next(p.name for p in self.out.iterdir() if p.name.startswith('33-')))
        self.assertIn('Letters in brackets are NDIC\'s own codes for the status and well type.', well)
        for unit in (self.out / 'units').glob('dsu-*/index.html'):
            for slug in re.findall(r'href="/wells/counties/([^"/]+)/"', unit.read_text(encoding='utf-8')):
                self.assertTrue((self.out / 'counties' / slug / 'index.html').exists(), (unit.parent.name, slug))
        self.assertIn('.scroll{overflow-x:auto}', (self.out / 'assets' / 'well.css').read_text(encoding='utf-8'))

    def test_outside_the_basin_and_south_of_the_baseline(self):
        html = self.page('25-001-05000')
        self.assertNotIn('well=2500105000', html)          # Beaverhead is not in the viewer's Montana layer
        self.assertIn('href="/wells/townships/mt-7s-10w/#section-2"', html)
        self.assertIn('class="badge off"', html)
        township = self.page('townships/mt-7s-10w')
        self.assertIn('Township 7 South, Range 10 West', township)
        self.assertIn('Montana townships run north or south', township)
        permit = self.page('25-083-99999')
        self.assertIn('has no production rows', permit)
        self.assertNotIn('<h2>Completion report</h2>', permit)

    def test_follow_links_name_the_well_the_county_and_the_operator(self):
        feed = 'https://bakkensubsurface.com/feeds/changes.xml'
        well = self.page('25-083-22812')
        self.assertIn(f'<a href="{feed}?well=25-083-22812">Follow changes to this well</a>', well)
        self.assertIn(f'<link rel="alternate" type="application/atom+xml" title="Changes to ', well)
        self.assertEqual(well.count('class="follow-line"'), 1)
        county = self.page('counties/mt-richland')
        self.assertIn(f'href="{feed}?county=Richland&amp;state=MT"', county)      # both states have a Richland County
        operator = self.page('operators/swanson-oil-gas-llc')
        self.assertIn(f'href="{feed}?operator=swanson-oil-gas-llc"', operator)
        self.assertIn('href="https://bakkensubsurface.com/follow/"', self.page('changes'))

    def test_counties_operators_and_search(self):
        county = self.page('counties/mt-richland')
        self.assertIn('well records in Richland, Montana', county)
        operator = (self.out / 'operators' / 'swanson-oil-gas-llc' / 'index.html').read_text(encoding='utf-8')
        self.assertIn("the Montana Board's well list", operator)
        self.assertIn('1</b><span>permitted, not drilled', operator)
        index = json.loads((self.out / 'index.json').read_text(encoding='utf-8'))
        montana = [row for row in index['wells'] if row[1].startswith('25')]
        self.assertEqual(len(montana), 3)
        self.assertTrue(all(row[2] is None for row in montana))
        self.assertEqual(index['countyStates'][montana[0][4]], 'MT')
        self.assertTrue(all('-' in t and not t.startswith('7-') for t in index['townships']))   # North Dakota's only
        search = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('Find any well in North Dakota or Montana.', search)
        self.assertEqual(self.report['montana']['wells'], 3)

    def test_north_dakota_pages_keep_their_wording(self):
        nd = next(p for p in self.out.iterdir() if p.name.startswith('33-'))
        html = (nd / 'index.html').read_text(encoding='utf-8')
        self.assertIn('NDIC file', html)
        self.assertIn('/wells/counties/nd-', html)

    def test_daily_dates_stay_out_of_the_pages(self):
        # Every page carrying the day's date would differ every day, and each daily publish would rewrite all of them in KV.
        today = self.report['generated'][:10] if 'generated' in self.report else None
        for rel in ('25-083-22812', next(p.name for p in self.out.iterdir() if p.name.startswith('33-'))):
            html = self.page(rel)
            self.assertIn('built <!--wells:built-->', html, rel)
            if today:
                self.assertNotIn(f'built {today}', html, rel)
        nd = self.page(next(p.name for p in self.out.iterdir() if p.name.startswith('33-')))
        self.assertIn('public GIS download retrieved <!--wells:retrieved-->.', nd)
        stamp = json.loads((self.out / 'stamp.json').read_text(encoding='utf-8'))
        self.assertEqual(set(stamp), {'built', 'wellsRetrieved', 'wellsLayerDate', 'productionGenerated', 'montanaGenerated', 'montanaRetrieved',
                                      'montanaRecords', 'montanaListIssued'})
        self.assertEqual((stamp['montanaRecords'], stamp['montanaListIssued']), (None, None))   # a file built on the well list alone
        self.assertEqual(stamp['montanaGenerated'], '2026-11-25T12:00:00Z')
        self.assertEqual(stamp['montanaRetrieved'], '2026-11-19')

    def test_well_json_carries_the_page(self):
        mt = json.loads((self.out / '25-083-22812' / 'well.json').read_text(encoding='utf-8'))
        self.assertEqual((mt['state'], mt['api'], mt['ndicFileNumber'], mt['status'], mt['county']),
                         ('MT', '25-083-22812-00-00', None, 'Producing', 'Richland'))
        self.assertEqual(mt['location']['datum'], 'NAD83')
        p = mt['production']
        self.assertEqual((p['firstMonth'], p['lastMonth'], p['months']), ('2026-05', '2026-08', ['2026-05', '2026-06', '2026-07', '2026-08']))
        self.assertEqual(p['series']['oil'], [900, None, 800, 0])
        self.assertEqual(set(p['series']), {'oil', 'gas', 'water', 'days'})        # no empty gas sold or flared columns
        self.assertEqual(p['formations'], ['Bakken'])
        self.assertEqual(mt['completion']['page'], 2)
        self.assertEqual(mt['fracfocus']['waterGallons'], 618510)
        self.assertEqual(mt['page'], 'https://bakkensubsurface.com/wells/25-083-22812/')
        self.assertEqual(mt['terms'], 'https://bakkensubsurface.com/terms/')
        self.assertNotIn('units', mt)
        self.assertNotIn('orders', mt)
        permit = json.loads((self.out / '25-083-99999' / 'well.json').read_text(encoding='utf-8'))
        self.assertIsNone(permit['production'])
        self.assertIsNone(permit['location'])
        nd_dir = next(p for p in self.out.iterdir() if p.name.startswith('33-') and json.loads((p / 'well.json').read_text(encoding='utf-8'))['production'])
        nd = json.loads((nd_dir / 'well.json').read_text(encoding='utf-8'))
        self.assertEqual(nd['state'], 'ND')
        self.assertTrue(nd['ndicFileNumber'])
        self.assertIn('gasSold', nd['production']['series'])
        self.assertIn('pools', nd['production'])
        self.assertTrue(all(len(v) == len(nd['production']['months']) for v in nd['production']['series'].values()))
        self.assertTrue(all(set(n) == {'slug', 'name', 'operator', 'state', 'miles'} for n in nd['nearby']))
        # the same wells as the search index, one file each
        index = json.loads((self.out / 'index.json').read_text(encoding='utf-8'))
        self.assertEqual(len(index['wells']), sum(1 for p in self.out.glob('*/well.json')))

    def test_montana_needs_the_site_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture.write_fixture(root / 'dmr', wells=60)
            montana_fixture(root / 'mt.json.gz')
            with self.assertRaises(bwp.BuildError):
                bwp.build(root / 'dmr', root / 'out', 'https://example.github.io/repo', montana=root / 'mt.json.gz')

    def test_helpers(self):
        self.assertEqual(mtw.pipe(9.625), '9⅝')
        self.assertEqual(mtw.pipe(5.5), '5½')
        self.assertEqual(mtw.pipe(7.0), '7')
        self.assertEqual(mtw.legal_text({'twp': 23, 'twpDir': 'N', 'rng': 53, 'rngDir': 'E', 'sec': 16, 'qtr': 'NE NW'}), 'NE NW Sec 16 T23N R53E')
        self.assertEqual(mtw.legal_text({'county': 'Richland'}), '')


if __name__ == '__main__':
    unittest.main()


class MontanaRebuildTest(unittest.TestCase):
    """A rebuild of the Montana index rewrites only the wells whose content changed (2026-11-28: the feed's build time in
    every well.json made one rebuild write 29,104 KV keys for 7,689 changed wells)."""

    def build(self, root: Path, name: str, change=None) -> dict:
        index = json.loads(gzip.decompress((root / 'mt.json.gz').read_bytes()))
        index['built'], index['generated'] = '2026-11-28', f'2026-11-28T0{len(name)}:00:00Z'   # a later rebuild
        if change:
            change(index)
        (root / f'{name}.json.gz').write_bytes(gzip.compress(json.dumps(index).encode('utf-8')))
        out = root / name
        bwp.build(root / 'dmr', out, 'https://bakkensubsurface.com/wells', layout='site', montana=root / f'{name}.json.gz',
                  data=root / 'dmr' / 'well-index-data.json.gz', production=root / 'dmr' / 'well-production.json.gz')
        return {p.relative_to(out).as_posix(): p.read_bytes() for p in out.glob('25-*/*')}

    def test_only_changed_wells_are_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture.write_fixture(root / 'dmr', wells=60)
            montana_fixture(root / 'mt.json.gz')
            first = self.build(root, 'a')
            again = self.build(root, 'bb')
            self.assertEqual(sorted(k for k in first if first[k] != again.get(k)), [], 'a rebuild with nothing new rewrites no Montana file')

            def one_well(index):
                well = next(w for w in index['wells'] if w['api'] == '2508322812')
                well['completion']['sand'] = 31000
            changed = self.build(root, 'ccc', one_well)
            self.assertEqual(sorted(k for k in first if first[k] != changed.get(k)),
                             ['25-083-22812/index.html', '25-083-22812/well.json'], 'a change to one well rewrites that well only')
