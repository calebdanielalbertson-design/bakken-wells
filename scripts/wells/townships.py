"""Township pages for the well index: one page per PLSS township with wells or spacing units.

    /townships/                    townships by county, with well and unit counts
    /townships/<T>n-<R>w/          one township: a schematic 6 x 6 section grid with every well
                                   head placed by its published legal location, the wells and
                                   spacing units section by section, the orders that touched
                                   those units, and the operators active there

Everything comes from data the index already has: the legal location of every well in the DMR
wells layer ("NWNW Sec 28 T153N R91W") and the land description of every spacing unit in the
well-index data file ("T153N R91W sections 21, 28"). The grid is schematic: sections are drawn
as equal squares in the standard PLSS numbering, and a well sits in the quarter-quarter its
legal location names, not at its surveyed coordinates. Every North Dakota township is north of
the baseline and every range west of the fifth principal meridian, so "153n-91w" is unambiguous.
"""
from __future__ import annotations

import html
import re
from collections import Counter, defaultdict

esc = lambda value: html.escape('' if value is None else str(value), quote=True)
slugify = lambda value: re.sub(r'[^a-z0-9]+', '-', str(value or '').lower()).strip('-')[:80] or 'unknown'

LEGAL = re.compile(r'^(?:(?P<qq>[A-Z0-9 ]+?) )?Sec (?P<sec>\d{1,2}) T(?P<t>\d{1,3})(?P<td>[NS]) R(?P<r>\d{1,3})(?P<rd>[EW])$')
STATES = {'ND': ('North Dakota', 'NDIC'), 'MT': ('Montana', 'the Montana Board of Oil and Gas Conservation')}
WORDS = {'N': 'North', 'S': 'South', 'E': 'East', 'W': 'West'}
LAND = re.compile(r'T(?P<t>\d{3})N R(?P<r>\d{2,3})W sections? (?P<secs>[\d, ]+)')
QUARTER_X = {'W': 0.0, 'E': 0.5}
QUARTER_Y = {'N': 0.0, 'S': 0.5}
# Section numbers in a standard township, row by row from the north, west to east.
GRID = [[6, 5, 4, 3, 2, 1], [7, 8, 9, 10, 11, 12], [18, 17, 16, 15, 14, 13],
        [19, 20, 21, 22, 23, 24], [30, 29, 28, 27, 26, 25], [31, 32, 33, 34, 35, 36]]
CELL = {sec: (col, row) for row, sections in enumerate(GRID) for col, sec in enumerate(sections)}
ORDERS_SHOWN = 30


def parse_legal(text):
    """{'qq', 'section', 'township', 'range'} from a legal location string, or None."""
    match = LEGAL.match((text or '').strip())
    if not match:
        return None
    section = int(match.group('sec'))
    if not 1 <= section <= 36:
        return None
    return {'qq': (match.group('qq') or '').strip(), 'section': section, 'township': int(match.group('t')), 'range': int(match.group('r')),
            'tdir': match.group('td'), 'rdir': match.group('rd')}


def parse_lands(lands):
    """[(township, range, [sections]), ...] from a unit's land description strings."""
    out = []
    for text in lands or []:
        for match in LAND.finditer(text or ''):
            sections = sorted({int(s) for s in re.findall(r'\d+', match.group('secs')) if 1 <= int(s) <= 36})
            if sections:
                out.append((int(match.group('t')), int(match.group('r')), sections))
    return out


def slug_of(t, r, td='N', rd='W') -> str:
    return f'{t}{td.lower()}-{r}{rd.lower()}'


def short_name(t, r, td='N', rd='W') -> str:
    return f'T{t}{td} R{r}{rd}'


def long_name(t, r, td='N', rd='W') -> str:
    return f'Township {t} {WORDS[td]}, Range {r} {WORDS[rd]}'


def state_of(item) -> str:
    return (item or {}).get('state') or 'ND'


def is_active(well) -> bool:
    """Producing or otherwise active: NDIC's code A, or the flag a Montana well carries (montana.py)."""
    return well['active'] if 'active' in well else well.get('status') == 'A'


def is_permit_only(well) -> bool:
    """Permitted and not yet drilled: NDIC's code LOC, or the flag a Montana well carries."""
    return well['permit_only'] if 'permit_only' in well else well.get('status') == 'LOC'


