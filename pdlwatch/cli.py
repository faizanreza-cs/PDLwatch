"""Command line: ``pdlwatch corpus | build | extract | drug | state | changes | review | query |
sql | ask | charts | export-powerbi | load | sync | audit | inspect | rxnorm | alerts``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pdlwatch.config import get_settings


def _print_table(rows: list[dict]) -> None:
    import pandas as pd

    with pd.option_context("display.width", 180, "display.max_columns", 20,
                           "display.max_colwidth", 60):  # fmt: skip
        print(pd.DataFrame(rows).to_string(index=False, na_rep=""))


def _summary(res: dict[str, Any]) -> str:
    out: dict[str, Any] = {"data": res["data"], "speed": res["speed"],
                           "extractor": res.get("extractor")}  # fmt: skip
    if "extraction" in res:
        keep = ("documents", "row_recall", "row_precision", "rows_fully_correct",
                "accepted_share", "accepted_error_rate")  # fmt: skip
        out["test_split"] = {g: {k: m[k] for k in keep}
                             for g, m in res["extraction"]["test"].items()}  # fmt: skip
        out["changes"] = {k: v for k, v in res["changes"].items() if k != "by_type"}
    return json.dumps(out, indent=2)


def _llm(enabled: bool) -> Any:
    if not enabled:
        return None
    from pdlwatch.agent.provider import get_provider
    from pdlwatch.extract.llm import LLMExtractor

    return LLMExtractor(get_provider())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pdlwatch", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("corpus", help="generate the synthetic PDLs and their truth")
    c.add_argument("--out", type=Path, default=Path("data/corpus"))
    c.add_argument("--seed", type=int, default=7)
    b = sub.add_parser("build", help="extract the synthetic corpus, score it, write the warehouse")
    b.add_argument("--llm", action="store_true", help="read prose with the LLM (needs a key)")
    b.add_argument("--workers", type=int, default=4)
    bm = sub.add_parser("benchmark", help="extraction speed on this machine (the synthetic "
                        "corpus, or --folder of PDFs)")  # fmt: skip
    bm.add_argument("--folder", type=Path, help="PDFs to read instead of the synthetic corpus")
    bm.add_argument("--workers", default="1,4", help="worker counts to time, e.g. 1,4")
    bm.add_argument("--out", type=Path, help="also write the numbers as JSON")
    e = sub.add_parser("extract", help="extract one PDF (rows to CSV) or a folder (warehouse)")
    e.add_argument("path", type=Path)
    e.add_argument("--state", help="two-letter code, when the PDF doesn't name its state")
    e.add_argument("--out", type=Path, help="CSV for a single PDF's rows")
    e.add_argument("--llm", action="store_true")
    d = sub.add_parser("drug", help="a drug's status in every state")
    d.add_argument("name")
    d.add_argument("--as-of", help="the status in force on this date (YYYY-MM-DD)")
    st = sub.add_parser("state", help="a state's PDL, optionally one class")
    st.add_argument("state")
    st.add_argument("--class", dest="drug_class")
    ch = sub.add_parser("changes", help="changes between PDL versions")
    ch.add_argument("--state")
    ch.add_argument("--drug")
    rv = sub.add_parser("review", help="rows waiting for review (CSV with --out); record "
                        "decisions made on one with --apply")  # fmt: skip
    rv.add_argument("--state")
    rv.add_argument("--out", type=Path, help="write the queue as a CSV with decision columns")
    rv.add_argument("--apply", type=Path, help="a review CSV with decisions filled in")
    rv.add_argument("--reviewer", help="who made the decisions (with --apply)")
    q = sub.add_parser("query", help="run a saved query (no name: list them)")
    q.add_argument("name", nargs="?")
    s = sub.add_parser("sql", help="run a guarded read-only Snowflake SQL query")
    s.add_argument("sql")
    a = sub.add_parser("ask", help="ask the Access Copilot a question")
    a.add_argument("question")
    a.add_argument("--provider", default=None, help="anthropic | openai | azure | mock")
    ch2 = sub.add_parser("charts", help="render the README charts")
    ch2.add_argument("--out", default="docs/img")
    ep = sub.add_parser("export-powerbi", help="write the Power BI star schema as CSV files")
    ep.add_argument("--out", default="powerbi/data")
    sub.add_parser("load", help="copy the tables to Snowflake (SNOWFLAKE_* variables)")
    au = sub.add_parser("audit", help="print sampled rows beside their source line to check")
    au.add_argument("-n", type=int, default=40)
    au.add_argument("--seed", type=int, default=1)
    au.add_argument("--state")
    au.add_argument("--pdfs", help="folder of the PDFs (default: the synthetic corpus)")
    al = sub.add_parser("alerts", help="changes a watchlist covers, rated; --send posts them once")
    al.add_argument("--watchlist", type=Path, required=True)
    al.add_argument("--all", action="store_true", help="include changes already sent")
    al.add_argument("--send", action="store_true",
                    help="post to PDLWATCH_ALERT_WEBHOOK and remember what was sent")  # fmt: skip
    rx = sub.add_parser("rxnorm", help="build the RxNorm name lexicon (NLM's free monthly release)")
    rx.add_argument("--out", type=Path, default=Path("data/real/cache/rxnorm.json"))
    rx.add_argument("--zip", type=Path, help="a release zip already downloaded")
    ins = sub.add_parser("inspect", help="show how the parser reads pages of a PDF")
    ins.add_argument("pdf", type=Path)
    ins.add_argument("--pages", required=True, help="comma-separated page numbers, e.g. 3,52")
    ins.add_argument("--width", type=int, default=48, help="characters shown per phrase")
    pub = sub.add_parser("publish", help="write the real-data warehouse as an open dataset")
    pub.add_argument("--out", type=Path, default=Path("data/release"))
    pub.add_argument("--sources", type=Path, default=Path("sources/medicaid_pdls.yaml"))
    pub.add_argument("--run-url", help="link to the run that built it, for the manifest")
    trk = sub.add_parser(
        "tracker", help="build the coverage tracker pages from a published dataset"
    )
    trk.add_argument("--data", type=Path, default=Path("data/release"))
    trk.add_argument("--out", type=Path, default=Path("data/tracker"))
    f = sub.add_parser("sync", help="download new state PDL versions and extract them")
    f.add_argument("--sources", type=Path, default=Path("sources/medicaid_pdls.yaml"))
    f.add_argument("--out", type=Path, default=Path("data/real"))
    f.add_argument("--states", help="comma-separated codes to fetch (default: all)")
    f.add_argument("--llm", action="store_true")
    args = p.parse_args(argv)

    if args.cmd == "corpus":
        from pdlwatch.synth.corpus import build as build_corpus

        truth = build_corpus(args.out, args.seed)
        n = len(truth["documents"])
        print(f"wrote {n} PDFs to {args.out / 'pdfs'} and their truth to {args.out / 'truth.json'}")
        return 0
    if args.cmd == "build":
        from pdlwatch.pipeline import build

        res = build(llm=_llm(args.llm), workers=args.workers)
        print(_summary(res))
        print(f"wrote {get_settings().db_path} and results.json")
        return 0
    if args.cmd == "benchmark":
        return _benchmark(args.folder, args.workers, args.out)
    if args.cmd == "extract":
        return _extract(args)
    if args.cmd == "tracker":
        from pdlwatch.tracker import build as build_tracker

        print(json.dumps(build_tracker(args.data, args.out)))
        return 0

    if args.cmd == "publish":
        from pdlwatch.publish import build as publish

        m = publish(args.out, sources=args.sources, run_url=args.run_url)
        print(json.dumps({k: m[k] for k in ("states_tracked", "counts")}, indent=1))
        print(f"wrote the dataset to {args.out}")
        return 0

    if args.cmd == "sync":
        from pdlwatch.realdata import fetch_and_build

        states = [x.strip().upper() for x in args.states.split(",")] if args.states else None
        res = fetch_and_build(args.sources, args.out, states, llm=_llm(args.llm))
        print(_summary(res))
        return 0

    if args.cmd == "alerts":
        from pdlwatch import alerts
        from pdlwatch.warehouse import get_warehouse

        wl = alerts.Watchlist.load(args.watchlist)
        wh = get_warehouse()
        found = alerts.match(wh.query("SELECT * FROM changes"),
                             wh.query("SELECT product, ingredient FROM products"), wl)  # fmt: skip
        ledger = alerts.ledger_path(get_settings().db_path)
        if not args.all:
            found = found[~found["key"].isin(alerts.sent_keys(ledger, wl.name))]
        text = alerts.digest(found, wl)
        print(text)
        if args.send:
            sure = found[found["confirmed"]]
            if len(sure) and alerts.send(text):
                alerts.record(ledger, wl.name, sure)
                print(f"sent {len(sure)} alerts")
            elif len(sure):
                print("PDLWATCH_ALERT_WEBHOOK is not set: nothing sent")
        return 0
    if args.cmd == "rxnorm":
        from collections import Counter

        from pdlwatch import rxnorm

        lex = rxnorm.build(args.zip or rxnorm.download(args.out.parent / "rxnorm"))
        rxnorm.save(lex, args.out)
        kinds = Counter(v["kind"] for v in lex["names"].values())
        print(
            f"{len(lex['names'])} names from {lex['source']} ({kinds['brand']} brands, "
            f"{kinds['generic']} ingredients) -> {args.out}; set PDLWATCH_RXNORM to use them"
        )
        return 0
    if args.cmd == "inspect":
        from pdlwatch.audit import inspect

        pages = [int(x) for x in args.pages.split(",") if x.strip().isdigit()]
        print("\n".join(inspect(str(args.pdf), pages, args.width)))
        return 0
    if args.cmd == "audit":
        from pdlwatch.audit import report

        for i, r in enumerate(report(args.n, args.seed, args.state, args.pdfs), 1):
            flags = ", ".join(f"{k}={int(r[k]) if k == 'tier' else r[k]}"
                              for k in ("tier", "pa", "ql") if _given(r[k]))  # fmt: skip
            print(f"[{i}] {r['doc']} p.{r['page']} {r['method']}: {r['drug']} -> {r['status']}"
                  f" ({flags})\n    header: {r['header']}\n    line:   {r['line']}")  # fmt: skip
        return 0

    from pdlwatch.agent import tools

    if args.cmd == "drug":
        out, err = tools.execute("drug_access", {"drug": args.name, "as_of": args.as_of})
    elif args.cmd == "state":
        out, err = tools.execute("state_formulary", {"state": args.state,
                                                     "drug_class": args.drug_class})  # fmt: skip
    elif args.cmd == "changes":
        out, err = tools.execute("pdl_changes", {"state": args.state, "drug": args.drug})
    elif args.cmd == "review":
        if args.apply:
            return _apply_review(args.apply, args.reviewer)
        if args.out:
            return _review_csv(args.state, args.out)
        out, err = tools.execute("review_queue", {"state": args.state, "limit": 50})
    elif args.cmd == "query":
        out, err = tools.execute(
            "run_saved_query" if args.name else "list_saved_queries",
            {"name": args.name} if args.name else {},
        )
    elif args.cmd == "sql":
        out, err = tools.execute("run_sql", {"sql": args.sql})
    elif args.cmd == "ask":
        from pdlwatch.agent.core import Agent
        from pdlwatch.agent.provider import get_provider

        reply = Agent(get_provider(args.provider)).ask(args.question)
        print(reply.answer)
        print(f"\n[{reply.provider} | tools: {', '.join(reply.tools_used) or 'none'} | "
              f"{reply.latency_ms} ms]")  # fmt: skip
        return 0
    elif args.cmd == "charts":
        try:
            from pdlwatch.charts import render
        except ImportError:
            print("charts need matplotlib: pip install 'pdlwatch[charts]'")
            return 1
        for path in render(args.out):
            print(f"wrote {path}")
        return 0
    elif args.cmd == "export-powerbi":
        from pdlwatch.powerbi import export

        for path in export(args.out):
            print(f"wrote {path}")
        return 0
    else:  # load
        from pdlwatch.warehouse import TABLES, DuckDBWarehouse, SnowflakeWarehouse

        local, remote = DuckDBWarehouse(get_settings().db_path), SnowflakeWarehouse()
        for t in TABLES:
            n = remote.write(t, local.query(f"SELECT * FROM {t}"))
            print(f"{t}: {n:,} rows")
        return 0

    payload = json.loads(out)
    if err:
        print(payload["error"], file=sys.stderr)
        return 1
    _print_table(payload["rows"])
    if payload.get("note"):
        print(f"\n{payload['note']}")
    return 0


def _given(v: Any) -> bool:
    import pandas as pd

    return v is not None and not (isinstance(v, float) and pd.isna(v)) and v is not pd.NA


def _extract(args: argparse.Namespace) -> int:
    from pdlwatch.extract.document import extract_document

    if args.path.is_dir():
        from pdlwatch.pipeline import run_folder

        res = run_folder(args.path, llm=_llm(args.llm), source=str(args.path))
        print(_summary(res))
        return 0
    doc = extract_document(args.path, state=args.state, llm=_llm(args.llm))
    print(json.dumps(doc.summary(), indent=2))
    if args.out:
        import pandas as pd

        args.out.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([r.to_dict() for r in doc.rows]).to_csv(args.out, index=False)
        print(f"wrote {len(doc.rows)} rows to {args.out}")
    return 0


def _benchmark(folder: Path | None, workers: str, out: Path | None) -> int:
    from pdlwatch import benchmark
    from pdlwatch.config import corpus_path
    from pdlwatch.synth.corpus import build as build_corpus

    if folder is None:
        corpus = corpus_path(get_settings().db_path)
        if not (corpus / "truth.json").exists():
            build_corpus(corpus)
        folder = corpus / "pdfs"
    counts = tuple(int(w) for w in workers.split(",") if w.strip().isdigit() and int(w) > 0)
    res = benchmark.run(benchmark.jobs_for(folder), counts or (1,))
    print(benchmark.report(res))
    if out:
        out.write_text(json.dumps(res, indent=1))
    return 0


def _review_csv(state: str | None, out: Path) -> int:
    """The review queue as a CSV a reviewer can work through (source page and text included),
    with empty decision columns to fill in."""
    from pdlwatch import review
    from pdlwatch.agent.tools import resolve_state
    from pdlwatch.warehouse import get_warehouse

    where = f"WHERE state = '{resolve_state(state)}'" if state else ""
    df = get_warehouse().query(f"SELECT * FROM review_queue {where} ORDER BY doc_id, page")
    print(f"wrote {review.to_csv(df, out)} rows to {out}; fill in the decision columns and run "
          f"pdlwatch review --apply {out} --reviewer YOUR_NAME")  # fmt: skip
    return 0


def _apply_review(path: Path, reviewer: str | None) -> int:
    """Record the decisions filled in on a review CSV; they apply from the next build or sync."""
    from pdlwatch import review
    from pdlwatch.config import get_settings

    if not reviewer:
        print("name the reviewer: --reviewer NAME", file=sys.stderr)
        return 2
    decisions, errors = review.read_csv(path)
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        print(f"nothing recorded: fix the {len(errors)} line(s) above and apply again",
              file=sys.stderr)  # fmt: skip
        return 1
    log = review.decisions_path(get_settings().db_path)
    n = review.record(log, decisions, reviewer)
    print(f"recorded {n} decision(s) in {log}; the next build or sync applies them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
