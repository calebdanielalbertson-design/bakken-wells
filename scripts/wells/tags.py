"""Tags on the North Dakota well pages: short labels this site works out for a well, each with a stated rule.

Three families:

    activity   'Active 14' / 'Not active 4': how many monthly reports in a row, counted back from the latest one, show
               oil or gas (or show none). Worked out in every build from the free NDIC Monthly Production Reports
               feed (--production), so it moves by itself when a month is added. It is a count, not the state's status.
    pattern    how the well produced over its first 24 months: early shut-in, delayed peak, steep decline, or shallow
               decline with a high or a low water cut. Read from well-pattern.json.gz (--pattern), a file this project
               makes from its production-pattern study and uploads to the well-index-data release: one tag key per
               well and no figures.
    caveat     things about the record to know before using its figures: months withheld, years reported only as a
               unit total, pools summed, a status that disagrees with the reports.

Written: a Tags panel on each well page that has one, a `tags` block in its well.json, the dictionary
/wells/tags.json with its page /wells/tags/, an `act` column in the search index, and (changes.py) an event when a
well passes 3 or 12 months off production or comes back after 3 or more.

Nothing here carries a build or retrieval date: the tags change when a production month is added or the tag file is
replaced, not daily, so a daily publish does not rewrite the pages for them (see well_json.py).
"""
from __future__ import annotations

import gzip
import html
import json
import re
from pathlib import Path

from wells import production as prod

RULES = 'tags-v1'
SITE = 'https://bakkensubsurface.com'
esc = lambda value: html.escape('' if value is None else str(value), quote=True)

# NDIC well types that are not oil or gas producers: no oil or gas from them says nothing, so they get no activity tag.
NOT_PRODUCERS = {'AGD', 'AI', 'ALTI', 'CO2I', 'CO2S', 'DF', 'GI', 'GS', 'IT', 'MWOG', 'MWUI', 'NJ', 'SFI', 'ST', 'SWD', 'WI', 'WS'}
# The state's statuses that say a well is not producing, for the tag that flags a record the reports disagree with.
NOT_PRODUCING_STATUS = {'IA', 'AB', 'TA', 'PA'}
STATUS_ACTIVE_OFF_MONTHS = 6        # status Active with no oil or gas for this many reports in a row
STATUS_OFF_ON_MONTHS = 3            # a not-producing status with oil or gas for this many reports in a row
OFF_MARKS = (12, 3)                 # months off production that make an event in the change feed, largest first
BACK_ON_AFTER = 3                   # a restart is an event after this many months off

