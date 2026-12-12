"""Publish the real-data warehouse as an open dataset: CSV and Parquet files, a per-state
coverage table and a dataset card, ready to upload to Hugging Face or attach to a release.

    pdlwatch publish --out data/release

Every row keeps the document and page it came from, every state lists the documents behind it
with their source address and effective date, and states with no current list are listed as
such, so nobody mistakes a gap in coverage for a state that covers nothing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

from pdlwatch.config import Settings, get_settings
from pdlwatch.synth.states import STATES
from pdlwatch.warehouse import DuckDBWarehouse

LEDGER = "ledger.jsonl"
DATASET = "faizanreza01/medicaid-pdl-coverage"

COVERAGE_SQL = """
SELECT a.state, a.state_name, a.drug_class, a.product, a.ingredient, a.kind, a.rxcui,
       a.status, a.tier, a.pa, a.st, a.ql, a.ql_detail, a.bvg, a.effective,
       a.doc_id, a.page, a.confidence, a.reviewed
FROM drug_access a
ORDER BY a.drug_class, a.product, a.state
"""
CHANGES_SQL = """
SELECT state, product, drug_class, change, before, after, from_doc, to_doc, effective,
       confidence, needs_review
FROM changes
ORDER BY effective DESC, state, product
"""
HISTORY_SQL = """
SELECT state, product, drug_class, status, tier, pa, st, ql, ql_detail, valid_from, valid_to,
       confirmed, doc_id, page
FROM drug_access_history
ORDER BY state, product, valid_from
"""
DOCS_SQL = """
SELECT doc_id, state, title, doc_type, effective, effective_from, first_seen, pages, rows,
       accepted, review, file
FROM documents
ORDER BY state, effective
"""


def _urls(ledger: Path) -> dict[str, dict[str, str]]:
    """File name to the address it was downloaded from and the title it was listed under."""
    out: dict[str, dict[str, str]] = {}
    if not ledger.exists():
        return out
    for line in ledger.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("file") and e.get("url"):
            out[Path(e["file"]).name] = {"url": e["url"], "listed_as": e.get("title", "")}
    return out


def _write(df: pd.DataFrame, out: Path, name: str) -> list[Path]:
    csv, parquet = out / f"{name}.csv", out / f"{name}.parquet"
    df.to_csv(csv, index=False)
    df.to_parquet(parquet, index=False)
    return [csv, parquet]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    out: Path,
    settings: Settings | None = None,
    sources: Path = Path("sources/medicaid_pdls.yaml"),
    run_url: str | None = None,
) -> dict[str, Any]:
    import yaml

    s = settings or get_settings()
    wh = DuckDBWarehouse(s.db_path)
    out.mkdir(parents=True, exist_ok=True)

    coverage = wh.query(COVERAGE_SQL)
    changes = wh.query(CHANGES_SQL)
    history = wh.query(HISTORY_SQL)
    docs = wh.query(DOCS_SQL)
    urls = _urls(Path(s.db_path).with_name(LEDGER))
    docs["source_url"] = docs["file"].map(lambda f: urls.get(str(f), {}).get("url"))
    docs = docs.drop(columns=["file"])

    listed = {e["state"] for e in yaml.safe_load(sources.read_text()) if e.get("state")}
    states = []
    for code, name in STATES.items():
        d = docs[docs["state"] == code]
        c = coverage[coverage["state"] == code]
        if not c.empty:
            status = "tracked"
        elif not d.empty:  # its list downloads, but no row is confirmed yet (a layout the
            status = "downloaded, not yet readable"  # parser can't read, or all in review)
        elif code in listed:
            status = "listed, not downloaded"
        else:
            status = "not tracked yet"
        states.append(
            {
                "state": code,
                "state_name": name,
                "status": status,
                "documents": len(d),
                "latest_effective": str(d["effective"].dropna().max()) if not d.empty else None,
                "drugs_with_status": int(c["product"].nunique()) if not c.empty else 0,
            }
        )
    states_df = pd.DataFrame(states)

    files: list[Path] = []
    files += _write(coverage, out, "coverage")
    files += _write(changes, out, "changes")
    files += _write(history, out, "history")
    files += _write(docs, out, "documents")
    files += _write(states_df, out, "states")

    tracked = states_df[states_df["status"] == "tracked"]
    manifest = {
        "dataset": DATASET,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "run": run_url,
        "states_tracked": tracked["state"].tolist(),
        "states_downloaded_not_readable": states_df.loc[
            states_df["status"] == "downloaded, not yet readable", "state"
        ].tolist(),
        "states_listed_not_downloaded": states_df.loc[
            states_df["status"] == "listed, not downloaded", "state"
        ].tolist(),
        "counts": {
            "coverage_rows": len(coverage),
            "products": int(coverage["product"].nunique()) if len(coverage) else 0,
            "changes": len(changes),
            "history_rows": len(history),
            "documents": len(docs),
        },
        "files": {p.name: _sha256(p) for p in files},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (out / "README.md").write_text(card(manifest, states_df))
    return manifest


def card(m: dict[str, Any], states: pd.DataFrame) -> str:
    """The Hugging Face dataset card."""
    tracked = states[states["status"] == "tracked"]
    rows = "\n".join(
        f"| {r.state_name} | {r.latest_effective or ''} | {r.documents} | {r.drugs_with_status} |"
        for r in tracked.itertuples()
    )
    c = m["counts"]
    day = m["generated_at"][:10]
    return f"""---
