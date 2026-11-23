#!/usr/bin/env python3
"""Acceptance check for LO.BENCH1: the locked suite, the scored TSV, the summary, the precomputed views, and the in-site component.

Run as `python3 -I tools/check_lo_bench1.py` from the repo root (stdlib only).
"""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODALITIES = ("riboseq", "scrna", "spatial", "proteomics", "perturbation")
UA = "locus-benchmark/1.0"


def fail(what: str) -> None:
    print(f"LO.BENCH1 check FAILED: {what}")
    sys.exit(1)


def precompute_dir() -> Path:
    db = Path(os.environ.get("OMICS_DB") or Path.home() / "fast" / "locus" / "data" / "omics.db")
    return db.parent / "lo_bench1" / "precompute"


def main() -> None:
    # 1. The locked suite, hashed before scoring.
    suite_path = REPO / "specs" / "LO.BENCH1_queries.json"
    lock_path = REPO / "specs" / "LO.BENCH1_queries.sha256"
    if not suite_path.exists() or not lock_path.exists():
        fail("specs/LO.BENCH1_queries.json or its hash is missing")
    raw = suite_path.read_bytes()
    locked = lock_path.read_text().split()[0]
    if not re.fullmatch(r"[0-9a-f]{64}", locked) or hashlib.sha256(raw).hexdigest() != locked:
        fail("the locked suite no longer matches its recorded sha256")
    suite = json.loads(raw)
    queries = suite["queries"]
    if len(queries) != 30:
        fail(f"expected 30 queries, found {len(queries)}")
    if any(q["modality"] not in MODALITIES or not q.get("question") or not q.get("gold") for q in queries):
        fail("every query needs a modality, a question and gold labels")
    per = {m: sum(1 for q in queries if q["modality"] == m) for m in MODALITIES}
    if any(n != 6 for n in per.values()):
        fail(f"expected 6 queries per modality, got {per}")
    for q in queries:
        for g in q["gold"]:
            if not re.fullmatch(r"[A-Z]+-?[0-9]+", g["accession"]) or g["fit"] not in ("strong", "partial"):
                fail(f"bad gold label in {q['id']}: {g}")

    # 2. The scored head-to-head table: one row per system per query.
    tsv = REPO / "results" / "lo_bench1_vs_omicsdi.tsv"
    if not tsv.exists():
        fail("results/lo_bench1_vs_omicsdi.tsv is missing")
    lines = tsv.read_text().rstrip("\n").split("\n")
    if len(lines) != 61:
        fail(f"expected 61 lines (header + 30 queries x 2 systems), found {len(lines)}")
    header = lines[0].split("\t")
    if header != ["query_id", "modality", "system", "n_returned", "recall_at_10", "mrr", "first_gold_rank", "gold_covered", "gold_total", "metadata_completeness", "fit_accuracy", "wall_seconds"]:
        fail(f"unexpected TSV header: {header}")
    seen = set()
    for line in lines[1:]:
        cells = line.split("\t")
        if len(cells) != 12:
            fail(f"row has {len(cells)} cells: {line[:80]}")
        qid, modality, system, n_ret, recall, mrr, fg, covered, total, completeness, fit, wall = cells
        seen.add((qid, system))
        if modality not in MODALITIES or system not in ("locus", "omicsdi"):
            fail(f"bad modality/system in row {qid}: {modality} {system}")
        for name, value in (("n_returned", n_ret), ("gold_covered", covered), ("gold_total", total)):
            if not value.isdigit():
                fail(f"{name} is not a count in {qid}/{system}: {value!r}")
        for name, value in (("recall_at_10", recall), ("mrr", mrr), ("metadata_completeness", completeness)):
            v = float(value)
            if not 0.0 <= v <= 1.0:
                fail(f"{name} out of range in {qid}/{system}: {value}")
        if system == "omicsdi":
            if fit != "n/a":
                fail(f"OmicsDI makes no fit judgement; fit_accuracy must be n/a, got {fit!r}")
        else:
            v = float(fit)
            if not 0.0 <= v <= 1.0:
                fail(f"locus fit_accuracy out of range in {qid}: {fit}")
    if len(seen) != 60:
        fail("the TSV must cover every query for both systems exactly once")

    # 3. The summary: provenance and the locked hash echoed back.
    summary_path = REPO / "results" / "lo_bench1_summary.json"
    if not summary_path.exists():
        fail("results/lo_bench1_summary.json is missing")
    summary = json.loads(summary_path.read_text())
    if summary["suite"]["sha256"] != locked:
        fail("the summary scores a different suite than the locked one")
    if summary["suite"]["n_queries"] != 30:
        fail("the summary does not cover all 30 queries")
    if summary["omicsdi"]["user_agent"] != UA:
        fail(f"OmicsDI was queried with the wrong User-Agent: {summary['omicsdi']['user_agent']!r}")
    for system in ("locus", "omicsdi"):
        if system not in summary["results"]:
            fail(f"the summary has no results for {system}")
    if not summary["locus"]["index_datasets"]:
        fail("the summary does not record the size of the index queried")

    # 4. The precomputed in-site views, with their ssh staging commands.
    views = sorted(p for p in precompute_dir().glob("*.json")) if precompute_dir().exists() else []
    if len(views) < 3:
        fail(f"expected at least 3 precomputed views under {precompute_dir()}, found {len(views)}")
    for path in views:
        view = json.loads(path.read_text())
        look = view["look"]
        if not look.get("available"):
            fail(f"{path.name}: no comparison available")
        if not view.get("ssh", "").startswith("#"):
            fail(f"{path.name}: missing the ssh staging comment")
        if 'ssh ix "mkdir -p ~/locus-staging' not in view["ssh"] or "rsync -a ix:~/locus-staging" not in view["ssh"]:
            fail(f"{path.name}: the ssh snippet is not the two-command staging form")
        if not isinstance(look.get("genes"), list) or not look["genes"]:
            fail(f"{path.name}: no genes in the precomputed view")

    # 5. The in-site component and its API route.
    component = REPO / "web" / "components" / "bench-preview.tsx"
    if not component.exists():
        fail("web/components/bench-preview.tsx is missing")
    text = component.read_text()
    for needle in ("benchPrecompute", "ssh", "Volcano"):
        if needle not in text:
            fail(f"bench-preview.tsx does not reference {needle!r}")
    page = (REPO / "web" / "components" / "dataset.tsx").read_text()
    if "BenchPreviewSection" not in page:
        fail("the dataset page does not mount BenchPreviewSection")
    api = (REPO / "omics_agent" / "api.py").read_text()
    if '/precompute/{accession}' not in api:
        fail("the API has no /precompute/{accession} route")

    print("LO.BENCH1 check passed")


if __name__ == "__main__":
    main()
