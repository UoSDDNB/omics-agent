"""Ask a running locus API every gold-v2 question once and keep the ranked accessions and stage timings."""
import csv, json, sys, time, urllib.request
from pathlib import Path
gold, out, port = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
out.mkdir(parents=True, exist_ok=True)
questions = {}
for row in csv.DictReader(gold.open(), delimiter="\t"):
    questions[row["question_n"]] = row["question"]
for n, question in questions.items():
    path = out / f"Q{n}.json"
    if path.exists():
        continue
    started = time.time()
    request = urllib.request.Request(f"http://127.0.0.1:{port}/search", data=json.dumps({"question": question}).encode(), headers={"Content-Type": "application/json"})
    capture = {"question_n": n, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    entry = {"query": question, "ranked": []}
    try:
        with urllib.request.urlopen(request, timeout=1200) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("stage") == "done":
                    data = event["data"]
                    entry["ranked"] = [d["accession"] for d in data["datasets"]]
                    entry["fits"] = [d["fit"] for d in data["datasets"]]
                    entry["timings"] = data.get("timings")
                    entry["candidates"] = data["candidates"]
                elif event.get("stage") == "error":
                    entry["error"] = str(event["data"])[:200]
    except Exception as error:
        entry["error"] = str(error)[:200]
    entry["seconds"] = round(time.time() - started, 2)
    capture["question"] = entry
    path.write_text(json.dumps(capture, indent=1))
    print(n, entry["seconds"], len(entry["ranked"]), entry.get("error", ""), flush=True)
