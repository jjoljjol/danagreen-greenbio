#!/usr/bin/env python3
"""Stage 05: junction extraction validation and config-driven junction DB gate.

Rules (same as scripts/classify_junctions_db.py):
  * Annotation DB with strand: primary match is strand-aware (chrom,start,end,strand).
    All DBs also get an agnostic (chrom,start,end) sensitivity flag.
  * Strandless DB (NCBI SRA tracks): primary match is strand-agnostic.
  * baseline 3-class uses annotation + filtered DBs only.
  * standard 3-class uses annotation + filtered + unfiltered configured DBs.
  * unfiltered-only absorbed junctions are tagged filtered_unconfirmed=1.
  * If no measurement DB exists -> annotation-only fallback (2-stage), no truly novel call.

Standalone:
  python3 pipeline/stages/05_junction_gate.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402

BASELINE_OVERLAP_COLUMNS_FIXED = [
    "sample", "rows", "n_refseq", "n_ensembl", "n_ncbi_sra_filtered_aggregate", "n_ncbi_sra_filtered_unique_hits",
    "pair_ensembl&ncbi_sra_filtered_aggregate", "pair_ensembl&ncbi_sra_filtered_unique_hits",
    "pair_ncbi_sra_filtered_aggregate&ncbi_sra_filtered_unique_hits", "pair_refseq&ensembl",
    "pair_refseq&ncbi_sra_filtered_aggregate", "pair_refseq&ncbi_sra_filtered_unique_hits",
    "n_any_annotation", "n_any_measurement", "n_both_annotation_measurement",
    "n_all_annotations", "n_all_measurements", "n_all_dbs", "n_known_but_unannotated",
    "n_truly_novel", "n_annotation_strand_agnostic",
]


def load_db(db):
    sw, sa = set(), set()
    with open(db["path_abs"], "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if p[0].lower() == "chrom" or len(p) < 3:
                continue
            try:
                ch, s, e = p[0], int(p[1]), int(p[2])
            except ValueError:
                continue
            sa.add((ch, s, e))
            if len(p) >= 4 and p[3].strip() in ("+", "-"):
                sw.add((ch, s, e, p[3].strip()))
    return {"sw": sw, "sa": sa, "has_strand": bool(sw)}


def pct(n, d):
    return round(100.0 * n / d, 4) if d else None


DENOVO_SUMMARY_FIELDS = [
    "sample", "analysis_mode", "total_junctions", "shallow_candidate_n", "shallow_candidate_pct",
    "canonical_support_ge3_n", "canonical_support_lt3_n", "noncanonical_n", "filtered_out_n",
    "reference_status", "public_novel_claim_allowed",
]
DENOVO_CANDIDATE_FIELDS = [
    "chrom", "intron_start", "intron_end", "strand", "donor_acceptor", "canonical_class",
    "n_samples_support_ge3", "n_samples_observed", "max_support", "total_support", "sample_supports",
    "support_stratum", "reference_status", "public_novel_claim_allowed",
]
INTERNAL_SUMMARY_FIELDS = [
    "sample", "analysis_mode", "total_junctions", "panel_known_n", "panel_known_pct",
    "sample_private_n", "sample_private_pct", "loo_panel_known_n", "loo_panel_known_pct",
    "panel_rule", "independent_validation", "reference_status",
]
INTERNAL_MEMBER_FIELDS = [
    "chrom", "intron_start", "intron_end", "strand", "donor_acceptor", "canonical_class",
    "n_samples_observed_pass", "n_samples_observed_any", "supporting_samples", "total_support",
    "max_support", "support_stratum",
]


def run_denovo_shallow(cfg, outdir):
    gdir = pl.ensure_dir(outdir / "gate")
    cdir = pl.ensure_dir(gdir / "junction_classified")
    thr = cfg["thresholds"]
    high = int(thr.get("high_support", 3))
    low_max = int(thr.get("low_support_max", 2))
    canonical_motif = str(thr.get("canonical_motif", "GT-AG"))
    low_label = str(thr.get("low_support_label", "support_1_2"))
    high_label = str(thr.get("high_support_label", "support_ge3"))
    sample_order = [s["sample"] for s in cfg["_samples"]]
    candidates = {}
    summary_rows = []
    totals = collections.Counter()
    header_out = [
        "sample", "chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor",
        "canonical", "support_stratum", "shallow_candidate", "filter_reason", "category_final",
        "evidence_class", "reference_status", "public_novel_claim_allowed",
    ]
    for sample in cfg["_samples"]:
        sname = sample["sample"]
        jpath = Path(sample["junction_tsv_abs"])
        if not jpath.exists():
            raise SystemExit(f"junction TSV missing: {jpath}")
        counts = collections.Counter()
        seen_keys = set()
        duplicates = 0
        gz_path = cdir / f"{sname}_junction_db_classified.tsv.gz"
        with open(jpath, "r", encoding="utf-8") as f, gzip.open(gz_path, "wt", encoding="utf-8", newline="") as gz:
            raw_header = f.readline().rstrip("\n").split("\t")
            if raw_header[:6] != ["chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor"]:
                raise SystemExit(f"unexpected junction TSV header in {jpath}: {raw_header}")
            gz.write("\t".join(header_out) + "\n")
            for line in f:
                if not line.strip():
                    continue
                q = line.rstrip("\n").split("\t")
                if len(q) < 6:
                    continue
                chrom, st_s, en_s, strand, sup_s, motif = q[:6]
                st, en, support = int(st_s), int(en_s), int(sup_s)
                key = (chrom, st, en, strand)
                if key in seen_keys:
                    duplicates += 1
                seen_keys.add(key)
                canonical = (motif == canonical_motif)
                pass_candidate = canonical and support >= high
                if pass_candidate:
                    category = "shallow_candidate"
                    filter_reason = "pass"
                    evidence = "denovo_shallow_unverified_candidate"
                else:
                    category = "below_shallow_threshold"
                    if canonical:
                        filter_reason = "canonical_support_lt3"
                    elif support >= high:
                        filter_reason = "noncanonical"
                    else:
                        filter_reason = "noncanonical_support_lt3"
                    evidence = "denovo_shallow_filtered_out"
                if not canonical:
                    counts["noncanonical"] += 1
                else:
                    if support >= high:
                        counts["canonical_support_ge3"] += 1
                    else:
                        counts["canonical_support_lt3"] += 1
                counts["total"] += 1
                counts["candidates"] += 1 if pass_candidate else 0
                counts["filtered_out"] += 1 if not pass_candidate else 0
                sup_stratum = low_label if support <= low_max else high_label
                row = [
                    sname, chrom, st, en, strand, support, motif, "yes" if canonical else "no", sup_stratum,
                    1 if pass_candidate else 0, filter_reason, category, evidence,
                    "참조 대비 검증 불가", "no",
                ]
                gz.write("\t".join(map(str, row)) + "\n")
                if pass_candidate:
                    rec = candidates.setdefault(key, {"supports": {}, "motif": motif})
                    rec["supports"][sname] = support
        if duplicates:
            raise SystemExit(f"{sname}: duplicate (chrom,start,end,strand) keys found: {duplicates}")
        total = counts["total"]
        summary_rows.append({
            "sample": sname, "analysis_mode": "denovo_shallow", "total_junctions": total,
            "shallow_candidate_n": counts["candidates"], "shallow_candidate_pct": pct(counts["candidates"], total),
            "canonical_support_ge3_n": counts["canonical_support_ge3"],
            "canonical_support_lt3_n": counts["canonical_support_lt3"],
            "noncanonical_n": counts["noncanonical"], "filtered_out_n": counts["filtered_out"],
            "reference_status": "참조 대비 검증 불가", "public_novel_claim_allowed": "no",
        })
        totals["total"] += total
        totals["candidates"] += counts["candidates"]
        totals["canonical_support_ge3"] += counts["canonical_support_ge3"]
        totals["canonical_support_lt3"] += counts["canonical_support_lt3"]
        totals["noncanonical"] += counts["noncanonical"]
        totals["filtered_out"] += counts["filtered_out"]
        pl.print_stage("05_junction_gate",
                       f"{sname} mode=denovo_shallow rows={total} candidates={counts['candidates']} "
                       f"canonical_lt3={counts['canonical_support_lt3']} noncanonical={counts['noncanonical']}")

    candidate_rows = []
    for key, rec in candidates.items():
        chrom, st, en, strand = key
        supports = rec["supports"]
        n_sup = len(supports)
        max_sup = max(supports.values()) if supports else 0
        total_sup = sum(supports.values())
        sample_supports = ";".join(f"{s}:{supports[s]}" for s in sample_order if s in supports)
        candidate_rows.append({
            "chrom": chrom, "intron_start": st, "intron_end": en, "strand": strand,
            "donor_acceptor": rec["motif"], "canonical_class": "canonical_GT_AG",
            "n_samples_support_ge3": n_sup, "n_samples_observed": n_sup,
            "max_support": max_sup, "total_support": total_sup, "sample_supports": sample_supports,
            "support_stratum": high_label if max_sup >= high else low_label,
            "reference_status": "참조 대비 검증 불가", "public_novel_claim_allowed": "no",
        })
    candidate_rows.sort(key=lambda r: (-int(r["n_samples_support_ge3"]), -int(r["max_support"]),
                                       -int(r["total_support"]), r["chrom"], int(r["intron_start"]),
                                       int(r["intron_end"]), r["strand"]))
    pl.write_tsv(gdir / "denovo_shallow_summary.tsv", summary_rows, fieldnames=DENOVO_SUMMARY_FIELDS)
    pl.write_tsv(gdir / "per_sample_summary.tsv", summary_rows, fieldnames=DENOVO_SUMMARY_FIELDS)
    pl.write_tsv(gdir / "denovo_shallow_candidates.tsv", candidate_rows, fieldnames=DENOVO_CANDIDATE_FIELDS)
    align_status = {}
    asp = outdir / "align" / "align_status.json"
    if asp.exists():
        try:
            align_status = pl.read_json(asp)
        except Exception:
            align_status = {}
    gate_summary = {
        "analysis_mode": "denovo_shallow",
        "fallback_notice": pl.DENOVO_NOTICE,
        "reference_status": "참조 대비 검증 불가",
        "public_novel_claim_allowed": False,
        "requires_orthogonal_validation_before_public_claim": True,
        "mode": cfg["_mode"],
        "thresholds": thr,
        "candidate_rule": {
            "source": "aligner seeding/seed-chain junction TSV without annotation or empirical junction DB gate",
            "donor_acceptor": canonical_motif, "min_support": high,
            "rule": f"donor_acceptor=={canonical_motif} & support>={high}",
            "label": "shallow_candidate (exploratory, not a public novel-junction claim)",
        },
        "alignment": {"mode": align_status.get("mode", cfg["_mode"]),
                      "guide_mode": align_status.get("guide_mode", ""),
                      "samples_executed_aligner": sum(1 for v in (align_status.get("samples") or {}).values() if v.get("executed_aligner"))},
        "databases": [],
        "samples": summary_rows,
        "totals": {
            "total_junctions": totals["total"], "shallow_candidate_n": totals["candidates"],
            "shallow_candidate_rows": totals["candidates"], "union_candidates": len(candidate_rows),
            "canonical_support_ge3_n": totals["canonical_support_ge3"],
            "canonical_support_lt3_n": totals["canonical_support_lt3"],
            "noncanonical_n": totals["noncanonical"], "filtered_out_n": totals["filtered_out"],
        },
        "config": pl.rel_path(cfg["_config_path_abs"]),
        "config_sha256": cfg["_config_sha256"],
        "sample_sheet": pl.rel_path(cfg["_sample_sheet_abs"]),
    }
    pl.write_json(gdir / "gate_summary.json", gate_summary)
    print(f"[05_junction_gate] analysis_mode=denovo_shallow samples={len(summary_rows)} "
          f"total={totals['total']} candidate_rows={totals['candidates']} union_candidates={len(candidate_rows)} "
          f"canonical_support_lt3={totals['canonical_support_lt3']} noncanonical={totals['noncanonical']}", flush=True)
    print(f"[05_junction_gate] {pl.DENOVO_NOTICE}", flush=True)


def run_internal_panel(cfg, outdir):
    gdir = pl.ensure_dir(outdir / "gate")
    cdir = pl.ensure_dir(gdir / "junction_classified")
    sample_order = [s["sample"] for s in cfg["_samples"]]
    if len(sample_order) < 2:
        raise SystemExit("internal_panel requires at least 2 same-species samples; single sample unsupported")
    thr = cfg["thresholds"]
    high = int(thr.get("high_support", 3))
    low_max = int(thr.get("low_support_max", 2))
    low_label = str(thr.get("low_support_label", "support_1_2"))
    high_label = str(thr.get("high_support_label", "support_ge3"))
    ip = cfg["_internal_panel_cfg"]
    min_obs = int(ip["min_samples_observed"])
    per_min_sup = int(ip["per_sample_min_support"])
    canonical_motif = str(ip.get("canonical_motif", thr.get("canonical_motif", "GT-AG")))
    leave_one_out = bool(ip.get("leave_one_sample_out", True))
    if min_obs < 2:
        raise SystemExit(f"internal_panel min_samples_observed must be >= 2, got {min_obs}")
    if min_obs > len(sample_order):
        raise SystemExit(f"internal_panel min_samples_observed={min_obs} exceeds sample count {len(sample_order)}")

    sample_jpaths = {}
    seen_any = {}
    pass_samples = {}
    # Pass 1: collect panel membership from all samples using configured canonical + support thresholds.
    for sample in cfg["_samples"]:
        sname = sample["sample"]
        jpath = Path(sample["junction_tsv_abs"])
        if not jpath.exists():
            raise SystemExit(f"junction TSV missing: {jpath}")
        sample_jpaths[sname] = jpath
        seen_keys = set()
        duplicates = 0
        with open(jpath, "r", encoding="utf-8") as f:
            raw_header = f.readline().rstrip("\n").split("\t")
            if raw_header[:6] != ["chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor"]:
                raise SystemExit(f"unexpected junction TSV header in {jpath}: {raw_header}")
            for line in f:
                if not line.strip():
                    continue
                q = line.rstrip("\n").split("\t")
                if len(q) < 6:
                    continue
                chrom, st_s, en_s, strand, sup_s, motif = q[:6]
                key = (chrom, int(st_s), int(en_s), strand)
                if key in seen_keys:
                    duplicates += 1
                seen_keys.add(key)
                seen_any.setdefault(key, set()).add(sname)
                if motif == canonical_motif and int(sup_s) >= per_min_sup:
                    pass_samples.setdefault(key, {})[sname] = int(sup_s)
        if duplicates:
            raise SystemExit(f"{sname}: duplicate (chrom,start,end,strand) keys found: {duplicates}")

    panel_keys = {k for k, v in pass_samples.items() if len(v) >= min_obs}
    member_rows = []
    for key in sorted(panel_keys, key=lambda k: (k[0], int(k[1]), int(k[2]), k[3])):
        chrom, st, en, strand = key
        supp = pass_samples[key]
        max_sup = max(supp.values()) if supp else 0
        member_rows.append({
            "chrom": chrom, "intron_start": st, "intron_end": en, "strand": strand,
            "donor_acceptor": canonical_motif, "canonical_class": "canonical_GT_AG",
            "n_samples_observed_pass": len(supp),
            "n_samples_observed_any": len(seen_any.get(key, set())),
            "supporting_samples": ";".join(f"{s}:{supp[s]}" for s in sample_order if s in supp),
            "total_support": sum(supp.values()), "max_support": max_sup,
            "support_stratum": high_label if max_sup >= high else low_label,
        })

    header_out = [
        "sample", "chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor",
        "canonical", "support_stratum", "panel_member", "panel_status", "evidence_class",
        "n_samples_observed_pass", "n_samples_observed_any", "n_other_samples_pass", "panel_known_loo",
        "independent_validation", "reference_status", "public_novel_claim_allowed",
    ]
    summary_rows = []
    totals = collections.Counter()
    panel_rule = f"canonical {canonical_motif} & support>={per_min_sup} in >={min_obs} samples"
    # Pass 2: classify every sample junction as panel_known or sample_private.
    for sample in cfg["_samples"]:
        sname = sample["sample"]
        jpath = sample_jpaths[sname]
        counts = collections.Counter()
        gz_path = cdir / f"{sname}_junction_db_classified.tsv.gz"
        with open(jpath, "r", encoding="utf-8") as f, gzip.open(gz_path, "wt", encoding="utf-8", newline="") as gz:
            f.readline()
            gz.write("\t".join(header_out) + "\n")
            for line in f:
                if not line.strip():
                    continue
                q = line.rstrip("\n").split("\t")
                if len(q) < 6:
                    continue
                chrom, st_s, en_s, strand, sup_s, motif = q[:6]
                st, en, support = int(st_s), int(en_s), int(sup_s)
                key = (chrom, st, en, strand)
                in_panel = key in panel_keys
                n_pass = len(pass_samples.get(key, {}))
                n_any = len(seen_any.get(key, set()))
                sample_passed = sname in pass_samples.get(key, {})
                n_other = n_pass - (1 if sample_passed else 0)
                loo_known = in_panel and (not leave_one_out or n_other >= min_obs)
                panel_status = "panel_known" if in_panel else "sample_private"
                evidence = "internal_panel_known" if in_panel else "internal_panel_sample_private"
                sup_stratum = low_label if support <= low_max else high_label
                canonical = (motif == canonical_motif)
                row = [
                    sname, chrom, st, en, strand, support, motif, "yes" if canonical else "no", sup_stratum,
                    1 if in_panel else 0, panel_status, evidence,
                    n_pass, n_any, n_other, "yes" if loo_known else "no",
                    "no", "internal_reference_panel_not_independent_validation", "no",
                ]
                gz.write("\t".join(map(str, row)) + "\n")
                counts["total"] += 1
                counts["panel_known"] += 1 if in_panel else 0
                counts["sample_private"] += 0 if in_panel else 1
                counts["loo_known"] += 1 if loo_known else 0
        total = counts["total"]
        summary_rows.append({
            "sample": sname, "analysis_mode": "internal_panel", "total_junctions": total,
            "panel_known_n": counts["panel_known"], "panel_known_pct": pct(counts["panel_known"], total),
            "sample_private_n": counts["sample_private"], "sample_private_pct": pct(counts["sample_private"], total),
            "loo_panel_known_n": counts["loo_known"], "loo_panel_known_pct": pct(counts["loo_known"], total),
            "panel_rule": panel_rule, "independent_validation": "no",
            "reference_status": "internal_reference_panel_not_independent_validation",
        })
        totals["total"] += total
        totals["panel_known"] += counts["panel_known"]
        totals["sample_private"] += counts["sample_private"]
        totals["loo_known"] += counts["loo_known"]
        pl.print_stage("05_junction_gate",
                       f"{sname} mode=internal_panel rows={total} panel_known={counts['panel_known']} "
                       f"sample_private={counts['sample_private']}")

    pl.write_tsv(gdir / "internal_panel_members.tsv", member_rows, fieldnames=INTERNAL_MEMBER_FIELDS)
    pl.write_tsv(gdir / "internal_panel_summary.tsv", summary_rows, fieldnames=INTERNAL_SUMMARY_FIELDS)
    pl.write_tsv(gdir / "per_sample_summary.tsv", summary_rows, fieldnames=INTERNAL_SUMMARY_FIELDS)
    summary_json = {
        "analysis_mode": "internal_panel",
        "fallback_notice": pl.INTERNAL_PANEL_NOTICE,
        "reference_status": "internal_reference_panel_not_independent_validation",
        "independent_validation": False,
        "single_sample_supported": False,
        "public_novel_claim_allowed": False,
        "mode": cfg["_mode"],
        "thresholds": {**thr, "internal_panel": ip},
        "panel_definition": {
            "rule": panel_rule, "min_samples_observed": min_obs,
            "per_sample_min_support": per_min_sup, "canonical_motif": canonical_motif,
            "leave_one_sample_out": leave_one_out,
            "classification": "panel_known if junction is in the internal reference panel; else sample_private",
        },
        "sample_count": len(sample_order),
        "panel_size": len(panel_rows := panel_keys),
        "samples": summary_rows,
        "totals": {
            "total_junctions": totals["total"], "panel_known_n": totals["panel_known"],
            "sample_private_n": totals["sample_private"], "loo_panel_known_n": totals["loo_known"],
        },
        "config": pl.rel_path(cfg["_config_path_abs"]),
        "config_sha256": cfg["_config_sha256"],
        "sample_sheet": pl.rel_path(cfg["_sample_sheet_abs"]),
    }
    pl.write_json(gdir / "internal_panel_summary.json", summary_json)
    gate_summary = {
        "analysis_mode": "internal_panel",
        "fallback_notice": pl.INTERNAL_PANEL_NOTICE,
        "reference_status": "internal_reference_panel_not_independent_validation",
        "independent_validation": False,
        "single_sample_supported": False,
        "public_novel_claim_allowed": False,
        "mode": cfg["_mode"],
        "thresholds": {**thr, "internal_panel": ip},
        "panel_definition": summary_json["panel_definition"],
        "panel_size": summary_json["panel_size"],
        "sample_count": len(sample_order),
        "databases": [],
        "samples": summary_rows,
        "totals": summary_json["totals"],
        "config": pl.rel_path(cfg["_config_path_abs"]),
        "config_sha256": cfg["_config_sha256"],
        "sample_sheet": pl.rel_path(cfg["_sample_sheet_abs"]),
    }
    pl.write_json(gdir / "gate_summary.json", gate_summary)
    print(f"[05_junction_gate] analysis_mode=internal_panel samples={len(summary_rows)} panel_members={len(panel_keys)} "
          f"total={totals['total']} panel_known={totals['panel_known']} sample_private={totals['sample_private']}", flush=True)
    print(f"[05_junction_gate] {pl.INTERNAL_PANEL_NOTICE}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    if cfg["_analysis_mode"] == "denovo_shallow":
        run_denovo_shallow(cfg, outdir)
        return
    if cfg["_analysis_mode"] == "internal_panel":
        run_internal_panel(cfg, outdir)
        return
    gdir = pl.ensure_dir(outdir / "gate")
    cdir = pl.ensure_dir(gdir / "junction_classified")
    thr = cfg["thresholds"]
    high = int(thr.get("high_support", 3))
    low_max = int(thr.get("low_support_max", 2))
    canonical_motif = str(thr.get("canonical_motif", "GT-AG"))
    low_label = str(thr.get("low_support_label", "support_1_2"))
    high_label = str(thr.get("high_support_label", "support_ge3"))
    all_dbs = cfg["_databases"]
    ann_dbs = cfg["_annotation_dbs"]
    filt_dbs = cfg["_filtered_dbs"]
    unf_dbs = cfg["_unfiltered_dbs"]
    ann_names = [d["name"] for d in ann_dbs]
    filt_names = [d["name"] for d in filt_dbs]
    unf_names = [d["name"] for d in unf_dbs]
    all_names = [d["name"] for d in all_dbs]
    analysis_mode = cfg["_analysis_mode"]
    full_3class = analysis_mode == "full_3class"
    panel = list(cfg["_panel_chroms"])
    panel_set = set(panel)
    # Prefer the canonical catfish unfiltered names for sensitivity fields; otherwise use first two.
    unf_agg_name = "ncbi_sra_unfiltered_aggregate" if "ncbi_sra_unfiltered_aggregate" in unf_names else (unf_names[0] if unf_names else "")
    unf_uniq_name = "ncbi_sra_unfiltered_unique_hits" if "ncbi_sra_unfiltered_unique_hits" in unf_names else (unf_names[1] if len(unf_names) > 1 else "")
    fagg_name = "ncbi_sra_filtered_aggregate" if "ncbi_sra_filtered_aggregate" in filt_names else (filt_names[0] if filt_names else "")
    funiq_name = "ncbi_sra_filtered_unique_hits" if "ncbi_sra_filtered_unique_hits" in filt_names else (filt_names[1] if len(filt_names) > 1 else "")
    ref_name = "refseq" if "refseq" in ann_names else (ann_names[0] if ann_names else "")
    ens_name = "ensembl" if "ensembl" in ann_names else (ann_names[1] if len(ann_names) > 1 else "")

    dbs = []
    for d in all_dbs:
        ld = load_db(d)
        if bool(ld["has_strand"]) != bool(d["has_strand"]):
            raise SystemExit(f"DB strand mismatch in stage 05: {d['name']} config={d['has_strand']} file={ld['has_strand']}")
        dbs.append({**d, **ld})
    db_by_name = {d["name"]: d for d in dbs}

    per_sample_rows = []
    alias_rows = []
    panel_summary_rows = []
    panel_alias_rows = []
    panel_transition_counter = collections.Counter()
    panel_overlap_rows = []
    overlap_rows = []
    transition_counter = collections.Counter()
    totals = collections.Counter()
    sample_summaries = []

    for sample in cfg["_samples"]:
        sname = sample["sample"]
        jpath = Path(sample["junction_tsv_abs"])
        if not jpath.exists():
            raise SystemExit(f"junction TSV missing: {jpath}")
        counts = collections.Counter()
        prio_baseline = 0
        prio_standard = 0
        panel_counts = collections.Counter()
        panel_prio_baseline = 0
        panel_prio_absorbed = 0
        panel_prio_remaining = 0
        panel_prio_absorbed_agg = 0
        panel_prio_absorbed_uniq = 0
        panel_prio_absorbed_both = 0
        panel_pairs = collections.Counter()
        db_primary = collections.Counter()
        db_agnostic = collections.Counter()
        db_sole_base = collections.Counter()
        db_sole_std = collections.Counter()
        db_mismatch = collections.Counter()
        panel_db_primary = collections.Counter()
        panel_db_sole = collections.Counter()
        base_pairs = collections.Counter()
        ann_agnostic_annotated = 0
        seen_keys = set()
        duplicate_keys = 0
        n_rows = 0

        gz_path = cdir / f"{sname}_junction_db_classified.tsv.gz"
        header_out = (
            ["sample", "chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor",
             "canonical", "support_stratum"]
            + [f"{n}_primary" for n in all_names] + [f"{n}_agnostic" for n in all_names]
            + ["annotation_any", "annotation_agnostic_any", "filtered_any", "unfiltered_any", "measurement_any",
               "category_baseline", "category_standard", "category_final", "unfiltered_absorbed",
               "filtered_unconfirmed", "evidence_class", "panel_member"]
        )
        with open(jpath, "r", encoding="utf-8") as f, gzip.open(gz_path, "wt", encoding="utf-8", newline="") as gz:
            raw_header = f.readline().rstrip("\n").split("\t")
            if raw_header[:6] != ["chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor"]:
                raise SystemExit(f"unexpected junction TSV header in {jpath}: {raw_header}")
            gz.write("\t".join(header_out) + "\n")
            for line in f:
                if not line.strip():
                    continue
                q = line.rstrip("\n").split("\t")
                if len(q) < 6:
                    continue
                chrom, st_s, en_s, strand, sup_s, motif = q[:6]
                st, en, support = int(st_s), int(en_s), int(sup_s)
                key_sw = (chrom, st, en, strand)
                key_sa = (chrom, st, en)
                if key_sw in seen_keys:
                    duplicate_keys += 1
                seen_keys.add(key_sw)
                n_rows += 1
                flags = {}
                fits = {}
                ags = {}
                for d in dbs:
                    n = d["name"]
                    if d["has_strand"]:
                        pr = key_sw in d["sw"]
                    else:
                        pr = key_sa in d["sa"]
                    ag = key_sa in d["sa"]
                    flags[n] = pr
                    fits[n] = pr
                    ags[n] = ag
                    if pr:
                        db_primary[n] += 1
                    if ag:
                        db_agnostic[n] += 1
                    if d["has_strand"] and ag and not pr:
                        db_mismatch[n] += 1
                matched = [n for n in all_names if flags[n]]
                if len(matched) == 1:
                    db_sole_std[matched[0]] += 1
                # baseline sole is over annotation + filtered DBs
                base_matched = [n for n in ann_names + filt_names if flags[n]]
                if len(base_matched) == 1:
                    db_sole_base[base_matched[0]] += 1
                ann_any = any(flags[n] for n in ann_names)
                ann_ag_any = any(ags[n] for n in ann_names)
                filt_any = any(flags[n] for n in filt_names)
                unf_any = any(flags[n] for n in unf_names)
                meas_all = filt_any or unf_any
                if full_3class:
                    cat_base = "annotated" if ann_any else ("known_but_unannotated" if filt_any else "truly_novel")
                    cat_std = "annotated" if ann_any else ("known_but_unannotated" if meas_all else "truly_novel")
                else:
                    cat_base = "annotated" if ann_any else "unannotated"
                    cat_std = cat_base
                cat_final = cat_std
                canonical = (motif == canonical_motif)
                sup_stratum = low_label if support <= low_max else high_label
                unfiltered_absorbed = 1 if (full_3class and cat_base == "truly_novel" and cat_std == "known_but_unannotated" and unf_any) else 0
                filtered_unconfirmed = 1 if (full_3class and cat_std == "known_but_unannotated" and (not filt_any) and unf_any) else 0
                if not full_3class:
                    evidence = "annotated" if ann_any else "annotation_only_unannotated"
                elif cat_std == "annotated":
                    evidence = "annotated"
                elif cat_std == "known_but_unannotated":
                    evidence = "known_filtered_supported" if filt_any else "known_unfiltered_only_filtered_unconfirmed"
                else:
                    evidence = "truly_novel"
                if canonical and support >= high:
                    if full_3class and cat_base == "truly_novel":
                        prio_baseline += 1
                    if full_3class and cat_std == "truly_novel":
                        prio_standard += 1
                counts["total"] += 1
                counts["cat_base_" + cat_base] += 1
                counts["cat_std_" + cat_std] += 1
                counts["panel_rows"] += 1 if chrom in panel_set else 0
                if ann_ag_any:
                    ann_agnostic_annotated += 1
                if full_3class:
                    counts["newly_known"] += 1 if (cat_base == "truly_novel" and cat_std == "known_but_unannotated") else 0
                    counts["unfiltered_absorbed"] += unfiltered_absorbed
                    counts["filtered_unconfirmed"] += filtered_unconfirmed
                # baseline pairs and any/all counts
                for i in range(len(ann_names + filt_names)):
                    for j in range(i + 1, len(ann_names + filt_names)):
                        a, b = (ann_names + filt_names)[i], (ann_names + filt_names)[j]
                        if flags[a] and flags[b]:
                            base_pairs[a + "&" + b] += 1
                counts["any_annotation"] += 1 if ann_any else 0
                counts["any_filtered"] += 1 if filt_any else 0
                counts["any_unfiltered"] += 1 if unf_any else 0
                counts["any_measurement_baseline"] += 1 if filt_any else 0
                counts["any_measurement_standard"] += 1 if meas_all else 0
                counts["both_ann_base_meas"] += 1 if (ann_any and filt_any) else 0
                counts["all_annotations"] += 1 if all(flags[n] for n in ann_names) else 0
                counts["all_filtered"] += 1 if (filt_names and all(flags[n] for n in filt_names)) else 0
                counts["all_baseline"] += 1 if all(flags[n] for n in ann_names + filt_names) else 0
                if chrom in panel_set and full_3class:
                    panel_counts["rows"] += 1
                    panel_counts["cat_base_" + cat_base] += 1
                    panel_counts["cat_std_" + cat_std] += 1
                    panel_counts["newly_known"] += 1 if (cat_base == "truly_novel" and cat_std == "known_but_unannotated") else 0
                    panel_counts["newly_known_agg"] += 1 if (cat_base == "truly_novel" and flags.get(unf_agg_name, False)) else 0
                    panel_counts["newly_known_uniq"] += 1 if (cat_base == "truly_novel" and flags.get(unf_uniq_name, False)) else 0
                    panel_counts["newly_known_both"] += 1 if (cat_base == "truly_novel" and flags.get(unf_agg_name, False) and flags.get(unf_uniq_name, False)) else 0
                    panel_counts["any_annotation"] += 1 if ann_any else 0
                    panel_counts["any_filtered"] += 1 if filt_any else 0
                    panel_counts["any_unfiltered"] += 1 if unf_any else 0
                    panel_counts["any_measurement_standard"] += 1 if meas_all else 0
                    for n in all_names:
                        if flags[n]:
                            panel_db_primary[n] += 1
                    pmatched = [n for n in all_names if flags[n]]
                    if len(pmatched) == 1:
                        panel_db_sole[pmatched[0]] += 1
                    for i in range(len(all_names)):
                        for j in range(i + 1, len(all_names)):
                            a, b = all_names[i], all_names[j]
                            if flags[a] and flags[b]:
                                panel_pairs[a + "&" + b] += 1
                    p_prio_base = (cat_base == "truly_novel" and canonical and support >= high)
                    p_prio_std = (cat_std == "truly_novel" and canonical and support >= high)
                    if p_prio_base:
                        panel_prio_baseline += 1
                    if p_prio_base and not p_prio_std:
                        panel_prio_absorbed += 1
                        panel_counts["priority_absorbed"] += 1
                        if flags.get(unf_agg_name, False) and flags.get(unf_uniq_name, False):
                            panel_prio_absorbed_both += 1
                        elif flags.get(unf_agg_name, False):
                            panel_prio_absorbed_agg += 1
                        elif flags.get(unf_uniq_name, False):
                            panel_prio_absorbed_uniq += 1
                    if p_prio_std:
                        panel_prio_remaining += 1
                    panel_transition_counter[(sname, cat_base, cat_std)] += 1
                transition_counter[(sname, cat_base, cat_std)] += 1
                row = [sname, chrom, st, en, strand, support, motif, "yes" if canonical else "no", sup_stratum]
                row += [1 if flags[n] else 0 for n in all_names]
                row += [1 if ags[n] else 0 for n in all_names]
                row += [1 if ann_any else 0, 1 if ann_ag_any else 0, 1 if filt_any else 0, 1 if unf_any else 0,
                        1 if meas_all else 0, cat_base, cat_std, cat_final, unfiltered_absorbed,
                        filtered_unconfirmed, evidence, 1 if chrom in panel_set else 0]
                gz.write("\t".join(map(str, row)) + "\n")
        if duplicate_keys:
            raise SystemExit(f"{sname}: duplicate (chrom,start,end,strand) keys found: {duplicate_keys}")
        total = n_rows
        if full_3class:
            row_summary = {
                "sample": sname, "analysis_mode": analysis_mode, "total_junctions": total,
                "panel_rows": counts["panel_rows"],
                "annotated_baseline_n": counts["cat_base_annotated"], "annotated_baseline_pct": pct(counts["cat_base_annotated"], total),
                "known_baseline_n": counts["cat_base_known_but_unannotated"], "known_baseline_pct": pct(counts["cat_base_known_but_unannotated"], total),
                "truly_novel_baseline_n": counts["cat_base_truly_novel"], "truly_novel_baseline_pct": pct(counts["cat_base_truly_novel"], total),
                "priority_baseline_n": prio_baseline, "priority_baseline_pct": pct(prio_baseline, total),
                "annotation_agnostic_annotated_baseline_n": ann_agnostic_annotated,
                "annotated_standard_n": counts["cat_std_annotated"], "annotated_standard_pct": pct(counts["cat_std_annotated"], total),
                "known_standard_n": counts["cat_std_known_but_unannotated"], "known_standard_pct": pct(counts["cat_std_known_but_unannotated"], total),
                "truly_novel_standard_n": counts["cat_std_truly_novel"], "truly_novel_standard_pct": pct(counts["cat_std_truly_novel"], total),
                "priority_standard_n": prio_standard, "priority_standard_pct": pct(prio_standard, total),
                "newly_known_n": counts["newly_known"], "newly_known_pct": pct(counts["newly_known"], total),
                "unfiltered_absorbed_n": counts["unfiltered_absorbed"], "filtered_unconfirmed_n": counts["filtered_unconfirmed"],
                "priority_absorbed_n": prio_baseline - prio_standard, "priority_remaining_n": prio_standard,
                "annotation_only_unannotated_n": "",
            }
        else:
            row_summary = {
                "sample": sname, "analysis_mode": analysis_mode, "total_junctions": total, "panel_rows": counts["panel_rows"],
                "annotated_baseline_n": counts["cat_base_annotated"], "annotated_baseline_pct": pct(counts["cat_base_annotated"], total),
                "known_baseline_n": "", "known_baseline_pct": "", "truly_novel_baseline_n": "", "truly_novel_baseline_pct": "",
                "priority_baseline_n": "", "priority_baseline_pct": "",
                "annotation_agnostic_annotated_baseline_n": ann_agnostic_annotated,
                "annotated_standard_n": counts["cat_std_annotated"], "annotated_standard_pct": pct(counts["cat_std_annotated"], total),
                "known_standard_n": "", "known_standard_pct": "", "truly_novel_standard_n": "", "truly_novel_standard_pct": "",
                "priority_standard_n": "", "priority_standard_pct": "",
                "newly_known_n": "", "newly_known_pct": "", "unfiltered_absorbed_n": 0, "filtered_unconfirmed_n": 0,
                "priority_absorbed_n": "", "priority_remaining_n": "",
                "annotation_only_unannotated_n": counts["cat_base_unannotated"],
            }
        per_sample_rows.append(row_summary)
        sample_summaries.append({**row_summary, "duplicate_keys": duplicate_keys})
        totals["total"] += total
        totals["annotated_baseline"] += counts["cat_base_annotated"]
        totals["known_baseline"] += counts["cat_base_known_but_unannotated"]
        totals["truly_novel_baseline"] += counts["cat_base_truly_novel"]
        totals["priority_baseline"] += prio_baseline
        totals["annotated_standard"] += counts["cat_std_annotated"]
        totals["known_standard"] += counts["cat_std_known_but_unannotated"]
        totals["truly_novel_standard"] += counts["cat_std_truly_novel"]
        totals["priority_standard"] += prio_standard
        totals["newly_known"] += counts["newly_known"]
        totals["unfiltered_absorbed"] += counts["unfiltered_absorbed"]
        totals["filtered_unconfirmed"] += counts["filtered_unconfirmed"]
        totals["annotation_only_unannotated"] += counts["cat_base_unannotated"]

        for d in dbs:
            n = d["name"]
            alias_rows.append({
                "sample": sname, "db": n, "kind": d["kind"],
                "db_type": "annotation" if d["kind"] == "annotation" else "measurement",
                "has_strand": "yes" if d["has_strand"] else "no",
                "primary_match_mode": "strand-aware" if d["has_strand"] else "strand-agnostic",
                "scope": d.get("scope", "genome"),
                "matched_primary_n": db_primary[n], "matched_primary_pct": pct(db_primary[n], total),
                "matched_agnostic_n": db_agnostic[n], "matched_agnostic_pct": pct(db_agnostic[n], total),
                "sole_match_baseline_n": db_sole_base[n], "sole_match_standard_n": db_sole_std[n],
                "coordinate_match_strand_mismatch_n": db_mismatch[n] if d["has_strand"] else "",
            })
        if full_3class and panel:
            p_rows = counts["panel_rows"]
            panel_summary_rows.append({
                "sample": sname, "panel_rows": p_rows, "panel_pct_of_full_rows": pct(p_rows, total),
                "annotated_baseline_n": panel_counts["cat_base_annotated"], "annotated_baseline_pct": pct(panel_counts["cat_base_annotated"], p_rows),
                "known_baseline_n": panel_counts["cat_base_known_but_unannotated"], "known_baseline_pct": pct(panel_counts["cat_base_known_but_unannotated"], p_rows),
                "novel_baseline_n": panel_counts["cat_base_truly_novel"], "novel_baseline_pct": pct(panel_counts["cat_base_truly_novel"], p_rows),
                "annotated_unfiltered_n": panel_counts["cat_std_annotated"], "annotated_unfiltered_pct": pct(panel_counts["cat_std_annotated"], p_rows),
                "known_unfiltered_n": panel_counts["cat_std_known_but_unannotated"], "known_unfiltered_pct": pct(panel_counts["cat_std_known_but_unannotated"], p_rows),
                "novel_unfiltered_n": panel_counts["cat_std_truly_novel"], "novel_unfiltered_pct": pct(panel_counts["cat_std_truly_novel"], p_rows),
                "newly_known_n": panel_counts["newly_known"], "newly_known_agg_n": panel_counts["newly_known_agg"],
                "newly_known_uniq_n": panel_counts["newly_known_uniq"], "newly_known_both_n": panel_counts["newly_known_both"],
                "priority_baseline_panel_n": panel_prio_baseline,
                "priority_absorbed_n": panel_prio_absorbed,
                "priority_remaining_panel_n": panel_prio_remaining,
                "priority_absorbed_pct_of_panel_priority": pct(panel_prio_absorbed, panel_prio_baseline),
                "priority_baseline_full_n": prio_baseline,
                "priority_absorbed_pct_of_full_priority": pct(panel_prio_absorbed, prio_baseline),
            })
            for d in dbs:
                n = d["name"]
                panel_alias_rows.append({
                    "sample": sname, "db": n, "matched_n": panel_db_primary[n],
                    "matched_pct_of_panel_rows": pct(panel_db_primary[n], p_rows), "sole_match_n": panel_db_sole[n],
                })
            # sensitivity overlap row (current catfish DB naming; generic fallback zeros)
            def fl(n):
                return bool(db_by_name.get(n, {}).get("_last_flag", False))
            # Store per-panel flags needed for overlap by recomputing pair names from panel_pairs:
            # n_<name> are available in panel_db_primary; pairs are in panel_pairs.
            n_unf = panel_counts["cat_std_known_but_unannotated"] - panel_counts["known_baseline_n"] if False else None
            overlap_row = {
                "sample": sname, "panel_rows": p_rows,
                "n_refseq": panel_db_primary.get("refseq", 0), "n_ensembl": panel_db_primary.get("ensembl", 0),
                "n_ncbi_sra_filtered_aggregate": panel_db_primary.get("ncbi_sra_filtered_aggregate", 0),
                "n_ncbi_sra_filtered_unique_hits": panel_db_primary.get("ncbi_sra_filtered_unique_hits", 0),
                "n_ncbi_sra_unfiltered_aggregate": panel_db_primary.get("ncbi_sra_unfiltered_aggregate", 0),
                "n_ncbi_sra_unfiltered_unique_hits": panel_db_primary.get("ncbi_sra_unfiltered_unique_hits", 0),
                "pair_refseq&ensembl": panel_pairs.get("refseq&ensembl", panel_pairs.get("ensembl&refseq", 0)),
                "pair_refseq&filtered_agg": panel_pairs.get("refseq&ncbi_sra_filtered_aggregate", panel_pairs.get("ncbi_sra_filtered_aggregate&refseq", 0)),
                "pair_refseq&unfiltered_agg": panel_pairs.get("ncbi_sra_unfiltered_aggregate&refseq", panel_pairs.get("refseq&ncbi_sra_unfiltered_aggregate", 0)),
                "pair_ensembl&filtered_agg": panel_pairs.get("ensembl&ncbi_sra_filtered_aggregate", panel_pairs.get("ncbi_sra_filtered_aggregate&ensembl", 0)),
                "pair_ensembl&unfiltered_agg": panel_pairs.get("ensembl&ncbi_sra_unfiltered_aggregate", panel_pairs.get("ncbi_sra_unfiltered_aggregate&ensembl", 0)),
                "pair_filtered_agg&unfiltered_agg": panel_pairs.get("ncbi_sra_filtered_aggregate&ncbi_sra_unfiltered_aggregate", panel_pairs.get("ncbi_sra_unfiltered_aggregate&ncbi_sra_filtered_aggregate", 0)),
                "pair_unfiltered_agg&unfiltered_uniq": panel_pairs.get("ncbi_sra_unfiltered_aggregate&ncbi_sra_unfiltered_unique_hits", panel_pairs.get("ncbi_sra_unfiltered_unique_hits&ncbi_sra_unfiltered_aggregate", 0)),
                "any_annotation": panel_counts["cat_base_annotated"] + panel_counts["cat_std_known_but_unannotated"] * 0 if False else "",
            }
            # Directly compute overlap summary fields from category counters where possible:
            # any_annotation = annotated_baseline; any_filtered = annotated? no, compute from flags not retained.
            # We retain only compact counters; add exact needed counts during loop via panel_counts below.
            overlap_row["any_annotation"] = panel_counts["any_annotation"]
            overlap_row["any_filtered_measurement"] = panel_counts["any_filtered"]
            overlap_row["any_unfiltered_measurement"] = panel_counts["any_unfiltered"]
            overlap_row["any_measurement_all"] = panel_counts["any_measurement_standard"]
            overlap_row["novel_baseline"] = panel_counts["cat_base_truly_novel"]
            overlap_row["novel_with_unfiltered"] = panel_counts["cat_std_truly_novel"]
            overlap_row["newly_known"] = panel_counts["newly_known"]
            overlap_row["newly_known_agg"] = panel_counts["newly_known_agg"]
            overlap_row["newly_known_uniq"] = panel_counts["newly_known_uniq"]
            overlap_row["newly_known_both"] = panel_counts["newly_known_both"]
            overlap_row["priority_baseline_panel"] = panel_prio_baseline
            overlap_row["priority_absorbed"] = panel_prio_absorbed
            overlap_row["priority_remaining_panel"] = panel_prio_remaining
            panel_overlap_rows.append(overlap_row)
        # baseline overlap exact schema
        ov = {"sample": sname, "rows": total}
        for n in ann_names + filt_names:
            ov["n_" + n] = db_primary[n]
        base_all_names = ann_names + filt_names
        for i in range(len(base_all_names)):
            for j in range(i + 1, len(base_all_names)):
                a, b = base_all_names[i], base_all_names[j]
                ov["pair_" + a + "&" + b] = base_pairs[a + "&" + b]
        ov["n_any_annotation"] = counts["any_annotation"]
        ov["n_any_measurement"] = counts["any_filtered"]
        ov["n_both_annotation_measurement"] = counts["both_ann_base_meas"]
        ov["n_all_annotations"] = counts["all_annotations"]
        ov["n_all_measurements"] = counts["all_filtered"]
        ov["n_all_dbs"] = counts["all_baseline"]
        ov["n_known_but_unannotated"] = counts["cat_base_known_but_unannotated"]
        ov["n_truly_novel"] = counts["cat_base_truly_novel"]
        ov["n_annotation_strand_agnostic"] = ann_agnostic_annotated
        overlap_rows.append(ov)
        pl.print_stage("05_junction_gate", f"{sname} rows={total} base_novel={counts['cat_base_truly_novel']} std_known={counts['cat_std_known_but_unannotated']} filtered_unconfirmed={counts['filtered_unconfirmed']}")

    summary_fields = [
        "sample", "analysis_mode", "total_junctions", "panel_rows",
        "annotated_baseline_n", "annotated_baseline_pct", "known_baseline_n", "known_baseline_pct",
        "truly_novel_baseline_n", "truly_novel_baseline_pct", "priority_baseline_n", "priority_baseline_pct",
        "annotation_agnostic_annotated_baseline_n",
        "annotated_standard_n", "annotated_standard_pct", "known_standard_n", "known_standard_pct",
        "truly_novel_standard_n", "truly_novel_standard_pct", "priority_standard_n", "priority_standard_pct",
        "newly_known_n", "newly_known_pct", "unfiltered_absorbed_n", "filtered_unconfirmed_n",
        "priority_absorbed_n", "priority_remaining_n", "annotation_only_unannotated_n",
    ]
    pl.write_tsv(gdir / "per_sample_summary.tsv", per_sample_rows, fieldnames=summary_fields)
    alias_fields = [
        "sample", "db", "kind", "db_type", "has_strand", "primary_match_mode", "scope",
        "matched_primary_n", "matched_primary_pct", "matched_agnostic_n", "matched_agnostic_pct",
        "sole_match_baseline_n", "sole_match_standard_n", "coordinate_match_strand_mismatch_n",
    ]
    pl.write_tsv(gdir / "db_alias_summary.tsv", alias_rows, fieldnames=alias_fields)
    # exact existing baseline overlap schema for verification; generic configs keep dynamic names
    ov_fields = list(BASELINE_OVERLAP_COLUMNS_FIXED)
    if set(ann_names + filt_names) != {"refseq", "ensembl", "ncbi_sra_filtered_aggregate", "ncbi_sra_filtered_unique_hits"}:
        ov_fields = []
        for r in overlap_rows:
            for k in r:
                if k not in ov_fields:
                    ov_fields.append(k)
    pl.write_tsv(gdir / "baseline_db_overlap_summary.tsv", overlap_rows, fieldnames=ov_fields)
    trans_rows = [{"sample": s, "baseline_category": b, "standard_category": st, "n": n}
                  for (s, b, st), n in sorted(transition_counter.items())]
    pl.write_tsv(gdir / "transition_matrix.tsv", trans_rows, fieldnames=["sample", "baseline_category", "standard_category", "n"])
    if full_3class and panel:
        panel_fields = [
            "sample", "panel_rows", "panel_pct_of_full_rows",
            "annotated_baseline_n", "annotated_baseline_pct", "known_baseline_n", "known_baseline_pct",
            "novel_baseline_n", "novel_baseline_pct", "annotated_unfiltered_n", "annotated_unfiltered_pct",
            "known_unfiltered_n", "known_unfiltered_pct", "novel_unfiltered_n", "novel_unfiltered_pct",
            "newly_known_n", "newly_known_agg_n", "newly_known_uniq_n", "newly_known_both_n",
            "priority_baseline_panel_n", "priority_absorbed_n", "priority_remaining_panel_n",
            "priority_absorbed_pct_of_panel_priority", "priority_baseline_full_n", "priority_absorbed_pct_of_full_priority",
        ]
        pl.write_tsv(gdir / "panel5_summary.tsv", panel_summary_rows, fieldnames=panel_fields)
        pl.write_tsv(gdir / "panel5_db_alias_summary.tsv", panel_alias_rows,
                    fieldnames=["sample", "db", "matched_n", "matched_pct_of_panel_rows", "sole_match_n"])
        pt_rows = [{"sample": s, "baseline_4db_category": b, "with_unfiltered_panel_category": st, "n": n}
                   for (s, b, st), n in sorted(panel_transition_counter.items()) if n]
        pl.write_tsv(gdir / "panel5_transition_matrix.tsv", pt_rows,
                    fieldnames=["sample", "baseline_4db_category", "with_unfiltered_panel_category", "n"])
        po_fields = [
            "sample", "panel_rows", "n_refseq", "n_ensembl", "n_ncbi_sra_filtered_aggregate",
            "n_ncbi_sra_filtered_unique_hits", "n_ncbi_sra_unfiltered_aggregate", "n_ncbi_sra_unfiltered_unique_hits",
            "pair_refseq&ensembl", "pair_refseq&filtered_agg", "pair_refseq&unfiltered_agg",
            "pair_ensembl&filtered_agg", "pair_ensembl&unfiltered_agg", "pair_filtered_agg&unfiltered_agg",
            "pair_unfiltered_agg&unfiltered_uniq", "any_annotation", "any_filtered_measurement",
            "any_unfiltered_measurement", "any_measurement_all", "novel_baseline", "novel_with_unfiltered",
            "newly_known", "newly_known_agg", "newly_known_uniq", "newly_known_both",
            "priority_baseline_panel", "priority_absorbed", "priority_remaining_panel",
        ]
        pl.write_tsv(gdir / "panel5_db_overlap_summary.tsv", panel_overlap_rows, fieldnames=po_fields)

    gate_summary = {
        "analysis_mode": analysis_mode,
        "fallback_notice": cfg["_fallback_notice"],
        "mode": cfg["_mode"],
        "thresholds": thr,
        "unfiltered_screen_scope": "panel_only" if cfg["_has_unfiltered"] else "none" if not full_3class else "not_configured",
        "panel_chroms": panel,
        "unfiltered_scope_note": "Unfiltered NCBI tracks (T2670728/T2670729) were collected only for the 5-chromosome panel; chromosomes outside the panel are not screened for unfiltered evidence." if cfg["_has_unfiltered"] else "",
        "databases": [{"name": d["name"], "kind": d["kind"], "has_strand": d["has_strand"], "scope": d.get("scope", "genome"), "path": pl.rel_path(d["path_abs"])} for d in dbs],
        "totals": dict(totals),
        "samples": sample_summaries,
        "config": pl.rel_path(cfg["_config_path_abs"]),
        "config_sha256": cfg["_config_sha256"],
        "sample_sheet": pl.rel_path(cfg["_sample_sheet_abs"]),
    }
    pl.write_json(gdir / "gate_summary.json", gate_summary)
    # update panel overlap counters that need flags not currently kept: fixed below by recomputing only if needed later
    print(f"[05_junction_gate] analysis_mode={analysis_mode} samples={len(per_sample_rows)} "
          f"total={totals['total']} base_known={totals['known_baseline']} base_novel={totals['truly_novel_baseline']} "
          f"std_known={totals['known_standard']} std_novel={totals['truly_novel_standard']} filtered_unconfirmed={totals['filtered_unconfirmed']}", flush=True)
    if not full_3class:
        print(f"[05_junction_gate] {pl.FALLBACK_NOTICE}", flush=True)


if __name__ == "__main__":
    main()
