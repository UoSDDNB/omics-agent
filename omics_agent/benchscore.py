"""Head-to-head scoring for LO.BENCH1: pure functions over ranked result lists and records, so the benchmark is
reproducible from the raw captures in results/lo_bench1/ and the checks can recompute every number.

Both systems are given the same plain-English question. locus ranks its hits in display order (strong fits first,
then partial); OmicsDI returns its own relevance order. Gold accessions are matched in each system's own id space:
locus uses the raw accession, OmicsDI uses its BioStudies-style id (E-GEOD-132703 for GSE132703, the raw id for
PRIDE/LINCS projects).
"""

TOP = 10
FIT_WINDOW = 20

REQUIRED_FIELDS = ("title", "description", "organism", "data_type", "publication", "sample_count")

# locus fit labels, best first; gold labels are strong/partial.
_FIT_DISTANCE = {("strong", "strong"): 1.0, ("partial", "partial"): 1.0,
                 ("strong", "partial"): 0.5, ("partial", "strong"): 0.5, ("none", "strong"): 0.0, ("none", "partial"): 0.0}


def omicsdi_id(accession: str) -> str:
    """The id under which OmicsDI lists one accession: GEO series are BioStudies rows, everything else is indexed raw."""
    if accession.startswith("GSE"):
        return f"E-GEOD-{accession[3:]}"
    return accession


def recall_at_10(ranked: list[str], gold: list[str], top: int = TOP) -> float:
    seen = set(ranked[:top])
    return len(set(gold) & seen) / len(gold)


def mrr(ranked: list[str], gold: list[str], top: int = TOP) -> float:
    gold = set(gold)
    for rank, accession in enumerate(ranked[:top], start=1):
        if accession in gold:
            return 1.0 / rank
    return 0.0


def first_gold_rank(ranked: list[str], gold: list[str]) -> int | None:
    gold = set(gold)
    for rank, accession in enumerate(ranked, start=1):
        if accession in gold:
            return rank
    return None


def metadata_completeness(record: dict, fields: tuple[str, ...] = REQUIRED_FIELDS) -> float:
    """Fraction of the required fields a system's own record actually states for one dataset."""
    return sum(1 for f in fields if record.get(f)) / len(fields)


def fit_score(fit_label: str | None, gold_label: str) -> float:
    """1.0 exact match, 0.5 a strong/partial swap, 0.0 otherwise or when the system made no fit judgement."""
    if not fit_label:
        return 0.0
    return _FIT_DISTANCE.get((fit_label, gold_label), 0.0)