FAMILIES = [
    {'key': 'activity', 'name': 'Activity',
     'about': 'Monthly reports in a row, counted back from the latest one, with oil or gas (Active) or with none (Not active). '
              'A count from the free NDIC Monthly Production Reports, recounted when a month is added. It is not the state\'s status: '
              'the state lists a well as Inactive after 3 months shut in and Abandoned after 12.'},
    {'key': 'pattern', 'name': 'Production pattern',
     'about': 'How the well produced over its first 24 months on production, by five rules applied in order. From this site\'s study of '
              'NDIC production records; a well gets a tag once it has 24 months. A description of what happened, not a forecast and not a cause.'},
    {'key': 'caveat', 'name': 'About the record',
     'about': 'Things to know before using a well\'s figures: months with no public figures, years reported only as a unit total, pools summed, '
              'a status the reports disagree with.'},
]
ACTIVITY = {
    'active': ('Active N', 'A<N>', 'Oil or gas in each of the last N monthly reports. N is the number of reports in a row, counted back from the latest.',
               'month is on when oil > 0 or gas > 0; N = months in a row that are on, back from the latest report'),
    'not-active': ('Not active N', 'N<N>', 'No oil and no gas in the last N monthly reports, with the well still listed in them.',
                   'month is off when oil = 0 and gas = 0; N = months in a row that are off, back from the latest report'),
    'not-reported': ('Not reported N', 'R<N>', 'The well is not listed in the last N monthly reports. Plugged wells drop out of the reports, so for them this is expected.',
                     'N = months from the last report that lists the well to the latest report'),
    'unknown': ('Activity unknown', None, 'The latest report lists the well with no figures (wells on confidential status report none), so it cannot be counted.',
                'oil and gas are both blank in the latest report'),
}
CAVEATS = {
    'early-months-withheld': ('First N months withheld', 'The first N monthly reports that list the well give no figures; wells on confidential status report none. '
                              'Totals and first-year figures start after them.', 'months with no figures before the first month with figures'),
    'unknown-months': ('N months unknown', 'N months inside the well\'s record have no figures. They are unknown, not zero, so a cumulative total is a lower bound.',
                       'months with no figures between the first and the last month with figures'),
    'unit-total-years': ('In a unit total before <month>', 'Before that month the well\'s pool was reported only as a unit total, so the reports hold no figures '
                         'for the well itself in those years.', 'the feed marks the well\'s pool as unit-reported and the well was drilled before the change'),
    'several-pools': ('N pools summed', 'The well reported from more than one pool; the figures shown add them together.', 'two or more named pools in the reports'),
    'status-active-not-producing': ('Listed Active, not producing', f'The state\'s well record lists the well as Active while the monthly reports show no oil or gas '
                                    f'for {STATUS_ACTIVE_OFF_MONTHS} or more reports in a row. The status is the newer record: the reports come out about '
                                    'two months behind, so a well that has just restarted shows this until its reports catch up.',
                                    f'status A, an oil or gas well type, and Not active {STATUS_ACTIVE_OFF_MONTHS} or more'),
    'status-off-producing': ('Listed idle or plugged, producing', f'The state\'s well record lists the well as inactive, abandoned or plugged while the monthly '
                             f'reports show oil or gas for {STATUS_OFF_ON_MONTHS} or more reports in a row. The two records are kept on different dates.',
                             f'status IA, AB, TA or PA and Active {STATUS_OFF_ON_MONTHS} or more'),
}
# One plain sentence per pattern tag for the page; the thresholds come from the tag file, so the words cannot drift from the rules.
PATTERN_TEXT = {
    'early-shut-in': 'In its first 24 months it had {shutInMonthsInARow} or more months in a row with no oil, after a normal start.',
    'delayed-peak': 'Its best month came in month {delayedPeakMonth} or later, or under {slowStartShareOfOil:.0%} of its first 24 months of oil came in the first 6.',
    'steep-decline': 'By months 19 to 24 its oil rate per producing day was under {steepRateRatio:.0%} of its rate in months 7 to 12.',
    'shallow-decline-high-water-cut': 'By months 19 to 24 its oil rate per producing day still held {steepRateRatio:.0%} or more of its rate in months 7 to 12, '
                                      'and water was {highWaterCut:.0%} or more of the liquid.',
    'shallow-decline-low-water-cut': 'By months 19 to 24 its oil rate per producing day still held {steepRateRatio:.0%} or more of its rate in months 7 to 12, '
                                     'and water was under {highWaterCut:.0%} of the liquid.',
}


# ---------------------------------------------------------------- activity

def month_state(oil, gas):
    """'on' when the month has oil or gas, 'off' when both are reported as none, None when that cannot be told."""
    if (oil or 0) > 0 or (gas or 0) > 0:
        return 'on'
    if oil is None or gas is None:
        return None
    return 'off'


def months_between(first: str, last: str) -> int:
    """Whole months from first to last ('2026-06' to '2026-09' is 3)."""
    return (int(last[:4]) - int(first[:4])) * 12 + int(last[5:7]) - int(first[5:7])


def code_of(state: str, months, at_least: bool = False):
    letter = {'active': 'A', 'not-active': 'N', 'not-reported': 'R'}.get(state)
    return f'{letter}{months}{"+" if at_least else ""}' if letter and months else None


