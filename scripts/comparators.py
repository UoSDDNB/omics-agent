#!/usr/bin/env python3
"""Keyword search services on the gold-v2 questions: what each returns in its top 10/50 and how long it takes.

Every service is asked twice per question, once with the question as written and once with the keyword form in
specs/comparators_keywords.tsv (written before any result was seen; its sha256 is beside it), and is scored on the
better of the two. Gold: docs/evidence/benchmark/gold-v2.tsv, dataset-level accessions only (run and sample
accessions, SRR and GSM, are dropped because no service lists them as results).

  python3 scripts/comparators.py fetch   # resumable: one JSON capture per service and question
  python3 scripts/comparators.py score   # results/comparators/scores.tsv and summary.json

locus captures (results/comparators/locus*/Q<n>.json) are written by scripts/locus_capture.py against a running API.
Stdlib only; a generic User-Agent, no contact details.
"""
import csv, json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GOLD = Path.home() / "fast/locus/omics-agent.wt/modalities/docs/evidence/benchmark/gold-v2.tsv"
OUT = REPO / "results" / "comparators"
UA = "locus-benchmark/1.0"
DEPTH = 100


def get(url: str, headers: dict | None = None):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def q(params: dict) -> str:
    return urllib.parse.urlencode(params)


def omicsdi(text: str) -> list[str]:
    data = get("https://www.omicsdi.org/ws/dataset/search?" + q({"query": text, "start": 0, "size": DEPTH, "faceCount": 0}),
               {"X-Requested-With": "XMLHttpRequest"})
    return [d["id"] for d in data.get("datasets", [])]


def _entrez(db: str, text: str, extra: str = "") -> list[str]:
    found = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" +
                q({"db": db, "term": text + extra, "retmax": DEPTH, "sort": "relevance", "retmode": "json"}))
    ids = found["esearchresult"].get("idlist", [])
    if not ids:
        return []
    time.sleep(0.4)
    summary = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + q({"db": db, "id": ",".join(ids), "retmode": "json"}))["result"]
    key = "accession" if db == "gds" else "project_acc"
    return [summary[i][key] for i in ids if i in summary and summary[i].get(key)]


def geo(text: str) -> list[str]:
    return _entrez("gds", text, " AND gse[ETYP]")


def bioproject(text: str) -> list[str]:
    return _entrez("bioproject", text)


def biostudies(text: str) -> list[str]:
    data = get("https://www.ebi.ac.uk/biostudies/api/v1/search?" + q({"query": text, "pageSize": DEPTH}))
    return [h["accession"] for h in data.get("hits", [])]


def pride(text: str) -> list[str]:
    # PRIDE's API reads a space-separated keyword as one exact phrase; commas make it separate words, as its website does.
    data = get("https://www.ebi.ac.uk/pride/ws/archive/v3/search/projects?" + q({"keyword": ",".join(text.split()), "pageSize": DEPTH}))
    return [p["accession"] for p in data]


SERVICES = {"omicsdi": omicsdi, "geo": geo, "bioproject": bioproject, "biostudies": biostudies, "pride": pride}


def normal(accession: str) -> str:
    """One spelling per dataset: ArrayExpress and BioStudies list GEO series as E-GEOD-<n>."""
    accession = accession.strip().upper()
    if m := re.fullmatch(r"E-GEOD-(\d+)", accession):
        return f"GSE{m.group(1)}"
    return accession


def load_gold() -> dict[str, dict]:
    questions: dict[str, dict] = {}
    for row in csv.DictReader(GOLD.open(), delimiter="\t"):
        entry = questions.setdefault(row["question_n"], {"question": row["question"], "gold": []})
        if not re.match(r"(SRR|GSM)", row["accession"]):
            entry["gold"].append(normal(row["accession"]))
    for row in csv.DictReader((REPO / "specs" / "comparators_keywords.tsv").open(), delimiter="\t"):
        questions[row["question_n"]]["keywords"] = row["keywords"]
    return questions


ALIASES = OUT / "gold_aliases.json"


def gold_aliases(questions: dict[str, dict]) -> dict[str, list[str]]:
    """Other accessions of the same study: a GEO series is also a BioProject (and ENA lists it under that PRJNA and its
    SRP), so a service that returns the study under the other name has still found it. Looked up once from NCBI."""
    if ALIASES.exists():
        return json.loads(ALIASES.read_text())
    aliases: dict[str, list[str]] = {}
    for accession in sorted({g for e in questions.values() for g in e["gold"] if g.startswith("GSE")}):
        try:
            ids = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + q({"db": "gds", "term": f"{accession}[ACCN] AND gse[ETYP]", "retmode": "json"}))["esearchresult"]["idlist"]
            time.sleep(0.4)
            record = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + q({"db": "gds", "id": ids[0], "retmode": "json"}))["result"][ids[0]]
            found = {record.get("bioproject", "")} | {m for r in record.get("extrelations", []) for m in re.findall(r"SRP\d+", r.get("targetobject", ""))}
            aliases[accession] = sorted(a for a in found if a)
        except Exception as error:
            print("no aliases for", accession, str(error)[:80])
        time.sleep(0.4)
    ALIASES.write_text(json.dumps(aliases, indent=1))
    return aliases