license: cc-by-4.0
pretty_name: US Medicaid preferred drug list coverage
language:
- en
tags:
- medicaid
- pharmacy
- formulary
- preferred-drug-list
- health-policy
size_categories:
- 10K<n<100K
configs:
- config_name: coverage
  data_files: coverage.csv
  default: true
- config_name: changes
  data_files: changes.csv
- config_name: history
  data_files: history.csv
- config_name: documents
  data_files: documents.csv
- config_name: states
  data_files: states.csv
---

# US Medicaid preferred drug list coverage

Which drugs each state Medicaid program prefers, requires prior authorization for, or lists as
non-preferred, extracted from the states' own published preferred drug lists (PDLs). Updated
daily by [PDLwatch](https://github.com/faizanreza-cs/PDLwatch). Last updated {day}.

**Coverage today:** {len(tracked)} of 51 jurisdictions (50 states and DC), {c["products"]:,}
products, {c["coverage_rows"]:,} state-product rows, {c["changes"]:,} recorded changes. States
not in the table below have no data yet (see `states` for why: not tracked yet, listed but not
downloaded, or downloaded but not yet readable). A missing state means no data, not "not covered".

## Files

| File | One row per |
|---|---|
| `coverage` | state and product: current status, tier, prior authorization (PA), step \
therapy (ST), quantity limit (QL), brand-over-generic, effective date, and the document and \
page it was read from |
| `changes` | a change in a product's status between two versions of a state's list |
| `history` | each period a status held, with `valid_from` and `valid_to` |
| `documents` | each source PDF: state, title, effective date, pages, rows read, and its \
public address |
| `states` | all 51 jurisdictions and whether they are tracked |

Each file comes as CSV and Parquet. `manifest.json` has the counts and file checksums.

```python
from datasets import load_dataset
coverage = load_dataset("{m["dataset"]}", "coverage", split="train")
```

## States tracked

| State | Latest list effective | Documents | Products with a status |
|---|---|---|---|
{rows}

## How it is made, and its limits

PDLwatch downloads each state's public PDL, reads its tables and lists with rules (and OCR for
scanned pages), and matches drug names to RxNorm. Every row keeps `doc_id` and `page`, so you can
check it against the source PDF in `documents`. Rows the parser was unsure of go to a review
queue and are not in `coverage` until confirmed; `confidence` shows how sure it was.

- This reflects each state's published fee-for-service PDL. Managed-care plans in the same state
  may use their own formularies.
- A state's list can change between publications; `effective` is the date the list states.
- Extraction errors are possible. Check the source page before relying on a row, and report
  errors at https://github.com/faizanreza-cs/PDLwatch/issues.
- Not medical, legal or reimbursement advice.

## Licence and citation

The extracted data is released under CC BY 4.0. The source PDLs are public documents of their
state agencies. Please cite as: Faizan Reza, *US Medicaid preferred drug list coverage*
(PDLwatch), {day[:4]}, https://huggingface.co/datasets/{m["dataset"]}.
"""