def label_of(code) -> str:
    """'A14' -> 'Active 14', 'N4+' -> 'Not active 4+', 'R30' -> 'Not reported 30'; anything else -> 'Activity unknown'."""
    found = re.fullmatch(r'([ANR])(\d+)(\+?)', code or '')
    if not found:
        return 'Activity unknown'
    word = {'A': 'Active', 'N': 'Not active', 'R': 'Not reported'}[found[1]]
    return f'{word} {found[2]}{found[3]}'


def activity(entry, feed, *, before_feed: bool = False) -> dict:
    """The activity tag of one feed entry. feed: {'firstMonth', 'lastMonth'}. before_feed: the well has history the entry cannot show
    (reported inside a unit total), so a run that reaches the entry's first month is 'at least' that long."""
    v = entry['v']
    n = len(v['oil'])
    months = prod.span_months(entry)
    states = [month_state(v['oil'][i], v['gas'][i]) for i in range(n)]
    produced = [i for i, s in enumerate(states) if s == 'on']
    last_produced = months[produced[-1]] if produced else None
    base = {'asOf': feed['lastMonth'], 'lastProduced': last_produced}
    if entry['last'] < feed['lastMonth']:
        gap = months_between(entry['last'], feed['lastMonth'])
        return {'key': 'not-reported', 'state': 'not-reported', 'months': gap, 'atLeast': False, 'since': prod.next_month(entry['last']),
                'lastListed': entry['last'], 'code': code_of('not-reported', gap), 'label': f'Not reported {gap}', **base}
    now = states[-1] if states else None
    if now is None:
        return {'key': 'unknown', 'state': 'unknown', 'months': None, 'atLeast': False, 'since': None, 'code': None, 'label': 'Activity unknown', **base}
    run, stopped = 1, 'start'
    for i in range(n - 2, -1, -1):
        if states[i] == now:
            run += 1
        else:
            stopped = 'unknown' if states[i] is None else 'change'
            break
    at_least = stopped == 'unknown' or (stopped == 'start' and (entry['first'] <= feed['firstMonth'] or before_feed))
    state = 'active' if now == 'on' else 'not-active'
    code = code_of(state, run, at_least)
    return {'key': state, 'state': state, 'months': run, 'atLeast': at_least, 'since': months[n - run], 'stoppedBy': stopped,
            'code': code, 'label': label_of(code), **base}


def activity_text(a) -> str:
    """One sentence for the page."""
    label = prod.month_label
    if a['state'] == 'unknown':
        return f'The {label(a["asOf"])} report lists this well with no figures, so it cannot be counted.'
    n, s = a['months'], '' if a['months'] == 1 else 's'
    if a['state'] == 'not-reported':
        return (f'Not listed in the last {n:,} monthly report{s}: last listed in {label(a["lastListed"])}. Plugged wells drop out of the reports.'
                + (f' Last oil or gas: {label(a["lastProduced"])}.' if a.get('lastProduced') else ''))
    span = label(a['since']) if n == 1 else f'{label(a["since"])} to {label(a["asOf"])}'
    count = 'the latest monthly report' if n == 1 else f'each of the last {n:,} monthly reports'
    longer = ''
    if a['atLeast']:
        longer = (' Possibly longer: the month before has no figures.' if a.get('stoppedBy') == 'unknown' else
                  f' Possibly longer: its own figures in these reports start in {label(a["since"])}.')
    if a['state'] == 'active':
        return f'Oil or gas in {count}, {span}.{longer}'
    last = f' Last oil or gas: {label(a["lastProduced"])}.' if a.get('lastProduced') else ' No oil or gas in any report that lists it.'
    return f'No oil or gas in {count}, {span}.{last}{longer}'


# ---------------------------------------------------------------- caveats

