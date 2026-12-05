"""Tests for scripts/wells/tags.py: activity, production-pattern and record tags on the well pages."""
import gzip
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wells import build_well_pages as bwp  # noqa: E402
from wells import changed  # noqa: E402
from wells import changes as chg  # noqa: E402
from wells import fixture  # noqa: E402
from wells import tags as tg  # noqa: E402

FEED = {'firstMonth': '2003-01', 'lastMonth': '2026-09', 'pdf': {'firstMonth': '2003-01', 'lastMonth': '2015-04'}}


def entry(first, oil, gas=None, last=None, **extra):
    """A feed entry from an oil list (gas follows oil unless given)."""
    months = [first]
    while len(months) < len(oil):
        months.append(tg.prod.next_month(months[-1]))
    gas = list(oil) if gas is None else gas
    return {'api': '33053000010000', 'pools': ['BAKKEN'], 'first': first, 'last': last or months[-1], 'reported': len(oil),
            'v': {'oil': oil, 'gas': gas, 'water': [None if x is None else 5 for x in oil], 'gasSold': gas, 'flared': [None] * len(oil),
                  'days': [None if x is None else (30 if x else 0) for x in oil]}, **extra}


def pattern_file(wells):
    return {'version': 1, 'kind': 'well-pattern', 'generated': '2026-12-05T00:00:00Z',
            'rules': {'version': 'rules-v1.1', 'window': 'the first 24 months on production',
                      'appliedInOrder': [{'key': 'early-shut-in', 'name': 'Early shut-in', 'rule': 'two months in a row with no oil'},
                                         {'key': 'steep-decline', 'name': 'Steep decline', 'rule': 'none of the above, and the rate falls fast'},
                                         {'key': 'a-later-tag', 'name': 'A later tag', 'rule': 'a rule this code has no sentence for'}],
                      'thresholds': {'shutInMonthsInARow': 2, 'normalStartShareOfOil': 0.35, 'delayedPeakMonth': 6, 'slowStartShareOfOil': 0.25,
                                     'steepRateRatio': 0.45, 'highWaterCut': 0.45}},
            'source': {'scope': 'fixture wells', 'note': 'not an official record'}, 'counts': {'wells': len(wells)}, 'wells': wells}


class ActivityTests(unittest.TestCase):
    def test_a_month_is_on_with_oil_or_gas(self):
        self.assertEqual(tg.month_state(10, 0), 'on')
        self.assertEqual(tg.month_state(0, 25), 'on')              # a dry gas well is producing
        self.assertEqual(tg.month_state(0, 0), 'off')
        self.assertIsNone(tg.month_state(None, None))              # withheld: unknown, not off
        self.assertIsNone(tg.month_state(0, None))

    def test_active_counts_months_in_a_row(self):
        a = tg.activity(entry('2026-03', [0, 0, 40, 50, 60, 70, 80]), FEED)
        self.assertEqual((a['state'], a['months'], a['code'], a['label'], a['atLeast'], a['since'], a['asOf']),
                         ('active', 5, 'A5', 'Active 5', False, '2026-05', '2026-09'))
        self.assertEqual(tg.activity_text(a), 'Oil or gas in each of the last 5 monthly reports, May 2026 to Sep 2026.')

    def test_not_active_counts_months_with_nothing(self):
        a = tg.activity(entry('2026-01', [90, 80, 70, 60, 50, 0, 0, 0, 0]), FEED)
        self.assertEqual((a['state'], a['months'], a['code'], a['label'], a['since'], a['lastProduced']),
                         ('not-active', 4, 'N4', 'Not active 4', '2026-06', '2026-05'))
        self.assertIn('Last oil or gas: May 2026.', tg.activity_text(a))
        one = tg.activity(entry('2026-07', [5, 5, 0]), FEED)
        self.assertEqual(tg.activity_text(one), 'No oil or gas in the latest monthly report, Sep 2026. Last oil or gas: Aug 2026.')
        never = tg.activity(entry('2026-07', [0, 0, 0]), FEED)
        self.assertEqual((never['code'], never['lastProduced']), ('N3', None))
        self.assertIn('No oil or gas in any report that lists it.', tg.activity_text(never))

    def test_at_least_when_the_run_meets_an_unknown_month_or_the_start_of_the_reports(self):
        a = tg.activity(entry('2026-04', [None, None, 30, 20, 10, 5]), FEED)      # first months withheld
        self.assertEqual((a['code'], a['label'], a['atLeast']), ('A4+', 'Active 4+', True))
        self.assertIn('Possibly longer: the month before has no figures.', tg.activity_text(a))
        old = entry('2003-01', [5] * 285)
        self.assertEqual(tg.activity(old, FEED)['code'], 'A285+')                 # the reports start in January 2003
        unit = tg.activity(entry('2015-05', [5] * 137), FEED, before_feed=True)   # earlier years were inside a unit total
        self.assertEqual(unit['code'], 'A137+')
        self.assertIn('its own figures in these reports start in May 2015', tg.activity_text(unit))
        self.assertEqual(tg.activity(entry('2015-05', [5] * 137), FEED)['code'], 'A137')

    def test_not_reported_and_unknown(self):
        gone = tg.activity(entry('2020-01', [9, 8, 0], last='2020-03'), FEED)
        self.assertEqual((gone['state'], gone['months'], gone['code'], gone['label'], gone['lastListed'], gone['lastProduced']),
                         ('not-reported', 78, 'R78', 'Not reported 78', '2020-03', '2020-02'))
        tight = tg.activity(entry('2026-07', [None, None, None]), FEED)
        self.assertEqual((tight['state'], tight['code'], tight['label']), ('unknown', None, 'Activity unknown'))

    def test_labels_and_codes(self):
        self.assertEqual(tg.label_of('N12+'), 'Not active 12+')
        self.assertEqual(tg.label_of('R30'), 'Not reported 30')
        self.assertEqual(tg.label_of(None), 'Activity unknown')
        self.assertEqual(tg.months_between('2025-11', '2026-02'), 3)


