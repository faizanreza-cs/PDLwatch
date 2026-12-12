import json

import pandas as pd

from pdlwatch.config import get_settings
from pdlwatch.publish import build


def test_publish_writes_dataset(built, tmp_path):
    sources = tmp_path / "sources.yaml"
    sources.write_text("- state: ZZ\n  title: x\n  url: https://example.org/x.pdf\n")
    out = tmp_path / "release"
    m = build(out, get_settings(), sources=sources, run_url="https://example.org/run/1")

    for name in ("coverage", "changes", "history", "documents", "states"):
        assert (out / f"{name}.csv").exists() and (out / f"{name}.parquet").exists()
        assert f"{name}.csv" in m["files"]

    coverage = pd.read_csv(out / "coverage.csv")
    assert len(coverage) == m["counts"]["coverage_rows"] > 0
    assert {"state", "product", "status", "pa", "doc_id", "page"} <= set(coverage.columns)

    states = pd.read_csv(out / "states.csv")
    assert len(states) == 51  # all 50 states and DC, tracked or not
    tracked = set(states.loc[states["status"] == "tracked", "state"])
    assert tracked == set(m["states_tracked"])
    assert set(coverage["state"].unique()) == tracked  # tracked means it has rows
    unread = set(states.loc[states["status"] == "downloaded, not yet readable", "state"])
    assert unread == set(m["states_downloaded_not_readable"]) and not unread & tracked
    assert (states.loc[~states["state"].isin(tracked), "drugs_with_status"] == 0).all()

    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["run"] == "https://example.org/run/1"
    card = (out / "README.md").read_text()
    assert card.startswith("---\nlicense: cc-by-4.0")
    assert "not tracked yet" in card and f"{len(tracked)} of 51" in card


def test_tracker_pages_from_the_dataset(built, tmp_path):
    from pdlwatch.tracker import build as build_tracker
    from pdlwatch.tracker import slug

    sources = tmp_path / "sources.yaml"
    sources.write_text("- state: ZZ\n  title: x\n  url: https://example.org/x.pdf\n")
    data, out = tmp_path / "release", tmp_path / "tracker"
    build(data, get_settings(), sources=sources)
    res = build_tracker(data, out)

    coverage = pd.read_csv(data / "coverage.csv", low_memory=False)
    ingredients = coverage["ingredient"].dropna().unique()
    assert res["ingredients"] == len(ingredients) == len(list((out / "drugs").glob("*.html")))
    assert (out / "index.html").exists() and (out / "changes.html").exists()
    assert len(list((out / "states").glob("*.html"))) == 52  # 51 jurisdictions and an index
    index = json.loads((out / "assets" / "index.json").read_text())
    assert {r["i"] for r in index} == set(ingredients)
    page = (out / index[0]["u"]).read_text()
    assert "<table>" in page and "Not medical" in page and "generated" not in page.lower()
    assert len(slug("x" * 300)) <= 80 and slug("Insulin Glargine") == "insulin-glargine"
