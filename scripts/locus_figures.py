#!/usr/bin/env python3
"""Figures for LO.FAST1 from the committed captures: search time, retrieval against keyword services, index coverage.

  python3 scripts/locus_figures.py     # writes results/figures/*.pdf and *.png, and figure_numbers.json
"""
import csv, json, os, sqlite3, statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO = Path(__file__).resolve().parent.parent
COMP = REPO / "results" / "comparators"
FIG = REPO / "results" / "figures"
DB = Path(os.environ.get("OMICS_DB") or Path.home() / "fast/locus/data/omics.db")
P = {"blue": "#0F4D92", "blue2": "#3775BA", "green": "#8BCF8B", "red1": "#F6CFCB", "red2": "#E9A6A1", "red": "#B64342",
     "neutral": "#CFCECE", "grey": "#767676", "teal": "#42949E", "violet": "#9A4D8E", "gold": "#FFD700"}
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 15,
                     "axes.linewidth": 2, "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
                     "svg.fonttype": "none", "pdf.fonttype": 42, "xtick.major.width": 2, "ytick.major.width": 2})
NAMES = {"locus-haiku": "locus", "omicsdi": "OmicsDI", "geo": "GEO DataSets", "bioproject": "BioProject", "pride": "PRIDE", "biostudies": "BioStudies"}
ORDER = ["locus-haiku", "omicsdi", "geo", "bioproject", "pride", "biostudies"]
numbers: dict = {}


def save(fig, name: str) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(FIG / f"{name}.{ext}", dpi=300, bbox_inches="tight", pad_inches=0.1)
    plt.close(fig)


def locus_captures() -> list[dict]:
    return [json.loads(p.read_text())["question"] for p in sorted((COMP / "locus-haiku").glob("Q*.json"))]


