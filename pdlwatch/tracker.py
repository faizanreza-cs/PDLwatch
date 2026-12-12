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

FEATURED: list[tuple[str, list[str]]] = [
    ("GLP-1 and obesity", ["semaglutide", "tirzepatide", "liraglutide", "dulaglutide"]),
    ("Insulins", ["insulin glargine", "insulin lispro", "insulin aspart", "insulin degludec"]),
    ("Biologics and biosimilars", ["adalimumab", "ustekinumab", "etanercept", "infliximab"]),
    ("Most asked", ["apixaban", "empagliflozin", "dapagliflozin", "rivaroxaban"]),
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


def tile_map(classes: dict[str, str], *, link: str | None = None, mini: bool = False) -> str:
    """The states as tiles, each with a class (pref, nonpref, unlisted, nodata, tracked)."""
    cells = []
    for st, (r, c) in TILES.items():
        cls = classes.get(st, "nodata")
        tip = f"{STATES[st]}: {MAP_LABEL.get(cls, cls)}"
        inner = "" if mini else st
        style = f"grid-row:{r + 1};grid-column:{c + 1}"
        if link and not mini:
            cells.append(
                f'<a class="tile {cls}" style="{style}" href="{link}{st.lower()}.html" '
                f'title="{_e(tip)}">{inner}</a>'
            )
        else:
            cells.append(
                f'<span class="tile {cls}" style="{style}" title="{_e(tip)}">{inner}</span>'
            )
    return f'<div class="tiles{" mini" if mini else ""}" role="img" aria-label="Map of states">{"".join(cells)}</div>'


def _legend(keys: list[str]) -> str:
    return (
        '<div class="legend">'
        + "".join(f'<span><i class="tile {k}"></i>{MAP_LABEL[k]}</span>' for k in keys)
        + "</div>"
    )


def _page(title: str, body: str, depth: int, description: str = "", hero: str = "") -> str:
    up = "../" * depth
    desc = _e(
        description
        or "Which drugs each state Medicaid program prefers, from the states' own lists."
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)} · Medicaid PDL tracker</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{_e(title)} · Medicaid PDL tracker">
<meta property="og:description" content="{desc}">
<link rel="preload" href="{up}assets/inter.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{up}assets/tracker.css">
</head>
<body>
<header class="top"><div class="wrap">
  <a class="brand" href="{up}index.html"><span class="mark" aria-hidden="true"></span><span><span class="long">Medicaid </span>PDL tracker</span></a>
  <nav><a href="{up}index.html">Drugs</a><a href="{up}states/index.html">States</a><a href="{up}changes.html">Changes</a><a href="{DATASET_URL}">Data</a></nav>
</div></header>
{hero}
<main class="wrap">
{body}
</main>
<footer class="foot"><div class="wrap">
  <p><b>Medicaid PDL tracker</b> reads each state's published fee-for-service preferred drug list.
  Built with <a href="{REPO_URL}">PDLwatch</a>; data on <a href="{DATASET_URL}">Hugging Face</a> (CC BY 4.0).</p>
  <p class="small">Managed-care plans may use their own formularies. Lists change between publications, and reading
  errors are possible: check the linked source page before relying on a row. Not medical, legal or
  reimbursement advice.</p>
