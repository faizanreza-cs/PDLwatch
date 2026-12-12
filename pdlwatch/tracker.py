"""The coverage tracker: static pages built from the published dataset.

    pdlwatch tracker --data data/release --out data/tracker

One page per ingredient (every brand and generic of it, state by state), one per state, a page
of confirmed changes and a searchable index. Pages carry no build time, so a page only changes
when its data does. Every row links to the page of the state's own PDF it was read from.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from pdlwatch.synth.states import STATES

DATASET_URL = "https://huggingface.co/datasets/faizanreza01/medicaid-pdl-coverage"
REPO_URL = "https://github.com/faizanreza-cs/PDLwatch"

FEATURED: list[tuple[str, list[str]]] = [
    ("GLP-1 and obesity", ["semaglutide", "tirzepatide", "liraglutide", "dulaglutide"]),
    ("Insulins", ["insulin glargine", "insulin lispro", "insulin aspart", "insulin degludec"]),
    ("Biosimilars", ["adalimumab", "ustekinumab", "etanercept", "infliximab"]),
    ("Common asks", ["apixaban", "empagliflozin", "dapagliflozin", "rivaroxaban"]),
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
        return "Yes"
    if v is False or v == "False" or v == 0:
        return "No"
    return "–"


def _page(title: str, body: str, depth: int, description: str = "") -> str:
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
<link rel="stylesheet" href="{up}assets/tracker.css">
</head>
<body>
<header class="top"><div class="wrap">
  <a class="brand" href="{up}index.html">Medicaid PDL tracker</a>
  <nav><a href="{up}index.html">Drugs</a><a href="{up}states/index.html">States</a><a href="{up}changes.html">Changes</a><a href="{DATASET_URL}">Data</a></nav>
</div></header>
<main class="wrap">
{body}
</main>
<footer class="foot"><div class="wrap">
  <p>Built from each state's published fee-for-service preferred drug list by <a href="{REPO_URL}">PDLwatch</a>.
  Managed-care plans may use their own formularies. Lists change between publications, and reading
  errors are possible: check the linked source page before relying on a row. Not medical, legal or
  reimbursement advice. Data: <a href="{DATASET_URL}">Hugging Face</a> (CC BY 4.0).</p>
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
        return "–"
    page = int(row.page) if pd.notna(row.page) else None
    href = f"{url}#page={page}" if page else url
    label = f"p. {page}" if page else "source"
    return f'<a href="{_e(href)}" rel="nofollow">{label}</a>'


def build(data: Path, out: Path) -> dict[str, Any]:
    cov = pd.read_csv(data / "coverage.csv", low_memory=False)
    changes = pd.read_csv(data / "changes.csv", low_memory=False)
    docs = pd.read_csv(data / "documents.csv", low_memory=False)
    states = pd.read_csv(data / "states.csv", low_memory=False)
    manifest = json.loads((data / "manifest.json").read_text())
    urls = {str(r.doc_id): str(r.source_url) for r in docs.itertuples() if pd.notna(r.source_url)}

    (out / "drugs").mkdir(parents=True, exist_ok=True)
    (out / "states").mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "assets" / "tracker.css").write_text(CSS)
    (out / "assets" / "search.js").write_text(SEARCH_JS)

    tracked = states[states["status"] == "tracked"]
    n_tracked = len(tracked)
    index_rows: list[dict[str, Any]] = []
    slugs: dict[str, str] = {}
    used: set[str] = set()

    for ingredient, g in cov.groupby("ingredient", sort=True):
        sl = slug(ingredient)
        if sl in used:  # two names that simplify to the same file name
            sl = f"{sl}-{hashlib.sha1(str(ingredient).encode()).hexdigest()[:6]}"
        used.add(sl)
        slugs[str(ingredient)] = sl
        brands = sorted({p for p in g["product"] if str(p) != str(ingredient)})
        by_state = g.sort_values(["state", "product"])
        n_states = by_state["state"].nunique()
        pref_states = by_state.loc[by_state["status"] == "preferred", "state"].nunique()
        pa_states = by_state.loc[by_state["pa"].astype(str) == "True", "state"].nunique()
        rows = "\n".join(
            f"<tr><td>{_e(r.state_name)}</td><td>{_e(r.product)}</td><td>{_status_chip(r.status)}</td>"
            f"<td>{_flag(r.pa)}</td><td>{_flag(r.st)}</td>"
            f"<td>{_e(r.ql_detail) if pd.notna(r.ql_detail) else _flag(r.ql)}</td>"
            f"<td>{_e(r.effective)}</td><td>{_source(r, urls)}</td></tr>"
            for r in by_state.itertuples()
        )
        title = str(ingredient)
        sub = f"Brands: {_e(', '.join(brands))}" if brands else "Generic only in these lists"
        body = f"""
