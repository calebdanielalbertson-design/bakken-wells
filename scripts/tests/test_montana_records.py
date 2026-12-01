"""Offline tests for scripts/wells/montana_records.py against a stand-in for the Montana Board's site. No request is made
and no real record is used."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wells import montana_records as m  # noqa: E402

HEAD = ('"API #","Wh_Long","Wh_Lat","CoName","Well_Nm","Well_Type","Wl_Status","Dt_Cmp","Field","County","Wh_TR","Wh_Sec","Wh_Qtr",'
        '"Wh_FtNS","Wh_NS","Wh_FtEW","Wh_EW","DTD",\n')
PERMIT_HEAD = '"Dt_Effect","API #","Typ_Work","Dt_Effect","CoName","Well_Nm","Typ_Work","TypAction","Wl_Status","Slant",\n'
SUNDAY_NIGHT = dt.datetime(2026, 12, 6, 9, 30, tzinfo=dt.timezone.utc)      # 03:30 Central on a Sunday


def page(field='County|text', shown=''):
    options = ''.join(f'<option value="{v}"{" selected" if v == field else ""}>{v}</option>' for v in ('County|text', 'API_WellNo|text'))
    return (f'<form><input type="hidden" name="__VIEWSTATE" value="state"><select name="{m.FILTER}cboFilterOption">{options}</select>'
            f'<select name="{m.FILTER}cboFilterType"><option value="Begin">Begins With</option><option value="=">Equal To</option></select>'
            f'<input type="text" name="{m.FILTER}txtFilter" value=""><input type="submit" name="{m.FILTER}btnSearch" value="Search">'
            f'<input type="text" name="{m.FILTER}txtFilterString" value="{shown}"><input type="checkbox" name="unticked" value="1"></form>')


def surface_row(api14, name='Example 1', operator='Example Operating LLC', status='Producing', kind='Oil', completed='', td=''):
    api = f'{api14[:2]}-{api14[2:5]}-{api14[5:10]}-{api14[10:12]}-{api14[12:14]}'
    return (f'"{api}","-104.1","48.3","{operator}","{name}","{kind}","{status}","{completed}","Example Field","Example","30N-58E","24",'
            f'" SW SW","300","S","400","W","{td}",\n')


def rows(prefix, count):
    return (HEAD + ''.join(surface_row(f'{prefix}{n:05d}0000', name=f'Example {n}') for n in range(count))).encode()


class Site:
    """Answers like the Board's form. `stale` makes the first search after a reused form keep the previous filter; `drop`
    makes that many requests fail first, as a dropped connection does."""

    def __init__(self, wells=None, stale=False, wrong_rows=False, tables=None, drop=0):
        self.wells, self.stale, self.wrong_rows = wells or {}, stale, wrong_rows
        self.tables = tables or {}          # {(page, prefix): CSV bytes}, for the tests that need particular rows
        self.log, self.last, self.searches, self.page = [], None, 0, None
        self.requests, self.drop = 0, drop

    def request(self, path, data=None):
        if self.drop:
            self.drop -= 1
            raise ConnectionResetError('connection reset')
        self.requests += 1
        self.log.append((path, 'post' if data is not None else 'get'))
        if path == m.EXPORT:
            if (self.page, self.last) in self.tables:
                return self.tables[(self.page, self.last)], 'text/csv; charset=utf-8'
            prefix = '25999' if self.wrong_rows else self.last
            return rows(prefix, self.wells.get(self.last, 0)), 'text/csv; charset=utf-8'
        self.page = path
        if data is None:
            return page().encode(), 'text/html'
        if data.get('__EVENTTARGET'):
            return page(field=m.API_FIELD).encode(), 'text/html'
        self.searches += 1
        asked = data[m.FILTER + 'txtFilter']
        if self.stale and self.searches == 2:
            return page(field=m.API_FIELD, shown=f"API # Like '{self.last}%'").encode(), 'text/html'
        self.last = asked
        return page(field=m.API_FIELD, shown=f"API # Like '{asked}%' ").encode(), 'text/html'


def quiet(line):
    pass


class NoNetwork:
    """Stands where the module's real connection is, so a test that forgets its stand-in fails instead of asking the Board."""

    def __init__(self, *args, **kwargs):
        raise AssertionError("a test tried to open a real connection to the Board's site")


