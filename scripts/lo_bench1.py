#!/usr/bin/env python3
"""LO.BENCH1: locus vs OmicsDI, head-to-head on the locked 30-query suite.

  locus:   agent.run(question) - the same pipeline as POST /search; local model per .env (LOCAL_LLM_URL/MODEL)
  OmicsDI: https://www.omicsdi.org/ws/dataset/search  (the EBI URL in the mission 301s there), generic User-Agent
Outputs:   results/lo_bench1_vs_omicsdi.tsv, results/lo_bench1_summary.json, raw captures under results/lo_bench1/
Resumable: a query's capture is reused when present; --phase locus|omicsdi|score runs one phase; --force re-runs.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env")

QUERIES = REPO / "specs" / "LO.BENCH1_queries.json"
HASHFILE = REPO / "specs" / "LO.BENCH1_queries.sha256"
RESULTS = REPO / "results"
CAPTURE = RESULTS / "lo_bench1"
TSV = RESULTS / "lo_bench1_vs_omicsdi.tsv"
SUMMARY = RESULTS / "lo_bench1_summary.json"

UA = "locus-benchmark/1.0"
MISSION_SEARCH = "https://www.ebi.ac.uk/Tools/omicsdi/ws/dataset/search"
SEARCH = "https://www.omicsdi.org/ws/dataset/search"
GETRECORD = "https://www.omicsdi.org/ws/dataset/get"
SEARCH_SIZE = 20

DB = Path(os.environ.get("OMICS_DB") or Path.home() / "fast/locus" / "data" / "omics.db")
DATABASE = {"GSE": "GEO", "PXD": "PRIDE", "LDS": "LINCS", "E-MTAB": "ARRAYEXPRESS"}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_queries() -> dict:
    raw = QUERIES.read_bytes()
    locked = HASHFILE.read_text().split()[0]
    digest = hashlib.sha256(raw).hexdigest()
    if digest != locked:
        sys.exit(f"the locked suite changed: sha256 {digest} != {locked}; re-lock before scoring")
    suite = json.loads(raw)
    assert len(suite["queries"]) == 30 and all(q["gold"] for q in suite["queries"])
    return suite


def code_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    except Exception:
        return "unknown"


# -------------------------------------------------------------------------- locus

def run_locus(suite: dict) -> None:
    os.environ.setdefault("OMICS_DB", str(DB))
    from omics_agent import agent
    out = CAPTURE / "locus"
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("Q*.json"):  # a kill mid-write leaves a partial file, and a failed run an error; redo both
        try:
            if "error" in json.loads(stale.read_text()):
                raise json.JSONDecodeError("error capture", "", 0)
        except json.JSONDecodeError:
            stale.unlink()
            print(f"dropped bad capture {stale.name}", flush=True)
    for q in suite["queries"]:
        path = out / f"{q['id']}.json"
        if path.exists() and not force:
            continue
        t0 = time.time()
        print(f"locus {q['id']} {q['modality']}: {q['question'][:70]}", flush=True)
        try:
            result = agent.run(q["question"])
            payload = {
                "question": q["question"],
                "wall_seconds": round(time.time() - t0, 1),
                "candidates": result["candidates"],
                "plan": result["plan"],
                "datasets": [{k: d.get(k) for k in ("accession", "source", "modality", "title", "organism", "samples", "fit", "checks")} for d in result["datasets"]],
                "same_paper": result["same_paper"],
            }
        except Exception as error:
            payload = {"question": q["question"], "wall_seconds": round(time.time() - t0, 1), "error": f"{type(error).__name__}: {error}"}
        path.write_text(json.dumps(payload, indent=1))
        print(f"  done in {payload['wall_seconds']}s" + (f" ERROR {payload['error'][:80]}" if "error" in payload else f" {len(payload['datasets'])} hits"), flush=True)


# ---------------------------------------------------------------------- OmicsDI

HEADERS = {"User-Agent": UA, "X-Requested-With": "XMLHttpRequest"}


def omicsdi_id(accession: str) -> str:
    from omics_agent.benchscore import omicsdi_id as _id
    return _id(accession)


CONTROL_QUERY = "ribosome profiling liver human"  # a query OmicsDI answers with a few hundred hits; a canary for the service


def control_count(client) -> int:
    try:
        r = client.get(SEARCH, params={
            "query": CONTROL_QUERY, "domain": "omics", "facetcount": 1,
            "size": 1, "sortfield": "", "order": "ascending", "start": 0,
        })
        if r.status_code == 200:
            return int(json.loads(r.text).get("count") or 0)
    except httpx.HTTPError:
        pass
    return -1


def run_omicsdi(suite: dict) -> None:
    out = CAPTURE / "omicsdi"
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(headers=HEADERS, timeout=180, follow_redirects=True)
    try:
        # The search WS is intermittently down; captures are only trustworthy while the canary answers.
        for i in range(20):
            pre = control_count(client)
            if pre > 0:
                break
            print(f"omicsdi canary failed ({pre}); waiting 60s ({i + 1}/20)", flush=True)
            time.sleep(60)
        if pre <= 0:
            raise SystemExit("OmicsDI's search WS stayed down; the supervisor will retry")
        if force:
            for stale in out.glob("Q*.search.json"):
                stale.unlink()
        for q in suite["queries"]:
            path = out / f"{q['id']}.search.json"
            if not (path.exists() and not force):
                payload, r = None, None
                for attempt, wait in enumerate((20, 60, 120, 120)):
                    try:
                        r = client.get(SEARCH, params={
                            "query": q["question"], "domain": "omics", "facetcount": 1,
                            "size": SEARCH_SIZE, "sortfield": "", "order": "ascending", "start": 0,
                        })
                    except httpx.HTTPError as error:
                        print(f"  {q['id']}: {type(error).__name__}, retrying in {wait}s", flush=True)
                        time.sleep(wait)
                        continue
                    if r.status_code == 200:
                        payload = json.loads(r.text)
                        break
                    time.sleep(wait)
                if payload is None:
                    # A 404 is OmicsDI's answer to a query its search does not return a list for; the ranked list is empty.
                    payload = {"count": 0, "datasets": [], "http_status": r.status_code, "attempts": attempt + 1}
                path.write_text(json.dumps(payload))
                time.sleep(2)
            data = json.loads(path.read_text())
            print(f"omicsdi {q['id']}: {data.get('count')} hits" + (f" (http {data.get('http_status')})" if "http_status" in data else ""), flush=True)
        golds = sorted({g["accession"] for q in suite["queries"] for g in q["gold"]})
        for acc in golds:
            path = out / f"record_{acc}.json"
            if path.exists():
                continue
            database = next(d for p, d in DATABASE.items() if acc.startswith(p))
            r = client.get(GETRECORD, params={"database": database, "accession": acc})
            path.write_text(r.text)  # a 404 body has no "id", which scores as not covered
            time.sleep(0.3)
        print(f"omicsdi: {len(golds)} gold records in place", flush=True)
        post = control_count(client)
        (out / "service_state.json").write_text(json.dumps({
            "canary": CONTROL_QUERY, "canary_count_before": pre, "canary_count_after": post,
            "captured_at": now(),
        }, indent=1))
        print(f"omicsdi canary after run: {post}", flush=True)
    finally:
        client.close()


# ------------------------------------------------------------------------ scoring

def locus_metadata_record(accession: str, index: dict) -> dict:
    row = index.get(accession)
    if not row:
        return {f: False for f in ("title", "description", "organism", "data_type", "publication", "sample_count")}
    title, summary, organism, modality, samples, papers = row
    return {"title": bool(title), "description": bool(summary), "organism": bool(organism),
            "data_type": bool(modality), "publication": bool(papers), "sample_count": samples is not None}


def omicsdi_metadata_record(rec: dict | None) -> dict:
    if not rec or not rec.get("id"):
        return {f: False for f in ("title", "description", "organism", "data_type", "publication", "sample_count")}
    return {
        "title": bool(rec.get("name")),
        "description": bool(rec.get("description")),
        "organism": bool(rec.get("organisms")),
        "data_type": bool(rec.get("omics_type")) or bool(rec.get("experimentType")),
        "publication": bool(rec.get("publicationIds")) or bool(rec.get("publicationDate")),
        "sample_count": False,  # the record API states no sample count
    }


def score(suite: dict) -> None:
    import sqlite3
    from omics_agent import benchscore as sc

    gold_accs = [g["accession"] for q in suite["queries"] for g in q["gold"]]
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT accession, title, summary, organism, modality, samples, papers FROM datasets WHERE accession IN (%s)"
        % ",".join("?" * len(gold_accs)),
        gold_accs,
    ).fetchall()
    index = {r[0]: (r[1], r[2], r[3], r[4], r[5], json.loads(r[6])) for r in rows}
    conn.close()

    records = {}
    for q in suite["queries"]:
        for g in q["gold"]:
            path = CAPTURE / "omicsdi" / f"record_{g['accession']}.json"
            records[g["accession"]] = json.loads(path.read_text()) if path.exists() else None

    lines = ["query_id\tmodality\tsystem\tn_returned\trecall_at_10\tmrr\tfirst_gold_rank\tgold_covered\tgold_total\tmetadata_completeness\tfit_accuracy\twall_seconds"]
    stats = {}
    for q in suite["queries"]:
        golds = q["gold"]
        # ---- locus
        loc = json.loads((CAPTURE / "locus" / f"{q['id']}.json").read_text())
        ranked = [d["accession"] for d in loc.get("datasets", [])]
        fit_by_acc = {d["accession"]: d.get("fit") for d in loc.get("datasets", [])}
        covered = [g for g in golds if g["accession"] in index]
        completeness = sum(sc.metadata_completeness(locus_metadata_record(g["accession"], index)) for g in covered) / max(1, len(covered))
        found = [(g, fit_by_acc.get(g["accession"])) for g in golds if g["accession"] in ranked[: sc.FIT_WINDOW]]
        fit_acc = sum(sc.fit_score(f, g["fit"]) for g, f in found) / len(golds)
        row = (q["id"], q["modality"], "locus", len(ranked),
               f"{sc.recall_at_10(ranked, [g['accession'] for g in golds]):.4f}",
               f"{sc.mrr(ranked, [g['accession'] for g in golds]):.4f}",
               sc.first_gold_rank(ranked, [g["accession"] for g in golds]) or "",
               len(covered), len(golds), f"{completeness:.4f}", f"{fit_acc:.4f}", loc.get("wall_seconds", ""))
        lines.append("\t".join(str(x) for x in row))
        stats.setdefault(q["modality"], {})["locus"] = _acc(stats.get(q["modality"], {}).get("locus"), row)
        stats.setdefault("_all", {})["locus"] = _acc(stats.get("_all", {}).get("locus"), row)
        # ---- omicsdi
        search = json.loads((CAPTURE / "omicsdi" / f"{q['id']}.search.json").read_text())
        ranked_od = [d["id"] for d in search.get("datasets", [])]
        gold_od = [sc.omicsdi_id(g["accession"]) for g in golds]
        covered_od = [g for g in golds if (records[g["accession"]] or {}).get("id")]
        completeness_od = sum(sc.metadata_completeness(omicsdi_metadata_record(records[g["accession"]])) for g in covered_od) / max(1, len(covered_od))
        row = (q["id"], q["modality"], "omicsdi", len(ranked_od),
               f"{sc.recall_at_10(ranked_od, gold_od):.4f}",
               f"{sc.mrr(ranked_od, gold_od):.4f}",
               sc.first_gold_rank(ranked_od, gold_od) or "",
               len(covered_od), len(golds), f"{completeness_od:.4f}", "n/a", "")
        lines.append("\t".join(str(x) for x in row))
        stats.setdefault(q["modality"], {})["omicsdi"] = _acc(stats.get(q["modality"], {}).get("omicsdi"), row)
        stats.setdefault("_all", {})["omicsdi"] = _acc(stats.get("_all", {}).get("omicsdi"), row)

    TSV.write_text("\n".join(lines) + "\n")
    summary = {
        "goal": "LO.BENCH1",
        "run_at": now(),
        "suite": {"file": "specs/LO.BENCH1_queries.json", "sha256": HASHFILE.read_text().split()[0], "n_queries": len(suite["queries"]),
                  "modalities": {m: sum(1 for q in suite["queries"] if q["modality"] == m) for m in ("riboseq", "scrna", "spatial", "proteomics", "perturbation")}},
        "locus": {"code_head": code_head(), "pipeline": "agent.run (the POST /search pipeline, in-process)",
                  "model": os.environ.get("LOCAL_LLM_MODEL", "claude (per .env)"), "model_url": os.environ.get("LOCAL_LLM_URL", ""),
                  "index_db": str(DB), "index_datasets": _index_size()},
        "omicsdi": {"search_url": SEARCH, "mission_url": MISSION_SEARCH, "record_url": GETRECORD,
                    "user_agent": UA, "headers": ["User-Agent", "X-Requested-With"], "note": "the EBI URL 301-redirects to the live WS at www.omicsdi.org/ws; the search route requires X-Requested-With"},
        "metrics": suite["metrics"],
        "results": {s: _means(stats["_all"][s]) for s in ("locus", "omicsdi")},
        "per_modality": {m: {s: _means(stats[m][s]) for s in stats[m]} for m in stats if m != "_all"},
    }
    SUMMARY.write_text(json.dumps(summary, indent=1))
    print(f"wrote {TSV} ({len(lines) - 1} rows) and {SUMMARY}", flush=True)


def _index_size() -> int:
    import sqlite3
    conn = sqlite3.connect(DB)
    n = conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
    conn.close()
    return n


def _acc(acc, row) -> list:
    acc = acc or []
    acc.append(row)
    return acc


def _mean(rows, i) -> float:
    vals = [float(r[i]) for r in rows if r[i] not in ("", "n/a")]
    return round(sum(vals) / len(vals), 4) if vals else None


def _means(rows) -> dict:
    cols = {"n_returned": 3, "recall_at_10": 4, "mrr": 5, "first_gold_rank": 6, "gold_covered": 7, "gold_total": 8,
            "metadata_completeness": 9, "fit_accuracy": 10}
    out = {name: _mean(rows, i) for name, i in cols.items() if name != "first_gold_rank"}
    # The TSV column is the actual rank; here it is the fraction of queries where a gold was ranked at all.
    out["any_gold_in_ranked_list"] = round(sum(1 for r in rows if r[6]) / len(rows), 4) if rows else None
    return out


force = False


def main() -> None:
    global force
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["locus", "omicsdi", "score", "all"], default="all")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    force = args.force
    suite = load_queries()
    t0 = time.time()
    if args.phase in ("locus", "all"):
        run_locus(suite)
    if args.phase in ("omicsdi", "all"):
        run_omicsdi(suite)
    if args.phase in ("score", "all"):
        score(suite)
    print(f"finished in {(time.time() - t0) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
