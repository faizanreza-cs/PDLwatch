"""The coverage tracker: static pages built from the published dataset.

    pdlwatch tracker --data data/release --out data/tracker

One page per ingredient (every brand and generic of it, state by state, on a tile map of the
states), one per state, a page of confirmed changes and a searchable index. Pages carry no build
time, so a page only changes when its data does. Every row links to the page of the state's own
PDF it was read from.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pandas as pd

from pdlwatch.synth.states import STATES

DATASET_URL = "https://huggingface.co/datasets/faizanreza01/medicaid-pdl-coverage"
REPO_URL = "https://github.com/faizanreza-cs/PDLwatch"
ASSETS = Path(__file__).with_name("tracker_assets")
# the logo: one state tile cut on the diagonal, non-preferred (ink) and preferred (accent)
LOGO_UL = "M214.04 30.64A42 42 0 0 0 184.34 18.34H60.34A42 42 0 0 0 18.34 60.34V184.34A42 42 0 0 0 30.64 214.04Z"
LOGO_LR = "M225.36 41.96A42 42 0 0 1 237.66 71.66V195.66A42 42 0 0 1 195.66 237.66H71.66A42 42 0 0 1 41.96 225.36Z"


def logo(cls: str, top: str = "var(--ink)") -> str:
    return (
        f'<svg class="{cls}" viewBox="0 0 256 256" aria-hidden="true" focusable="false">'
        f'<path fill="{top}" d="{LOGO_UL}"/><path fill="var(--accent)" d="{LOGO_LR}"/></svg>'
    )


FEATURED: list[tuple[str, list[str]]] = [
    ("GLP-1 and obesity", ["semaglutide", "tirzepatide", "liraglutide", "dulaglutide"]),
    ("Insulins", ["insulin glargine", "insulin lispro", "insulin aspart", "insulin degludec"]),
    ("Biologics and biosimilars", ["adalimumab", "ustekinumab", "etanercept", "infliximab"]),
    ("Most asked", ["apixaban", "empagliflozin", "dapagliflozin", "rivaroxaban"]),
]
# the drugs the home page's map steps through as you scroll
TOUR: list[tuple[str, str]] = [
    ("semaglutide", "GLP-1"),
    ("tirzepatide", "GLP-1"),
    ("insulin glargine", "Insulin"),
    ("adalimumab", "Biologic"),
    ("apixaban", "Anticoagulant"),
]

STATUS_LABEL = {
    "preferred": "Preferred",
    "non_preferred": "Non-preferred",
    "not_covered": "Not covered",
}
CHANGE_LABEL = {
    "added": "Newly listed",
    "removed": "Not found in the newer list",
    "status": "Status changed",
    "ql": "Quantity limit changed",
}

# a tile map of the 50 states and DC: (row, column)
TILES: dict[str, tuple[int, int]] = {
    "AK": (0, 0), "ME": (0, 10),
    "VT": (1, 9), "NH": (1, 10),
    "WA": (2, 0), "ID": (2, 1), "MT": (2, 2), "ND": (2, 3), "MN": (2, 4), "IL": (2, 5),
    "WI": (2, 6), "MI": (2, 7), "NY": (2, 8), "RI": (2, 9), "MA": (2, 10),
    "OR": (3, 0), "NV": (3, 1), "WY": (3, 2), "SD": (3, 3), "IA": (3, 4), "IN": (3, 5),
    "OH": (3, 6), "PA": (3, 7), "NJ": (3, 8), "CT": (3, 9),
    "CA": (4, 0), "UT": (4, 1), "CO": (4, 2), "NE": (4, 3), "MO": (4, 4), "KY": (4, 5),
    "WV": (4, 6), "VA": (4, 7), "MD": (4, 8), "DE": (4, 9),
    "AZ": (5, 1), "NM": (5, 2), "KS": (5, 3), "AR": (5, 4), "TN": (5, 5), "NC": (5, 6),
    "SC": (5, 7), "DC": (5, 8),
    "OK": (6, 3), "LA": (6, 4), "MS": (6, 5), "AL": (6, 6), "GA": (6, 7),
    "HI": (7, 0), "TX": (7, 3), "FL": (7, 8),
}  # fmt: skip

MAP_LABEL = {
    "pref": "Preferred",
    "nonpref": "Non-preferred only",
    "unlisted": "Not on the list",
    "nodata": "No data yet",
    "tracked": "Tracked",
    "here": "This state",
}


def slug(text: str) -> str:
    """A file name for a page: readable, and short enough for any file system (long combination
    names are cut and given a short hash so they stay unique)."""
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "x"
    if len(s) > 80:
        s = s[:70].rstrip("-") + "-" + hashlib.sha1(str(text).encode()).hexdigest()[:8]
    return s


def _e(v: Any) -> str:
    return html.escape("" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))


def _flag(v: Any) -> str:
    if v is True or v == "True" or v == 1:
        return '<span class="yes">Yes</span>'
    if v is False or v == "False" or v == 0:
        return '<span class="no">No</span>'
    return '<span class="na">–</span>'


def _title(name: str) -> str:
    return name[:1].upper() + name[1:]


def tile_map(
    classes: dict[str, str], *, link: str | None = None, mini: bool = False, label: str = ""
) -> str:
    """The states as tiles, each with a class (pref, nonpref, unlisted, nodata, tracked, here)."""
    cells = []
    for st, (r, c) in TILES.items():
        cls = classes.get(st, "nodata")
        tip = f"{STATES[st]}: {MAP_LABEL.get(cls, cls)}"
        inner = "" if mini else st
        style = f"grid-row:{r + 1};grid-column:{c + 1};--c:{c}"
        if link and not mini:
            cells.append(
                f'<a class="tile {cls}" style="{style}" href="{link}{st.lower()}.html" '
                f'title="{_e(tip)}">{inner}</a>'
            )
        else:
            cells.append(
                f'<span class="tile {cls}" style="{style}" title="{_e(tip)}">{inner}</span>'
            )
    aria = _e(label or "Map of the states")
    return f'<div class="tiles{" mini" if mini else ""}" role="img" aria-label="{aria}">{"".join(cells)}</div>'


def _legend(keys: list[str]) -> str:
    return (
        '<div class="legend">'
        + "".join(f'<span><i class="tile {k}"></i>{MAP_LABEL[k]}</span>' for k in keys)
        + "</div>"
    )


def _page(title: str, body: str, depth: int, description: str = "", lead: str = "") -> str:
    up = "../" * depth
    desc = _e(
        description
        or "Which drugs each state Medicaid program prefers, from the states' own lists."
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<script>document.documentElement.classList.add('js');setTimeout(function(){{document.querySelectorAll('[data-reveal]').forEach(function(e){{e.classList.add('is-in')}})}},2500)</script>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)} · Medicaid PDL tracker</title>
<meta name="description" content="{desc}">
<meta name="theme-color" content="#efe9df">
<meta property="og:title" content="{_e(title)} · Medicaid PDL tracker">
<meta property="og:description" content="{desc}">
<link rel="preload" href="{up}assets/inter.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="{up}assets/serif-italic.woff2" as="font" type="font/woff2" crossorigin>
<link rel="icon" href="{up}assets/favicon.ico" sizes="48x48">
<link rel="icon" href="{up}assets/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{up}assets/apple-touch-icon.png">
<link rel="manifest" href="{up}assets/site.webmanifest">
<link rel="stylesheet" href="{up}assets/tracker.css">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="nav"><div class="wrap">
  <a class="brand" href="{up}index.html">{logo("mark")}PDL tracker</a>
  <nav aria-label="Main"><a href="{up}index.html#browse">Drugs</a><a href="{up}states/index.html">States</a><a href="{up}changes.html">Changes</a><a href="{DATASET_URL}">Data</a></nav>
</div></header>
<main id="main">
{lead}
<div class="wrap body">
{body}
</div>
</main>
<footer class="foot">
  <div class="wrap">
    <div class="footcols">
      <p>Read from each state's published fee-for-service preferred drug list. Built with
      <a href="{REPO_URL}">PDLwatch</a>; data on <a href="{DATASET_URL}">Hugging Face</a> under CC BY 4.0.</p>
      <p class="small">Managed-care plans may use their own formularies. Lists change between publications and
      reading errors are possible, so check the linked source page before relying on a row. Not medical,
      legal or reimbursement advice.</p>
    </div>
    <div class="fitbox"><span class="wordmark" data-fit>{logo("wm-mark", "var(--paper)")}PDL tracker</span></div>
  </div>
</footer>
<script src="{up}assets/site.js" defer></script>
</body>
</html>
"""