m.Session = NoNetwork


class AskingTheBoardTest(unittest.TestCase):
    def test_form_fields_are_what_a_browser_would_post(self):
        fields = m.form_fields(page(field=m.API_FIELD, shown="API # Like '25083%' "))
        self.assertEqual(fields['__VIEWSTATE'], 'state')
        self.assertEqual(fields[m.FILTER + 'cboFilterOption'], m.API_FIELD)
        self.assertEqual(fields[m.FILTER + 'cboFilterType'], 'Begin')          # no option marked: the first one
        self.assertNotIn(m.FILTER + 'btnSearch', fields)                       # submit buttons are added by the caller
        self.assertNotIn('unticked', fields)
        self.assertEqual(m.shown_filter(fields), "API # Like '25083%'")

    def test_every_county_code_is_asked_once(self):
        self.assertEqual(len(m.COUNTY_CODES), 56)
        self.assertEqual((m.COUNTY_CODES[0], m.COUNTY_CODES[-1]), ('25001', '25111'))

    def test_an_export_must_be_a_csv_of_the_county_asked_for(self):
        self.assertEqual(m.check_export(rows('25083', 3), 'text/csv; charset=utf-8', '25083'), 3)
        self.assertEqual(m.check_export(HEAD.encode(), 'text/csv', '25001'), 0)            # a county with no wells
        with self.assertRaises(m.FetchError):
            m.check_export(rows('25085', 3), 'text/csv', '25083')                           # another county's rows
        with self.assertRaises(m.FetchError):
            m.check_export(b'<html>Session expired</html>', 'text/html', '25083')
        with self.assertRaises(m.FetchError):
            m.check_export(b'no heading here\n', 'text/csv', '25083')

    def test_a_run_writes_each_county_and_reuses_the_form(self):
        site = Site({'25083': 4, '25085': 2})
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            manifest = m.export(out, 'surface', ['25083', '25085'], session=site, log=quiet)
            self.assertEqual([(e['prefix'], e['rows'], e['filter']) for e in manifest['files']],
                             [('25083', 4, "API # Like '25083%'"), ('25085', 2, "API # Like '25085%'")])
            self.assertEqual((out / 'surface' / '25085.csv').read_bytes(), rows('25085', 2))
            self.assertEqual(json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['kind'], m.KIND)
            # open the page, choose the field, search, export; the second county needs only a search and an export
            self.assertEqual(site.log, [(m.PAGES['surface'], 'get'), (m.PAGES['surface'], 'post'), (m.PAGES['surface'], 'post'), (m.EXPORT, 'get'),
                                        (m.PAGES['surface'], 'post'), (m.EXPORT, 'get')])
            before = site.requests
            m.export(out, 'surface', ['25083', '25085'], session=site, log=quiet)          # nothing is asked twice
            self.assertEqual(site.requests, before)

    def test_a_stale_filter_is_asked_again_from_a_fresh_page(self):
        site = Site({'25083': 1, '25085': 1}, stale=True)
        with tempfile.TemporaryDirectory() as folder:
            manifest = m.export(Path(folder), 'surface', ['25083', '25085'], session=site, log=quiet)
        self.assertEqual([e['prefix'] for e in manifest['files']], ['25083', '25085'])
        self.assertEqual(site.log.count((m.PAGES['surface'], 'get')), 2)

    def test_rows_of_another_county_are_never_saved(self):
        site = Site({'25083': 2}, wrong_rows=True)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            with self.assertRaises(m.FetchError):
                m.export(out, 'surface', ['25083'], session=site, log=quiet)
            self.assertFalse((out / 'surface' / '25083.csv').exists())
            self.assertFalse((out / 'manifest.json').exists())

    def test_a_dropped_connection_is_tried_again_and_a_wrong_answer_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            site, connections = Site({'25083': 2, '25085': 1}, drop=1), []
            manifest = m.export_patiently(Path(folder), 'surface', ['25083', '25085'], connect=lambda: connections.append(1) or site, log=quiet, wait=0)
            self.assertEqual([e['prefix'] for e in manifest['files']], ['25083', '25085'])
            self.assertEqual(len(connections), 2)                                           # the second attempt opened a new connection
        with tempfile.TemporaryDirectory() as folder:
            site = Site({'25083': 2}, drop=9)
            with self.assertRaises(ConnectionResetError):                                   # it gives up after the attempts allowed
                m.export_patiently(Path(folder), 'surface', ['25083'], connect=lambda: site, log=quiet, attempts=2, wait=0)
            self.assertEqual(site.drop, 7)
        with tempfile.TemporaryDirectory() as folder:
            site = Site({'25083': 2}, wrong_rows=True)
            with self.assertRaises(m.FetchError):
                m.export_patiently(Path(folder), 'surface', ['25083'], connect=lambda: site, log=quiet, wait=0)
            self.assertEqual(site.log.count((m.EXPORT, 'get')), 1)