<p class="crumb"><a href="../index.html">All drugs</a></p>
<h1 class="name">{_e(title)}</h1>
<p class="sub">{sub}</p>
<div class="stats">
  <div><b>{n_states}</b><span>of {n_tracked} tracked states list it</span></div>
  <div><b>{pref_states}</b><span>prefer at least one form</span></div>
  <div><b>{pa_states}</b><span>require prior authorization for at least one form</span></div>
</div>
<div class="tablewrap"><table>
<thead><tr><th>State</th><th>Product</th><th>Status</th><th>Prior auth</th><th>Step therapy</th><th>Quantity limit</th><th>List effective</th><th>Source</th></tr></thead>
<tbody>
{rows}
</tbody></table></div>
<p class="note">States not shown either don't list {_e(title)} or aren't tracked yet; see <a href="../states/index.html">States</a>.</p>
"""
        desc = f"{title}: Medicaid preferred drug list status in {n_states} states, with sources."
        (out / "drugs" / f"{sl}.html").write_text(_page(title, body, 1, desc))
        index_rows.append(
            {
                "i": str(ingredient),
                "b": brands,
                "s": n_states,
                "p": pref_states,
                "u": f"drugs/{sl}.html",
            }
        )

    # states
    st_rows = []
    for r in states.itertuples():
        d = docs[docs["state"] == r.state].sort_values("effective", ascending=False)
        c = cov[cov["state"] == r.state]
        doc_list = "".join(
            f'<li><a href="{_e(x.source_url)}" rel="nofollow">{_e(x.title)}</a> '
            f'<span class="muted">effective {_e(x.effective)} · {int(x.accepted)} rows read</span></li>'
            for x in d.itertuples()
            if pd.notna(x.source_url)
        )
        pref = c.loc[c["status"] == "preferred", "ingredient"].nunique()
        nonpref = c.loc[c["status"] == "non_preferred", "ingredient"].nunique()
        drugs = "".join(
            f'<li><a href="../drugs/{slugs.get(str(i), slug(i))}.html">{_e(i)}</a></li>'
            for i in sorted(c["ingredient"].dropna().unique())
        )
        body = f"""
<p class="crumb"><a href="index.html">All states</a></p>
<h1>{_e(r.state_name)}</h1>
<p class="sub">Status: {_e(r.status)}</p>
<div class="stats">
  <div><b>{c["ingredient"].nunique()}</b><span>ingredients with a status</span></div>
  <div><b>{pref}</b><span>preferred in at least one form</span></div>
  <div><b>{nonpref}</b><span>non-preferred in at least one form</span></div>
</div>
<h2>Source documents</h2>
<ul class="docs">{doc_list or '<li class="muted">None downloaded yet.</li>'}</ul>
<h2>Ingredients</h2>
<input class="filter" type="search" placeholder="Filter ingredients" data-filter="#druglist">
<ul class="cols" id="druglist">{drugs or '<li class="muted">No rows yet.</li>'}</ul>
<script src="../assets/search.js"></script>
"""
        (out / "states" / f"{r.state.lower()}.html").write_text(_page(r.state_name, body, 1))
        st_rows.append(
            f'<tr><td><a href="{r.state.lower()}.html">{_e(r.state_name)}</a></td>'
            f"<td>{_e(r.status)}</td><td>{_e(r.latest_effective)}</td><td>{int(r.drugs_with_status)}</td></tr>"
        )
    body = f"""