def caveats(w, entry, feed) -> list[dict]:
    v = entry['v']
    n = len(v['oil'])
    known = [i for i in range(n) if v['oil'][i] is not None or v['gas'][i] is not None]
    out = []
    if known:
        lead = known[0]
        if lead:
            first = prod.month_label(prod.span_months(entry)[lead])
            if lead == 1:
                label, text = 'First month withheld', 'The first monthly report that lists this well gives no figures'
            else:
                label, text = f'First {lead} months withheld', f'The first {lead} monthly reports that list this well give no figures'
            out.append({'key': 'early-months-withheld', 'label': label, 'months': lead,
                        'text': f'{text} (wells on confidential status report none); its figures start in {first}.'})
        inner = sum(1 for i in range(known[0], known[-1] + 1) if v['oil'][i] is None)
        if inner:
            s = '' if inner == 1 else 's'
            out.append({'key': 'unknown-months', 'label': f'{inner} month{s} unknown', 'months': inner,
                        'text': f'{inner} month{s} inside its record {"has" if inner == 1 else "have"} no oil figure. Unknown is not zero, so the cumulative total is a lower bound.'})
    if prod.unit_note(feed, w, entry):
        month = prod.month_label(prod.next_month(prod.pdf_span(feed)[1]))
        out.append({'key': 'unit-total-years', 'label': f'In a unit total before {month}', 'before': prod.next_month(prod.pdf_span(feed)[1]),
                    'text': f'Before {month} this well\'s pool was reported only as a unit total, so the reports hold no figures for the well itself in those years.'})
    pools = [p for p in entry.get('pools') or [] if p and p.upper() != 'CONFIDENTIAL']
    if len(pools) > 1:
        out.append({'key': 'several-pools', 'label': f'{len(pools)} pools summed', 'pools': pools,
                    'text': f'It reported from the {" and ".join(pools)} pools; the figures here add them together.'})
    return out


def status_caveat(w, a, status_text) -> dict | None:
    if not a or a['state'] not in ('active', 'not-active'):
        return None
    n = a['months']
    plus = ' or more' if a['atLeast'] else ''
    if w.get('status') == 'A' and a['state'] == 'not-active' and n >= STATUS_ACTIVE_OFF_MONTHS:
        return {'key': 'status-active-not-producing', 'label': 'Listed Active, not producing', 'months': n,
                'text': f'The state\'s well record lists it as {status_text(w["status"])}, while the monthly reports show no oil or gas for {n:,}{plus} reports in a row '
                        f'to {prod.month_label(a["asOf"])}. The status is the newer record: the reports come out about two months behind, so a well that '
                        'has just restarted shows this until its reports catch up. Neither record is corrected here.'}
    if w.get('status') in NOT_PRODUCING_STATUS and a['state'] == 'active' and n >= STATUS_OFF_ON_MONTHS:
        return {'key': 'status-off-producing', 'label': 'Listed idle or plugged, producing', 'months': n,
                'text': f'The state\'s well record lists it as {status_text(w["status"])}, while the monthly reports show oil or gas for {n:,}{plus} reports in a row '
                        f'to {prod.month_label(a["asOf"])}. The two records are kept on different dates; neither is corrected here.'}
    return None


# ---------------------------------------------------------------- the pattern file

def load_pattern(path) -> dict:
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as handle:
        data = json.load(handle)
    if data.get('version') != 1 or data.get('kind') != 'well-pattern' or 'wells' not in data or 'rules' not in data:
        raise ValueError(f'{path} is not a version 1 well-pattern file')
    return data


def pattern_names(pattern) -> dict:
    return {r['key']: r for r in (pattern.get('rules') or {}).get('appliedInOrder') or []}


def pattern_text(key, pattern) -> str:
    rule = pattern_names(pattern).get(key) or {}
    try:
        return PATTERN_TEXT[key].format(**((pattern.get('rules') or {}).get('thresholds') or {}))
    except (KeyError, ValueError):
        text = rule.get('rule') or ''
        return text[:1].upper() + text[1:] + ('.' if text and not text.endswith('.') else '')


# ---------------------------------------------------------------- attach