def qq_position(qq):
    """(x, y) in the unit square for a quarter-quarter code; approximate placements say so."""
    code = (qq or '').replace(' ', '').upper()
    if len(code) == 6 and all(code[i] in 'NS' and code[i + 1] in 'EW' for i in (0, 2, 4)):
        code = code[2:]                # Montana's three-part call ("SE NW NW"): placed by its quarter-quarter and quarter
    if len(code) == 4 and code[0] in 'NS' and code[1] in 'EW' and code[2] in 'NS' and code[3] in 'EW':
        return (QUARTER_X[code[3]] + QUARTER_X[code[1]] / 2 + 0.125, QUARTER_Y[code[2]] + QUARTER_Y[code[0]] / 2 + 0.125, False)
    if len(code) == 3 and code[0] == 'C' and code[1] in 'NS' and code[2] in 'EW':
        return (QUARTER_X[code[2]] + 0.25, QUARTER_Y[code[1]] + 0.25, False)
    if len(code) == 4 and code[1] == '2' and code[0] in 'NSEW' and code[2] in 'NS' and code[3] in 'EW':
        x, y = QUARTER_X[code[3]] + 0.25, QUARTER_Y[code[2]] + 0.25
        if code[0] == 'E':
            x += 0.125
        elif code[0] == 'W':
            x -= 0.125
        elif code[0] == 'S':
            y += 0.125
        else:
            y -= 0.125
        return (x, y, False)
    return (0.5, 0.5, True)


def new_township(t, r, td='N', rd='W', state='ND'):
    return {'t': t, 'r': r, 'td': td, 'rd': rd, 'state': state, 'slug': slug_of(t, r, td, rd), 'short': short_name(t, r, td, rd),
            'title': long_name(t, r, td, rd), 'wells': [],
            'sections': defaultdict(lambda: {'wells': [], 'units': []}), 'units': {}, 'operators': Counter(), 'county': None, 'county_slug': None}


def attach(wells, units, prefix=''):
    """Group wells (by legal location) and units (by land description) into townships. Returns slug -> township.

    prefix goes in front of every township and county slug: a string, or a dict by state ({"ND": "nd-", "MT": "mt-"} on
    bakkensubsurface.com/wells/, where Montana's townships share the pages). Units are North Dakota's.
    """
    prefixes = prefix if isinstance(prefix, dict) else {'ND': prefix, 'MT': prefix}
    townships = {}

    def township(t, r, td='N', rd='W', state='ND'):
        slug = prefixes.get(state, '') + slug_of(t, r, td, rd)
        if slug not in townships:
            townships[slug] = new_township(t, r, td, rd, state)
            townships[slug]['slug'] = slug
        return townships[slug]

    for well in wells:
        legal = parse_legal(well.get('legal'))
        if not legal:
            continue
        if state_of(well) == 'ND' and (legal['tdir'], legal['rdir']) != ('N', 'W'):
            continue
        tw = township(legal['township'], legal['range'], legal['tdir'], legal['rdir'], state_of(well))
        well['township'] = tw
        well['section'] = legal['section']
        well['qq'] = legal['qq']
        tw['wells'].append(well)
        tw['sections'][legal['section']]['wells'].append(well)
        if well.get('operator'):
            tw['operators'][well['operator']] += 1
    for unit in units or []:
        for t, r, sections in parse_lands(unit.get('lands')):
            tw = township(t, r)
            tw['units'][unit['id']] = unit
            for section in sections:
                if unit not in tw['sections'][section]['units']:
                    tw['sections'][section]['units'].append(unit)
            unit.setdefault('townships', []).append({'township': tw, 'sections': sections})
    for tw in townships.values():
        counties = Counter(w['county'] for w in tw['wells'] if w.get('county'))
        tw['county'] = counties.most_common(1)[0][0] if counties else None
        tw['county_slug'] = prefixes.get(tw['state'], '') + slugify(tw['county'] or 'unknown county')
        tw['wells'].sort(key=lambda w: (w.get('section') or 0, w['display_name'], w['file']))
    return dict(sorted(townships.items(), key=lambda item: (item[1]['state'] != 'ND', item[1]['td'], item[1]['t'], item[1]['rd'], item[1]['r'])))