<h1>States</h1>
<p class="sub">{n_tracked} of 51 jurisdictions have drug data. A state without data isn't a state that covers nothing.</p>
<div class="tablewrap"><table>
<thead><tr><th>State</th><th>Status</th><th>Latest list</th><th>Products</th></tr></thead>
<tbody>{"".join(st_rows)}</tbody></table></div>
"""
    (out / "states" / "index.html").write_text(_page("States", body, 1))

    # changes: confirmed only, newest first
    ch = changes[changes["needs_review"].astype(str) != "True"].copy()
    ch = ch.sort_values(["effective", "state", "product"], ascending=[False, True, True]).head(1500)
    names = dict(STATES)
    ch_rows = "".join(
        f"<tr><td>{_e(r.effective)}</td><td>{_e(names.get(r.state, r.state))}</td>"
        f"<td>{_e(r.product)}</td><td>{_e(CHANGE_LABEL.get(r.change, r.change))}</td>"
        f"<td>{_e(STATUS_LABEL.get(str(r.before), r.before)) or '–'} → "
        f"{_e(STATUS_LABEL.get(str(r.after), r.after)) or '–'}</td></tr>"
        for r in ch.itertuples()
    )
    body = f"""
<h1>Changes</h1>
<p class="sub">Differences between consecutive versions of each state's list, confirmed by the parser.
"Not found in the newer list" can be a real removal or a row the parser missed: check both sources.</p>
<input class="filter" type="search" placeholder="Filter by state or drug" data-filter="#changes tbody">
<div class="tablewrap"><table id="changes">
<thead><tr><th>Effective</th><th>State</th><th>Product</th><th>Change</th><th>Before → after</th></tr></thead>
<tbody>{ch_rows}</tbody></table></div>
<script src="assets/search.js"></script>
"""
    (out / "changes.html").write_text(_page("Changes", body, 0))

    # index
    (out / "assets" / "index.json").write_text(json.dumps(index_rows, separators=(",", ":")))
    by_name = {r["i"]: r for r in index_rows}
    featured = ""
    for label, items in FEATURED:
        cards = "".join(
            f'<a class="card" href="{by_name[i]["u"]}"><b>{_e(i)}</b>'
            f"<span>{_e(', '.join(by_name[i]['b'][:3]))}</span>"
            f'<span class="muted">{by_name[i]["s"]} states · preferred in {by_name[i]["p"]}</span></a>'
            for i in items
            if i in by_name
        )
        if cards:
            featured += f'<h2>{_e(label)}</h2><div class="cards">{cards}</div>'
    c = manifest.get("counts", {})
    body = f"""