def attach(wells, *, feed=None, pattern=None, status_text=str) -> dict:
    """Give each North Dakota well its tags (w['tags']). feed: ctx['production'] when the build has the production feed;
    pattern: a loaded well-pattern file. Returns counts for build.json."""
    stats = {'wellsWithTags': 0, 'activity': {}, 'pattern': {}, 'caveats': {}, 'patternNotInLayer': 0, 'patternWithheldConfidential': 0}
    names = pattern_names(pattern) if pattern else {}
    by_api = {}
    for w in wells:
        if w.get('state') == 'MT':
            continue
        tags = {}
        entry = w.get('production')
        if feed and entry:
            unit_before = bool(prod.unit_note(feed, w, entry))
            notes = caveats(w, entry, feed)
            if (w.get('type') or '') not in NOT_PRODUCERS:
                a = activity(entry, feed, before_feed=unit_before)
                tags['activity'] = a
                stats['activity'][a['state']] = stats['activity'].get(a['state'], 0) + 1
                differs = status_caveat(w, a, status_text)
                if differs:
                    notes.append(differs)
            if notes:
                tags['caveats'] = notes
                for c in notes:
                    stats['caveats'][c['key']] = stats['caveats'].get(c['key'], 0) + 1
        if tags:
            w['tags'] = tags
        api = re.sub(r'\D', '', w.get('api_full') or w.get('api') or '')
        if len(api) >= 10:
            by_api.setdefault(api[:10], w)
    if pattern:
        for api, key in pattern['wells'].items():
            w = by_api.get(api)
            if w is None:
                stats['patternNotInLayer'] += 1
                continue
            if w.get('confidential'):
                stats['patternWithheldConfidential'] += 1
                continue
            w.setdefault('tags', {})['pattern'] = {'key': key, 'label': (names.get(key) or {}).get('name') or key}
            stats['pattern'][key] = stats['pattern'].get(key, 0) + 1
    stats['wellsWithTags'] = sum(1 for w in wells if w.get('tags'))
    return stats


def index_code(w):
    """The activity code for the search index ('A14', 'N4+', 'R30'), or None."""
    return ((w.get('tags') or {}).get('activity') or {}).get('code')


def tag_keys(w) -> list[str]:
    t = w.get('tags') or {}
    return ([t['activity']['key']] if t.get('activity') else []) + ([t['pattern']['key']] if t.get('pattern') else []) + [c['key'] for c in t.get('caveats') or []]


def tags_block(w, ctx) -> dict | None:
    """The `tags` block of well.json."""
    t = w.get('tags')
    if not t:
        return None
    block = {'rules': RULES, 'dictionary': f'{ctx["base_url"]}{ctx["well_dir"]}/tags.json', 'keys': tag_keys(w)}
    if t.get('activity'):
        a = t['activity']
        block['activity'] = {k: a.get(k) for k in ('key', 'label', 'code', 'state', 'months', 'atLeast', 'since', 'asOf', 'lastProduced') if k in a}
        if a.get('lastListed'):
            block['activity']['lastListed'] = a['lastListed']
    if t.get('pattern'):
        info = (ctx.get('pattern') or {})
        block['pattern'] = {**t['pattern'], 'window': info.get('window'), 'rules': info.get('rulesVersion')}
    if t.get('caveats'):
        block['caveats'] = [{k: v for k, v in c.items() if k != 'text'} for c in t['caveats']]
    return block


# ---------------------------------------------------------------- the page

