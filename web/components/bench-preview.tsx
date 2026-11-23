"use client";
import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { Heading, LINK, MUTED_LINK } from "@/components/page-kit";
import { TopList, Volcano } from "@/components/first-look";
import { benchPrecompute, type BenchPrecompute, type Gene } from "@/lib/api";

export function BenchPreviewSection({ accession }: { accession: string }) {
  const [view, setView] = useState<BenchPrecompute | "loading" | null>("loading");
  useEffect(() => {
    const ctrl = new AbortController();
    benchPrecompute(accession, ctrl.signal).then((v) => !ctrl.signal.aborted && setView(v ?? null), () => {});
    return () => ctrl.abort();
  }, [accession]);
  if (view === "loading" || view === null) return null;
  const look = view.look;
  const unit = look.feature ?? "gene";
  const hits = (g: Gene) => g[3] < look.q && Math.abs(g[1]) >= look.lfc;
  return (
    <section className="grid content-start gap-6">
      <Heading id="quick-look">Quick look</Heading>
      <p className="max-w-[80ch] text-[13px] text-muted-foreground">
        Computed once on the locus home and served from here without re-reading the table, so it loads before the on-demand first look below does.
      </p>
      <p className="font-mono text-[12.5px] tabular">
        <span className="text-signal">{look.up.toLocaleString()} higher</span> · <span className="text-control">{look.down.toLocaleString()} lower</span> in {look.n_case} {look.case.join(", ")} than {look.n_control} {look.control.join(", ")}
        <span className="text-muted-foreground"> · {look.tested.toLocaleString()} {unit}s tested · q &lt; {look.q}, |log2FC| ≥ {look.lfc}</span>
      </p>
      {view.people && (
        <p className="text-[12.5px] text-muted-foreground">
          {view.people.total} {view.people.field.toLowerCase()}s{typeof view.people.case === "number" && typeof view.people.control === "number" && ` (${view.people.case} case, ${view.people.control} control)`} across {view.people.samples} samples.
        </p>
      )}
      {look.gene_sampled && <p className="text-[12.5px] text-muted-foreground">The plot shows the most significant {look.genes.length.toLocaleString()} of the tested {unit}s; the full list is in the table below.</p>}
      <Volcano look={look} ringed={new Set()} />
      <div className="grid content-start gap-6 sm:grid-cols-2 sm:gap-10">
        <TopList accession={accession} title={`Higher in ${look.case.join(", ")}`} genes={look.genes.filter((g) => hits(g) && g[1] > 0)} tone="signal" feature={unit} />
        <TopList accession={accession} title={`Higher in ${look.control.join(", ")}`} genes={look.genes.filter((g) => hits(g) && g[1] < 0)} tone="control" feature={unit} />
      </div>
      <StageCommands text={view.ssh} />
      <p className="max-w-[80ch] text-[12px] leading-relaxed text-muted-foreground">
        {look.method} {view.precomputed_at.slice(0, 10)}. A screen for direction, not a replacement for {unit === "gene" ? "DESeq2 or limma" : "the authors' statistics"}.
      </p>
    </section>
  );
}

function StageCommands({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1600);
    return () => clearTimeout(t);
  }, [copied]);
  return (
    <div className="grid min-w-0 gap-1.5 border-l-2 border-foreground pl-3">
      <p className="text-[12.5px] text-muted-foreground">On an Iridis account, stage this study&apos;s table from the locus home and pull it back to this machine:</p>
      <pre className="max-h-96 overflow-auto font-mono text-[12px] leading-relaxed">{text}</pre>
      <button type="button" onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true))} className={cn("w-fit text-xs font-medium", LINK)}>
        {copied ? "copied" : "copy"}
      </button>
      <p className="text-[12px] text-muted-foreground">No Iridis account? <a href="#files" className={MUTED_LINK}>Files</a> lists the locus-processed versions with their downloads.</p>
    </div>
  );
}