</div></footer>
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
    label = f"p.&nbsp;{page}" if page else "source"
    return f'<a class="src" href="{_e(href)}" rel="nofollow">{label}</a>'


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
    (out / "assets" / "search.js").write_text(SEARCH_JS)
    shutil.copyfile(ASSETS / "inter.woff2", out / "assets" / "inter.woff2")

    tracked_df = states[states["status"] == "tracked"]
    tracked = set(tracked_df["state"])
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
        pa_states = g.loc[g["pa"].astype(str) == "True", "state"].nunique()
        rows = "\n".join(
            f'<tr><td class="st"><a href="../states/{r.state.lower()}.html">{_e(r.state_name)}</a></td>'
            f"<td>{_e(r.product)}</td><td>{_status_chip(r.status)}</td>"
            f"<td>{_flag(r.pa)}</td><td>{_flag(r.st)}</td>"
            f"<td>{_e(r.ql_detail) if pd.notna(r.ql_detail) else _flag(r.ql)}</td>"
            f'<td class="num">{_e(r.effective)}</td><td>{_source(r, urls)}</td></tr>'
            for r in g.sort_values(["state_name", "product"]).itertuples()
        )
        pills = "".join(f'<span class="pill">{_e(b)}</span>' for b in brands[:12])
        hero = f"""
<section class="pagehead"><div class="wrap">
  <p class="crumb"><a href="../index.html">All drugs</a></p>
  <h1>{_e(_title(name))}</h1>
  <div class="pills">{pills or '<span class="pill ghost">Generic only in these lists</span>'}</div>
</div></section>"""
        body = f"""
<section class="mapcard">
  <div class="mapcol">{tile_map(classes, link="../states/")}{_legend(["pref", "nonpref", "unlisted", "nodata"])}</div>
  <div class="statcol">
    <div class="stat"><b>{n_pref}</b><span>states prefer at least one form</span></div>
    <div class="stat"><b>{n_non}</b><span>list it as non-preferred only</span></div>
    <div class="stat"><b>{pa_states}</b><span>require prior authorization for at least one form</span></div>
    <div class="stat"><b>{n_states}<small> / {n_tracked}</small></b><span>tracked states list it</span></div>
  </div>
</section>
<section>
  <div class="tablehead"><h2>State by state</h2><input class="filter" type="search" placeholder="Filter states or products" data-filter="#rows tbody"></div>
  <div class="tablewrap"><table id="rows">
  <thead><tr><th>State</th><th>Product</th><th>Status</th><th>Prior auth</th><th>Step therapy</th><th>Quantity limit</th><th>List effective</th><th>Source</th></tr></thead>
  <tbody>
{rows}
  </tbody></table></div>
  <p class="note">A state shown as "not on the list" has a tracked list that doesn't mention {_e(name)}.</p>
</section>
<script src="../assets/search.js"></script>
"""
        desc = f"{_title(name)}: preferred in {n_pref} of {n_tracked} tracked state Medicaid lists, with sources."
        (out / "drugs" / f"{sl}.html").write_text(_page(_title(name), body, 1, desc, hero))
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
            f'<li><a href="{_e(x.source_url)}" rel="nofollow">{_e(x.title)}</a>'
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
        here = {st: ("pref" if st == r.state else "unlisted") for st in TILES}
        badge = f'<span class="badge {slug(str(r.status))}">{_e(r.status)}</span>'
        hero = f"""
<section class="pagehead"><div class="wrap split">
  <div><p class="crumb"><a href="index.html">All states</a></p><h1>{_e(r.state_name)}</h1>{badge}</div>
  <div class="minimap">{tile_map(here, mini=True)}</div>
</div></section>"""
        body = f"""
<section class="statrow">
  <div class="stat"><b>{c["ingredient"].nunique():,}</b><span>ingredients with a status</span></div>
  <div class="stat"><b>{pref:,}</b><span>preferred in at least one form</span></div>
  <div class="stat"><b>{nonpref:,}</b><span>non-preferred in at least one form</span></div>
  <div class="stat"><b>{_e(r.latest_effective) if pd.notna(r.latest_effective) else "–"}</b><span>latest list effective</span></div>
</section>
<section>
  <h2>Source documents</h2>
  <ul class="docs">{doc_list or '<li class="na">None downloaded yet.</li>'}</ul>
</section>
<section>
  <div class="tablehead"><h2>Ingredients</h2><input class="filter" type="search" placeholder="Filter ingredients" data-filter="#druglist"></div>
  <ul class="cols" id="druglist">{drugs or '<li class="na">No rows yet.</li>'}</ul>
</section>
<script src="../assets/search.js"></script>
"""
        (out / "states" / f"{r.state.lower()}.html").write_text(
            _page(r.state_name, body, 1, hero=hero)
        )
        st_rows.append(
            f'<tr><td class="st"><a href="{r.state.lower()}.html">{_e(r.state_name)}</a></td>'
            f'<td><span class="badge {slug(str(r.status))}">{_e(r.status)}</span></td>'
            f'<td class="num">{_e(r.latest_effective) if pd.notna(r.latest_effective) else "–"}</td>'
            f'<td class="num">{int(r.drugs_with_status):,}</td></tr>'
        )
    cov_map = {st: ("tracked" if st in tracked else "nodata") for st in TILES}
    hero = f"""
<section class="pagehead"><div class="wrap">
  <h1>States</h1>
  <p class="lede">{n_tracked} of 51 jurisdictions have drug data. A state without data isn't a state that covers nothing.</p>
</div></section>"""
    body = f"""
<section class="mapcard single">{tile_map(cov_map, link="")}{_legend(["tracked", "nodata"])}</section>
<section><div class="tablewrap"><table>
<thead><tr><th>State</th><th>Status</th><th>Latest list</th><th>Products</th></tr></thead>
<tbody>{"".join(st_rows)}</tbody></table></div></section>
"""
    (out / "states" / "index.html").write_text(_page("States", body, 1, hero=hero))

    # changes: confirmed only, newest first
    ch = changes[changes["needs_review"].astype(str) != "True"].copy()
    ch = ch.sort_values(["effective", "state", "product"], ascending=[False, True, True]).head(1500)
    ch_rows = "".join(
        f'<tr><td class="num">{_e(r.effective)}</td><td class="st">{_e(names.get(r.state, r.state))}</td>'
        f'<td>{_e(r.product)}</td><td><span class="ctype {_e(r.change)}">{_e(CHANGE_LABEL.get(r.change, r.change))}</span></td>'
        f"<td>{_e(STATUS_LABEL.get(str(r.before), r.before)) or '–'} → "
        f"{_e(STATUS_LABEL.get(str(r.after), r.after)) or '–'}</td></tr>"
        for r in ch.itertuples()
    )
    hero = """
<section class="pagehead"><div class="wrap">
  <h1>Changes</h1>
  <p class="lede">Differences between consecutive versions of each state's list, confirmed by the parser.
  "Not found in the newer list" can be a real removal or a row the parser missed: check both sources.</p>
</div></section>"""
    body = f"""
<section>
  <div class="tablehead"><h2>{len(ch):,} confirmed changes</h2><input class="filter" type="search" placeholder="Filter by state or drug" data-filter="#changes tbody"></div>
  <div class="tablewrap"><table id="changes">
  <thead><tr><th>Effective</th><th>State</th><th>Product</th><th>Change</th><th>Before → after</th></tr></thead>
  <tbody>{ch_rows}</tbody></table></div>
</section>
<script src="assets/search.js"></script>
"""
    (out / "changes.html").write_text(_page("Changes", body, 0, hero=hero))

    # index
    (out / "assets" / "index.json").write_text(json.dumps(index_rows, separators=(",", ":")))
    by_name = {r["i"]: r for r in index_rows}
    featured = ""
    for label, items in FEATURED:
        cards = "".join(
            f'<a class="card" href="{by_name[i]["u"]}">'
            f'<div class="cardtop"><b>{_e(_title(i))}</b><span>{_e(", ".join(by_name[i]["b"][:3]))}</span></div>'
            f"{tile_map(maps[i], mini=True)}"
            f'<div class="cardfoot"><span><b>{by_name[i]["p"]}</b> prefer</span><span><b>{by_name[i]["s"]}</b> list it</span></div></a>'
            for i in items
            if i in by_name
        )
        if cards:
            featured += f'<section><h2>{_e(label)}</h2><div class="cards">{cards}</div></section>'
    c = manifest.get("counts", {})
    hero = f"""
<section class="hero"><div class="wrap herogrid">
  <div>
    <p class="eyebrow">Medicaid preferred drug lists, {n_tracked} states</p>
    <h1>Which states prefer which drugs</h1>
    <p class="lede">Read from each state's own published list, updated daily, and every row linked to the page it came from.</p>
    <div class="searchbox"><input id="q" type="search" placeholder="Search a drug or brand, e.g. Zepbound" autocomplete="off" aria-label="Search drugs"><ul id="results" class="results"></ul></div>
  </div>
  <div class="heromap">{tile_map(cov_map, link="states/")}{_legend(["tracked", "nodata"])}</div>
</div></section>
<section class="band"><div class="wrap figures">
  <div><b>{n_tracked}</b><span>states tracked</span></div>
  <div><b>{c.get("products", 0):,}</b><span>products</span></div>
  <div><b>{c.get("coverage_rows", 0):,}</b><span>state-and-drug rows</span></div>
  <div><b>{_e(str(manifest.get("generated_at", ""))[:10])}</b><span>data as of</span></div>
</div></section>"""
    body = f"""
{featured}
<section class="about">
  <h2>About the data</h2>
  <p>{c.get("coverage_rows", 0):,} state-and-drug rows from {c.get("documents", 0)} source documents, with
  {c.get("changes", 0):,} recorded changes between versions. Download everything as CSV or Parquet from
  <a href="{DATASET_URL}">Hugging Face</a>, or see how it's made on <a href="{REPO_URL}">GitHub</a>.</p>
</section>
<script src="assets/search.js"></script>
"""
    (out / "index.html").write_text(_page("Which states prefer which drugs", body, 0, hero=hero))
    return {"ingredients": len(index_rows), "states": len(states), "changes": len(ch)}