def tags_panel(ctx, w) -> str:
    t = w.get('tags')
    if not t:
        return ''
    rows = []
    if t.get('activity'):
        a = t['activity']
        tone = {'active': 'on', 'not-active': 'idle', 'not-reported': 'gone', 'unknown': 'gone'}[a['state']]
        rows.append(f'<li><span class="tag act {tone}">{esc(a["label"])}</span><span class="what">{esc(activity_text(a))}</span></li>')
    if t.get('pattern'):
        p = t['pattern']
        text = pattern_text(p['key'], ctx['pattern_file']) if ctx.get('pattern_file') else ''
        rows.append(f'<li><span class="tag pat">{esc(p["label"])}</span><span class="what">{esc(text)}</span></li>')
    for c in t.get('caveats') or []:
        rows.append(f'<li><span class="tag cav">{esc(c["label"])}</span><span class="what">{esc(c["text"])}</span></li>')
    notes = ['Tags are worked out by this site, not by the state: they are not an official record and not a forecast.']
    if t.get('activity'):
        notes.append('The activity tag counts monthly reports in a row and is recounted when a month is added; it is not the state\'s status above.')
    if t.get('pattern'):
        notes.append('The pattern tag describes the first 24 months on production, from this site\'s study of NDIC production records. Those records '
                     'include months and corrections the free monthly reports charted below do not, so the two can differ.')
    return (f'<section class="panel tags"><h2>Tags</h2><ul class="taglist">{"".join(rows)}</ul>'
            f'<p class="note">{" ".join(notes)} <a href="{ctx["well_root"]}/tags/">How each tag is assigned</a>.</p></section>')


# ---------------------------------------------------------------- the dictionary

def dictionary(ctx) -> dict:
    """/wells/tags.json: every tag a well page or well.json can carry, with its rule. No dates: it changes only with the rules."""
    feed, pattern = ctx.get('production'), ctx.get('pattern_file')
    tags = []
    if feed:
        for key, (label, code, meaning, rule) in ACTIVITY.items():
            tags.append({'key': key, 'family': 'activity', 'label': label, 'code': code, 'meaning': meaning, 'rule': rule})
    if pattern:
        thresholds = (pattern.get('rules') or {}).get('thresholds') or {}
        for order, r in enumerate((pattern.get('rules') or {}).get('appliedInOrder') or [], 1):
            tags.append({'key': r['key'], 'family': 'pattern', 'label': r['name'], 'order': order, 'meaning': pattern_text(r['key'], pattern), 'rule': r['rule']})
    if feed:
        for key, (label, meaning, rule) in CAVEATS.items():
            tags.append({'key': key, 'family': 'caveat', 'label': label, 'meaning': meaning, 'rule': rule})
    out = {'version': 1, 'kind': 'well-tags', 'rules': RULES,
           'about': 'Tags on the well pages of bakkensubsurface.com and in each well.json (tags.keys). Worked out by this site from public records with '
                    'the rules listed here: not an official record, not a forecast. North Dakota wells only.',
           'families': [f for f in FAMILIES if (f['key'] == 'pattern' and pattern) or (f['key'] != 'pattern' and feed)],
           'tags': tags,
           'activity': ({'source': 'NDIC Monthly Production Reports, as first reported in each month\'s report (the free reports; operators amend months '
                                   'later and the published reports are not updated)',
                         'counts': 'oil or gas wells listed in the reports; injection, disposal and source wells are left out',
                         'codes': 'A<N> Active N, N<N> Not active N, R<N> Not reported N; a + after the number means at least N, because the month '
                                  'before the run has no figures or the well\'s record here starts there',
                         'inWellJson': 'tags.activity: key, label, code, state, months, atLeast, since, asOf, lastProduced',
                         'changeFeed': f'/changes/ records a well passing {OFF_MARKS[1]} and {OFF_MARKS[0]} months not active, and a well active again after '
                                       f'{BACK_ON_AFTER} or more (type "production")'} if feed else None),
           'pattern': ({'rulesVersion': (pattern.get('rules') or {}).get('version'), 'window': (pattern.get('rules') or {}).get('window'),
                        'thresholds': (pattern.get('rules') or {}).get('thresholds'), 'scope': (pattern.get('source') or {}).get('scope'),
                        'note': (pattern.get('source') or {}).get('note'),
                        'order': 'The rules are tried in the order given; a well takes the first that fits. A well whose rate ratio or water cut '
                                 'cannot be measured, a well with under 24 months, and a well on confidential status carry no pattern tag.'} if pattern else None),
           'terms': SITE + '/terms/', 'attribution': 'Bakken Subsurface Analytics (bakkensubsurface.com), from public records'}
    return {k: v for k, v in out.items() if v is not None}


