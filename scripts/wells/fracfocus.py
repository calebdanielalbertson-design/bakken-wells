"""Frac jobs from the FracFocus Chemical Disclosure Registry, for the well pages.

    python scripts/wells/fracfocus.py --zip FracFocusCSV.zip --out work/data/well-frac.json.gz [--states 33,25]

FracFocus (https://fracfocus.org/data-download) publishes every disclosure as a bulk CSV download. The download sits
behind FracFocus's terms of use, which a person accepts in a browser, so this script never downloads anything: it reads
a zip that was saved by hand. It reads only the DisclosureList files (one row per frac job: start and end date, true
vertical depth, base water and non-water volume, operator as disclosed), keeps the wells of the states asked for (API
state codes 33 North Dakota, 25 Montana), and writes one small file keyed by the 10-digit API number. Values are kept
as disclosed: FracFocus asks that its data not be altered, so nothing is converted or rounded. The ingredient lists
(FracFocusRegistry files) are not read.

The well pages builder reads the file with --frac and shows a 'Frac jobs' panel on each well with a disclosure.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

esc = lambda value: html.escape('' if value is None else str(value), quote=True)
SOURCE_URL = 'https://fracfocus.org/data-download'
TITLE = 'FracFocus Chemical Disclosure Registry'
NEED = {'DisclosureId', 'JobStartDate', 'JobEndDate', 'APINumber', 'OperatorName', 'TVD', 'TotalBaseWaterVolume', 'TotalBaseNonWaterVolume'}


def iso_date(text: str) -> str | None:
    """'10/25/2010 2:00:43 PM' (FracFocus' export format) or ISO -> 'YYYY-MM-DD'; None when it is not a date."""
    text = (text or '').strip()
    found = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})', text)
    if found:
        month, day, year = (int(x) for x in found.groups())
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None
    found = re.match(r'(\d{4})-(\d{2})-(\d{2})', text)
    return '-'.join(found.groups()) if found else None


def number(text: str):
    """A disclosed number as given (int when whole), or None when blank or not a number."""
    text = (text or '').strip().replace(',', '')
    try:
        value = float(text)
    except ValueError:
        return None
    return int(value) if value.is_integer() else value


def extract(zip_path: Path, states: tuple[str, ...] = ('33', '25')) -> dict:
    archive = zipfile.ZipFile(zip_path)
    parts = sorted(i.filename for i in archive.infolist() if re.fullmatch(r'DisclosureList_\d+\.csv', i.filename))
    if not parts:
        raise SystemExit(f'{zip_path}: no DisclosureList_*.csv inside; is this the FracFocus CSV download?')
    wells, read, kept, skipped = {}, 0, 0, 0
    for name in parts:
        with archive.open(name) as raw:
            rows = csv.DictReader(io.TextIOWrapper(raw, encoding='latin-1', newline=''))
            if not NEED <= set(rows.fieldnames or ()):
                raise SystemExit(f'{name}: columns changed; need {sorted(NEED)}')
            for row in rows:
                read += 1
                api = re.sub(r'\D', '', row['APINumber'] or '')
                if len(api) < 10 or not api.startswith(states):
                    continue
                start, end = iso_date(row['JobStartDate']), iso_date(row['JobEndDate'])
                if not start and not end:
                    skipped += 1
                    continue
                job = {'id': (row['DisclosureId'] or '').strip(), 'start': start, 'end': end, 'tvd': number(row['TVD']),
                       'water': number(row['TotalBaseWaterVolume']), 'nonWater': number(row['TotalBaseNonWaterVolume']),
                       'operator': (row['OperatorName'] or '').strip()}
                wells.setdefault(api[:10], []).append(job)
                kept += 1
    for jobs in wells.values():
        jobs.sort(key=lambda j: (j['start'] or j['end'] or '', j['id']))
    digest = hashlib.sha256()
    with open(zip_path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 22), b''):
            digest.update(block)
    stamp = re.search(r'(\d{4}-\d{2}-\d{2})', Path(zip_path).name)
    ends = sorted(j['end'] for jobs in wells.values() for j in jobs if j['end'])
    return {'version': 1, 'kind': 'well-frac', 'generated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'source': {'title': TITLE, 'url': SOURCE_URL, 'file': Path(zip_path).name, 'bytes': Path(zip_path).stat().st_size,
                       'sha256': digest.hexdigest(), 'downloaded': stamp.group(1) if stamp else None, 'states': list(states),
                       'note': 'As disclosed to FracFocus; values are not altered. Base water and non-water volumes are in gallons.'},
            'counts': {'disclosuresRead': read, 'disclosures': kept, 'withoutDates': skipped, 'wells': len(wells),
                       'latestJobEnd': ends[-1] if ends else None},
            'wells': wells}