def grid_svg(tw, base='', cell=58, pad=4, well_root=None):
    """The township as a 6 x 6 grid; wells as dots in their quarter-quarter, unit sections shaded."""
    size = cell * 6 + pad * 2
    parts = [f'<svg class="twpgrid" viewBox="0 0 {size} {size}" role="img" aria-label="Sections of {esc(tw["short"])} with well locations">']
    for sec, (col, row) in CELL.items():
        x, y = pad + col * cell, pad + row * cell
        data = tw['sections'].get(sec)
        classes = ['sec']
        if data and data['units']:
            classes.append('unit')
        if data and data['wells']:
            classes.append('wells')
        rect = f'<rect class="{" ".join(classes)}" x="{x}" y="{y}" width="{cell}" height="{cell}"/><text x="{x + 4}" y="{y + 12}">{sec}</text>'
        if data and data['wells']:
            parts.append(f'<a href="#section-{sec}"><title>Section {sec}: {len(data["wells"])} wells</title>{rect}</a>')
        else:
            parts.append(rect)
    dots = []
    for well in tw['wells']:
        col, row = CELL[well['section']]
        fx, fy, approx = qq_position(well.get('qq'))
        cx, cy = pad + col * cell + fx * cell, pad + row * cell + fy * cell
        dots.append(f'<a href="{(well_root if well_root is not None else base + "/wells")}/{esc(well["slug"])}/"><circle class="{"approx" if approx else "head"} s-{slugify(well["status"] or "none")}" cx="{cx:.1f}" cy="{cy:.1f}" r="3.2">'
                    f'<title>{esc(well["display_name"])} · {esc(well["operator"] or "unknown operator")} · {esc(well["legal"])}</title></circle></a>')
    parts.append('<g class="heads">' + ''.join(dots) + '</g></svg>')
    return ''.join(parts)


def unit_line(ctx, unit, *, sections=None):
    base = ctx['base_path']
    allowance = unit.get('allowance') or {}
    bits = [esc(unit.get('label') or unit['id'])]
    if sections:
        bits.append('sections ' + ', '.join(str(s) for s in sections) if len(sections) > 1 else f'section {sections[0]}')
    if allowance.get('terminated'):
        bits.append('terminated')
    elif allowance.get('wells') is not None:
        bits.append(f'{allowance["wells"]:g} wells allowed')
    members = unit.get('members')
    if members is not None:
        bits.append(f'{len(members)} surveyed wells inside')
    where = unit.get('where') or unit.get('title') or unit['id']
    return f'<li><a href="{base}/units/{esc(unit["id"])}/">{esc(where)}</a><small>{" · ".join(bits)}</small></li>'


def township_orders(tw):
    """One row per order that touched the township's units: (date, order, verbs, units), newest first."""
    by_order = {}
    for unit in sorted(tw['units'].values(), key=lambda u: (-(u.get('acres') or 0), u['id'])):
        for event in unit.get('events') or []:
            order = event.get('order')
            if not order:
                continue
            row = by_order.setdefault(order, {'date': event.get('date') or '', 'order': order, 'verbs': [], 'units': []})
            verb = event.get('verb') or event.get('event') or ''
            if verb and verb not in row['verbs']:
                row['verbs'].append(verb)
            if unit not in row['units']:
                row['units'].append(unit)
            if (event.get('date') or '') > row['date']:
                row['date'] = event['date']
    return sorted(by_order.values(), key=lambda row: (row['date'], row['order']), reverse=True)