def well(api, **more):
    return {'api': api, 'api14': api + '0000', 'name': 'Example 1', 'operator': 'Example Operating LLC', 'status': 'Producing', 'type': 'Oil',
            'county': 'Example', **more}


def well_file(path: Path, wells, counts=None):
    data = {'version': 1, 'kind': 'montana-well-index', 'state': 'MT', 'built': '2026-11-30', 'generated': '2026-11-30T15:42:10Z',
            'source': {'title': 'Montana Board of Oil and Gas Conservation, public files', 'retrieved': '2026-11-19',
                       'inputs': [{'file': 'MT_CompleteWellList.zip', 'issued': '2026-10-16'}]},
            'production': {'firstMonth': '2026-05', 'lastMonth': '2026-08'}, 'counts': {'wells': len(wells), **(counts or {})}, 'wells': wells}
    path.write_bytes(gzip.compress(json.dumps(data).encode('utf-8'), mtime=0))
    return path


def export_folder(folder: Path, surface: dict, permits: dict | None = None, counties=('25083', '25085')) -> Path:
    """An export folder made through the stand-in site: `surface` and `permits` are {county code: CSV bytes}."""
    tables = {(m.PAGES['surface'], c): surface.get(c, HEAD.encode()) for c in counties}
    tables.update({(m.PAGES['permits'], c): body for c, body in (permits or {}).items()})
    site = Site(tables=tables)
    m.export(folder, 'surface', list(counties), session=site, log=quiet)
    if permits:
        m.export(folder, 'permits', sorted(permits), session=site, log=quiet)
    return folder


