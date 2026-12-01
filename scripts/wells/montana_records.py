"""Keep Montana's well records current: read the Board's online database and refresh the Montana well file.

    python scripts/wells/montana_records.py --file work/montana-well-index.json.gz --export work/mt-export \
        --out work/out/montana-well-index.json.gz [--summary "$GITHUB_STEP_SUMMARY"] [--github-output "$GITHUB_OUTPUT"]

    --no-fetch            use the export folder as it is and ask the Board's server nothing (tests, a second look)
    --any-hour            ask inside Central business hours (the owner's call, that day)
    --allow-large-change  write the file although more wells changed or arrived than a week should bring

Why: the Montana Board of Oil and Gas Conservation reissues its bulk well list only now and then (the list of
2026-10-16 was still the newest on 2026-11-30), while its online database (Data Miner) is the current record. The
Montana well file (montana-well-index.json.gz, built by the pipeline from the Board's files) therefore goes stale in
between. This script brings the file's well records up to the database, once a week
(.github/workflows/montana-records.yml), and changes nothing else in the file: production, completion reports and
FracFocus water stay as the pipeline built them.

What is asked of the Board's server: the "Well Surface Long/Lat" list, once per county code (56 searches), and the
recent permits list for the counties that have a well the file does not hold yet. One request at a time, a pause after
each, a plain browser user agent, nothing personal sent. Free public query and export with no login or agreement
(bakken-wellbore-viewer docs/data-rights.md row 29, Tier 1). Nothing is asked on a weekday between 07:00 and 18:00
Central unless --any-hour is given.

The rule, which is the pipeline's (explorer/prepare_montana_well_index.py --current; change the two together):
  - status, operator, well name and well type are the database's wherever it states them;
  - completion date and total depth are the database's only where the file has none (the database's date is the
    well's latest completion, the list's is its first);
  - a well the database holds and the file does not is added, with its permit date and slant from the permits list
    where that has it; a record whose status is "Expired Permit" is not added, as the Board's own list leaves them out;
  - no well is ever removed, and location, field, permit and spud dates, slant and lease or unit are never changed.

Every answer is checked before it is kept: the filter the page says it applied must be the one asked for, and every
row must belong to the county asked for. Before the file is written the result is checked too (check()): an export
that lost wells, or a week that would change more than a twentieth of the file, stops the run with nothing written.

Output: the refreshed file (same layout; source.wellRecords, generated and counts.refresh say what was done), the export
folder (<table>/<county code>.csv exactly as served and manifest.json) and a summary.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import http.cookiejar
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wells import hours  # noqa: E402

BASE = 'https://bogapps.dnrc.mt.gov/dataminer/'
PAGES = {'surface': 'Wells/WellSurfaceLongLat.aspx', 'permits': 'Wells/WellPermits.aspx'}
EXPORT = 'Export.aspx?type=csv'
FILTER = 'ctl00$SiteContentPlaceHolder$FormFilterNoNav1$'
API_FIELD = 'API_WellNo|text'
COUNTY_CODES = tuple(f'25{n:03d}' for n in range(1, 112, 2))   # Montana's 56 counties: 25001 Beaverhead ... 25111 Yellowstone
USER_AGENT = 'Mozilla/5.0 (compatible; public well list export, one request at a time)'
PAUSE_SECONDS = 2.0
TIMEOUT_SECONDS = 300
MAX_BYTES = 60_000_000
ATTEMPTS, RETRY_SECONDS = 3, 90        # a dropped connection is tried again; what was saved is not asked for twice
KIND = 'montana-live-well-list'        # the export folder's kind, as the pipeline's fetch_montana_well_list.py writes it
FILE_KIND = 'montana-well-index'
TITLE = 'Montana Board of Oil and Gas Conservation, online data system (Data Miner)'
SOURCE = 'Montana Board of Oil and Gas Conservation, online data system (bogapps.dnrc.mt.gov/dataminer)'
ACCESS = 'free public query and export; no login or agreement'
REGISTER, REGISTER_ROW = 'bakken-wellbore-viewer docs/data-rights.md', 29
WELL_FILE_URL = 'https://bogfiles.dnrc.mt.gov/Well_Data/{api10}/{api10}.pdf'
NOTE = ('Status, operator, well name and well type are the Board\'s online database\'s on its retrieval date, with the '
        'completion date and total depth of wells finished since the well list, and wells the list does not hold are added '
        'from it (expired permits left out, as in the list). Location, field, permit and spud dates and slant are the well '
        'list\'s for the wells in it.')
FIELDS = ('status', 'operator', 'name', 'type')   # what changes after a well list is issued: the database's
FILL = ('completed', 'td')                        # the database's only where the file states none
EXPIRED_PERMIT = 'Expired Permit'                 # the database's status for a permit that ran out undrilled
# What a week may bring, as shares of the wells in the file. Six weeks, 2026-10-16 to 2026-11-30, changed 1.1% of the
# wells and added 0.16%. Beyond these the run stops and writes nothing, so a person looks first.
MISSING_SHARE = 0.005     # wells in the file that the export does not return: the export is short
SHRINK_SHARE = 0.98       # the database's well count against the last refresh's: the export is short
CHANGED_SHARE = 0.05      # wells whose record changed (--allow-large-change lets these two through)
ADDED_SHARE = 0.02        # wells added


class FetchError(Exception):
    """The Board's site answered with something other than what was asked for."""


