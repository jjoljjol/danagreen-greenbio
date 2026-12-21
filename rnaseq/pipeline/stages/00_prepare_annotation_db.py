#!/usr/bin/env python3
"""Optional prep tool: build a normalized strand-aware intron TSV from a GTF.

Usage:
  python3 pipeline/stages/00_prepare_annotation_db.py --gtf genes.gtf[.gz] \
      --out-tsv out/db/annotation/refseq_introns.tsv --out-meta out/db/annotation/refseq_introns.meta.json \
      [--assembly-report assembly_report.txt] [--name refseq]

This is the standard-pipeline equivalent of out/junctiondb/tools/build_annotation_introns.py.
Existing normalized RefSeq/Ensembl intron TSVs are used as-is during setup validation.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402


def build_map(path):
    cmap = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 10:
                continue
            role, assigned, genbank, refseq, ucsc = p[1], p[2], p[4], p[6], p[9] if len(p) > 9 else ""
            if refseq and refseq != "na":
                for v in (genbank, ucsc, refseq):
                    if v and v != "na":
                        cmap[v] = refseq
                if role == "assembled-molecule" and assigned and assigned != "na":
                    cmap[assigned] = refseq
    return cmap


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gtf", required=True)
    ap.add_argument("--out-tsv", required=True)
    ap.add_argument("--out-meta", required=True)
    ap.add_argument("--assembly-report", default=None)
    ap.add_argument("--name", default="annotation")
    args = ap.parse_args()
    gtf = pl.abs_path(args.gtf)
    cmap = build_map(pl.abs_path(args.assembly_report)) if args.assembly_report else {}
    opener = gzip.open if str(gtf).endswith(".gz") else open
    exons = defaultdict(list)
    used_chroms = set()
    with opener(gtf, "rt", encoding="utf-8") as f:
        for line in f:
            if not line or line[0] == "#":
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 9 or p[2] != "exon":
                continue
            ch = cmap.get(p[0], p[0]) if cmap else p[0]
            m = re.search(r'transcript_id "([^"]+)"', p[8])
            if not m:
                continue
            tid = m.group(1)
            strand = p[6]
            exons[(tid, ch, strand)].append((int(p[3]), int(p[4])))
            used_chroms.add(ch)
    introns = set()
    transcripts = 0
    for (tid, ch, strand), ex in exons.items():
        transcripts += 1
        ex = sorted(set(ex))
        cur_end = ex[0][1]
        for s, e in ex[1:]:
            if s > cur_end + 1:
                introns.add((ch, cur_end + 1, s - 1, strand))
            cur_end = max(cur_end, e)
    out_tsv = Path(args.out_tsv)
    out_meta = Path(args.out_meta)
    pl.ensure_dir(out_tsv.parent)
    pl.ensure_dir(out_meta.parent)
    with open(out_tsv, "w", encoding="utf-8") as f:
        for ch, s, e, strand in sorted(introns):
            f.write(f"{ch}\t{s}\t{e}\t{strand}\n")
    meta = {
        "name": args.name,
        "source_gtf": pl.rel_path(gtf),
        "source_gtf_sha256": pl.sha256_file(gtf),
        "assembly_report": pl.rel_path(pl.abs_path(args.assembly_report)) if args.assembly_report else None,
        "mapped_chromosomes": sorted(used_chroms),
        "transcripts": transcripts,
        "unique_introns_strand_aware": len(introns),
        "unique_introns_coordinate_only": len({(a, b, c) for a, b, c, _ in introns}),
        "output_tsv_sha256": pl.sha256_file(out_tsv),
        "chrom_map_entries": len(cmap),
        "note": "GTF exon pairs -> intron (prev_exon_end+1 .. next_exon_start-1); strand-aware.",
    }
    pl.write_json(out_meta, meta)
    print(f"[00_prepare_annotation_db] {args.name} transcripts={transcripts} introns={len(introns)} out={pl.rel_path(out_tsv)}", flush=True)


if __name__ == "__main__":
    main()
