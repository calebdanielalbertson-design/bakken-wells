# Bakken Subsurface: North Dakota well pages

One page for every well record the North Dakota Industrial Commission publishes, built from the
public DMR GIS download and republished automatically. It answers the questions the 3D viewers at
[bakkensubsurface.com](https://bakkensubsurface.com) cannot answer quickly: what is this well, who
operates it, where is it, how do I get there.

| URL | What it is |
|---|---|
| `/` | Fuzzy search over every well (name, API, NDIC file number, operator, county); a township typed as `153-91`, `T153N R91W` or `sec 28 153-91` links to its page; `?q=` prefills |
| `/wells/33-053-04567/` | One well: operator, status, type, spud, depth, legal location, map directions, nearby wells, every published attribute, links into the 3D viewers. Wells without an API use `/wells/file-<fileno>/` |
| `/operators/<slug>/` | Every operator name NDIC publishes, wells grouped by county |
| `/counties/<slug>/` | Operators, most recent spuds and permitted-not-drilled locations in a county |
| `/units/<id>/` | One drilling spacing unit: footprint map with its well heads, acreage, formation, land described, the surveyed wells inside it, the NDIC orders that created or changed it, the latest stated well allowance and headroom, overlapping units; links into the 3D viewer and the cases-and-orders map |
| `/units/`, `/units/by-county/<slug>/` | Units by county (the county of most of a unit's wells) |
| `/orders/<no>/` | One NDIC hearing order: date, case, applicant, pool, and what it did to each unit it touched |
| `/orders/`, `/orders/by-year/<year>/` | Orders by the year they were signed |
| `/townships/<T>n-<R>w/` | One PLSS township (for example `/townships/153n-91w/`): a schematic 6 x 6 section grid with every well head placed in the quarter-quarter its legal location names, the wells and spacing units section by section (`#section-28` anchors), the orders on those units, the operators active there |
| `/townships/` | Townships with wells or units, by county |
| `/sitemap.xml` | Sitemap index: `sitemap-pages.xml`, `sitemap-townships.xml`, `sitemap-wells-N.xml` and `sitemap-units-N.xml` (10,000 URLs each) |
| `/wells/index.json` | The compact search index |
| `/build.json` | Counts, field mapping and warnings for the last build |

Each well page carries a canonical URL, description, Open Graph tags, `schema.org/Place` JSON-LD
with coordinates and a breadcrumb list, so a search for a well name or API number can land on it
directly.

## Why this is its own repository

The main site is published as a static upload with a 250 MiB ceiling, almost all of it viewer
data, so tens of thousands of small pages cannot live there. GitHub Pages has no such limit at
this volume and deploys straight from the workflow. GitHub Pages is only free on public
repositories, so the generator lives here, in the open, and the rest of the project's code stays
in its private repositories. Nothing here is secret: the input is a public download and the output
is a public website.

## How it is built

```
scripts/wells/fetch_dmr.py        downloads the archives in scripts/wells/sources.json (needs network)
scripts/wells/shapefile.py        standard-library reader for the DBF and SHP point layer inside each zip
scripts/wells/build_well_pages.py turns the layer into the static site described above
scripts/wells/units.py            spacing-unit and order pages from the pipeline's data file (--data)
scripts/wells/changed.py          tells a scheduled run whether anything changed since the live build
scripts/wells/fracfocus.py        frac jobs from a FracFocus CSV download saved by hand (--frac)
scripts/wells/hours.py            tells a run to wait when it starts inside Central business hours
scripts/wells/fixture.py          synthetic OGD_Wells-shaped archives and a small data file for tests and previews
scripts/wells/codes.json          plain-language readings of NDIC status and well-type codes (edit freely)
scripts/wells/templates/          well.css, search.js (fuzzy search), page.js
.github/workflows/well-pages.yml  tests, weekly build and deploy to GitHub Pages
```

The workflow runs every day at 10:27 UTC (DMR regenerates the wells layer each morning at about
09:15 UTC) and again at 00:47 UTC (18:47 CST, 19:47 CDT), on demand from the Actions tab, and
whenever the generator changes on `main`.

Downloads from DMR stay outside Central business hours (07:00 to 18:00, Monday to Friday). GitHub
can start a scheduled run hours late (the 10:27 UTC run has started around 16:30 UTC, mid-morning
in North Dakota), so `scripts/wells/hours.py` checks the time when a run actually starts. A run
that lands in business hours runs the tests, downloads nothing and deploys nothing; the evening
run then picks up the day's layer, or a generator change pushed during the day, because
`changed.py` compares the generator commit. A manual run can go ahead anyway with the
`during_business_hours` input. A pull request opened during business hours runs the tests only;
re-run it after 18:00 Central to see the build.

Each run that goes ahead tests the code, lists the archives linked from the DMR download page, downloads
`OGD_Wells.zip` (and the optional permit-status layer), fetches the spacing-unit data, builds
into `work/wells-site/`, writes a Markdown report to the job summary (record counts, which DBF
columns were recognised, status codes seen, warnings) and deploys. Pull requests build and
report without deploying.

A scheduled run first compares what it downloaded with the live site's `build.json`
(`scripts/wells/changed.py`): the SHA-256 of each DMR archive, the generation time of the unit
data and the generator commit. When all three match, the run stops without building or
deploying, so a day on which DMR published nothing new leaves the site, and its sitemap dates,
untouched. Anything it cannot compare counts as a change. Sitemap `lastmod` is the date DMR
last regenerated the layer (the archive's `Last-Modified`), not the day the pages were built;
`build.json` records both, plus the generator commit.

The November 2026 layer holds 44,048 wells across 1,591 operator names and 53 counties, every one
with coordinates and an API number. Columns and how they are used:

| DMR column | Used as |
|---|---|
| `fileno`, `api`, `api_no` | NDIC file number, 14-digit API (the URL uses the first ten digits), DMR's own `33-053-04567-00-00` formatting for display |
| `well_name`, `operator`, `status`, `well_type`, `county`, `field_name` | the headline facts; status and type codes get a plain-language reading from `codes.json` |
| `spud_date`, `td` | spud date, total depth |
| `latitude`, `longitude` | map links, nearby wells, JSON-LD (the point geometry is the fallback) |
| `qq`, `sec`, `twp`, `rng`, `feet_ns`, `fnsl`, `feet_ew`, `fewl` | legal location (`NWNW Sec 28 T153N R91W`) and footage calls (`250 ft FSL · 250 ft FWL`) |
| `symbol` | not used; shown under "Other published attributes" |

Codes without a reading in `codes.json` are shown as published; add readings there as they are
confirmed against NDIC's documentation. Columns the alias table does not recognise still appear
on each page, so a schema change at DMR degrades gracefully; the job summary lists them under
"Not mapped".

Coordinates come from the DBF latitude and longitude columns when present and plausible for North
Dakota, otherwise from the point geometry when the `.prj` is geographic (NAD83). Nearby wells are
the eight closest published well heads within three miles.

## Spacing units and orders

The unit and order pages are built from one file, `well-index-data.json.gz`, that the project's
private pipeline prepares (`explorer/prepare_well_index_data.py` there) from:

- the DMR drilling-spacing-unit footprints (public GIS download), simplified for a small map;
- which surveyed Bakken-system laterals have at least 660 ft of plan-view length inside each
  footprint (geometric membership, not a legal assignment; a lateral can cross several units);
- the order history of each footprint: order and case numbers, dates, applicants, pools, the land
  described and the well counts allowed, extracted from the operative text of signed NDIC orders by
  the pipeline's order tooling. These facts are machine-extracted and not human-reviewed, and every
  page says so. No order document is copied; each order page points to the NDIC Oil and Gas
  Division by order number.

- since 8 November 2026, for each eligible Bakken unit, the number of laterals that still fit at the
  density its neighbourhood has reached (`roomToDrill`: candidates, two-mile equivalents, the target
  and achieved density, whether the target is a county or basin stand-in), from the public
  room-to-drill run described at bakkensubsurface.com/room-to-drill. Unit pages state the count as
  machine-made and geometric, not a commitment to drill, and well pages repeat it in their unit list.

Nothing from the viewer's estimated depth zones or the saved inventory model is in the file.

The workflow downloads the file from this repository's `well-index-data` release
(`gh release download well-index-data --pattern well-index-data.json.gz`) and passes it to the
builder with `--data`. If the asset is missing the build still succeeds, without unit or order
pages. To publish a new data snapshot from the pipeline checkout:

```
python explorer/prepare_well_index_data.py --candidates work/room-to-drill/<run>/feeds/unit-candidates.json --out work/well-index-data.json.gz
gh release upload well-index-data work/well-index-data.json.gz --clobber --repo calebdanielalbertson-design/bakken-wells
gh release edit well-index-data --notes "Data generated $(date -u +%F) from the DSU snapshot of ..." --repo calebdanielalbertson-design/bakken-wells
gh workflow run well-pages.yml --repo calebdanielalbertson-design/bakken-wells
```

The first time, create the release instead: `gh release create well-index-data work/well-index-data.json.gz --title "Well index data" --notes "..."`.
The file records its own generation time and the hashes of its inputs; `build.json` repeats them
under `data`, and the unit and order sitemaps use the generation date as `lastmod`.

## Townships

Every well's published legal location ("NWNW Sec 28 T153N R91W") and every spacing unit's land
description ("T153N R91W sections 21, 28") already name a PLSS township, so the index has a page
per township with wells or units, no extra data needed. The page draws the township as a
schematic grid: 36 equal squares in standard PLSS numbering (section 1 in the north-east corner,
snaking west and east), each well head placed in the quarter-quarter its legal location names
(a lot or an unparsed description sits at the section centre and is drawn hollow), and sections
that lie in a spacing unit shaded. Below the grid: the wells and units of each section, the
units whose land description names the township, the orders on those units and the operators
active there. Well pages link their legal location to the section anchor; county pages list
their townships; the search box recognises a township typed in any of the usual spellings.
Township and range are north and west throughout North Dakota, so `153n-91w` is unambiguous.
The grid is not a map: it says nothing about where a lateral goes, only where its surface
location is recorded.

## Production

Each well page carries a "Production" panel laid out as an engineer reads a well. The page itself
holds six stat tiles (cumulative oil; the peak rate in barrels per producing day; the last twelve
months against the twelve before; gas-oil ratio and water cut now and in the first year; the share
of gas sold), the early-time and current facts (months to peak, first 3, 6, 12 and 24-month
cumulatives, the latest rate as a share of the peak, uptime), a twelve-month table with rate and
ratio columns, and one chart strip, oil in barrels per producing day. `templates/production.js`
builds the rest in the browser from the data embedded in the page: the controls, gas and water
strips on their own axes over one time axis, volume and cumulative views, a log scale, trailing
three-month gas-oil ratio, water cut and uptime, a crosshair readout (arrow keys too), the CSV with
derived columns, and an optional Arps decline fit: a modified hyperbolic with the operator study's
conventions (fit from the peak month or the last 60 months, months with fewer than 20 producing
days left out, b capped at 1.5, 8 %/yr terminal decline, forecast to a 5 bbl/d floor within a
30-year life, scaled to the actual cumulative), labelled orientation only. `strip_svg` in
`production.py` and `stripSvg` in the module draw identical markup for the same input (integer
coordinates, ties to even, the same tick and number formats); `test_production.py` runs the module
through node on random series to prove it. Rates per producing day divide a month's volume by the
days reported, so a month without producing days has no rate; a ratio is taken over the months where
both sides are known. The source is NDIC's free Monthly Production Reports
(<https://www.dmr.nd.gov/oilgas/mprindex.asp>): one report per month since January 2003, listing
every well that reported in that month, as a PDF print until April 2015 and as an Excel workbook
from May 2015. The pipeline downloads them with full provenance
(`explorer/fetch_monthly_production.py`), reads the PDF years from the print layout and checks
every pool group against the report's own totals (`explorer/parse_monthly_pdf.py`), and packs
everything into `well-production.json.gz` (`explorer/prepare_free_production.py`), published as a
second asset of the same `well-index-data` release:

```
python explorer/fetch_monthly_production.py --cache local-data/monthly-production --pdf
python explorer/prepare_free_production.py --cache local-data/monthly-production --out work/well-production.json.gz
gh release upload well-index-data work/well-production.json.gz --clobber --repo calebdanielalbertson-design/bakken-wells
gh workflow run well-pages.yml --repo calebdanielalbertson-design/bakken-wells
```

Rules the panel keeps: a reported zero is a zero; a month the report left NULL (confidential
wells), a month without a row and a negative cell are unknown and shown as "—", never as zero;
totals count known months only and say when nothing is known; two pools reported in one month are
summed. The values are as first reported: operators amend past months later and the Division does
not update the published workbooks, so a month can differ from the current record, and every
panel says so. Wells matched to the feed by NDIC file number, or by API when the file number is
not in the layer. A well absent from the feed gets a short note, not a chart. The PDF years
(January 2003 to April 2015) print no flared gas, so that series is unknown there, and they list
a well in a unitized pool only inside its unit's total: the feed flags such wells (`unitPool`) and
the panel of a well drilled before May 2015 says that its own figures start later for that reason.
The flags SI and TA (shut in, temporarily abandoned) printed in place of the oil figure read as 0,
as the Division's own workbooks have them; a dash (withheld) and NR (not reported) are unknown.
`build.json` records the feed's file, generation time, month range, PDF month range and match
counts under `production`, and the daily change check treats a new feed as a reason to rebuild.

A well page can also compare its well with the other surveyed wells of its spacing unit, and a
unit page can show the production of every well inside it (`templates/compare.js`). Nothing is
stored for this: on request the module fetches the unit page, which lists the wells with at least
660 ft of lateral inside the footprint with the feet inside and the share, then fetches each well's
page and reads the production data it already embeds, its name, operator and spud date. It draws
oil rate, cumulative oil, gas-oil ratio or water cut for every well against months on production
or calendar time (the page's own well in colour, the others in grey, the median while at least
half of the wells report), a sortable table, figures per 1,000 ft of surveyed lateral (feet inside
divided by the share), and overlapping units on a switch. The block states first that this is a
neighbourhood comparison and not a type curve: geometric membership, overlapping units not
additive, wells of different vintage, lateral and design, volumes as first reported. The only
static hooks are `data-acres` on each unit in a well page's list and the module tag.

## Frac jobs (FracFocus)

Each well with a disclosure in the FracFocus Chemical Disclosure Registry has a **Frac jobs** panel:
job start and end dates, true vertical depth, base water volume (gallons) and, where disclosed,
non-water base volume, with the operator as disclosed. A well can have more than one disclosure
(a refrac or a corrected filing); they are listed oldest first. Values are shown as disclosed and
are not converted or rounded, as FracFocus asks. The ingredient lists are not used.

FracFocus publishes its data as a bulk CSV download behind a terms-of-use page, so the download is
saved by hand and this repository never fetches it. `scripts/wells/fracfocus.py` reads only the
`DisclosureList` files from the saved zip, keeps North Dakota (API 33) and Montana (API 25) wells,
and writes `well-frac.json.gz`, keyed by the 10-digit API number (about 0.8 MB). It is published as
an asset of the `well-index-data` release, which the workflow downloads like the other data files;
`changed.py` treats a newer file as a reason to rebuild.

```
python scripts/wells/fracfocus.py --zip FracFocusCSV_2026-11-14.zip --out work/data/well-frac.json.gz
gh release upload well-index-data work/data/well-frac.json.gz --clobber --repo calebdanielalbertson-design/bakken-wells
```

The first file (December 2026) is from the download of November 14, 2026: 18,785 disclosures on
17,680 North Dakota wells and 1,004 on Montana wells, with jobs ending through November 4, 2026.
Refresh it whenever a new download is saved.

## Tags

Each North Dakota well page can carry a **Tags** panel (`scripts/wells/tags.py`): short labels this
site works out for the well, each by a stated rule, with one sentence saying what it rests on. They
are not an official record and not a forecast. Three families:

- **Activity.** `Active 14` or `Not active 4`: the number of monthly reports in a row, counted back
  from the latest one, with oil or gas, or with none. A month counts as producing when oil or gas is
  above zero, so a dry gas well is active. `Not reported 30` is a well the last 30 reports do not
  list (plugged wells drop out), and a well whose latest figures are withheld is `Activity unknown`.
  A plus sign (`Active 14+`) means at least that many: the month before the run has no figures, or
  the well's own figures in the reports start there. Injection, disposal and source wells get no
  activity tag. The count comes from the free production feed (`--production`) in every build, so
  it moves by itself when a month is added. It is a count, not the state's status: the two are kept
  on different dates, and a well listed Active with six or more months of nothing is flagged.
- **Production pattern.** How the well produced over its first 24 months: Early shut-in, Delayed
  peak, Steep decline, Shallow decline with a high water cut, or Shallow decline with a low water
  cut, by five rules applied in order. These come from `well-pattern.json.gz` (`--pattern`), a file
  the project makes from its production-pattern study and uploads to the `well-index-data` release
  by hand. It holds one tag key per well and the rules with their thresholds: no volumes, rates or
  ratios. `changed.py` treats a newer file as a reason to rebuild. Without the file the panel
  carries the other two families.
- **About the record.** First months withheld, months unknown, years reported only inside a unit
  total, pools summed, and a status the reports disagree with.

Where the tags go:

| Place | What |
|---|---|
| Well page | The Tags panel, above Production |
| `well.json` | `tags`: `keys` (every tag key, for filtering), `activity` (`state`, `months`, `atLeast`, `since`, `asOf`, `lastProduced`, `code`, `label`), `pattern`, `caveats` |
| `/wells/tags.json`, `/wells/tags/` | The dictionary: every tag, what it means and its rule, for programs and for people |
| `/wells/index.json` | `act`, the last column: the activity code (`A14`, `N4`, `R30`, `+` for at least) or null |
| `/wells/changes/` | Type `production`: a well passing 3 or 12 months not active (`what: off-3`, `off-12`), or active again after 3 or more (`back-on`) |

The activity state is stored as two fields, a state and a whole number of months, so a program can
sort and filter on it ("not active six months or more") without parsing the label. The label on the
page reads `Not active 4`, not `NA 4`, because spreadsheets and data tools read the letters NA as an
empty cell.

A well without tags keeps the page and the `well.json` it had, and nothing in the tags carries a
build date, so the daily publish rewrites a well only when its tags change: once a month for a
producing well, when the production feed gains a month. The first build with tags compares against
an index that has no `act` column and so records no events; they start with the next production
month. The site's Worker has to know the `production` event type before this is published
(bakken-site `worker/api.js`, `worker/feeds.js`, `worker/mcp.js`).

Montana wells carry no tags in this version.

## bakkensubsurface.com/wells/: both states, served by the site's Worker

GitHub Pages caps a site at 1 GB, and this index was already at 914 MB with North Dakota alone. So the same pages are also built for bakkensubsurface.com/wells/ (Caleb's decision, 25 November 2026), where Montana's 42,050 wells join them.

That site is a Cloudflare Worker, which allows too few static files for 110,000 pages. The pages are stored in a Workers KV namespace instead, and the Worker serves each one on request, adding the site's own header and footer (bakken-site `worker/wells.js`). The arrangement between the two repositories is written down in `Bakken HQ/wells/kv-contract.md`.

```
python scripts/wells/build_well_pages.py --layout site --base-url https://bakkensubsurface.com/wells \
    --source work/dmr --out work/wells-kv-site --data ... --production ... --montana work/data/montana-well-index.json.gz \
    --land-index work/live/land-index.json   # the site's /land/index-v1.json: wells and townships link to their land page
python scripts/wells/publish_kv.py --site work/wells-kv-site --to-folder work/wells-kv   # local stand-in for the preview
python scripts/wells/publish_kv.py --site work/wells-kv-site --kv                       # upload what changed
```

With `--layout site`:

- Well pages sit directly under the mount: `/wells/33-053-04567/`, `/wells/25-083-22812/`.
- County and township addresses carry the state, because both states have a Richland and a Sheridan County: `/wells/counties/nd-mckenzie/`, `/wells/townships/mt-23n-53e/`.
- Pages leave the header and footer to the Worker (two markers in each page).
- Visits count under the site's `wells` section.

**Publishing.** `publish_kv.py` works like this:

- It gzips every file and keys it by the address it is served at.
- It sends only the keys whose content changed since the last publish, and deletes keys the build no longer has.
- It keeps its manifest in KV itself and writes it last, so a run that fails part-way sends the rest next time.

The workflow publishes after the GitHub Pages build when the repository variable `WELLS_KV` is `on`. It needs:

- the variables `CLOUDFLARE_ACCOUNT_ID` and `WELLS_KV_NAMESPACE_ID`;
- the secret `CLOUDFLARE_KV_TOKEN`, an API token with Workers KV Storage write access on that account.

**Montana** (`scripts/wells/montana.py`) comes from one file, `montana-well-index.json.gz`. The pipeline builds it with `explorer/prepare_montana_well_index.py` from the free downloads of the Montana Board of Oil and Gas Conservation. That script holds the rules. The file is uploaded to the `well-index-data` release, like the North Dakota files.

Every well in the Board's well list gets a page showing:

- the Board's facts and its own status words;
- production as the Board's file holds it, which includes amended figures (gas sold and flared gas are not in that file);
- where the scanned well file was read by machine, the completion report block from the 3D viewer's well card;
- the frac water the operator disclosed to FracFocus;
- a link to the Board's scanned file.

Montana has no file number, so the API number is the key. Township and range keep their N/S and E/W directions.

A scheduled run also rebuilds when a newer Montana file is in the release: it compares the file's `generated` time with the live build's (`changed.py --montana`). To publish one at once, start the workflow by hand.

**Montana's well records are refreshed once a week** (`.github/workflows/montana-records.yml`, `scripts/wells/montana_records.py`). The Board reissues its bulk well list only now and then, while its online database is the current record. Every Sunday the workflow:

- asks the database for its well list, once per county code (56 searches, one at a time, two seconds apart), and for the recent permits of the counties that have a new well;
- takes each well's status, operator, name and type from it, and a completion date or total depth where the file has none;
- adds the wells the file does not hold, except permits that expired without a well (the Board's own list leaves those out);
- uploads the refreshed file to the release, and the next scheduled build publishes it.

It never removes a well and never touches production or completion reports, which stay as the pipeline built them. It stops, and uploads nothing, if the export looks short or if a week would change more than 5% of the wells or add more than 2%; start it by hand with `allow_large_change` once the export has been looked at. Nothing is asked of the Board's server on a weekday between 07:00 and 18:00 Central. The rule is the same as the pipeline's `prepare_montana_well_index.py --current`; change the two together.

Montana pages carry three date markers that the site's Worker fills from `/wells/stamp.json` (`montanaRecords`, `montanaRetrieved`, `montanaListIssued`), like the two daily dates on every page. A weekly refresh therefore rewrites only the pages whose facts changed.

**The GitHub Pages copy forwards.** Find a well went live at bakkensubsurface.com/wells/ on 26 November 2026. Since then GitHub Pages serves a small page in place of every old page, forwarding to the same page at the new address (`scripts/wells/redirects.py`):

- each one has a meta refresh of 0 seconds, a canonical link, a script that keeps the query and #fragment, and a plain link;
- `/wells/<api>/` loses its `wells/` folder, and county and township addresses gain `nd-`;
- every target is checked against the site build, and a page the site lacks forwards to the nearest page above it;
- `404.html` applies the same rule in the browser for addresses that never had a page.

The daily check reads the live `build.json` from bakkensubsurface.com/wells/.

**What changed** (2026-11-26, `scripts/wells/changes.py`). Before the site build, the workflow fetches the live `/wells/index.json` and `/wells/changes/index.json`. The build records each difference from the live index as an event:

- a new record (in North Dakota mostly new permits);
- a status, operator or name change;
- a record the state no longer lists;
- a note when production reaches a newer month.

It adds the day to the live feed and keeps 45 days, in three files: `/wells/changes/index.json`, the Atom feed `/wells/changes/feed.xml` and the page `/wells/changes/`. The site's API (`/api/v1/changes`) and MCP server read the JSON. A fetch that fails means only that this run records no changes.

**No daily dates in the pages, and a write alarm.**

- Pages carry `<!--wells:built-->` and `<!--wells:retrieved-->`. The site's Worker fills them from `/wells/stamp.json`, so a daily run rewrites only the pages whose content changed.
- `publish_kv.py --github-output` records the number of keys written.
- On scheduled runs, the step "Check the run's KV writes" fails the run, so GitHub emails the owner, when that number passes `vars.WELLS_KV_WRITE_ALERT` (default 25,000). Workers Paid includes 1 million writes a month.

## Running locally

```
python scripts/wells/fixture.py --out work/dmr-fixture --wells 1500         # no network needed
python scripts/wells/build_well_pages.py --source work/dmr-fixture --out work/wells-site --base-url http://127.0.0.1:8765
python -m http.server 8765 --directory work/wells-site
```

With network access, replace the first line with `python scripts/wells/fetch_dmr.py --out work/dmr`
and point `--source` at `work/dmr`. `--limit 2000` builds a quick subset. `--inspect work/dmr/OGD_Wells.zip`
prints the layer's columns with sample values and how each was mapped. The fixture folder also
holds a four-unit `well-index-data.json.gz`; pass it (or the real file from the release) with
`--data` to build the unit and order pages too.

Tests: `python -m unittest discover -s scripts/tests` (reader, builder, fixtures, nearby wells,
units and orders, production panel and its parity with the browser module, tags), `node tests/test_well_search.mjs`
(fuzzy search), `node tests/test_production.mjs` (the browser module: decoding, derived series,
the strip, the Arps fit, the CSV) and `node tests/test_compare.mjs` (the comparison module: per-well
figures, the median, the multi-line chart). Python 3.12 and Node 22; no packages.

The stylesheet (`templates/well.css`) uses the brand tokens of bakkensubsurface.com: white paper,
ink, blue and lime, with oil, gas and water in the brand's dark lime, the site's copper and its dark
blue, a triple checked to stay distinct under the common forms of colour-vision deficiency and to
clear 3:1 on white.

## Custom domain

1. DNS: add a `CNAME` record `wells` pointing at `calebdanielalbertson-design.github.io`.
2. Repository Settings → Pages → Custom domain `wells.bakkensubsurface.com`, then tick
   *Enforce HTTPS* once the certificate is issued.
3. Repository Settings → Secrets and variables → Actions → Variables: `WELLS_BASE_URL` =
   `https://wells.bakkensubsurface.com`. The next build writes canonical URLs, sitemaps and a
   `CNAME` file for the new host.
4. Submit `https://wells.bakkensubsurface.com/sitemap.xml` in Google Search Console.

## Search Console

The GitHub Pages address is a URL-prefix property in Google Search Console, verified by the HTML
tag method: the Actions variable `GOOGLE_SITE_VERIFICATION` holds the `content` value of the
`google-site-verification` meta tag Search Console issued, and the build (`--site-verification`,
or that environment variable) writes the tag into the head of every page and records it in
`build.json`. Leave the variable empty to publish without the tag. A custom domain under
`bakkensubsurface.com` is covered by that domain's Domain property instead, so the tag is not
needed there.

## Deep links into the viewers

Every well page links to `https://bakkensubsurface.com/viewer/?dataset=full&well=<fileno>`; the
regional viewer selects and centres that well on load. The viewer only holds Bakken-system
horizontals with surveys, so for other wells the link opens the viewer with "No matching mapped
wells". The 3D page has no URL state yet, so its link is generic.

## Known limits and what comes next

- Production covers January 2003 onward, as first reported, from the free monthly reports; wells
  in unitized pools have no figures of their own before May 2015, and nothing before 2003 is
  published for free. Survey summaries are not on the pages yet.
- Unit membership covers surveyed Bakken-system horizontals only, so vertical wells and wells
  without a survey do not appear inside any unit. Order history covers the orders in the research
  snapshot whose land description could be matched to a published footprint, not every order the
  Commission has signed, and the data file is refreshed by hand from the pipeline, not weekly.
- Status and type glosses cover the common NDIC codes only.
- Operator pages group by the operator string as published, so spelling variants of one company
  are separate pages until a grouping table is added.
- New wells appear within a day of DMR adding them to the wells layer; the unit and order data
  refreshes only when a new snapshot is published from the pipeline.
- About 896.8 MB of HTML in all (70,922 files): 560 MB before production, 904 MB with production
  back to 2003 and the township pages, 810 MB after the trim of 7 November 2026, and the
  engineer-grade panel of 8 November 2026 added about 87 MB of tiles, facts and table rows (about
  3.2 KB on each of the 25,000 pages with production). GitHub
  Pages allows 1 GB, so every addition is weighed against that budget; the next levers are the
  JSON-LD block of each well page and drawing the oil strip in the browser too.

## Data

North Dakota Industrial Commission, Department of Mineral Resources, Oil and Gas Division, public
GIS downloads at <https://gis.dmr.nd.gov/gisdownload.asp> and the public Monthly Production Reports
at <https://www.dmr.nd.gov/oilgas/mprindex.asp>. The state's accuracy disclaimer applies; every
page states the retrieval date and the production panel states its report months. This is an
independent project, not affiliated with NDIC.
