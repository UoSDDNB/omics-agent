"""LO.BENCH1's pure functions: the benchmark metrics, OmicsDI id mapping, downsampling, the ssh snippet, and the locked suite."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from omics_agent import benchscore, benchview

REPO = Path(__file__).parent.parent
SUITE = REPO / "specs" / "LO.BENCH1_queries.json"
LOCKED = REPO / "specs" / "LO.BENCH1_queries.sha256"


def test_omicsdi_id_maps_geo_series_to_biostudies_and_keeps_the_rest_raw():
    assert benchscore.omicsdi_id("GSE132703") == "E-GEOD-132703"
    assert benchscore.omicsdi_id("PXD068489") == "PXD068489"
    assert benchscore.omicsdi_id("LDS0001") == "LDS0001"


def test_recall_at_10_counts_only_gold_reached_in_the_top_ten():
    ranked = [f"R{i}" for i in range(12)] + ["G1", "G2"]
    assert benchscore.recall_at_10(ranked, ["G1", "G2", "G3"]) == 0.0
    ranked[9] = "G1"
    assert benchscore.recall_at_10(ranked, ["G1", "G2", "G3"]) == 1 / 3
    assert benchscore.recall_at_10(["G2", "G1", "G3"], ["G1", "G2", "G3"]) == 1.0


def test_mrr_uses_the_first_gold_within_the_top_ten():
    assert benchscore.mrr(["G1"], ["G1"]) == 1.0
    assert benchscore.mrr(["A", "G1", "G2"], ["G1", "G2"]) == 1 / 2
    assert benchscore.mrr(["A"] * 10 + ["G1"], ["G1"]) == 0.0


def test_first_gold_rank_searches_the_whole_list():
    assert benchscore.first_gold_rank(["A", "B", "G"], ["G"]) == 3
    assert benchscore.first_gold_rank(["A"], ["G"]) is None


def test_metadata_completeness_counts_only_stated_fields():
    rec = {"title": "x", "organism": "Homo sapiens", "data_type": "RNA-seq", "publication": ["pmid:123"]}
    assert benchscore.metadata_completeness(rec) == 4 / 6
    assert benchscore.metadata_completeness({}) == 0.0


def test_fit_score_is_exact_swap_or_zero():
    assert benchscore.fit_score("strong", "strong") == 1.0
    assert benchscore.fit_score("partial", "partial") == 1.0
    assert benchscore.fit_score("partial", "strong") == 0.5
    assert benchscore.fit_score(None, "strong") == 0.0
    assert benchscore.fit_score("none", "partial") == 0.0


def genes(n: int) -> list:
    return [[f"G{i}", 1.0 - i * 0.01, 10.0 - i * 0.01, 0.001 + i * 1e-6] for i in range(n)]


def test_downsample_keeps_the_significant_head_and_a_spread_of_the_tail():
    look = {"genes": genes(10000)}
    out = benchview._downsample(look, max_genes=1500)
    assert len(out["genes"]) == 1500
    assert out["genes"][:1125] == look["genes"][:1125]  # the three quarters of the most significant stay intact, in order
    assert out["gene_sampled"] is True
    assert look["genes"] == genes(10000)  # the input is not mutated


def test_downsample_is_a_noop_under_the_limit():
    look = {"genes": genes(500)}
    out = benchview._downsample(look, max_genes=1500)
    assert out["genes"] == look["genes"]
    assert "gene_sampled" not in out


def test_ssh_snippet_is_two_commands_against_the_stage_root():
    snippet = benchview.ssh_snippet("GSE132703")
    lines = snippet.splitlines()
    assert lines[1] == f'ssh ix "mkdir -p ~/locus-staging && rsync -a --ignore-existing {benchview.STAGE_ROOT}/GSE132703/ ~/locus-staging/GSE132703/"'
    assert lines[2] == "rsync -a ix:~/locus-staging/GSE132703/ ./locus-GSE132703/"


@pytest.mark.parametrize("bad", ["GSE;rm", "GSE 1", "GSE$1", "", "GSE/../x"])
def test_ssh_snippet_rejects_characters_it_does_not_quote(bad: str):
    with pytest.raises(ValueError):
        benchview.ssh_snippet(bad)


def test_the_locked_suite_is_intact():
    raw = SUITE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == LOCKED.read_text().split()[0]
    suite = json.loads(raw)
    assert len(suite["queries"]) == 30
    assert Counter(q["modality"] for q in suite["queries"]) == {m: 6 for m in ("riboseq", "scrna", "spatial", "proteomics", "perturbation")}
    assert all(g["fit"] in ("strong", "partial") for q in suite["queries"] for g in q["gold"])
