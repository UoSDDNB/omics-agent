#!/usr/bin/env python3
"""Build the precomputed first-look views for the LO.BENCH1 shortlist: one JSON per study under <data>/lo_bench1/precompute/.

A study without a table or without a control-like comparison is skipped with its reason; the API serves only the files that exist.
"""

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env")
os.environ.setdefault("OMICS_DB", "/home/jlw/fast/locus/data/omics.db")

from omics_agent import benchview  # noqa: E402

# Gold benchmark studies that carry a gene-by-sample table (NCBI raw counts); the rest of the gold set has no table to view.
SHORTLIST = ["GSE125832", "GSE131349", "GSE132703", "GSE159547", "GSE168445", "GSE197265", "GSE74365"]

if __name__ == "__main__":
    views = benchview.build_top(SHORTLIST)
    print(f"{len(views)} precomputed views under {benchview.precompute_dir()}")