CSS = """@font-face{font-family:"Inter";src:url("inter.woff2") format("woff2");font-weight:100 900;font-display:swap}
:root{--ink:#0b1220;--body:#334155;--muted:#64748b;--line:#e2e8f0;--panel:#f8fafc;--accent:#0f766e;--accent-2:#14b8a6;
--pref:#16a34a;--pref-soft:#dcfce7;--pref-ink:#166534;--np:#f59e0b;--np-soft:#fef3c7;--np-ink:#92400e;--un:#cbd5e1;--nc-soft:#fee2e2;--nc-ink:#991b1b;
--radius:16px;--shadow:0 1px 2px rgba(15,23,42,.04),0 8px 24px -12px rgba(15,23,42,.18)}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.6 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--body);background:#fff;-webkit-font-smoothing:antialiased;font-feature-settings:"cv11","ss01"}
a{color:var(--accent);text-underline-offset:3px}h1,h2{color:var(--ink);letter-spacing:-.02em;line-height:1.1;margin:0}
h1{font-size:clamp(34px,5vw,56px);font-weight:700}h2{font-size:22px;font-weight:650;margin:0 0 16px}
.wrap{width:min(1180px,100% - 40px);margin:0 auto}main section{margin:48px 0}
.top{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.86);backdrop-filter:saturate(1.4) blur(10px);border-bottom:1px solid var(--line)}
.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;height:64px}
.brand{display:flex;white-space:nowrap;align-items:center;gap:10px;font-weight:650;color:var(--ink);text-decoration:none;letter-spacing:-.01em}
.mark{width:22px;height:22px;border-radius:6px;background:linear-gradient(135deg,var(--accent),var(--accent-2));box-shadow:inset 0 0 0 5px rgba(255,255,255,.35)}
.top nav{display:flex;gap:4px}.top nav a{color:var(--body);text-decoration:none;font-size:15px;padding:6px 12px;border-radius:8px}.top nav a:hover{background:var(--panel);color:var(--ink)}
.hero{background:radial-gradient(1200px 500px at 85% -10%,rgba(20,184,166,.22),transparent 60%),var(--ink);color:#cbd5e1;padding:72px 0 64px}
.hero h1{color:#fff;font-size:clamp(40px,6vw,68px);max-width:12ch}.hero .lede{color:#94a3b8;font-size:19px;max-width:34rem;margin:18px 0 28px}
.eyebrow{display:inline-block;color:#5eead4;font-size:14px;font-weight:600;letter-spacing:.02em;margin:0 0 18px;padding:4px 10px;border:1px solid rgba(94,234,212,.3);border-radius:999px}
.herogrid{display:grid;grid-template-columns:1.05fr .95fr;gap:56px;align-items:center}
.searchbox{position:relative;max-width:520px}
.searchbox input{width:100%;height:56px;padding:0 20px;border:0;border-radius:14px;font:inherit;font-size:17px;color:var(--ink);background:#fff;box-shadow:0 10px 30px -10px rgba(0,0,0,.5)}
.searchbox input:focus{outline:3px solid rgba(94,234,212,.6);outline-offset:2px}
.results{position:absolute;left:0;right:0;top:62px;z-index:10;list-style:none;margin:0;padding:6px;background:#fff;border-radius:14px;box-shadow:var(--shadow);display:none}
.results.open{display:block}.results li a{display:flex;justify-content:space-between;gap:12px;padding:10px 12px;border-radius:10px;text-decoration:none;color:var(--ink);font-weight:550}
.results li a:hover,.results li a.active{background:var(--panel)}.results li span{color:var(--muted);font-weight:400;font-size:14px;text-align:right}
.heromap .tiles .tile.tracked{background:var(--accent-2);color:#042f2e}.heromap .tiles .tile.nodata{background:rgba(148,163,184,.14);color:#64748b;border-color:transparent}
.heromap .legend{color:#94a3b8}
.band{border-bottom:1px solid var(--line);background:var(--panel)}
.figures{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;padding:28px 0}
.figures b{display:block;font-size:30px;color:var(--ink);letter-spacing:-.02em}.figures span{color:var(--muted);font-size:14px}
.tiles{display:grid;grid-template-columns:repeat(11,1fr);gap:5px;width:100%;max-width:560px}
.tile{aspect-ratio:1;display:grid;place-items:center;border-radius:8px;font-size:12px;font-weight:650;text-decoration:none;color:var(--ink);border:1px solid transparent;transition:transform .15s}
a.tile:hover{transform:translateY(-2px);box-shadow:var(--shadow)}
.tile.pref{background:var(--pref);color:#fff}.tile.nonpref{background:var(--np);color:#3b2604}.tile.unlisted{background:#e2e8f0;color:#64748b}
.tile.nodata{background:#fff;color:#cbd5e1;border:1px dashed #cbd5e1}.tile.tracked{background:var(--accent);color:#fff}
.tiles.mini{gap:2px;max-width:none}.tiles.mini .tile{border-radius:3px}.tiles.mini .tile.nodata{border:0;background:#f1f5f9}
.legend{display:flex;flex-wrap:wrap;gap:16px;margin-top:14px;font-size:13px;color:var(--muted)}.legend span{display:inline-flex;align-items:center;gap:7px}
.legend i.tile{width:14px;height:14px;aspect-ratio:auto;border-radius:4px}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}
.card{display:flex;flex-direction:column;gap:14px;padding:18px;border:1px solid var(--line);border-radius:var(--radius);text-decoration:none;color:var(--body);background:#fff;transition:box-shadow .2s,transform .2s,border-color .2s}
.card:hover{box-shadow:var(--shadow);transform:translateY(-2px);border-color:#cbd5e1}
.cardtop b{display:block;color:var(--ink);font-size:17px;letter-spacing:-.01em}.cardtop span{font-size:14px;color:var(--muted)}
.cardfoot{display:flex;justify-content:space-between;font-size:14px;color:var(--muted)}.cardfoot b{color:var(--ink)}
.pagehead{background:var(--panel);border-bottom:1px solid var(--line);padding:36px 0 32px}.pagehead .lede{color:var(--muted);font-size:18px;max-width:44rem;margin:14px 0 0}
.pagehead .split{display:flex;justify-content:space-between;align-items:flex-end;gap:24px}.minimap{width:220px}
.crumb{margin:0 0 14px;font-size:14px}.crumb a{text-decoration:none}
.pills{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}.pill{padding:4px 12px;border-radius:999px;background:#fff;border:1px solid var(--line);font-size:14px;color:var(--ink)}.pill.ghost{color:var(--muted)}
.mapcard{display:grid;grid-template-columns:1.25fr .75fr;gap:40px;align-items:center;padding:28px;border:1px solid var(--line);border-radius:20px;box-shadow:var(--shadow)}
.mapcard.single{display:block}
.statcol{display:grid;gap:12px}.stat{padding:14px 18px;border-radius:14px;background:var(--panel)}
.stat b{display:block;font-size:30px;color:var(--ink);letter-spacing:-.02em;line-height:1.15}.stat b small{font-size:16px;color:var(--muted);font-weight:500}.stat span{font-size:14px;color:var(--muted)}
.statrow{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.tablehead{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:14px}.tablehead h2{margin:0}
.filter{height:42px;width:min(320px,100%);padding:0 14px;border:1px solid #cbd5e1;border-radius:10px;font:inherit;font-size:15px}
.filter:focus{outline:3px solid rgba(20,184,166,.35);border-color:var(--accent-2)}
.tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:var(--radius)}
table{border-collapse:collapse;width:100%;font-size:15px}
th{position:sticky;top:0;text-align:left;font-weight:600;font-size:13px;color:var(--muted);background:var(--panel);padding:12px 14px;white-space:nowrap;border-bottom:1px solid var(--line)}
td{padding:11px 14px;border-top:1px solid var(--line);vertical-align:middle}tbody tr:first-child td{border-top:0}tbody tr:hover{background:#fbfdfe}
td.st a{color:var(--ink);font-weight:550;text-decoration:none}td.st a:hover{color:var(--accent)}td.num{white-space:nowrap;color:var(--muted)}
.chip,.badge,.ctype{display:inline-block;padding:3px 10px;border-radius:999px;font-size:13px;font-weight:550;white-space:nowrap}
.chip.preferred{background:var(--pref-soft);color:var(--pref-ink)}.chip.non-preferred{background:var(--np-soft);color:var(--np-ink)}.chip.not-covered{background:var(--nc-soft);color:var(--nc-ink)}
.badge{background:#e2e8f0;color:var(--body);margin-top:12px}.badge.tracked{background:#ccfbf1;color:#115e59}
.ctype.added{background:var(--pref-soft);color:var(--pref-ink)}.ctype.removed{background:var(--nc-soft);color:var(--nc-ink)}.ctype.status,.ctype.ql{background:#e0e7ff;color:#3730a3}
.yes{color:var(--ink);font-weight:550}.no{color:var(--muted)}.na{color:#cbd5e1}
.src{font-weight:550;text-decoration:none;white-space:nowrap}.src:after{content:" ↗";font-size:12px}
.docs{list-style:none;padding:0;margin:0;display:grid;gap:10px}.docs li{padding:14px 16px;border:1px solid var(--line);border-radius:12px;display:flex;flex-direction:column}
.docs li a{font-weight:550;text-decoration:none}.docs li span{font-size:14px;color:var(--muted)}
.cols{columns:4 200px;padding:0;margin:0;list-style:none;font-size:15px}.cols li{padding:3px 0;break-inside:avoid}.cols a{text-decoration:none;color:var(--body)}.cols a:hover{color:var(--accent)}
.note{font-size:14px;color:var(--muted)}.about p{max-width:48rem}
.foot{margin-top:72px;background:var(--ink);color:#94a3b8;font-size:15px}.foot .wrap{padding:40px 0}.foot p{max-width:52rem;margin:0 0 12px}.foot b{color:#fff}.foot a{color:#5eead4}.foot .small{font-size:13px;color:#64748b}
@media(max-width:960px){.herogrid,.mapcard{grid-template-columns:1fr;gap:32px}.cards{grid-template-columns:repeat(2,1fr)}.figures,.statrow{grid-template-columns:repeat(2,1fr)}}
@media(max-width:600px){.wrap{width:calc(100% - 32px)}.hero{padding:48px 0 44px}.top nav a{padding:6px 8px;font-size:14px}.brand{font-size:15px}
.cards{grid-template-columns:1fr}.tile{font-size:9px;border-radius:5px}.tiles{gap:3px}.mapcard{padding:18px}.pagehead .split{flex-direction:column;align-items:flex-start}.minimap{display:none}
.top nav{gap:0}.top nav a{padding:6px 6px;font-size:13px}.brand{font-size:14px;gap:8px}.mark{width:18px;height:18px}.brand .long{display:none}.statcol{grid-template-columns:1fr 1fr}.stat{padding:12px 14px}.stat b{font-size:24px}.stat span{font-size:13px}}
"""