<h1>Which states prefer which drugs</h1>
<p class="sub">Medicaid preferred drug lists from {n_tracked} states, read from each state's own published list.
Every row links to the page it came from.</p>
<input id="q" class="search" type="search" placeholder="Search a drug or brand, e.g. Zepbound" autocomplete="off">
<ul id="results" class="results"></ul>
{featured}
<h2>About the data</h2>
<p>{c.get("coverage_rows", 0):,} state-and-drug rows, {c.get("products", 0):,} products,
{c.get("changes", 0):,} recorded changes, from {c.get("documents", 0)} source documents. Data as of
{_e(str(manifest.get("generated_at", ""))[:10])}. Download it from <a href="{DATASET_URL}">Hugging Face</a>.</p>
<script src="assets/search.js"></script>
"""
    (out / "index.html").write_text(_page("Which states prefer which drugs", body, 0))
    return {"ingredients": len(index_rows), "states": len(states), "changes": len(ch)}


CSS = """:root{--ink:#14181f;--body:#3d4450;--muted:#6b7280;--line:#e4e7ec;--panel:#f6f7f9;--accent:#0b6e6e;
--pref:#e6f4ea;--pref-ink:#1e6b34;--np:#fdf1e3;--np-ink:#8a4b08;--nc:#fbe9e9;--nc-ink:#8c2727}
*{box-sizing:border-box}body{margin:0;font:16px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--body);background:#fff}
a{color:var(--accent)}h1,h2{color:var(--ink);font-weight:600;line-height:1.2}h1{font-size:34px;margin:32px 0 8px}h2{font-size:20px;margin:36px 0 12px}
.wrap{width:min(1100px,100% - 32px);margin:0 auto}.top{border-bottom:1px solid var(--line)}
.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;height:60px}
.brand{font-weight:600;color:var(--ink);text-decoration:none}.top nav{display:flex;gap:18px}.top nav a{color:var(--body);text-decoration:none;font-size:15px}
.sub{color:var(--muted);margin:0 0 24px;max-width:44rem}.crumb{margin:24px 0 0;font-size:14px}.muted{color:var(--muted)}
.search,.filter{width:100%;max-width:560px;height:46px;padding:0 14px;border:1px solid #cfd4dc;border-radius:10px;font:inherit}
.filter{height:38px;max-width:360px;margin:4px 0 12px}
.results{list-style:none;padding:0;margin:8px 0 0;max-width:560px}.results li a{display:block;padding:8px 12px;border-bottom:1px solid var(--line);text-decoration:none}
.results li span{color:var(--muted);font-size:14px;margin-left:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
.card{display:flex;flex-direction:column;gap:2px;padding:14px 16px;border:1px solid var(--line);border-radius:12px;text-decoration:none;color:var(--body)}
.card b{color:var(--ink);text-transform:capitalize}.card:hover{background:var(--panel)}
.stats{display:flex;flex-wrap:wrap;gap:12px;margin:0 0 20px}.stats div{padding:12px 16px;background:var(--panel);border-radius:10px;min-width:170px}
.stats b{display:block;font-size:24px;color:var(--ink);font-variant-numeric:tabular-nums}.stats span{font-size:14px;color:var(--muted)}
.tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px}table{border-collapse:collapse;width:100%;font-size:15px}
th{text-align:left;font-weight:600;color:var(--ink);background:var(--panel);padding:10px 12px;white-space:nowrap}
td{padding:9px 12px;border-top:1px solid var(--line);vertical-align:top}td:nth-child(7),#changes td:first-child{white-space:nowrap;font-variant-numeric:tabular-nums}
h1.name::first-letter{text-transform:uppercase}
.chip{display:inline-block;padding:1px 8px;border-radius:6px;font-size:13px;font-weight:500;white-space:nowrap}
.chip.preferred{background:var(--pref);color:var(--pref-ink)}.chip.non-preferred{background:var(--np);color:var(--np-ink)}.chip.not-covered{background:var(--nc);color:var(--nc-ink)}
.docs{padding-left:18px}.cols{columns:3 220px;padding-left:18px;font-size:15px}.note{font-size:14px;color:var(--muted)}
.foot{margin-top:56px;border-top:1px solid var(--line);font-size:14px;color:var(--muted)}.foot p{max-width:52rem;margin:20px 0 32px}
@media(max-width:600px){h1{font-size:28px}.top nav{gap:12px}.top nav a{font-size:14px}.brand{font-size:15px}
.stats div{min-width:0;flex:1 1 30%;padding:10px 12px}.stats b{font-size:20px}.stats span{font-size:13px}}
"""

SEARCH_JS = """(function(){
  var q=document.getElementById('q');
  if(q){var out=document.getElementById('results'),data=null;
    fetch('assets/index.json').then(function(r){return r.json()}).then(function(d){data=d;if(q.value)run()});
    function run(){var t=q.value.trim().toLowerCase();out.innerHTML='';if(!t||!data)return;
      var hits=data.filter(function(r){return r.i.toLowerCase().indexOf(t)>=0||r.b.some(function(b){return b.toLowerCase().indexOf(t)>=0})})
        .sort(function(a,b){return b.s-a.s}).slice(0,25);
      hits.forEach(function(r){var li=document.createElement('li'),a=document.createElement('a');a.href=r.u;a.textContent=r.i;
        var s=document.createElement('span');s.textContent=(r.b.length?r.b.slice(0,3).join(', ')+' · ':'')+r.s+' states';a.appendChild(s);li.appendChild(a);out.appendChild(li)});
      if(!hits.length){out.innerHTML='<li class="muted" style="padding:8px 12px">No match in the tracked states.</li>'}}
    q.addEventListener('input',run);}
  document.querySelectorAll('[data-filter]').forEach(function(f){var box=document.querySelector(f.getAttribute('data-filter'));
    f.addEventListener('input',function(){var t=f.value.trim().toLowerCase();
      Array.prototype.forEach.call(box.children,function(el){el.style.display=!t||el.textContent.toLowerCase().indexOf(t)>=0?'':'none'})})});
})();
"""