class RefreshError(Exception):
    """The export or the file is not what this script works on."""


# ---------------------------------------------------------------------------------------------------------------------
# Asking the Board's online database
# ---------------------------------------------------------------------------------------------------------------------

class Form(HTMLParser):
    """The fields of a page's form as a browser would post them (submit buttons left out)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields: dict[str, str] = {}
        self._select = None
        self._first = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'input' and a.get('name'):
            kind = (a.get('type') or 'text').lower()
            if kind in ('submit', 'button', 'image', 'reset', 'file'):
                return
            if kind in ('checkbox', 'radio') and 'checked' not in a:
                return
            self.fields[a['name']] = a.get('value') or ''
        elif tag == 'select' and a.get('name'):
            self._select, self._first = a['name'], None
        elif tag == 'option' and self._select:
            value = a.get('value') or ''
            if self._first is None:
                self._first = value
            if 'selected' in a:
                self.fields[self._select] = value

    def handle_endtag(self, tag):
        if tag == 'select' and self._select:
            self.fields.setdefault(self._select, self._first or '')
            self._select = None


def form_fields(html: str) -> dict:
    parser = Form()
    parser.feed(html)
    return parser.fields


def expected_filter(prefix: str) -> str:
    return f"API # Like '{prefix}%'"


def shown_filter(fields: dict) -> str:
    return ' '.join((fields.get(FILTER + 'txtFilterString') or '').split())


def digits(value) -> str:
    return re.sub(r'\D', '', str(value or ''))


def check_export(body: bytes, content_type: str, prefix: str) -> int:
    """The number of well rows in an export, after checking that it is a CSV whose every row belongs to the county asked
    for. Raises FetchError otherwise."""
    if 'csv' not in (content_type or '').lower():
        raise FetchError(f'the export for {prefix} is not a CSV ({content_type or "no content type"})')
    rows = list(csv.reader(io.StringIO(body.decode('utf-8-sig', errors='replace'))))
    if not rows or not any('API' in cell.upper() for cell in rows[0]):
        raise FetchError(f'the export for {prefix} has no heading row with an API column')
    column = next(i for i, cell in enumerate(rows[0]) if 'API' in cell.upper())
    wrong = [row[column] for row in rows[1:] if row and len(row) > column and not digits(row[column]).startswith(prefix)]
    if wrong:
        raise FetchError(f'the export for {prefix} holds {len(wrong)} rows of another county (first {wrong[0]!r})')
    return sum(1 for row in rows[1:] if row and len(row) > column and digits(row[column]))


class Session:
    """One connection to the Board's site: a cookie jar, a pause after every request."""

    def __init__(self, pause: float = PAUSE_SECONDS):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.pause = pause
        self.requests = 0

    def request(self, path: str, data: dict | None = None) -> tuple[bytes, str]:
        body = urllib.parse.urlencode(data).encode('utf-8') if data is not None else None
        request = urllib.request.Request(BASE + path, data=body, headers={'User-Agent': USER_AGENT})
        with self.opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            content = response.read(MAX_BYTES + 1)
            content_type = response.headers.get('Content-Type') or ''
        self.requests += 1
        time.sleep(self.pause)
        if len(content) > MAX_BYTES:
            raise FetchError(f'{path} answered with more than {MAX_BYTES:,} bytes')
        return content, content_type