def load_frac(path) -> dict:
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as handle:
        data = json.load(handle)
    if data.get('version') != 1 or data.get('kind') != 'well-frac' or 'wells' not in data:
        raise ValueError(f'{path} is not a version 1 well-frac file')
    return data


def attach(wells, data) -> dict:
    """Give each well its disclosures, by the first 10 digits of its API number. Returns counts."""
    by_api = {}
    for w in wells:
        api = re.sub(r'\D', '', w.get('api_full') or w.get('api') or '')
        if len(api) >= 10:
            by_api.setdefault(api[:10], w)
    stats = {'wellsWithFrac': 0, 'disclosures': 0, 'notInLayer': 0}
    for api, jobs in data['wells'].items():
        well = by_api.get(api)
        if well is None:
            stats['notInLayer'] += 1
            continue
        well['frac'] = jobs
        stats['wellsWithFrac'] += 1
        stats['disclosures'] += len(jobs)
    return stats


def _num(value) -> str:
    if value is None:
        return '—'
    return f'{value:,}' if isinstance(value, int) else f'{value:,.2f}'.rstrip('0').rstrip('.')


def frac_panel(ctx, w) -> str:
    jobs = w.get('frac')
    if not jobs:
        return ''
    fmt = ctx.get('format_date') or (lambda d: d)
    info = ctx.get('frac') or {}
    non_water = any(j.get('nonWater') for j in jobs)
    head = ('<tr><th>Job start</th><th>Job end</th><th class="num">True vertical depth (ft)</th><th class="num">Base water (gal)</th>'
            + ('<th class="num">Non-water base (gal)</th>' if non_water else '') + '<th>Operator as disclosed</th></tr>')
    rows = ''.join(
        f'<tr><td>{esc(fmt(j["start"]) if j.get("start") else "—")}</td><td>{esc(fmt(j["end"]) if j.get("end") else "—")}</td>'
        f'<td class="num">{_num(j.get("tvd"))}</td><td class="num">{_num(j.get("water"))}</td>'
        + (f'<td class="num">{_num(j.get("nonWater"))}</td>' if non_water else '')
        + f'<td>{esc(j.get("operator") or "—")}</td></tr>' for j in jobs)
    when = f', download of {esc(fmt(info["downloaded"]))}' if info.get('downloaded') else ''
    many = ' A well can have more than one disclosure: a refrac, or a corrected filing.' if len(jobs) > 1 else ''
    return (f'<section class="panel frac"><h2>Frac jobs</h2><div class="scroll"><table class="units frac"><thead>{head}</thead><tbody>{rows}</tbody></table></div>'
            f'<p class="note">As disclosed by the operator to the <a href="https://fracfocus.org/" rel="noopener">{TITLE}</a>{when}; '
            f'values are shown as disclosed.{many}</p></section>')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--zip', required=True, type=Path, help='the FracFocus CSV download (FracFocusCSV.zip), saved by hand')
    parser.add_argument('--out', required=True, type=Path, help='well-frac.json.gz to write')
    parser.add_argument('--states', default='33,25', help='API state codes to keep (33 North Dakota, 25 Montana)')
    args = parser.parse_args(argv)
    data = extract(args.zip, tuple(s.strip() for s in args.states.split(',') if s.strip()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, 'wt', encoding='utf-8') as handle:
        json.dump(data, handle, separators=(',', ':'), ensure_ascii=False)
    c = data['counts']
    print(f'{c["disclosures"]:,} disclosures on {c["wells"]:,} wells (of {c["disclosuresRead"]:,} read; {c["withoutDates"]} without dates); '
          f'latest job end {c["latestJobEnd"]}; wrote {args.out} ({args.out.stat().st_size:,} bytes)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