class TransitionTests(unittest.TestCase):
    def test_passing_three_and_twelve_months_and_coming_back(self):
        self.assertEqual(tg.transition('N2', 'N3')['what'], 'off-3')
        self.assertEqual(tg.transition('A40', 'N3')['what'], 'off-3')             # a build was skipped
        self.assertEqual(tg.transition('N11', 'N12+')['what'], 'off-12')
        self.assertEqual(tg.transition('N11+', 'N12+')['text'], 'No oil or gas for at least 12 monthly reports in a row')
        back = tg.transition('N7', 'A1')
        self.assertEqual((back['what'], back['months'], back['from'], back['to']), ('back-on', 7, 'Not active 7', 'Active 1'))

    def test_the_ordinary_month_is_not_an_event(self):
        for before, after in (('A14', 'A15'), ('A14', 'N1'), ('N1', 'N2'), ('N3', 'N4'), ('N12', 'N13'), ('N2', 'A1'), ('R5', 'R6'),
                              (None, 'N40'), ('N40', None), ('A3', 'R1')):
            self.assertIsNone(tg.transition(before, after), (before, after))


class CaveatTests(unittest.TestCase):
    def test_withheld_unknown_pools_and_unit_years(self):
        e = entry('2014-11', [None, None, 30, None, 10, 5], pools=['BAKKEN', 'CONFIDENTIAL', 'THREE FORKS'])
        keys = {c['key']: c for c in tg.caveats({'extras': {}}, e, FEED)}
        self.assertEqual(keys['early-months-withheld']['label'], 'First 2 months withheld')
        self.assertEqual(keys['unknown-months']['months'], 1)
        self.assertEqual(keys['several-pools']['pools'], ['BAKKEN', 'THREE FORKS'])                # the confidential label is not a pool
        self.assertNotIn('unit-total-years', keys)
        one = tg.caveats({'extras': {}}, entry('2020-01', [None, 4, 4]), FEED)
        self.assertEqual(one[0]['label'], 'First month withheld')
        unit = tg.caveats({'extras': {'spud': '1988-05-01'}}, entry('2015-05', [5, 5], unitPool=True), FEED)
        self.assertEqual([(c['key'], c['label'], c['before']) for c in unit], [('unit-total-years', 'In a unit total before May 2015', '2015-05')])
        self.assertEqual(tg.caveats({'extras': {'spud': '2019-05-01'}}, entry('2019-09', [5, 5], unitPool=True), FEED), [])   # drilled after the PDF years

    def test_a_status_the_reports_disagree_with(self):
        text = lambda code: f'Status {code}'
        off = tg.activity(entry('2025-01', [5] + [0] * 20), FEED)
        c = tg.status_caveat({'status': 'A'}, off, text)
        self.assertEqual((c['key'], c['months']), ('status-active-not-producing', 20))
        self.assertIsNone(tg.status_caveat({'status': 'IA'}, off, text))
        self.assertIsNone(tg.status_caveat({'status': 'A'}, tg.activity(entry('2026-05', [5, 0, 0, 0, 0]), FEED), text))   # four months: not yet
        on = tg.activity(entry('2026-05', [0, 0, 5, 5, 5]), FEED)
        self.assertEqual(tg.status_caveat({'status': 'PA'}, on, text)['key'], 'status-off-producing')
        self.assertIsNone(tg.status_caveat({'status': 'A'}, on, text))