class RefreshingTheFileTest(unittest.TestCase):
    COUNTIES = ('25083', '25085')

    def current(self, folder, surface, permits=None):
        return m.read_export(export_folder(Path(folder), surface, permits, self.COUNTIES), counties=self.COUNTIES)

    def test_days_and_townships_as_the_database_prints_them(self):
        self.assertEqual(m.board_day('11/3/2026 12:00:00 AM'), '2026-11-03')
        self.assertIsNone(m.board_day(''))
        self.assertIsNone(m.board_day('13/45/2026'))
        self.assertEqual(m.township_range('30N-58E'), (30, 'N', 58, 'E'))
        self.assertEqual(m.township_range(''), (None, None, None, None))

    def test_the_databases_status_operator_name_and_type_replace_the_files(self):
        records = [well('2508300001', status='Shut In', completed='2012-05-01', td=9000, lat=48.3, lon=-104.1, permitted='2011-01-05',
                        production={'first': '2026-05'})]
        with tempfile.TemporaryDirectory() as folder:
            current = self.current(folder, {'25083': (HEAD + surface_row('25083000010000', name='Example 1R', operator='Other Operating LLC',
                                                                           status='Producing', completed='6/9/2020 12:00:00 AM', td='9500')).encode()})
        out, counts, moved = m.merge(records, current)
        self.assertEqual((out[0]['status'], out[0]['operator'], out[0]['name']), ('Producing', 'Other Operating LLC', 'Example 1R'))
        self.assertEqual((out[0]['completed'], out[0]['td']), ('2012-05-01', 9000))        # the first completion stays the file's
        self.assertEqual((out[0]['permitted'], out[0]['lat'], out[0]['production']), ('2011-01-05', 48.3, {'first': '2026-05'}))
        self.assertEqual(counts['changedFromDatabase'], {'status': 1, 'operator': 1, 'name': 1, 'type': 0, 'completed': 0, 'td': 0})
        self.assertEqual((counts['wellsChangedFromDatabase'], counts['wellsAddedFromDatabase'], counts['listWellsNotInDatabase']), (1, 0, 0))
        self.assertIn(('2508300001', 'status', 'Shut In', 'Producing'), moved['changed'])

    def test_a_completion_date_and_depth_are_filled_only_where_the_file_has_none(self):
        records = [well('2508300001', status='Spudded')]
        with tempfile.TemporaryDirectory() as folder:
            current = self.current(folder, {'25083': (HEAD + surface_row('25083000010000', status='Producing', completed='3/24/2026 12:00:00 AM',
                                                                           td='22750')).encode()})
        out, counts, _ = m.merge(records, current)
        self.assertEqual((out[0]['status'], out[0]['completed'], out[0]['td']), ('Producing', '2026-03-24', 22750))
        self.assertEqual((counts['changedFromDatabase']['completed'], counts['changedFromDatabase']['td'], counts['wellsChangedFromDatabase']), (1, 1, 1))

    def test_a_new_well_is_added_with_its_permit_and_an_expired_permit_is_not(self):
        records = [well('2508300001')]
        surface = {'25083': (HEAD + surface_row('25083000010000') + surface_row('25083000020000', name='New 1H', status='Permit to Drill')
                             + surface_row('25083000030000', name='Never Drilled 1', status='Expired Permit', kind='Expired Location')).encode()}
        permits = {'25083': (PERMIT_HEAD + '"11/13/2026 12:00:00 AM","25-083-00002-00-00","Drill","11/13/2026 12:00:00 AM","Example Operating LLC",'
                             '"New 1H","Drill","Permit to Drill Issued","Permit to Drill","Horizontal",\n').encode()}
        with tempfile.TemporaryDirectory() as folder:
            before = self.current(folder + '/a', surface)
            self.assertEqual(m.new_well_counties(records, before['records']), ['25083'])    # the county whose permits to ask for
            current = self.current(folder + '/b', surface, permits)
        out, counts, moved = m.merge(records, current)
        self.assertEqual([w['api'] for w in out], ['2508300001', '2508300002'])
        self.assertEqual((out[1]['status'], out[1]['permitted'], out[1]['slant'], out[1]['twp'], out[1]['sec']),
                         ('Permit to Drill', '2026-11-13', 'Horizontal', 30, 24))
        self.assertEqual((counts['wellsAddedFromDatabase'], counts['addedWithPermitDate'], counts['expiredPermitsLeftOut']), (1, 1, 1))
        self.assertEqual([w['api'] for w in moved['added']], ['2508300002'])

    def test_a_well_keeps_its_page_when_its_permit_expires_and_no_well_is_removed(self):
        records = [well('2508300001', status='Permit to Drill'), well('2508500009')]
        with tempfile.TemporaryDirectory() as folder:
            current = self.current(folder, {'25083': (HEAD + surface_row('25083000010000', status='Expired Permit')).encode()})
        out, counts, _ = m.merge(records, current)
        self.assertEqual([(w['api'], w['status']) for w in out], [('2508300001', 'Expired Permit'), ('2508500009', 'Producing')])
        self.assertEqual(counts['listWellsNotInDatabase'], 1)

    def test_of_two_database_records_with_one_api_number_the_00_record_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            current = self.current(folder, {'25083': (HEAD + surface_row('25083000010100', status='Shut In') + surface_row('25083000010000', status='Producing')
                                                      + surface_row('25083000010200', status='P&A - Approved')).encode()})
        out, counts, _ = m.merge([well('2508300001', status='Spudded')], current)
        self.assertEqual((out[0]['status'], counts['databaseWells'], counts['databaseDuplicateApi10']), ('Producing', 1, 2))

    def test_an_export_must_be_the_boards_whole_and_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            out = export_folder(Path(folder), {'25083': rows('25083', 2)}, counties=('25083',))
            with self.assertRaises(m.RefreshError):
                m.read_export(out, counties=self.COUNTIES)                                  # a county's list is missing
            (out / 'surface' / '25083.csv').write_bytes(rows('25083', 3))
            with self.assertRaises(m.RefreshError):
                m.read_export(out, counties=('25083',))                                     # not the file the manifest recorded
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(m.RefreshError):
                m.read_export(Path(folder))                                                 # no export at all

    def test_a_short_export_or_too_large_a_change_stops_the_run(self):
        base = {'databaseWells': 45000, 'listWellsNotInDatabase': 0, 'wellsChangedFromDatabase': 400, 'wellsAddedFromDatabase': 60}
        self.assertEqual(m.check(42000, base, 45000), [])
        self.assertEqual(len(m.check(42000, {**base, 'listWellsNotInDatabase': 300}, 45000)), 1)       # wells missing from the export
        self.assertEqual(len(m.check(42000, {**base, 'databaseWells': 40000}, 45000)), 1)              # the export shrank
        self.assertEqual(len(m.check(42000, {**base, 'wellsChangedFromDatabase': 3000}, 45000)), 1)
        self.assertEqual(len(m.check(42000, {**base, 'wellsAddedFromDatabase': 1000}, 45000)), 1)
        self.assertEqual(m.check(42000, {**base, 'wellsChangedFromDatabase': 3000, 'wellsAddedFromDatabase': 1000}, 45000, allow_large_change=True), [])
        self.assertEqual(len(m.check(42000, {**base, 'databaseWells': 40000}, 45000, allow_large_change=True)), 1)   # never waved through

    def test_the_file_keeps_everything_but_its_well_records(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = well_file(folder / 'in.json.gz', [well('2508300001', status='Shut In', production={'first': '2026-05', 'v': {'oil': [1, 2]}})],
                               {'databaseWells': 2, 'wellsWithProduction': 1})
            export_folder(folder / 'export', {'25083': (HEAD + surface_row('25083000010000') + surface_row('25083000020000', name='New 1H')).encode()},
                          counties=m.COUNTY_CODES)
            code = m.main(['--file', str(source), '--export', str(folder / 'export'), '--out', str(folder / 'out' / 'montana-well-index.json.gz'),
                           '--no-fetch', '--now', '2026-12-06T09:30:00Z', '--summary', str(folder / 'summary.md'), '--github-output', str(folder / 'out.txt'),
                           '--allow-large-change'])
            self.assertEqual(code, 0)
            data = m.load(folder / 'out' / 'montana-well-index.json.gz')
            self.assertEqual([(w['api'], w['status']) for w in data['wells']], [('2508300001', 'Producing'), ('2508300002', 'Producing')])
            self.assertEqual(data['wells'][0]['production'], {'first': '2026-05', 'v': {'oil': [1, 2]}})
            self.assertEqual((data['built'], data['generated'], data['source']['retrieved']), ('2026-11-30', '2026-12-06T09:30:00Z', '2026-11-19'))
            self.assertEqual(data['source']['inputs'], [{'file': 'MT_CompleteWellList.zip', 'issued': '2026-10-16'}])
            self.assertEqual(data['source']['wellRecords']['countyFiles'], 56)
            self.assertRegex(data['source']['wellRecords']['retrieved'], r'^\d{4}-\d{2}-\d{2}$')
            self.assertEqual((data['counts']['wells'], data['counts']['wellsWithProduction'], data['counts']['databaseWells']), (2, 1, 2))
            self.assertEqual((data['counts']['refresh']['wellsAddedFromDatabase'], data['counts']['refresh']['wellsBefore']), (1, 1))
            self.assertIn('written=true', (folder / 'out.txt').read_text(encoding='utf-8'))
            self.assertIn('2508300002 New 1H', (folder / 'summary.md').read_text(encoding='utf-8'))
            # Without leave to make a large change, one well added to a file of one is too much: nothing is written.
            code = m.main(['--file', str(source), '--export', str(folder / 'export'), '--out', str(folder / 'second' / 'x.json.gz'), '--no-fetch',
                           '--now', '2026-12-06T09:30:00Z', '--github-output', str(folder / 'out2.txt')])
            self.assertEqual(code, 1)
            self.assertFalse((folder / 'second').exists())
            self.assertIn('written=false', (folder / 'out2.txt').read_text(encoding='utf-8'))

    def test_nothing_is_asked_inside_central_business_hours(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            code = m.main(['--file', str(folder / 'none.json.gz'), '--export', str(folder / 'export'), '--out', str(folder / 'out.json.gz'),
                           '--now', '2026-12-07T16:00:00Z', '--github-output', str(folder / 'out.txt')])      # Monday 10:00 Central
            self.assertEqual(code, 0)
            self.assertFalse((folder / 'export').exists())
            self.assertIn('deferred=true', (folder / 'out.txt').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