def dictionary_page(ctx) -> str:
    """Body of /wells/tags/: the dictionary in plain words."""
    data = dictionary(ctx)
    blocks = []
    for family in data['families']:
        items = [t for t in data['tags'] if t['family'] == family['key']]
        rows = ''.join(f'<tr><td><b>{esc(t["label"])}</b>{("<br><code>" + esc(t["code"]) + "</code>") if t.get("code") else ""}</td>'
                       f'<td>{esc(t["meaning"])}</td><td>{esc(t["rule"][:1].upper() + t["rule"][1:])}</td></tr>' for t in items)
        extra = ''
        if family['key'] == 'activity':
            extra = ('<p class="note">A plus sign after the number (Active 14+) means at least that many: the month before the run has no figures, or the '
                     'well\'s record in these reports starts there. Injection, disposal and water-source wells get no activity tag. '
                     f'<a href="{ctx["well_root"]}/changes/">What changed</a> lists a well when it passes {OFF_MARKS[1]} and {OFF_MARKS[0]} months not active, '
                     f'and when it is active again after {BACK_ON_AFTER} or more.</p>')
        if family['key'] == 'pattern':
            extra = (f'<p class="note">{esc(data["pattern"]["order"])} Scope: {esc(data["pattern"].get("scope") or "")}. '
                     'The rules look only at the first 24 months, so a pattern tag does not change afterwards.</p>')
        blocks.append(f'<section class="panel" id="{family["key"]}"><h2>{esc(family["name"])}</h2><p class="sub">{esc(family["about"])}</p>'
                      f'<div class="scroll"><table class="units tagdict"><thead><tr><th>Tag</th><th>What it means</th><th>Rule</th></tr></thead>'
                      f'<tbody>{rows}</tbody></table></div>{extra}</section>')
    intro = ('<p class="eyebrow">Find a well · Tags</p><h1>How each tag is assigned</h1>'
             '<p class="lede">Tags are short labels this site works out for a North Dakota well, each by a stated rule, so a reader or a program can '
             'sort wells without reading every month.</p>'
             '<p class="note">Tags are not an official record and not a forecast. The same list for programs is at '
             f'<a href="{ctx["well_root"]}/tags.json"><code>{ctx["well_root"]}/tags.json</code></a>; each well\'s tags are in its <code>well.json</code> '
             'under <code>tags</code>, and at <code>/api/v1/wells/{api}</code>.</p>')
    return intro + ''.join(blocks)


# ---------------------------------------------------------------- the change feed

def transition(before, after) -> dict | None:
    """The event, if any, between two activity codes of one well: passing 3 or 12 months not active, or active again after 3 or more.
    `text` says it in words; a reader of the feed (the site's Worker, an email) prints it in place of 'from → to'."""
    b, a = (re.fullmatch(r'([AN])(\d+)(\+?)', code or '') for code in (before, after))
    if not b or not a:
        return None
    b_state, b_n, a_state, a_n = b[1], int(b[2]), a[1], int(a[2])
    labels = {'from': label_of(before), 'to': label_of(after)}
    if a_state == 'N':
        for mark in OFF_MARKS:
            if a_n >= mark and (b_state == 'A' or b_n < mark):
                return {'what': f'off-{mark}', 'months': a_n, **labels,
                        'text': f'No oil or gas for {"at least " if a[3] else ""}{a_n} monthly reports in a row'}
        return None
    if b_state == 'N' and b_n >= BACK_ON_AFTER:
        return {'what': 'back-on', 'months': b_n, **labels,
                'text': f'Oil or gas again after {"at least " if b[3] else ""}{b_n} monthly reports with none'}
    return None