def search(session, table: str, prefix: str, fields: dict | None) -> dict:
    """Ask one table for the wells whose API number begins with `prefix`. `fields` is the form as the last answer left it
    (None: open the page first). Returns the form of the result page; the filter it shows is checked by the caller."""
    page = PAGES[table]
    if fields is None:
        fields = form_fields(session.request(page)[0].decode('utf-8', errors='replace'))
    if fields.get(FILTER + 'cboFilterOption') != API_FIELD:          # choosing the field re-posts the page
        fields = dict(fields)
        fields[FILTER + 'cboFilterOption'] = API_FIELD
        fields['__EVENTTARGET'] = FILTER + 'cboFilterOption'
        fields = form_fields(session.request(page, fields)[0].decode('utf-8', errors='replace'))
    fields = dict(fields)
    fields.update({FILTER + 'cboFilterOption': API_FIELD, FILTER + 'cboFilterType': 'Begin', FILTER + 'txtFilter': prefix,
                   FILTER + 'btnSearch': 'Search', '__EVENTTARGET': '', '__EVENTARGUMENT': ''})
    return form_fields(session.request(page, fields)[0].decode('utf-8', errors='replace'))


def fetch_one(session, table: str, prefix: str, fields: dict | None) -> tuple[bytes, int, str, dict]:
    """One county of one table: (the CSV as served, its well rows, the filter the page showed, the form for the next
    search). The form is reused from the last answer; if the page then shows any other filter, it is opened afresh once."""
    result = search(session, table, prefix, fields)
    if shown_filter(result) != expected_filter(prefix) and fields is not None:
        result = search(session, table, prefix, None)
    if shown_filter(result) != expected_filter(prefix):
        raise FetchError(f'asked {table} for {expected_filter(prefix)!r}, the page shows {shown_filter(result)!r}')
    body, content_type = session.request(EXPORT)
    return body, check_export(body, content_type, prefix), shown_filter(result), result