def fetch() -> None:
    questions = load_gold()
    gold_aliases(questions)
    for name, search in SERVICES.items():
        (OUT / name).mkdir(parents=True, exist_ok=True)
        for n, entry in questions.items():
            path = OUT / name / f"Q{n}.json"
            if path.exists():
                continue
            capture = {"question_n": n, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            for form in ("question", "keywords"):
                started = time.time()
                try:
                    capture[form] = {"query": entry[form], "ranked": [normal(a) for a in search(entry[form])]}
                except urllib.error.HTTPError as error:
                    capture[form] = {"query": entry[form], "ranked": [], "error": f"http {error.code}"}
                except Exception as error:
                    capture[form] = {"query": entry[form], "ranked": [], "error": str(error)[:120]}
                capture[form]["seconds"] = round(time.time() - started, 2)
                time.sleep(0.5)
            path.write_text(json.dumps(capture, indent=1))
            print(name, n, {f: (len(capture[f]["ranked"]), capture[f].get("error", "")) for f in ("question", "keywords")}, flush=True)


def measures(ranked: list[str], gold: list[str], aliases: dict[str, list[str]]) -> dict:
    """A gold dataset's rank is the first position holding it under any of its accessions."""
    positions = [[ranked.index(a) + 1 for a in (g, *aliases.get(g, [])) if a in ranked] for g in gold]
    ranks = sorted(min(found) for found in positions if found)
    return {"hit10": sum(r <= 10 for r in ranks), "hit50": sum(r <= 50 for r in ranks),
            "rr": 1 / ranks[0] if ranks and ranks[0] <= 10 else 0.0, "returned": len(ranked)}


def score() -> None:
    questions = load_gold()
    aliases = gold_aliases(questions)
    rows, summary = [], {}
    systems = sorted(p.name for p in OUT.iterdir() if p.is_dir())
    for name in systems:
        per = []
        for n, entry in questions.items():
            path = OUT / name / f"Q{n}.json"
            if not path.exists() or not entry["gold"]:
                continue
            capture = json.loads(path.read_text())
            forms = [f for f in ("question", "keywords") if f in capture]
            scored = {f: measures([normal(a) for a in capture[f]["ranked"]], entry["gold"], aliases) for f in forms}
            best = max(forms, key=lambda f: (scored[f]["hit10"], scored[f]["hit50"], scored[f]["rr"]))
            m = scored[best] | {"gold": len(entry["gold"]), "form": best, "seconds": capture[best].get("seconds"),
                                "error": capture[best].get("error", "")}
            per.append(m)
            rows.append([n, name, best, m["returned"], m["gold"], m["hit10"], m["hit50"], f"{m['rr']:.4f}", m["seconds"], m["error"]])
        if not per:
            continue
        total = sum(m["gold"] for m in per)
        times = sorted(m["seconds"] for m in per if m["seconds"] is not None)
        summary[name] = {
            "questions": len(per), "gold": total,
            "recall_at_10": round(sum(m["hit10"] for m in per) / total, 4),
            "recall_at_50": round(sum(m["hit50"] for m in per) / total, 4),
            "questions_with_gold_in_top_10": round(sum(m["hit10"] > 0 for m in per) / len(per), 4),
            "mrr_at_10": round(sum(m["rr"] for m in per) / len(per), 4),
            "median_seconds": times[len(times) // 2] if times else None,
            "errors": sum(bool(m["error"]) for m in per),
        }
    with (OUT / "scores.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["question_n", "system", "query_form", "returned", "gold", "gold_in_top_10", "gold_in_top_50", "reciprocal_rank_at_10", "seconds", "error"])
        writer.writerows(rows)
    (OUT / "summary.json").write_text(json.dumps({"scored": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "gold_file": str(GOLD), "systems": summary}, indent=1))
    for name, s in summary.items():
        print(f"{name:22s} R@10 {s['recall_at_10']:.2f}  R@50 {s['recall_at_50']:.2f}  any@10 {s['questions_with_gold_in_top_10']:.2f}  MRR {s['mrr_at_10']:.2f}  median {s['median_seconds']}s  errors {s['errors']}")


if __name__ == "__main__":
    {"fetch": fetch, "score": score}[sys.argv[1]]()