def _status_chip(status: Any) -> str:
    s = str(status)
    return f'<span class="chip {slug(s)}">{_e(STATUS_LABEL.get(s, s))}</span>'


def _source(row: Any, urls: dict[str, str]) -> str:
    url = urls.get(str(row.doc_id))
    if not url:
        return '<span class="na">–</span>'
    page = int(row.page) if pd.notna(row.page) else None
    href = f"{url}#page={page}" if page else url
    label = f"p.{page}" if page else "PDF"
    return f'<a class="src" href="{_e(href)}" rel="nofollow">{label}<span aria-hidden="true"> ↗</span></a>'


def _classes(g: pd.DataFrame, tracked: set[str]) -> dict[str, str]:
    """Each state's class on the map for one ingredient."""
    out = {}
    for st in TILES:
        if st not in tracked:
            out[st] = "nodata"
            continue
        rows = g[g["state"] == st]
        if (rows["status"] == "preferred").any():
            out[st] = "pref"
        elif len(rows):
            out[st] = "nonpref"
        else:
            out[st] = "unlisted"
    return out


def _readout(n: Any, label: str, of: str = "") -> str:
    tail = f"<small>/{_e(of)}</small>" if of else ""
    return f'<div class="readout"><b>{_e(n)}{tail}</b><span>{_e(label)}</span></div>'