def export(out: Path, table: str, prefixes, session=None, log=print) -> dict:
    """Save one table for each county code in `prefixes` under `out`, skipping what its manifest already holds."""
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / 'manifest.json'
    manifest = (json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists()
                else {'kind': KIND, 'source': SOURCE, 'access': ACCESS, 'files': []})
    have = {(f['table'], f['prefix']) for f in manifest['files']}
    session = session or Session()
    (out / table).mkdir(exist_ok=True)
    fields = None
    for prefix in prefixes:
        if (table, prefix) in have:
            continue
        body, rows, shown, fields = fetch_one(session, table, prefix, fields)
        (out / table / f'{prefix}.csv').write_bytes(body)
        manifest['files'].append({'table': table, 'prefix': prefix, 'file': f'{table}/{prefix}.csv', 'page': BASE + PAGES[table],
                                  'filter': shown, 'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(), 'rows': rows,
                                  'retrieved': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')})
        manifest['retrieved'] = max(f['retrieved'] for f in manifest['files'])
        temporary = manifest_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(manifest, indent=1), encoding='utf-8')
        temporary.replace(manifest_path)
        log(f'{table} {prefix}: {rows:,} wells, {len(body):,} bytes')
    return manifest


def export_patiently(out: Path, table: str, prefixes, connect=Session, log=print, attempts: int = ATTEMPTS,
                     wait: float = RETRY_SECONDS) -> dict:
    """export(), tried again from where it stopped when the connection drops: each attempt gets a new connection from
    `connect` and a new form. A wrong answer (FetchError) is not retried."""
    for attempt in range(1, attempts + 1):
        try:
            return export(out, table, prefixes, session=connect(), log=log)
        except OSError as error:
            if attempt == attempts:
                raise
            log(f'{table}: {error.__class__.__name__}: {error}; waiting {wait:.0f} s, then attempt {attempt + 1} of {attempts}')
            time.sleep(wait)
    raise AssertionError('unreachable')


# ---------------------------------------------------------------------------------------------------------------------
# Reading an export
# ---------------------------------------------------------------------------------------------------------------------

def text(value):
    value = re.sub(r'\s+', ' ', str(value)).strip() if value is not None else ''
    return value or None


def number(value):
    try:
        number_ = float(value)
    except (TypeError, ValueError):
        return None
    return number_ if number_ == number_ else None


def whole(value):
    n = number(value)
    return None if n is None else int(round(n))


def board_day(value):
    """'11/3/2026 12:00:00 AM', as the online database prints a day -> '2026-11-03'; None when there is none."""
    found = re.match(r'^\s*(\d{1,2})/(\d{1,2})/(\d{4})\b', str(value or ''))
    if not found:
        return None
    try:
        return dt.date(int(found[3]), int(found[1]), int(found[2])).isoformat()
    except ValueError:
        return None


def township_range(value):
    """'30N-58E' -> (30, 'N', 58, 'E'); four Nones when the database gives no township."""
    found = re.match(r'^\s*(\d+)\s*([NS])\s*-\s*(\d+)\s*([EW])\s*$', str(value or ''), re.I)
    return (int(found[1]), found[2].upper(), int(found[3]), found[4].upper()) if found else (None, None, None, None)


def current_record(row: dict) -> dict:
    """One row of the online database's surface list as a well record, with the fields that list carries."""
    api14 = digits(row.get('API #'))
    twp, twp_dir, rng, rng_dir = township_range(row.get('Wh_TR'))
    record = {
        'api': api14[:10], 'api14': api14, 'name': text(row.get('Well_Nm')), 'operator': text(row.get('CoName')),
        'status': text(row.get('Wl_Status')), 'type': text(row.get('Well_Type')), 'county': text(row.get('County')),
        'twp': twp, 'twpDir': twp_dir, 'rng': rng, 'rngDir': rng_dir, 'sec': whole(row.get('Wh_Sec')) or None, 'qtr': text(row.get('Wh_Qtr')),
        'field': text(row.get('Field')), 'completed': board_day(row.get('Dt_Cmp')), 'td': whole(row.get('DTD')) or None,
        'lat': number(row.get('Wh_Lat')) or None, 'lon': number(row.get('Wh_Long')) or None,
        'wellFile': WELL_FILE_URL.format(api10=api14[:10]),
    }
    if record['lat'] is not None:
        record['lat'] = round(record['lat'], 6)
    if record['lon'] is not None:
        record['lon'] = round(record['lon'], 6)
    return {key: value for key, value in record.items() if value is not None}


def csv_rows(payload: bytes):
    """Rows of a database export as dicts. A column name the export repeats keeps its first place."""
    reader = csv.reader(io.StringIO(payload.decode('utf-8-sig', errors='replace')))
    header = [h.strip() for h in next(reader, [])]
    first = {}
    for i, name in enumerate(header):
        if name:
            first.setdefault(name, i)
    for row in reader:
        if row:
            yield {name: (row[i] if i < len(row) else '') for name, i in first.items()}


def permit_facts(rows) -> dict:
    """{api10: {'permitted': day, 'slant': text}} from the permits list: the well's earliest permit to drill."""
    facts = {}
    for row in rows:
        api10 = digits(row.get('API #'))[:10]
        day_ = board_day(row.get('Dt_Effect'))
        if len(api10) != 10 or not day_ or not str(row.get('TypAction') or '').strip().lower().startswith('permit to drill'):
            continue
        if api10 not in facts or day_ < facts[api10]['permitted']:
            facts[api10] = {key: value for key, value in (('permitted', day_), ('slant', text(row.get('Slant')))) if value}
    return facts


def read_export(folder: Path, counties=COUNTY_CODES) -> dict:
    """An export folder as {'records', 'permits', 'source', 'permitCounties'}. Every file is checked against the SHA-256
    its manifest recorded when it was served, and the surface list must cover every county code in `counties`."""
    manifest_path = folder / 'manifest.json'
    if not manifest_path.exists():
        raise RefreshError(f'{folder} holds no export (no manifest.json)')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    files = manifest.get('files') or []
    if manifest.get('kind') != KIND or not files or not all(str(f.get('page', '')).startswith(BASE) for f in files):
        raise RefreshError(f'{folder} is not an export of the Board\'s online database ({BASE})')
    records, permit_rows, used = [], [], {'surface': [], 'permits': []}
    for entry in sorted(files, key=lambda f: (f['table'], f['prefix'])):
        if entry['table'] not in used:
            continue
        payload = (folder / entry['file']).read_bytes()
        if hashlib.sha256(payload).hexdigest() != entry['sha256']:
            raise RefreshError(f'{entry["file"]} is not the file its manifest recorded')
        used[entry['table']].append(entry)
        if entry['table'] == 'surface':
            records += [current_record(row) for row in csv_rows(payload)]
        else:
            permit_rows += list(csv_rows(payload))
    missing = sorted(set(counties) - {f['prefix'] for f in used['surface']})
    if missing:
        raise RefreshError(f'the export lacks the surface list of {len(missing)} county codes (first {missing[0]})')
    combined = hashlib.sha256('\n'.join(f'{f["table"]}/{f["prefix"]}:{f["sha256"]}' for t in used.values() for f in t).encode()).hexdigest()
    source = {'title': TITLE, 'url': BASE, 'access': ACCESS, 'tier': 1, 'registerRow': REGISTER_ROW, 'register': REGISTER,
              'retrieved': max(f['retrieved'] for f in used['surface'])[:10],
              'countyFiles': len(used['surface']), 'permitFiles': len(used['permits']),
              'bytes': sum(f['bytes'] for t in used.values() for f in t), 'sha256': combined, 'note': NOTE}
    return {'records': records, 'permits': permit_facts(permit_rows), 'source': source,
            'permitCounties': sorted(f['prefix'] for f in used['permits'])}


# ---------------------------------------------------------------------------------------------------------------------
# Refreshing the file
# ---------------------------------------------------------------------------------------------------------------------

def database_wells(current_records) -> tuple[dict, int, int]:
    """({api10: record}, duplicate API numbers, records that are not Montana wells). Of two records with one API
    number the one whose sidetrack and completion codes are 00 is kept."""
    now, duplicates, strangers = {}, 0, 0
    for record in current_records:
        api = record.get('api') or ''
        if len(api) != 10 or not api.startswith('25'):
            strangers += 1
            continue
        if api in now:
            duplicates += 1
            if record['api14'][10:12] != '00':
                continue
        now[api] = record
    return now, duplicates, strangers


def new_well_counties(records: list[dict], current_records) -> list[str]:
    """County codes (first five digits of the API number) with a well the file does not hold and the database does, expired
    permits apart: the counties whose recent permits are worth asking for."""
    have = {record['api'] for record in records}
    now = database_wells(current_records)[0]
    return sorted({api[:5] for api, live in now.items() if api not in have and live.get('status') != EXPIRED_PERMIT})


def merge(records: list[dict], current: dict) -> tuple[list[dict], dict, dict]:
    """Bring the file's well records up to the online database's (the rule is in the module docstring). Returns the
    records ordered by API number, what was counted, and what moved: {'added': [records], 'changed': [(api, field, old,
    new)]}. The records given are changed in place."""
    now, duplicates, strangers = database_wells(current['records'])
    by_api = {record['api']: record for record in records}
    changed = {field: 0 for field in FIELDS + FILL}
    moved = {'added': [], 'changed': []}
    added_with_permit = wells_changed = expired = 0
    for api, live in now.items():
        record = by_api.get(api)
        if record is None:
            if live.get('status') == EXPIRED_PERMIT:
                expired += 1
                continue
            permit = current['permits'].get(api) or {}
            by_api[api] = {**live, **permit}
            moved['added'].append(by_api[api])
            added_with_permit += 'permitted' in permit
            continue
        touched = False
        for field in FIELDS + FILL:
            value = live.get(field)
            if value is not None and value != record.get(field) and (field in FIELDS or record.get(field) is None):
                moved['changed'].append((api, field, record.get(field), value))
                record[field] = value
                changed[field] += 1
                touched = True
        wells_changed += touched
    counts = {'databaseWells': len(now), 'databaseDuplicateApi10': duplicates, 'databaseNotMontanaApi': strangers,
              'wellsAddedFromDatabase': len(moved['added']), 'addedWithPermitDate': added_with_permit, 'expiredPermitsLeftOut': expired,
              'listWellsNotInDatabase': sum(1 for record in records if record['api'] not in now),
              'wellsChangedFromDatabase': wells_changed, 'changedFromDatabase': changed}
    return [by_api[api] for api in sorted(by_api)], counts, moved


def check(wells_before: int, counts: dict, last_database_wells: int | None, allow_large_change: bool = False) -> list[str]:
    """Reasons not to write the refreshed file; an empty list when it may be written."""
    problems = []
    if counts['listWellsNotInDatabase'] > wells_before * MISSING_SHARE:
        problems.append(f'{counts["listWellsNotInDatabase"]:,} of the file\'s {wells_before:,} wells are not in the export '
                        f'(more than {MISSING_SHARE:.1%}): the export looks short')
    if last_database_wells and counts['databaseWells'] < last_database_wells * SHRINK_SHARE:
        problems.append(f'the database export holds {counts["databaseWells"]:,} wells, the last one held {last_database_wells:,}: '
                        'the export looks short')
    if not allow_large_change:
        if counts['wellsChangedFromDatabase'] > wells_before * CHANGED_SHARE:
            problems.append(f'{counts["wellsChangedFromDatabase"]:,} wells would change (more than {CHANGED_SHARE:.0%} of '
                            f'{wells_before:,}); look at the export, then run again with --allow-large-change if it is right')
        if counts['wellsAddedFromDatabase'] > wells_before * ADDED_SHARE:
            problems.append(f'{counts["wellsAddedFromDatabase"]:,} wells would be added (more than {ADDED_SHARE:.0%} of '
                            f'{wells_before:,}); look at the export, then run again with --allow-large-change if it is right')
    return problems


def last_database_wells(data: dict) -> int | None:
    counts = data.get('counts') or {}
    return (counts.get('refresh') or {}).get('databaseWells') or counts.get('databaseWells')


def refresh(data: dict, current: dict, now_utc: dt.datetime) -> tuple[dict, dict, dict]:
    """The file with its well records brought up to the export: (file, counts, moved). Everything but the well records,
    source.wellRecords, generated and counts stays as it was."""
    wells, counts, moved = merge(data['wells'], current)
    report = {**counts, 'retrieved': current['source']['retrieved'], 'wellsBefore': len(data['wells'])}
    out = {**data,
           'generated': now_utc.strftime('%Y-%m-%dT%H:%M:%SZ'),
           'source': {**(data.get('source') or {}), 'wellRecords': {**current['source'], 'by': 'bakken-wells scripts/wells/montana_records.py'}},
           'counts': {**(data.get('counts') or {}), 'wells': len(wells), 'refresh': report},
           'wells': wells}
    return out, counts, moved


def load(path: Path) -> dict:
    with gzip.open(path, 'rt', encoding='utf-8') as handle:
        data = json.load(handle)
    if data.get('version') != 1 or data.get('kind') != FILE_KIND or not isinstance(data.get('wells'), list):
        raise RefreshError(f'{path} is not a version 1 {FILE_KIND} file')
    return data


def write(path: Path, data: dict) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    path.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))
    return len(payload)