class AttachTests(unittest.TestCase):
    def wells(self):
        return [
            {'file': '1', 'api_full': '33053000010000', 'type': 'OG', 'status': 'A', 'extras': {}, 'production': entry('2026-01', [9] * 9)},
            {'file': '2', 'api_full': '33053000020000', 'type': 'SWD', 'status': 'A', 'extras': {}, 'production': entry('2026-01', [0] * 9)},
            {'file': '3', 'api_full': '33053000030000', 'type': 'OG', 'status': 'CONFIDENTIAL', 'confidential': True, 'extras': {}},
            {'file': '4', 'api': '2508300004', 'state': 'MT', 'type': 'Oil', 'status': 'Producing', 'extras': {}, 'production': entry('2026-01', [9] * 9)},
            {'file': '5', 'api_full': '33053000050000', 'type': 'OG', 'status': 'A', 'extras': {}},
        ]

    def test_who_gets_which_tag(self):
        wells = self.wells()
        pattern = pattern_file({'3305300001': 'steep-decline', '3305300003': 'early-shut-in', '3305300005': 'a-later-tag', '3399999999': 'steep-decline'})
        stats = tg.attach(wells, feed=FEED, pattern=pattern, status_text=str)
        self.assertEqual(tg.tag_keys(wells[0]), ['active', 'steep-decline'])
        self.assertEqual(tg.index_code(wells[0]), 'A9')
        self.assertNotIn('activity', wells[1].get('tags', {}))        # a disposal well: no oil or gas says nothing
        self.assertNotIn('tags', wells[2])                            # confidential: its pattern tag is withheld
        self.assertNotIn('tags', wells[3])                            # Montana: not in this version
        self.assertEqual(tg.tag_keys(wells[4]), ['a-later-tag'])      # a tag only in the file still shows, with the file's own rule
        self.assertEqual((stats['wellsWithTags'], stats['patternNotInLayer'], stats['patternWithheldConfidential']), (2, 1, 1))
        self.assertEqual(stats['activity'], {'active': 1})
        ctx = {'production': FEED, 'pattern_file': pattern, 'pattern': {'rulesVersion': 'rules-v1.1', 'window': 'the first 24 months on production'},
               'base_url': 'https://bakkensubsurface.com/wells', 'well_dir': '', 'well_root': '/wells'}
        html = tg.tags_panel(ctx, wells[0])
        self.assertIn('<span class="tag act on">Active 9</span>', html)
        self.assertIn('<span class="tag pat">Steep decline</span>', html)
        self.assertIn('under 45% of its rate in months 7 to 12', html)
        self.assertIn('not an official record and not a forecast', html)
        self.assertIn('href="/wells/tags/"', html)
        self.assertIn('A rule this code has no sentence for.', tg.tags_panel(ctx, wells[4]))
        self.assertEqual(tg.tags_panel(ctx, wells[2]), '')
        block = tg.tags_block(wells[0], ctx)
        self.assertEqual(block['keys'], ['active', 'steep-decline'])
        self.assertEqual(block['activity'], {'key': 'active', 'label': 'Active 9', 'code': 'A9', 'state': 'active', 'months': 9, 'atLeast': False,
                                             'since': '2026-01', 'asOf': '2026-09', 'lastProduced': '2026-09'})
        self.assertEqual(block['pattern'], {'key': 'steep-decline', 'label': 'Steep decline', 'window': 'the first 24 months on production', 'rules': 'rules-v1.1'})
        self.assertIsNone(tg.tags_block(wells[2], ctx))

    def test_the_dictionary_lists_every_tag_and_no_date(self):
        pattern = pattern_file({})
        ctx = {'production': FEED, 'pattern_file': pattern, 'well_root': '/wells'}
        data = tg.dictionary(ctx)
        keys = {t['key'] for t in data['tags']}
        self.assertTrue({'active', 'not-active', 'not-reported', 'unknown', 'steep-decline', 'early-shut-in', 'early-months-withheld',
                         'status-active-not-producing'} <= keys)
        self.assertEqual([f['key'] for f in data['families']], ['activity', 'pattern', 'caveat'])
        self.assertIsNone(re.search(r'20\d\d-\d\d-\d\d', json.dumps(data)))       # nothing that changes from day to day
        self.assertNotIn('2026', json.dumps(data))
        self.assertEqual([f['key'] for f in tg.dictionary({'production': FEED})['families']], ['activity', 'caveat'])
        page = tg.dictionary_page(ctx)
        self.assertIn('<h1>How each tag is assigned</h1>', page)
        self.assertIn('Not active N', page)

    def test_the_pattern_file_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'well-pattern.json.gz'
            with gzip.open(path, 'wt', encoding='utf-8') as handle:
                json.dump(pattern_file({'3305300001': 'steep-decline'}), handle)
            self.assertEqual(tg.load_pattern(path)['wells'], {'3305300001': 'steep-decline'})
            with gzip.open(path, 'wt', encoding='utf-8') as handle:
                json.dump({'version': 1, 'kind': 'well-frac', 'wells': {}}, handle)
            with self.assertRaises(ValueError):
                tg.load_pattern(path)


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.source, cls.out = root / 'dmr', root / 'site'
        fixture.write_fixture(cls.source, wells=40, permits=False)
        cls.rows = fixture.make_rows(40)
        cls.api = {case: cls.rows[i]['api'] for case, i in fixture.PRODUCTION_CASES.items()}
        cls.pattern = root / 'well-pattern.json.gz'
        with gzip.open(cls.pattern, 'wt', encoding='utf-8') as handle:
            json.dump(pattern_file({re.sub(r'\D', '', cls.api['full'])[:10]: 'steep-decline'}), handle)
        cls.report = bwp.build(cls.source, cls.out, 'https://bakkensubsurface.com/wells', layout='site',
                               production=cls.source / 'well-production.json.gz', pattern=cls.pattern)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def slug(self, case):
        api = re.sub(r'\D', '', self.api[case])[:10]
        return f'{api[:2]}-{api[2:5]}-{api[5:]}'

    def test_page_well_json_index_and_dictionary(self):
        page = (self.out / self.slug('full') / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<section class="panel tags"><h2>Tags</h2>', page)
        self.assertIn('<span class="tag act on">Active 3</span>', page)              # the fixture well was off in September 2024
        self.assertIn('<span class="tag pat">Steep decline</span>', page)
        self.assertIn('<span class="tag cav">1 month unknown</span>', page)
        self.assertLess(page.index('class="panel tags"'), page.index('class="panel production"'))
        well = json.loads((self.out / self.slug('full') / 'well.json').read_text(encoding='utf-8'))
        self.assertEqual(well['tags']['keys'], ['active', 'steep-decline', 'unknown-months'])
        self.assertEqual(well['tags']['activity']['code'], 'A3')
        self.assertEqual(well['tags']['dictionary'], 'https://bakkensubsurface.com/wells/tags.json')
        none = json.loads((self.out / self.slug('none') / 'well.json').read_text(encoding='utf-8'))
        self.assertNotIn('tags', none)                                               # no reports, no pattern: the file is as it was
        self.assertNotIn('class="panel tags"', (self.out / self.slug('none') / 'index.html').read_text(encoding='utf-8'))
        index = json.loads((self.out / 'index.json').read_text(encoding='utf-8'))
        act = {slug: rec['act'] for slug, rec in chg.records(index).items()}
        self.assertEqual(act[self.slug('full')], 'A3')
        self.assertEqual(act[self.slug('byApi')], 'R5')                              # last listed in July, reports run to December
        self.assertIsNone(act[self.slug('none')])
        tags = json.loads((self.out / 'tags.json').read_text(encoding='utf-8'))
        self.assertEqual((tags['kind'], tags['rules']), ('well-tags', 'tags-v1'))
        self.assertIn('<h1>How each tag is assigned</h1>', (self.out / 'tags' / 'index.html').read_text(encoding='utf-8'))
        self.assertIn('https://bakkensubsurface.com/wells/tags/', (self.out / 'sitemap-pages.xml').read_text(encoding='utf-8'))
        self.assertEqual(self.report['pattern']['rules'], 'rules-v1.1')
        self.assertEqual(self.report['tags']['pattern'], {'steep-decline': 1})
        self.assertEqual(self.report['tags']['activity']['active'], 3)

    def test_only_a_tagged_well_gets_new_follow_wording(self):
        # a page without tags keeps the words it had, so the first publish with tags rewrites only the tagged wells
        tagged = (self.out / self.slug('full') / 'index.html').read_text(encoding='utf-8')
        plain = (self.out / self.slug('none') / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<small>Status, production, operator and name changes in a feed reader', tagged)
        self.assertIn('<small>Status, operator and name changes in a feed reader', plain)

    def test_a_new_month_makes_feed_events(self):
        # yesterday's index: the same wells, one month earlier in their runs
        live = json.loads((self.out / 'index.json').read_text(encoding='utf-8'))
        at = live['fields'].index('act')
        slugs = list(chg.records(live))
        for row, slug in zip(live['wells'], slugs):
            if slug == self.slug('full'):
                row[at] = 'N5'                    # was five months off: today's 'A3' is a restart
            elif slug == self.slug('short'):
                row[at] = 'A2'                    # one more month of the same: no event
        root = Path(self.tmp.name)
        (root / 'live-index.json').write_text(json.dumps(live), encoding='utf-8')
        out = root / 'site2'
        bwp.build(self.source, out, 'https://bakkensubsurface.com/wells', layout='site', production=self.source / 'well-production.json.gz',
                  pattern=self.pattern, previous_index=root / 'live-index.json')
        feed = json.loads((out / 'changes' / 'index.json').read_text(encoding='utf-8'))
        events = [e for e in feed['days'][0]['changes'] if e['type'] == 'production']
        self.assertEqual([(e['what'], e['from'], e['to'], e['months']) for e in events], [('back-on', 'Not active 5', 'Active 3', 5)])
        self.assertEqual(feed['days'][0]['counts']['production'], 1)
        self.assertEqual(events[0]['text'], 'Oil or gas again after 5 monthly reports with none')
        self.assertIn('Oil or gas again after 5 monthly reports with none (Active 3)', (out / 'changes' / 'index.html').read_text(encoding='utf-8'))

    def test_without_the_feed_or_the_file_nothing_is_added(self):
        root = Path(self.tmp.name)
        out = root / 'plain'
        report = bwp.build(self.source, out, 'https://bakkensubsurface.com/wells', layout='site')
        self.assertIsNone(report['tags'])
        self.assertFalse((out / 'tags.json').exists())
        self.assertNotIn('class="panel tags"', (out / self.slug('full') / 'index.html').read_text(encoding='utf-8'))


class ChangedTests(unittest.TestCase):
    def test_a_new_pattern_file_is_a_change(self):
        live = {'archives': [{'kind': 'wells', 'sha256': 'a' * 64}], 'data': {'generated': 'g'}, 'pattern': {'generated': 'old'}}
        provenance = {'archives': [{'kind': 'wells', 'sha256': 'a' * 64}]}
        self.assertTrue(changed.compare(live, provenance, 'g', None, pattern_generated='old')[0])
        self.assertFalse(changed.compare(live, provenance, 'g', None, pattern_generated='new')[0])
        self.assertTrue(changed.compare(live, provenance, 'g', None)[0])              # no file given: not compared


if __name__ == '__main__':
    unittest.main()