def build(data: Path, out: Path) -> dict[str, Any]:
    cov = pd.read_csv(data / "coverage.csv", low_memory=False)
    changes = pd.read_csv(data / "changes.csv", low_memory=False)
    docs = pd.read_csv(data / "documents.csv", low_memory=False)
    states = pd.read_csv(data / "states.csv", low_memory=False)
    manifest = json.loads((data / "manifest.json").read_text())
    urls = {str(r.doc_id): str(r.source_url) for r in docs.itertuples() if pd.notna(r.source_url)}

    for sub in ("drugs", "states", "assets"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    (out / "assets" / "tracker.css").write_text(CSS)
    (out / "assets" / "site.js").write_text(SITE_JS)
    for asset in ASSETS.iterdir():  # fonts, logo and icons
        if asset.suffix != ".txt":
            shutil.copyfile(asset, out / "assets" / asset.name)

    tracked = set(states.loc[states["status"] == "tracked", "state"])
    n_tracked = len(tracked)
    index_rows: list[dict[str, Any]] = []
    slugs: dict[str, str] = {}
    used: set[str] = set()
    maps: dict[str, dict[str, str]] = {}

    for ingredient, g in cov.groupby("ingredient", sort=True):
        name = str(ingredient)
        sl = slug(name)
        if sl in used:  # two names that simplify to the same file name
            sl = f"{sl}-{hashlib.sha1(name.encode()).hexdigest()[:6]}"
        used.add(sl)
        slugs[name] = sl
        brands = sorted({str(p) for p in g["product"] if str(p).lower() != name.lower()})
        classes = _classes(g, tracked)
        maps[name] = classes
        n_states = g["state"].nunique()
        n_pref = sum(v == "pref" for v in classes.values())
        n_non = sum(v == "nonpref" for v in classes.values())
        n_unl = sum(v == "unlisted" for v in classes.values())
        pa_states = g.loc[g["pa"].astype(str) == "True", "state"].nunique()
        rows = "\n".join(
            f'<tr><td class="st"><a href="../states/{r.state.lower()}.html">{_e(r.state_name)}</a></td>'
            f"<td>{_e(r.product)}</td><td>{_status_chip(r.status)}</td>"
            f"<td>{_flag(r.pa)}</td><td>{_flag(r.st)}</td>"
            f"<td>{_e(r.ql_detail) if pd.notna(r.ql_detail) else _flag(r.ql)}</td>"
            f'<td class="num">{_e(r.effective)}</td><td>{_source(r, urls)}</td></tr>'
            for r in g.sort_values(["state_name", "product"]).itertuples()
        )
        tags = "".join(f'<span class="tag">{_e(b)}</span>' for b in brands[:12])
        lead = f"""
<section class="lead"><div class="wrap">
  <p class="eyebrow"><a href="../index.html#browse">Drugs</a><span>/</span>Listed in {n_states} of {n_tracked} tracked states</p>
  <h1 class="display">{_e(_title(name))}</h1>
  <div class="tags">{tags or '<span class="tag ghost">Listed under the generic name only</span>'}</div>
</div></section>"""
        body = f"""
<section class="panel mapcard" data-reveal>
  <div class="mapcol">{tile_map(classes, link="../states/", label=f"Where {name} is preferred")}{_legend(["pref", "nonpref", "unlisted", "nodata"])}</div>
  <div class="readouts">
    {_readout(n_pref, "states prefer at least one form", str(n_tracked))}
    {_readout(n_non, "list it as non-preferred only")}
    {_readout(n_unl, "tracked states don't list it")}
    {_readout(pa_states, "need prior authorization for a form")}
  </div>
</section>
<section>
  <div class="sechead"><h2>State by state</h2><input class="filter" type="search" placeholder="Filter states or products" aria-label="Filter rows" data-filter="#rows tbody"></div>
  <div class="tablewrap"><table id="rows">
  <thead><tr><th>State</th><th>Product</th><th>Status</th><th>Prior auth</th><th>Step therapy</th><th>Quantity limit</th><th>List effective</th><th>Source</th></tr></thead>
  <tbody>
{rows}
  </tbody></table></div>
</section>
"""
        desc = f"{_title(name)}: preferred in {n_pref} of {n_tracked} tracked state Medicaid lists, with sources."
        (out / "drugs" / f"{sl}.html").write_text(_page(_title(name), body, 1, desc, lead))
        index_rows.append(
            {"i": name, "b": brands, "s": n_states, "p": n_pref, "u": f"drugs/{sl}.html"}
        )

    # states
    names = dict(STATES)
    st_rows = []
    for r in states.itertuples():
        d = docs[docs["state"] == r.state].sort_values("effective", ascending=False)
        c = cov[cov["state"] == r.state]
        doc_list = "".join(
            f'<li><a href="{_e(x.source_url)}" rel="nofollow">{_e(x.title)}<span aria-hidden="true"> ↗</span></a>'
            f"<span>Effective {_e(x.effective)} · {int(x.accepted):,} rows read</span></li>"
            for x in d.itertuples()
            if pd.notna(x.source_url)
        )
        pref = c.loc[c["status"] == "preferred", "ingredient"].nunique()
        nonpref = c.loc[c["status"] == "non_preferred", "ingredient"].nunique()
        drugs = "".join(
            f'<li><a href="../drugs/{slugs.get(str(i), slug(i))}.html">{_e(i)}</a></li>'
            for i in sorted(c["ingredient"].dropna().unique())
        )
        here = {st: ("here" if st == r.state else "unlisted") for st in TILES}
        latest = _e(r.latest_effective) if pd.notna(r.latest_effective) else "–"
        lead = f"""
<section class="lead"><div class="wrap split">
  <div><p class="eyebrow"><a href="index.html">States</a><span>/</span>{_e(r.status)}</p>
  <h1 class="display">{_e(r.state_name)}</h1></div>
  <div class="minimap">{tile_map(here, mini=True, label=f"{r.state_name} on the map")}</div>
</div></section>"""
        body = f"""
<section class="readouts row" data-reveal>
  {_readout(f"{c['ingredient'].nunique():,}", "ingredients with a status")}
  {_readout(f"{pref:,}", "preferred in at least one form")}
  {_readout(f"{nonpref:,}", "non-preferred in at least one form")}
  {_readout(latest, "latest list effective")}
</section>
<section>
  <div class="sechead"><h2>Source documents</h2></div>
  <ul class="docs">{doc_list or '<li class="na">None downloaded yet.</li>'}</ul>
</section>
<section>
  <div class="sechead"><h2>Ingredients</h2><input class="filter" type="search" placeholder="Filter ingredients" aria-label="Filter ingredients" data-filter="#druglist"></div>
  <ul class="cols" id="druglist">{drugs or '<li class="na">No rows yet.</li>'}</ul>
</section>
"""
        (out / "states" / f"{r.state.lower()}.html").write_text(
            _page(r.state_name, body, 1, lead=lead)
        )
        st_rows.append(
            f'<tr><td class="st"><a href="{r.state.lower()}.html">{_e(r.state_name)}</a></td>'
            f'<td><span class="chip {slug(str(r.status))}">{_e(r.status)}</span></td>'
            f'<td class="num">{_e(r.latest_effective) if pd.notna(r.latest_effective) else "–"}</td>'
            f'<td class="num">{int(r.drugs_with_status):,}</td></tr>'
        )
    cov_map = {st: ("tracked" if st in tracked else "nodata") for st in TILES}
    lead = f"""
<section class="lead"><div class="wrap">
  <p class="eyebrow">States<span>/</span>{n_tracked} of 51 with data</p>
  <h1 class="display">Every state, <em>so far</em></h1>
  <p class="lede">A state without data is one whose list we can't read yet, not a state that covers nothing.</p>
</div></section>"""
    body = f"""
<section class="panel" data-reveal>{tile_map(cov_map, link="", label="States with data")}{_legend(["tracked", "nodata"])}</section>
<section><div class="tablewrap"><table>
<thead><tr><th>State</th><th>Status</th><th>Latest list</th><th>Products</th></tr></thead>
<tbody>{"".join(st_rows)}</tbody></table></div></section>
"""
    (out / "states" / "index.html").write_text(_page("States", body, 1, lead=lead))

    # changes: confirmed only, newest first
    ch = changes[changes["needs_review"].astype(str) != "True"].copy()
    ch = ch.sort_values(["effective", "state", "product"], ascending=[False, True, True]).head(1500)
    ch_rows = "".join(
        f'<tr><td class="num">{_e(r.effective)}</td><td class="st">{_e(names.get(r.state, r.state))}</td>'
        f'<td>{_e(r.product)}</td><td><span class="chip ch-{_e(r.change)}">{_e(CHANGE_LABEL.get(r.change, r.change))}</span></td>'
        f"<td>{_e(STATUS_LABEL.get(str(r.before), r.before)) or '–'} → "
        f"{_e(STATUS_LABEL.get(str(r.after), r.after)) or '–'}</td></tr>"
        for r in ch.itertuples()
    )
    lead = f"""
<section class="lead"><div class="wrap">
  <p class="eyebrow">Changes<span>/</span>{len(ch):,} confirmed</p>
  <h1 class="display">What moved, <em>and when</em></h1>
  <p class="lede">Differences between consecutive versions of each state's list. "Not found in the newer list"
  can be a real removal or a row the parser missed, so check both sources.</p>
</div></section>"""
    body = f"""
<section>
  <div class="sechead"><h2>Newest first</h2><input class="filter" type="search" placeholder="Filter by state or drug" aria-label="Filter changes" data-filter="#changes tbody"></div>
  <div class="tablewrap"><table id="changes">
  <thead><tr><th>Effective</th><th>State</th><th>Product</th><th>Change</th><th>Before → after</th></tr></thead>
  <tbody>{ch_rows}</tbody></table></div>
</section>
"""
    (out / "changes.html").write_text(_page("Changes", body, 0, lead=lead))

    # index
    (out / "assets" / "index.json").write_text(json.dumps(index_rows, separators=(",", ":")))
    by_name = {r["i"]: r for r in index_rows}
    c = manifest.get("counts", {})
    order = list(TILES)
    code = {"pref": "p", "nonpref": "n", "unlisted": "u", "nodata": "x"}
    tour = [
        {
            "name": _title(i),
            "kind": kind,
            "url": by_name[i]["u"],
            "brands": ", ".join(by_name[i]["b"][:3]),
            "pref": by_name[i]["p"],
            "non": sum(v == "nonpref" for v in maps[i].values()),
            "unl": sum(v == "unlisted" for v in maps[i].values()),
            "map": "".join(code[maps[i][st]] for st in order),
        }
        for i, kind in TOUR
        if i in by_name
    ]
    first = tour[0] if tour else None
    stage = ""
    if first:
        first_map = {st: maps[TOUR[0][0]][st] for st in order}
        steps = "".join(
            f"<li><span>{n + 1:02d}</span>{_e(t['name'])}</li>" for n, t in enumerate(tour)
        )
        stage = f"""
<section class="stage" id="tour" style="--steps:{len(tour)}" aria-label="Five drugs across the states">
  <div class="stage__pin"><div class="wrap stagegrid">
    <div class="stagecopy">
      <p class="eyebrow mono" data-k="count">01 / {len(tour):02d}<span>/</span><span data-k="kind">{_e(first["kind"])}</span></p>
      <h2 class="stagename" data-k="name">{_e(first["name"])}</h2>
      <p class="stagebrands" data-k="brands">{_e(first["brands"])}</p>
      <div class="readouts tight">
        <div class="readout pref"><b data-k="pref">{first["pref"]}<small>/{n_tracked}</small></b><span>states prefer it</span></div>
        <div class="readout"><b data-k="non">{first["non"]}</b><span>non-preferred only</span></div>
        <div class="readout"><b data-k="unl">{first["unl"]}</b><span>don't list it</span></div>
      </div>
      <a class="pill" data-k="url" href="{first["url"]}">Open the full breakdown <span aria-hidden="true">→</span></a>
    </div>
    <div class="stagemap">{tile_map(first_map, link="states/", label="Where the drug is preferred")}{_legend(["pref", "nonpref", "unlisted", "nodata"])}</div>
    <ol class="steps" aria-hidden="true">{steps}</ol>
    <div class="bar" aria-hidden="true"><i></i></div>
  </div></div>
  <script type="application/json" id="tour-data">{json.dumps(tour, separators=(",", ":"))}</script>
</section>"""
    featured = ""
    for n, (label, items) in enumerate(FEATURED):
        cards = "".join(
            f'<a class="card" href="{by_name[i]["u"]}" data-reveal style="--i:{k}">'
            f'<div class="cardtop"><b>{_e(_title(i))}</b><span>{_e(", ".join(by_name[i]["b"][:3]) or "Generic")}</span></div>'
            f"{tile_map(maps[i], mini=True, label=f'Where {i} is preferred')}"
            f'<div class="cardfoot"><span><b>{by_name[i]["p"]}</b> prefer</span><span><b>{by_name[i]["s"]}</b> list it</span></div></a>'
            for k, i in enumerate(items)
            if i in by_name
        )
        if cards:
            featured += f'<section class="group"><div class="sechead"><h2><span class="idx">{n + 1:02d}</span>{_e(label)}</h2></div><div class="cards">{cards}</div></section>'
    as_of = _e(str(manifest.get("generated_at", ""))[:10])
    lead = f"""
<section class="hero"><div class="wrap">
  <p class="eyebrow mono">Medicaid preferred drug lists<span>/</span>{n_tracked} states<span>/</span>Updated daily</p>
  <h1 class="display xl">Which states prefer<br>which <em>drugs</em></h1>
  <div class="herorow">
    <p class="lede">Read straight from each state's own published list. Every row links to the page of the PDF it came from.</p>
    <div class="searchbox"><input id="q" type="search" placeholder="Search a drug or brand, like Zepbound" autocomplete="off" aria-label="Search drugs"><ul id="results" class="results" role="listbox"></ul></div>
  </div>
  <dl class="ticker mono">
    <div><dt>States</dt><dd>{n_tracked}</dd></div>
    <div><dt>Products</dt><dd>{c.get("products", 0):,}</dd></div>
    <div><dt>State-drug rows</dt><dd>{c.get("coverage_rows", 0):,}</dd></div>
    <div><dt>Data as of</dt><dd>{as_of}</dd></div>
  </dl>
</div></section>
{stage}"""
    body = f"""
<div id="browse">{featured}</div>
<section class="about" data-reveal>
  <h2>About the <em>data</em></h2>
  <p>{c.get("coverage_rows", 0):,} state-and-drug rows from {c.get("documents", 0)} source documents, with
  {c.get("changes", 0):,} recorded changes between versions. Download all of it as CSV or Parquet from
  <a href="{DATASET_URL}">Hugging Face</a>, or see how it's made on <a href="{REPO_URL}">GitHub</a>.</p>
</section>
"""
    (out / "index.html").write_text(_page("Which states prefer which drugs", body, 0, lead=lead))
    return {"ingredients": len(index_rows), "states": len(states), "changes": len(ch)}


CSS = """@font-face{font-family:"Inter";src:url("inter.woff2") format("woff2");font-weight:100 900;font-display:swap}
@font-face{font-family:"Instrument Serif";src:url("serif-italic.woff2") format("woff2");font-style:italic;font-weight:400;font-display:swap}
@font-face{font-family:"JetBrains Mono";src:url("mono.woff2") format("woff2");font-weight:400 600;font-display:swap}
:root{--paper:#efe9df;--paper-2:#f6f2ea;--stone:#e4dccd;--stone-2:#d9d0bf;--ink:#0d1014;--ink-2:#3b3e44;--muted:#77706a;
--line:rgba(13,16,20,.12);--line-2:rgba(13,16,20,.22);--accent:#2541e6;--accent-soft:rgba(37,65,230,.1);
--sans:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;--serif:"Instrument Serif",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace;
--out:cubic-bezier(.16,1,.3,1);--settle:cubic-bezier(.2,.7,.1,1)}
html,body{background:var(--paper);overflow-x:clip}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.55 var(--sans);letter-spacing:-.01em;color:var(--ink-2);-webkit-font-smoothing:antialiased}
a{color:var(--ink);text-decoration-color:var(--line-2);text-underline-offset:3px}a:hover{text-decoration-color:var(--accent);color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:4px}
h1,h2,h3{color:var(--ink);margin:0;font-weight:600}
h2{font-size:clamp(22px,2.4vw,30px);letter-spacing:-.025em;line-height:1.1}
em{font-family:var(--serif);font-style:italic;font-weight:400;letter-spacing:-.01em;color:var(--accent)}
.mono,.eyebrow,th,.tag,.chip,.legend,.readout span,.ticker,.steps,.src,td.num,.cardfoot,.nav nav a{font-family:var(--mono);font-variant-numeric:tabular-nums}
.wrap{width:min(1280px,100% - 48px);margin:0 auto}
.body>section,.body>div>section{margin:72px 0}
.skip{position:absolute;left:-999px}.skip:focus{left:16px;top:12px;z-index:99;background:var(--ink);color:var(--paper);padding:8px 14px;border-radius:999px}
.nav{position:sticky;top:0;z-index:40;background:var(--paper);border-bottom:1px solid var(--line)}
.nav .wrap{display:flex;align-items:center;justify-content:space-between;height:60px;gap:16px}
.brand{display:flex;align-items:center;gap:10px;font-weight:600;color:var(--ink);text-decoration:none;letter-spacing:-.02em;white-space:nowrap}
.brand .mark{width:22px;height:22px;flex:none}.wm-mark{width:.7em;height:.7em;margin-right:.1em;vertical-align:-.02em}
.nav nav{display:flex;gap:2px}.nav nav a{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink-2);text-decoration:none;padding:8px 12px;border-radius:999px;transition:background .2s var(--out)}
.nav nav a:hover{background:var(--stone);color:var(--ink)}
.eyebrow{display:flex;flex-wrap:wrap;align-items:center;gap:10px;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);margin:0 0 22px}
.eyebrow span{color:var(--line-2)}.eyebrow a{color:var(--accent);text-decoration:none}
.display{font-size:clamp(44px,7vw,96px);line-height:.95;letter-spacing:-.04em;font-weight:600}
.display.xl{font-size:clamp(48px,8.4vw,128px);line-height:.92}
.lede{font-size:clamp(17px,1.5vw,20px);line-height:1.5;color:var(--ink-2);max-width:34rem;margin:0}
.hero{padding:clamp(56px,9vw,120px) 0 0}
.herorow{display:grid;grid-template-columns:1fr minmax(320px,520px);gap:40px;align-items:end;margin-top:clamp(32px,4vw,56px)}
.searchbox{position:relative}
.searchbox input{width:100%;height:60px;padding:0 26px;border:1px solid var(--line-2);border-radius:999px;font:inherit;font-size:17px;color:var(--ink);background:var(--paper-2);box-shadow:inset 0 1px 0 rgba(255,255,255,.7);transition:border-color .2s var(--out),box-shadow .2s var(--out)}
.searchbox input::placeholder{color:var(--muted)}
.searchbox input:focus{outline:0;border-color:var(--accent);box-shadow:0 0 0 4px var(--accent-soft)}
.results{position:absolute;left:0;right:0;top:68px;z-index:30;list-style:none;margin:0;padding:8px;background:var(--paper-2);border:1px solid var(--line);border-radius:24px;box-shadow:0 24px 48px -24px rgba(13,16,20,.35);display:none}
.results.open{display:block}
.results a{display:flex;justify-content:space-between;align-items:baseline;gap:14px;padding:11px 16px;border-radius:16px;text-decoration:none;color:var(--ink);font-weight:550}
.results a:hover,.results a.active{background:var(--stone)}
.results a span{font-family:var(--mono);font-size:12px;color:var(--muted);text-align:right;font-weight:400}
.ticker{display:grid;grid-template-columns:repeat(4,1fr);margin:clamp(48px,6vw,88px) 0 0;border-top:1px solid var(--line-2)}
.ticker div{padding:18px 0 22px;border-right:1px solid var(--line)}.ticker div:last-child{border:0}.ticker div+div{padding-left:24px}
.ticker dt{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.ticker dd{margin:6px 0 0;font-size:clamp(22px,2.4vw,32px);color:var(--ink);letter-spacing:-.03em}
.stage{position:relative;background:var(--ink);color:var(--paper);margin-top:0}
.js .stage{height:calc(var(--steps,5) * 90svh + 100svh)}
.stage__pin{min-height:100svh;display:flex;align-items:center;padding:72px 0 40px}
.js .stage__pin{position:sticky;top:0;height:100svh;overflow:hidden}
.stagegrid{display:grid;grid-template-columns:minmax(0,.85fr) minmax(0,1.15fr);grid-template-rows:1fr auto auto;gap:24px 64px;height:100%;align-items:center}
.stagecopy .eyebrow{color:rgba(239,233,223,.55)}.stagecopy .eyebrow span{color:rgba(239,233,223,.25)}
.stagename{color:var(--paper);font-size:clamp(44px,6.4vw,104px);line-height:.92;letter-spacing:-.045em;font-weight:600;min-height:1.9em;display:flex;align-items:flex-end}
.stagebrands{font-family:var(--serif);font-style:italic;font-size:clamp(20px,2vw,28px);color:rgba(239,233,223,.7);margin:14px 0 32px;min-height:1.3em}
.swap{animation:swap .7s var(--out)}
@keyframes swap{from{opacity:0;transform:translate3d(0,18px,0)}to{opacity:1;transform:none}}
.stage .readout b{color:var(--paper)}.stage .readout span{color:rgba(239,233,223,.55)}.stage .readout.pref b{color:#8fa0ff}
.stage .readout{border-color:rgba(239,233,223,.16)}.stage .readout small{color:rgba(239,233,223,.4)}
.pill{display:inline-flex;align-items:center;gap:10px;height:48px;padding:0 24px;border-radius:999px;background:var(--paper);color:var(--ink);font-weight:550;text-decoration:none;margin-top:32px;transition:transform .2s var(--out),background .2s var(--out)}
.pill:hover{transform:translateX(4px);color:var(--ink);background:#fff}
.stagemap .tiles{max-width:none}.stagemap .tile{transition:background-color .5s var(--settle),color .5s var(--settle),border-color .5s var(--settle);transition-delay:calc(var(--c) * 28ms)}
.stage .tile.unlisted{background:#2a2d33;color:#6b6f77}.stage .tile.nodata{background:transparent;border-color:#33363d;color:#4a4e55}
.stage .tile.nonpref{background:var(--paper);color:var(--ink)}.stage .tile.pref{background:var(--accent);color:#fff}
.stage .legend{color:rgba(239,233,223,.6)}.stage .legend .tile.nonpref{background:var(--paper)}.stage .legend .tile.unlisted{background:#2a2d33}.stage .legend .tile.nodata{border-color:#4a4e55}
.steps{grid-column:1/-1;display:flex;gap:28px;list-style:none;margin:0;padding:0;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:rgba(239,233,223,.35)}
.steps li{transition:color .3s var(--out)}.steps li span{margin-right:8px}.steps li.on{color:var(--paper)}
.bar{grid-column:1/-1;height:2px;background:rgba(239,233,223,.12);border-radius:2px;overflow:hidden}.bar i{display:block;height:100%;width:100%;background:var(--accent);transform-origin:0 50%;transform:scaleX(0)}
.tiles{display:grid;grid-template-columns:repeat(11,1fr);gap:5px;width:100%;max-width:620px}
.tile{aspect-ratio:1;display:grid;place-items:center;border-radius:6px;font:600 11px/1 var(--mono);letter-spacing:.02em;text-decoration:none;color:var(--ink);border:1px solid transparent}
a.tile{transition:transform .2s var(--out)}a.tile:hover{transform:translateY(-2px)}
.tile.pref,.tile.here{background:var(--accent);color:#fff}.tile.nonpref,.tile.tracked{background:var(--ink);color:var(--paper)}
.tile.unlisted{background:var(--stone-2);color:var(--muted)}.tile.nodata{background:transparent;border:1px dashed var(--line-2);color:var(--muted)}
.tiles.mini{gap:2px;max-width:none}.tiles.mini .tile{border-radius:2px}.tiles.mini .tile.nodata{border:0;background:rgba(13,16,20,.05)}
.legend{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:18px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.legend span{display:inline-flex;align-items:center;gap:8px}.legend i.tile{width:12px;height:12px;aspect-ratio:auto;border-radius:3px}
.panel{background:var(--paper-2);border:1px solid var(--line);border-radius:28px;padding:clamp(20px,3vw,40px);box-shadow:inset 0 1px 0 rgba(255,255,255,.8)}
.mapcard{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,.6fr);gap:48px;align-items:center}
.readouts{display:grid;gap:0}.readouts.row{grid-template-columns:repeat(4,1fr);gap:0 24px}.readouts.tight{grid-template-columns:repeat(3,auto);justify-content:start;gap:0 36px}
.readout{padding:16px 0;border-top:1px solid var(--line)}
.readout b{display:block;font-size:clamp(30px,3vw,44px);font-weight:600;letter-spacing:-.04em;line-height:1;color:var(--ink);font-variant-numeric:tabular-nums}
.readout b small{font-size:.45em;color:var(--muted);font-weight:500;letter-spacing:0;margin-left:2px}
.readout span{display:block;margin-top:8px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.lead{padding:clamp(48px,7vw,96px) 0 clamp(32px,4vw,48px);border-bottom:1px solid var(--line)}
.lead .lede{margin-top:24px}
.split{display:flex;justify-content:space-between;align-items:flex-end;gap:32px}.minimap{width:240px;flex:none}
.tags{display:flex;flex-wrap:wrap;gap:8px;margin-top:28px}
.tag{padding:6px 10px;border-radius:4px;border:1px solid var(--line-2);font-size:12px;letter-spacing:.02em;color:var(--ink)}.tag.ghost{color:var(--muted)}
.sechead{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:24px;padding-bottom:14px;border-bottom:1px solid var(--line-2)}
.idx{font-family:var(--mono);font-size:12px;letter-spacing:.1em;color:var(--accent);font-weight:500;margin-right:14px;vertical-align:.5em}
.filter{height:42px;width:min(300px,100%);padding:0 18px;border:1px solid var(--line-2);border-radius:999px;font:inherit;font-size:14px;background:var(--paper-2);color:var(--ink)}
.filter:focus{outline:0;border-color:var(--accent);box-shadow:0 0 0 4px var(--accent-soft)}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}
.card{display:flex;flex-direction:column;gap:18px;padding:22px;border-radius:28px;background:var(--paper-2);border:1px solid var(--line);box-shadow:inset 0 1px 0 rgba(255,255,255,.8);text-decoration:none;color:var(--ink-2);transition:transform .2s var(--out),border-color .2s var(--out)}
.card:hover{transform:translateY(-3px);border-color:var(--line-2);color:var(--ink-2)}
.cardtop b{display:block;color:var(--ink);font-size:19px;letter-spacing:-.025em}.cardtop span{font-size:14px;color:var(--muted)}
.cardfoot{display:flex;justify-content:space-between;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);padding-top:14px;border-top:1px solid var(--line)}.cardfoot b{color:var(--ink);font-size:13px}
.tablewrap{overflow-x:auto;border-top:1px solid var(--line-2)}
table{border-collapse:collapse;width:100%;font-size:15px}
th{text-align:left;font-weight:500;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);padding:14px 14px 12px 0;white-space:nowrap;border-bottom:1px solid var(--line)}
td{padding:13px 14px 13px 0;border-bottom:1px solid var(--line);vertical-align:middle}tbody tr{transition:background .2s var(--out)}tbody tr:hover{background:rgba(255,255,255,.45)}
td.st a{color:var(--ink);font-weight:550;text-decoration:none}td.st a:hover{color:var(--accent)}td.num{white-space:nowrap;font-size:13px;color:var(--muted)}
.chip{display:inline-block;padding:4px 8px;border-radius:4px;font-size:11px;letter-spacing:.06em;text-transform:uppercase;white-space:nowrap;border:1px solid var(--line-2);color:var(--ink-2)}
.chip.preferred,.chip.tracked,.chip.ch-added{background:var(--accent-soft);border-color:transparent;color:var(--accent)}
.chip.non-preferred{background:var(--ink);border-color:var(--ink);color:var(--paper)}
.chip.not-covered,.chip.ch-removed{color:var(--muted);text-decoration:line-through;text-decoration-color:var(--line-2)}
.yes{color:var(--ink);font-weight:550}.no{color:var(--muted)}.na{color:var(--line-2)}
.src{font-size:13px;text-decoration:none;color:var(--accent);white-space:nowrap}
.docs{list-style:none;padding:0;margin:0}.docs li{padding:18px 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:24px;flex-wrap:wrap}
.docs li a{font-weight:550;text-decoration:none}.docs li span{font-family:var(--mono);font-size:12px;color:var(--muted)}
.cols{columns:4 200px;column-gap:32px;padding:0;margin:0;list-style:none;font-size:15px}.cols li{padding:4px 0;break-inside:avoid}.cols a{text-decoration:none;color:var(--ink-2)}.cols a:hover{color:var(--accent)}
.about{display:grid;grid-template-columns:minmax(0,.8fr) minmax(0,1.2fr);gap:48px;padding-top:40px;border-top:1px solid var(--line-2)}
.about h2{font-size:clamp(32px,4vw,56px);letter-spacing:-.04em;line-height:1}.about p{font-size:18px;margin:0;max-width:40rem}
.foot{background:var(--ink);color:rgba(239,233,223,.65);margin-top:120px;padding:64px 0 0;overflow:hidden}
.foot a{color:var(--paper)}.foot a:hover{color:#8fa0ff}
.footcols{display:grid;grid-template-columns:1fr 1fr;gap:48px;font-size:15px}.footcols p{margin:0;max-width:34rem}.foot .small{font-size:13px;color:rgba(239,233,223,.45)}
.fitbox{margin-top:56px;line-height:0}
.wordmark{display:inline-block;white-space:nowrap;font-size:18vw;font-weight:600;letter-spacing:-.055em;line-height:.8;color:var(--paper);transform:translateY(.12em)}
.js [data-reveal]{opacity:0;transform:translate3d(0,24px,0);transition:opacity .8s var(--out),transform .8s var(--out);transition-delay:calc(var(--i,0) * 70ms)}
.js [data-reveal].is-in{opacity:1;transform:none}
.js .card[data-reveal].is-in{transition:opacity .8s var(--out),transform .2s var(--out),border-color .2s var(--out);transition-delay:0s}
@media (prefers-reduced-motion:reduce){.js [data-reveal]{opacity:1;transform:none;transition:none}.swap{animation:none}.stagemap .tile{transition:none}}
@media (hover:none){a.tile:hover,.card:hover,.pill:hover{transform:none}}
@media (max-width:1000px){.herorow,.mapcard,.about,.footcols{grid-template-columns:1fr;gap:28px}.cards{grid-template-columns:repeat(2,1fr)}
.readouts.row{grid-template-columns:repeat(2,1fr)}.mapcard .readouts{grid-template-columns:repeat(2,1fr);gap:0 24px}
.stagegrid{grid-template-columns:1fr;grid-template-rows:auto auto auto auto;align-content:center;gap:20px}.stagename{min-height:0}.stagebrands{margin:8px 0 18px}.pill{margin-top:20px}.stagemap{max-width:560px}}
@media (max-width:640px){.wrap{width:calc(100% - 32px)}.nav nav a{padding:6px 7px;font-size:10px;letter-spacing:.1em}.brand{font-size:15px}
.ticker{grid-template-columns:repeat(2,1fr)}.ticker div:nth-child(2){border-right:0}.ticker div:nth-child(3){padding-left:0;border-top:1px solid var(--line)}.ticker div:nth-child(4){border-top:1px solid var(--line)}
.cards{grid-template-columns:1fr}.tile{font-size:8px;border-radius:4px}.tiles{gap:3px}.split{flex-direction:column;align-items:flex-start}.minimap{display:none}
.stage__pin{padding:76px 0 24px}.stagename{font-size:40px}.stagebrands{font-size:19px}.readouts.tight{gap:0 22px}.readout b{font-size:28px}.stage .legend{display:none}.steps{display:none}.pill{height:44px;margin-top:14px}
.readout span{font-size:10px}.body>section,.body>div>section{margin:56px 0}.foot{margin-top:80px}}
"""

SITE_JS = """(function(){
  var reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
  // search
  var q=document.getElementById('q');
  if(q){var out=document.getElementById('results'),data=null,sel=-1;
    fetch('assets/index.json').then(function(r){return r.json()}).then(function(d){data=d;if(q.value)run()});
    function run(){var t=q.value.trim().toLowerCase();out.innerHTML='';sel=-1;if(!t||!data){out.classList.remove('open');return}
      var hits=data.filter(function(r){return r.i.toLowerCase().indexOf(t)>=0||r.b.some(function(b){return b.toLowerCase().indexOf(t)>=0})})
        .sort(function(a,b){var ai=a.i.toLowerCase().indexOf(t)===0,bi=b.i.toLowerCase().indexOf(t)===0;return (bi-ai)||(b.s-a.s)}).slice(0,8);
      hits.forEach(function(r){var li=document.createElement('li'),a=document.createElement('a');a.href=r.u;
        var n=document.createElement('strong');n.textContent=r.i.charAt(0).toUpperCase()+r.i.slice(1);a.appendChild(n);
        var s=document.createElement('span');s.textContent=(r.b.length?r.b.slice(0,2).join(', ')+' · ':'')+r.p+'/'+r.s+' prefer';a.appendChild(s);li.appendChild(a);out.appendChild(li)});
      if(!hits.length){out.innerHTML='<li style="padding:11px 16px;color:#77706a">No match in the tracked states.</li>'}
      out.classList.add('open')}
    q.addEventListener('input',run);
    q.addEventListener('keydown',function(e){var links=out.querySelectorAll('a');if(!links.length)return;
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+links.length)%links.length;
        links.forEach(function(l,i){l.classList.toggle('active',i===sel)})}
      if(e.key==='Enter'){window.location=links[Math.max(sel,0)].href}});
    document.addEventListener('click',function(e){if(!out.contains(e.target)&&e.target!==q)out.classList.remove('open')});}
  // table and list filters
  document.querySelectorAll('[data-filter]').forEach(function(f){var box=document.querySelector(f.getAttribute('data-filter'));
    f.addEventListener('input',function(){var t=f.value.trim().toLowerCase();
      Array.prototype.forEach.call(box.children,function(el){el.style.display=!t||el.textContent.toLowerCase().indexOf(t)>=0?'':'none'})})});
  // reveals, once each
  var targets=document.querySelectorAll('[data-reveal]');
  if('IntersectionObserver' in window){var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('is-in');io.unobserve(e.target)}})},{rootMargin:'0px 0px -10% 0px'});
    targets.forEach(function(el){io.observe(el)})}else{targets.forEach(function(el){el.classList.add('is-in')})}
  // the footer wordmark, measured to the width of its box
  document.querySelectorAll('[data-fit]').forEach(function(el){var box=el.parentElement;
    function fit(){el.style.fontSize='100px';var w=el.offsetWidth;if(w>0)el.style.fontSize=(100*box.clientWidth/w)+'px'}
    fit();if(document.fonts)document.fonts.ready.then(fit);if('ResizeObserver' in window)new ResizeObserver(fit).observe(box)});
  // the tour: one loop, each step a window of the pinned section's progress
  var stage=document.getElementById('tour');
  if(stage){var steps=JSON.parse(document.getElementById('tour-data').textContent),n=steps.length;
    var tiles=stage.querySelectorAll('.stagemap .tiles .tile'),bar=stage.querySelector('.bar i'),marks=stage.querySelectorAll('.steps li');
    var k=function(key){return stage.querySelector('[data-k="'+key+'"]')};
    var cls={p:'pref',n:'nonpref',u:'unlisted',x:'nodata'},cur=0,last=-1;marks[0]&&marks[0].classList.add('on');
    var total=k('pref').querySelector('small').outerHTML;
    function show(i){var s=steps[i];cur=i;
      k('count').firstChild.textContent=('0'+(i+1)).slice(-2)+' / '+('0'+n).slice(-2);k('kind').textContent=s.kind;
      k('name').textContent=s.name;k('brands').textContent=s.brands;k('pref').innerHTML=s.pref+total;k('non').textContent=s.non;k('unl').textContent=s.unl;k('url').href=s.url;
      if(!reduced){['name','brands'].forEach(function(key){var el=k(key);el.classList.remove('swap');void el.offsetWidth;el.classList.add('swap')})}
      for(var t=0;t<tiles.length;t++){var c=cls[s.map.charAt(t)];tiles[t].className='tile '+c;tiles[t].title=tiles[t].title.split(':')[0]+': '+c}
      marks.forEach(function(m,j){m.classList.toggle('on',j===i)})}
    function frame(){var r=stage.getBoundingClientRect(),vh=innerHeight;
      if(r.bottom>0&&r.top<vh){var p=Math.min(1,Math.max(0,-r.top/Math.max(1,r.height-vh)));
        if(Math.abs(p-last)>0.00005){last=p;bar.style.transform='scaleX('+p.toFixed(4)+')';
          var i=Math.min(n-1,Math.floor(Math.min(.999,Math.max(0,(p-.04)/.9))*n));if(i!==cur)show(i)}}
      requestAnimationFrame(frame)}
    requestAnimationFrame(frame)}
})();
"""