def fig_speed() -> None:
    """a: where one search spends its time, before and after. b: total time per question."""
    runs = [c for c in locus_captures() if c.get("timings")]
    # A question asked before is answered from remembered model answers; only first-time questions show the model's cost.
    fresh = [c["timings"] for c in runs if c["timings"]["plan"] > 0 and c["timings"]["triage"] > 0]
    stages = ["plan", "gather", "triage", "screen", "facts", "papers"]
    labels = ["Plan", "Find candidates", "Triage", "Screen", "Sample facts", "Papers"]
    after = [statistics.median(t[s] for t in fresh) for s in stages]
    # The one fresh search timed on the old path on 7 Dec 2026 (it failed in the papers step after 851 s); triage and
    # screen were not timed separately there, so they are drawn as one block.
    before = {"Plan": 79.0, "Find candidates": 12.7, "Triage + screen": 543.3, "Sample facts": 215.7}
    old = sorted(float(r["wall_seconds"]) for r in csv.DictReader((REPO / "results" / "lo_bench1_vs_omicsdi.tsv").open(), delimiter="\t")
                 if r["system"] == "locus" and r["wall_seconds"])
    new_fresh = sorted(t["total"] for t in fresh)
    new_all = sorted(c["timings"]["total"] for c in runs)
    numbers["speed"] = {"haiku_fresh_n": len(fresh), "haiku_fresh_median_s": statistics.median(new_fresh), "haiku_fresh_max_s": new_fresh[-1],
                        "haiku_all_n": len(new_all), "haiku_all_median_s": statistics.median(new_all),
                        "haiku_stage_medians_s": dict(zip(stages, after)), "qwen_23nov_n": len(old), "qwen_23nov_median_s": statistics.median(old),
                        "qwen_7dec_single_run_s": before, "speedup_median": statistics.median(old) / statistics.median(new_fresh)}
    colors = [P["blue"], P["neutral"], P["blue2"], P["teal"], P["green"], P["violet"]]
    fig, (a, b) = plt.subplots(1, 2, figsize=(15, 5.2), gridspec_kw={"width_ratios": [1.25, 1]})
    left = 0
    for (label, value), color in zip(before.items(), [P["blue"], P["neutral"], P["teal"], P["green"]]):
        a.barh(1, value, left=left, color=color, edgecolor="black", linewidth=1.5)
        if value > 60:
            a.text(left + value / 2, 1, f"{label}\n{value:.0f} s", ha="center", va="center", fontsize=12, color="white" if color in (P["blue"], P["teal"]) else "black")
        left += value
    a.text(left + 12, 1, f"{left:.0f} s", va="center", fontsize=14, fontweight="bold")
    left = 0
    for label, value, color in zip(labels, after, colors):
        a.barh(0, value, left=left, color=color, edgecolor="black", linewidth=1.5, label=label)
        left += value
    a.text(left + 12, 0, f"{left:.0f} s", va="center", fontsize=14, fontweight="bold")
    a.set_yticks([1, 0], ["Before\n(Gemini + Qwen,\none search)", f"After\n(Haiku 5.5, median\nof {len(fresh)} searches)"])
    a.set_xlabel("Seconds per new search")
    a.set_xlim(0, 980)
    a.legend(loc="lower right", fontsize=11, ncol=2, title="Stage", title_fontsize=11, bbox_to_anchor=(1.0, 0.18))
    a.set_title("a  Where a search spends its time", loc="left", fontweight="bold", fontsize=15)
    rng = np.random.default_rng(1)
    for x, values, color in ((0, old, P["red2"]), (1, new_fresh, P["blue"])):
        b.scatter(x + rng.uniform(-0.16, 0.16, len(values)), values, s=55, color=color, edgecolor="black", linewidth=0.8, alpha=0.9, zorder=3)
        median = statistics.median(values)
        b.hlines(median, x - 0.3, x + 0.3, color="black", linewidth=3, zorder=4)
        b.text(x + 0.34, median, f"{median:.0f} s", va="center", fontsize=14, fontweight="bold")
    b.set_yscale("log")
    b.set_yticks([10, 30, 100, 300, 1000], ["10", "30", "100", "300", "1,000"])
    b.set_xticks([0, 1], [f"Qwen on pgx, 23 Nov\n{len(old)} other questions", f"Haiku 5.5, 7 Dec\n{len(new_fresh)} gold questions"])
    b.set_xlim(-0.6, 1.8)
    b.set_ylabel("Seconds per search (log scale)")
    b.set_title("b  Every search, first time asked", loc="left", fontweight="bold", fontsize=15)
    fig.tight_layout(pad=2)
    save(fig, "fig1_search_time")


def fig_retrieval() -> None:
    summary = json.loads((COMP / "summary.json").read_text())["systems"]
    systems = [s for s in ORDER if s in summary]
    metrics = [("recall_at_10", "Gold datasets in top 10"), ("recall_at_50", "Gold datasets in top 50"), ("questions_with_gold_in_top_10", "Questions with a gold\ndataset in top 10")]
    # How often each service returns anything at all for the question exactly as a person would write it.
    answered = {}
    for s in systems:
        captures = [json.loads(p.read_text()) for p in (COMP / s).glob("Q*.json")]
        answered[s] = sum(bool(c["question"]["ranked"]) for c in captures) / len(captures)
    numbers["retrieval"] = {NAMES[s]: summary[s] | {"answers_question_as_written": round(answered[s], 4)} for s in systems}
    colors = [P["blue"]] + [P["red"], P["red2"], P["red1"], P["neutral"], "#E8E8E8"][: len(systems) - 1]
    fig, axes = plt.subplots(1, 4, figsize=(19, 5), gridspec_kw={"width_ratios": [1, 1, 1, 1]})
    panels = [(m, title, [summary[s][m] for s in systems]) for m, title in metrics] + [("answered", "Returns any result for the\nquestion as written", [answered[s] for s in systems])]
    for ax, letter, (_, title, values) in zip(axes, "abcd", panels):
        bars = ax.bar(range(len(systems)), [100 * v for v in values], color=colors, edgecolor="black", linewidth=1.8, width=0.78)
        for bar, v in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, 100 * v + 1.5, f"{100 * v:.0f}", ha="center", fontsize=13)
        ax.set_ylim(0, 108)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_xticks([])
        ax.set_title(f"{letter}  {title}", loc="left", fontweight="bold", fontsize=13.5)
        ax.set_ylabel("%" if letter == "a" else "")
    axes[0].legend(bars, [NAMES[s] for s in systems], loc="upper right", fontsize=12)
    fig.tight_layout(pad=2)
    save(fig, "fig2_retrieval_vs_keyword_services")