SEARCH_JS = """(function(){
  var q=document.getElementById('q');
  if(q){var out=document.getElementById('results'),data=null,sel=-1;
    fetch('assets/index.json').then(function(r){return r.json()}).then(function(d){data=d;if(q.value)run()});
    function run(){var t=q.value.trim().toLowerCase();out.innerHTML='';sel=-1;if(!t||!data){out.classList.remove('open');return}
      var hits=data.filter(function(r){return r.i.toLowerCase().indexOf(t)>=0||r.b.some(function(b){return b.toLowerCase().indexOf(t)>=0})})
        .sort(function(a,b){var ai=a.i.toLowerCase().indexOf(t)===0,bi=b.i.toLowerCase().indexOf(t)===0;return (bi-ai)||(b.s-a.s)}).slice(0,8);
      hits.forEach(function(r){var li=document.createElement('li'),a=document.createElement('a');a.href=r.u;
        var n=document.createElement('strong');n.textContent=r.i.charAt(0).toUpperCase()+r.i.slice(1);a.appendChild(n);
        var s=document.createElement('span');s.textContent=(r.b.length?r.b.slice(0,2).join(', ')+' · ':'')+r.s+' states';a.appendChild(s);li.appendChild(a);out.appendChild(li)});
      if(!hits.length){out.innerHTML='<li style="padding:10px 12px;color:#64748b">No match in the tracked states.</li>'}
      out.classList.add('open')}
    q.addEventListener('input',run);
    q.addEventListener('keydown',function(e){var links=out.querySelectorAll('a');if(!links.length)return;
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+links.length)%links.length;
        links.forEach(function(l,i){l.classList.toggle('active',i===sel)})}
      if(e.key==='Enter'){window.location=links[Math.max(sel,0)].href}});
    document.addEventListener('click',function(e){if(!out.contains(e.target)&&e.target!==q)out.classList.remove('open')});}
  document.querySelectorAll('[data-filter]').forEach(function(f){var box=document.querySelector(f.getAttribute('data-filter'));
    f.addEventListener('input',function(){var t=f.value.trim().toLowerCase();
      Array.prototype.forEach.call(box.children,function(el){el.style.display=!t||el.textContent.toLowerCase().indexOf(t)>=0?'':'none'})})});
})();
"""