def township_page(ctx, tw, *, shell, status_text, well_list, kpis, format_date):
    base = ctx['base_path']
    path = f'/townships/{tw["slug"]}/'
    wells = tw['wells']
    active = sum(1 for w in wells if is_active(w))
    permitted = sum(1 for w in wells if is_permit_only(w))
    state_name, agency = STATES[tw['state']]
    county_label = f'{tw["county"]} County' if tw['county'] else state_name
    county_link = f'<a href="{base}/counties/{tw["county_slug"]}/">{esc(county_label)}</a>' if tw['county'] else esc(county_label)
    sections_html = ''
    for sec in sorted(tw['sections']):
        data = tw['sections'][sec]
        if not data['wells'] and not data['units']:
            continue
        block = f'<h3 id="section-{sec}">Section {sec}</h3>'
        if data['wells']:
            block += well_list(ctx, data['wells'], with_operator=True)
        if data['units']:
            block += '<ul class="plain">' + ''.join(unit_line(ctx, u) for u in sorted(data['units'], key=lambda u: -(u.get('acres') or 0))) + '</ul>'
        sections_html += block
    units_html = ''
    if tw['units']:
        rows = []
        for unit in sorted(tw['units'].values(), key=lambda u: (-(u.get('acres') or 0), u['id'])):
            here = next((t['sections'] for t in unit.get('townships', []) if t['township'] is tw), None)
            rows.append(unit_line(ctx, unit, sections=here))
        units_html = f'<section class="panel"><h2>Spacing units</h2><ul class="nearby">{"".join(rows)}</ul><p class="note">Units whose published land description names this township. A unit can extend into a neighbouring township; overlapping units are not additive.</p></section>'
    orders = township_orders(tw)
    orders_html = ''
    if orders:
        items = ''
        for row in orders[:ORDERS_SHOWN]:
            first = row['units'][0]
            units_text = (f'<a class="land" href="{base}/units/{esc(first["id"])}/">{esc(first.get("where") or first.get("label") or first["id"])}</a>'
                          + (f' and {len(row["units"]) - 1} more units in this township' if len(row['units']) > 1 else ''))
            items += (f'<li><time datetime="{esc(row["date"])}">{esc(format_date(row["date"]) if row["date"] else "undated")}</time> '
                      f'<a href="{base}/orders/{esc(row["order"])}/">Order {esc(row["order"])}</a> <span class="what">{esc(", ".join(row["verbs"]))}</span> {units_text}</li>')
        more = f'<p class="note">{len(orders) - ORDERS_SHOWN:,} earlier orders are on the unit pages.</p>' if len(orders) > ORDERS_SHOWN else ''
        orders_html = f'<section class="panel"><h2>Orders</h2><ol class="timeline orders">{items}</ol>{more}<p class="note">Facts extracted from signed NDIC orders by the pipeline, machine-extracted and not human-reviewed.</p></section>'
    ops_html = ''.join(f'<li><a href="{base}/operators/{slugify(name)}/">{esc(name)}</a> <small>{count:,}</small></li>' for name, count in tw['operators'].most_common())
    # The unit and order data behind these pages is North Dakota's, so a Montana township states no unit count: it
    # would read "0 spacing units" beside a land page that lists the Board's units. Its land page is linked instead.
    has_units = tw['state'] == 'ND'
    units_count = f'{len(tw["units"]):,} spacing units, ' if has_units else ''
    land = land_href(ctx, tw)
    land_html = (f'<p class="note"><a href="{land}">Spacing units and orders in {esc(tw["short"])}</a> are on its land page'
                 + ('' if has_units else f', from the orders of {agency}') + '.</p>') if land else ''
    body = (f'<p class="eyebrow">Township · {county_link}</p><h1>{esc(tw["title"])}</h1>'
            f'<p class="lede">{esc(tw["short"])}: {len(wells):,} well records, {units_count}{len(tw["operators"]):,} operators.</p>{land_html}'
            + kpis([(f'{len(wells):,}', 'wells'), (f'{active:,}', 'active'), (f'{permitted:,}', 'permitted, not drilled')]
                   + ([(f'{len(tw["units"]):,}', 'spacing units')] if has_units else []))
            + f'<div class="grid"><section class="panel"><h2>Sections</h2>{grid_svg(tw, base, well_root=ctx.get("well_root"))}'
            '<p class="note">Schematic: sections drawn as equal squares in standard PLSS numbering; each dot is a well head placed in the quarter-quarter its published legal location names (a lot or an unparsed description sits at the section centre). Shaded sections lie in a spacing unit. Click a section or a dot.</p></section>'
            f'<section class="panel"><h2>Operators</h2><ul class="plain">{ops_html or "<li>No wells recorded</li>"}</ul></section></div>'
            f'<section class="panel"><h2>Wells and units by section</h2>{sections_html or "<p class=note>No wells or units recorded.</p>"}</section>'
            f'{units_html}{orders_html}'
            + (f'<p class="note">Legal locations as published by NDIC in the wells layer; a horizontal well\'s lateral can run into other sections. Township and range are north and west throughout North Dakota.</p>'
               if tw['state'] == 'ND' else
               f'<p class="note">Legal locations as published in the well list of {agency}; a horizontal well\'s lateral can run into other sections. Montana townships run north or south of the baseline and ranges east or west of the principal meridian.</p>'))
    description = (f'{tw["title"]} ({tw["short"]}), {county_label}, {state_name}: {len(wells):,} well records, {units_count}'
                   f'{len(tw["operators"]):,} operators, with every well placed in its section.')
    jsonld = [{'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': 1, 'name': 'Wells', 'item': ctx['base_url'] + '/'},
        {'@type': 'ListItem', 'position': 2, 'name': 'Townships', 'item': ctx['base_url'] + '/townships/'},
        {'@type': 'ListItem', 'position': 3, 'name': tw['short'], 'item': ctx['base_url'] + path}]}]
    return shell(ctx, title=f'{tw["short"]} · {tw["title"]} · {county_label}, {tw["state"]}', description=description, path=path, body=body,
                 crumbs=[('Wells', f'{base}/'), ('Townships', f'{base}/townships/'), (tw['short'], None)], jsonld=jsonld, current='townships')