def fig_coverage() -> None:
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    by_source = db.execute("SELECT source, COUNT(*) FROM datasets GROUP BY 1 ORDER BY 2 DESC").fetchall()
    by_year = dict(db.execute("SELECT substr(published, 1, 4), COUNT(*) FROM datasets WHERE published GLOB '[12][0-9][0-9][0-9]*' GROUP BY 1").fetchall())
    kinds = {"Sequencing": ("ENA", "GEO", "ArrayExpress", "EGA", "NODE", "dbGaP", "EVA", "ExpressionAtlas", "LINCS"),
             "Proteomics": ("PRIDE", "MassIVE", "iProX", "jPOST", "PeptideAtlas", "PanoramaPublic"),
             "Metabolomics": ("MetabolomicsWorkbench", "MetaboLights"), "Single-cell atlas": ("CELLxGENE",)}
    kind_of = {s: k for k, group in kinds.items() for s in group}
    kind_color = {"Sequencing": P["blue"], "Proteomics": P["teal"], "Metabolomics": P["green"], "Single-cell atlas": P["violet"]}
    total = sum(n for _, n in by_source)
    numbers["coverage"] = {"index": str(DB), "datasets": total, "repositories": len(by_source), "by_repository": dict(by_source)}
    fig, (a, b) = plt.subplots(1, 2, figsize=(16, 6.2), gridspec_kw={"width_ratios": [1.15, 1]})
    names = [s for s, _ in by_source][::-1]
    counts = [n for _, n in by_source][::-1]
    a.barh(range(len(names)), counts, color=[kind_color[kind_of.get(s, "Sequencing")] for s in names], edgecolor="black", linewidth=1.3)
    for i, n in enumerate(counts):
        a.text(n * 1.15, i, f"{n:,}", va="center", fontsize=11)
    a.set_xscale("log")
    a.set_xlim(100, 3e6)
    a.set_yticks(range(len(names)), names, fontsize=12)
    a.set_xlabel("Datasets in the locus index (log scale)")
    a.legend([plt.Rectangle((0, 0), 1, 1, color=c, ec="black") for c in kind_color.values()], kind_color.keys(), loc="lower right", fontsize=12)
    a.set_title(f"a  {total:,} datasets from {len(by_source)} repositories", loc="left", fontweight="bold", fontsize=15)
    years = [str(y) for y in range(2005, 2027)]
    b.bar(range(len(years)), [by_year.get(y, 0) / 1000 for y in years], color=P["blue2"], edgecolor="black", linewidth=1.3)
    b.set_xticks(range(0, len(years), 3), years[::3])
    b.set_ylabel("Datasets published (thousands)")
    b.set_xlabel("Year the dataset was made public")
    b.set_title("b  Index by publication year", loc="left", fontweight="bold", fontsize=15)
    fig.tight_layout(pad=2)
    save(fig, "fig3_index_coverage")


if __name__ == "__main__":
    fig_coverage()
    if (COMP / "locus-haiku").exists():
        fig_speed()
        fig_retrieval()
    (FIG / "figure_numbers.json").write_text(json.dumps(numbers, indent=1))
    print(json.dumps({k: v for k, v in numbers.items() if k != "coverage"}, indent=1))