def summary(data: dict, counts: dict, moved: dict, problems=()) -> str:
    """What the refresh did, as Markdown: counts for everyone, well names only as the Board publishes them."""
    source = data['source']['wellRecords']
    status = Counter((old or 'none', new) for _, field, old, new in moved['changed'] if field == 'status')
    lines = ['## Montana well records',
             '',
             f'Board\'s online database read {source["retrieved"]}: {counts["databaseWells"]:,} wells in {source["countyFiles"]} county lists '
             f'({source["bytes"] / 1e6:.1f} MB), {counts["expiredPermitsLeftOut"]:,} expired permits left out.',
             '',
             f'- Wells in the file: **{len(data["wells"]):,}** ({counts["wellsAddedFromDatabase"]:,} added, '
             f'{counts["addedWithPermitDate"]:,} of them with a permit date)',
             f'- Wells whose record changed: **{counts["wellsChangedFromDatabase"]:,}** '
             + ', '.join(f'{name} {n:,}' for name, n in counts['changedFromDatabase'].items() if n),
             f'- Wells in the file that the database did not return: {counts["listWellsNotInDatabase"]:,}']
    if status:
        lines += ['', 'Status changes:', ''] + [f'- {old} to {new}: {n:,}' for (old, new), n in status.most_common(12)]
    if moved['added']:
        lines += ['', 'Added (first 40):', '']
        lines += [f'- {r["api"]} {r.get("name") or "no name"}: {r.get("status") or "no status"}, {r.get("county") or "no county"}'
                  f'{", permit " + r["permitted"] if r.get("permitted") else ""}' for r in moved['added'][:40]]
    if problems:
        lines += ['', '**Not written:**', ''] + [f'- {p}' for p in problems]
    return '\n'.join(lines) + '\n'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--file', type=Path, required=True, help='the Montana well file to refresh (montana-well-index.json.gz)')
    parser.add_argument('--export', type=Path, required=True, help='folder for this export (new, or a finished one with --no-fetch)')
    parser.add_argument('--out', type=Path, required=True, help='where to write the refreshed file')
    parser.add_argument('--no-fetch', action='store_true', help='use the export folder as it is; ask the Board\'s server nothing')
    parser.add_argument('--any-hour', action='store_true', help='ask inside Central business hours (the owner\'s call, that day)')
    parser.add_argument('--allow-large-change', action='store_true', help='write although more wells changed or arrived than a week should bring')
    parser.add_argument('--now', help='UTC time to judge business hours by, ISO 8601 (default: now)')
    parser.add_argument('--summary', type=Path, help='append the Markdown summary to this file ($GITHUB_STEP_SUMMARY)')
    parser.add_argument('--github-output', type=Path, help='append written=true|false and deferred=true|false to this file')
    args = parser.parse_args(argv)
    now = dt.datetime.fromisoformat(args.now.replace('Z', '+00:00')) if args.now else dt.datetime.now(dt.timezone.utc)

    def output(**values):
        if args.github_output:
            with open(args.github_output, 'a', encoding='utf-8') as handle:
                handle.write(''.join(f'{key}={value}\n' for key, value in values.items()))

    if not args.no_fetch and not args.any_hour and hours.business_hours(hours.central(now)):
        print(f'{hours.central(now):%a %Y-%m-%d %H:%M} Central is inside business hours (07:00-18:00, Monday to Friday): '
              'nothing was asked of the Board\'s server. Run in the evening or at the weekend, or pass --any-hour.')
        output(written='false', deferred='true')
        return 0
    try:
        data = load(args.file)
        if not args.no_fetch:
            export_patiently(args.export, 'surface', COUNTY_CODES)
        current = read_export(args.export)
        wanted = [c for c in new_well_counties(data['wells'], current['records']) if c not in current['permitCounties']]
        if wanted and not args.no_fetch:
            export_patiently(args.export, 'permits', wanted)
            current = read_export(args.export)
        wells_before, last = len(data['wells']), last_database_wells(data)
        data, counts, moved = refresh(data, current, now)
    except (FetchError, RefreshError, OSError, ValueError) as error:
        print(f'error: {error.__class__.__name__}: {error}', file=sys.stderr)
        output(written='false', deferred='false')
        return 1
    problems = check(wells_before, counts, last, args.allow_large_change)
    report = summary(data, counts, moved, problems)
    print(report)
    if args.summary:
        with open(args.summary, 'a', encoding='utf-8') as handle:
            handle.write(report)
    if problems:
        output(written='false', deferred='false')
        return 1
    raw = write(args.out, data)
    print(f'{len(data["wells"]):,} wells -> {args.out} ({args.out.stat().st_size / 1e6:.1f} MB gzipped, {raw / 1e6:.1f} MB raw)')
    output(written='true', deferred='false', retrieved=data['source']['wellRecords']['retrieved'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