def townships_index_page(ctx, townships, *, shell):
    base = ctx['base_path']
    by_county = defaultdict(list)
    for tw in townships.values():
        by_county[(tw['state'], tw['county'] or 'County not recorded')].append(tw)
    states = sorted({state for state, _ in by_county}, key=lambda s: s != 'ND')
    sections = ''
    for state, county in sorted(by_county, key=lambda c: (c[0] != 'ND', c[1] == 'County not recorded', c[1])):
        items = ''.join(f'<li><a href="{base}/townships/{tw["slug"]}/">{esc(tw["short"])}</a> <small>{len(tw["wells"]):,} wells'
                        + (f' · {len(tw["units"]):,} units' if tw['units'] else '') + '</small></li>' for tw in by_county[(state, county)])
        slug = (state.lower() + '-' if len(states) > 1 else '') + slugify(county)
        label = f'{esc(county)}{" County" if county != "County not recorded" else ""}' + (f', {state}' if len(states) > 1 else '')
        sections += f'<section class="panel" id="{slug}"><h2>{label}</h2><ul class="plain long">{items}</ul></section>'
    total_wells = sum(len(tw['wells']) for tw in townships.values())
    names = ' and '.join(STATES[s][0] for s in states)
    body = (f'<h1>Townships</h1><p class="lede">{len(townships):,} townships with well records or spacing units, by county. '
            'Each page places every well in its section and lists the spacing units and orders on that land.</p>' + sections)
    return shell(ctx, title=f'Townships · {names} wells', description=f'{len(townships):,} {names} townships with {total_wells:,} well records, each with a section grid, its wells, spacing units and orders.',
                 path='/townships/', body=body, crumbs=[('Wells', f'{base}/'), ('Townships', None)], current='townships')


def county_townships_panel(ctx, county_slug, townships):
    base = ctx['base_path']
    mine = [tw for tw in townships.values() if tw['county_slug'] == county_slug]
    if not mine:
        return ''
    items = ''.join(f'<li><a href="{base}/townships/{tw["slug"]}/">{esc(tw["short"])}</a> <small>{len(tw["wells"]):,}</small></li>' for tw in mine)
    return f'<section class="panel"><h2>Townships</h2><ul class="plain">{items}</ul></section>'


def land_pages(index) -> dict:
    """The site's land pages, from its /land/index-v1.json: {(state, township, range, 'w' or 'e'): sections with a page}.

    The land pages (bakkensubsurface.com/land/) cover the sections that lie in a Bakken or Three Forks spacing unit, in
    townships north of the baseline. A township or a section outside the index has no page, so it gets no link.
    """
    pages = {}
    for row in (index or {}).get('townships') or []:
        key = (row.get('st') or 'ND', int(row['t']), int(row['r']), (row.get('d') or 'w').lower())
        pages[key] = frozenset(int(s) for s in row.get('s') or [])
    return pages


def land_href(ctx, tw, section=None):
    """The land page of a township, or of one section of it; None where the site has none (or no index was given)."""
    pages = ctx.get('land_pages')
    if not pages or not tw or tw.get('td') != 'N':
        return None
    sections = pages.get((tw['state'], int(tw['t']), int(tw['r']), tw['rd'].lower()))
    if sections is None or (section is not None and int(section) not in sections):
        return None
    return f'/land/t{int(tw["t"])}n-r{int(tw["r"])}{tw["rd"].lower()}/' + ('' if section is None else f'section-{int(section)}/')


def legal_link(ctx, well):
    """The well's legal location, linked to its section on the township page when parsed."""
    tw = well.get('township')
    if not tw:
        return esc(well.get('legal'))
    return f'<a href="{ctx["base_path"]}/townships/{tw["slug"]}/#section-{well["section"]}">{esc(well["legal"])}</a>'
