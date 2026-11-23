"""Precomputed first-look views for the top LO.BENCH1 studies (NORTHSTAR: iteratively precomputed views on
high-value/frequently accessed datasets).

One JSON per study under <data>/lo_bench1/precompute/, built once and served as-is by the API: the sample-metadata
summary, the volcano/count-distribution comparison (genes downsampled to the most significant), and the copy-paste
`ssh ix` commands that stage the study's table from the locus home on Iridis and pull it back.
"""

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from . import design, record, store, volcano

STAGE_ROOT = "/iridisfs/ddnb/jlw/projects/locus/omics-agent/tables"
MAX_GENES = 1500


def precompute_dir() -> Path:
    return store.DB.parent / "lo_bench1" / "precompute"


def ssh_snippet(accession: str) -> str:
    """The two commands a reader with an Iridis account pastes to stage one study's table and pull it back."""
    if not re.fullmatch(r"[A-Za-z0-9-]+", accession):
        raise ValueError(f"not an accession: {accession!r}")
    acc = accession
    return (
        f'# stage from the locus home on Iridis, then pull it back to this machine\n'
        f'ssh ix "mkdir -p ~/locus-staging && rsync -a --ignore-existing {STAGE_ROOT}/{acc}/ ~/locus-staging/{acc}/"\n'
        f'rsync -a ix:~/locus-staging/{acc}/ ./locus-{acc}/'
    )


def _downsample(look: dict, max_genes: int = MAX_GENES) -> dict:
    genes = look["genes"]
    if len(genes) <= max_genes:
        return look
    look = dict(look)
    # The list is already ordered by p; the significant head plus a spread of the quiet tail keeps the plot honest.
    head = max_genes * 3 // 4
    step = max(1, (len(genes) - head) // (max_genes - head))
    tail = genes[head::step][: max_genes - head]
    look["genes"] = genes[:head] + tail
    look["gene_sampled"] = True
    return look


def precompute(accession: str, out_dir: Path | None = None, max_genes: int = MAX_GENES, pick: dict | None = None) -> dict:
    """One study's precomputed view: the default comparison (case against control), its sample metadata, and the
    staging commands. When no characteristic has a control-like group, the first meaningful characteristic is
    compared at its first two levels, as the on-demand first look does by default. `build_top` records the reason
    for a study with no table or no comparison at all."""
    look = volcano.compare(accession, **pick) if pick else volcano.compare(accession)
    if not look.get("available") and not pick:
        factors = look.get("groups", {}).get("factors", [])
        first = next((f for f in factors if not f.get("nuisance") and len(f["levels"]) >= 2), None)
        if first:
            levels = list(first["levels"])
            look = volcano.compare(accession, factor=first["name"], case=[levels[0]], control=[levels[1]])
    rec = record.record(accession) or {}
    view = {
        "accession": accession,
        "title": rec.get("title") or "",
        "precomputed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "view": "precomputed-first-look",
        "look": _downsample(look, max_genes) if look.get("available") else look,
        "ssh": ssh_snippet(accession),
        "stage_root": STAGE_ROOT,
    }
    if look.get("available"):
        try:
            view["people"] = design.people(accession, {"factor": look["factor"], "case": look["case"], "control": look["control"]})
        except Exception:
            view["people"] = None
    if not look.get("available"):
        return view  # no file: a study without a comparison has nothing to show
    path = (out_dir or precompute_dir()) / f"{accession}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(view, indent=1))
    return view


def load(accession: str) -> dict | None:
    path = precompute_dir() / f"{accession}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def build_top(accessions: list[str], out_dir: Path | None = None) -> list[dict]:
    """Precompute the studies in order; a study without a table or a control-like comparison is skipped with its reason."""
    out = []
    for accession in accessions:
        try:
            view = precompute(accession, out_dir=out_dir)
        except Exception as error:
            print(f"  {accession}: skipped ({error})")
            continue
        if not view["look"].get("available"):
            print(f"  {accession}: no comparison ({view['look'].get('reason')})")
            continue
        print(f"  {accession}: {view['look']['up']} up / {view['look']['down']} down, {view['look']['tested']} tested")
        out.append(view)
        time.sleep(0.5)
    return out
