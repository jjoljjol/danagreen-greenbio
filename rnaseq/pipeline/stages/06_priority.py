#!/usr/bin/env python3
"""Stage 06: priority candidate strata, common-sample candidates, and unfiltered absorption.

Fixed candidate TSV columns are defined in CANDIDATE_COLUMNS. Candidate universe:
baseline 4DB truly_novel & canonical GT-AG & observed in >=1 sample. Priority flags:
  is_priority_baseline=yes  <=> support>=threshold in >=1 sample (existing definition)
  is_priority_augmented=yes <=> baseline priority not absorbed by unfiltered DB
  common_all_samples_*      <=> support>=threshold in all configured samples
  unfiltered_absorbed / filtered_unconfirmed mark unfiltered-only absorption.

Standalone:
  python3 pipeline/stages/06_priority.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import collections
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402

CANDIDATE_COLUMNS = [
    "chrom", "intron_start", "intron_end", "strand", "donor_acceptor", "canonical_class",
    "support_stratum", "n_samples", "n_samples_observed", "max_support", "total_support",
    "sample_supports", "recurrence_class", "common_all_samples_baseline",
    "common_all_samples_augmented", "is_priority_baseline", "is_priority_augmented",
    "unfiltered_absorbed", "filtered_unconfirmed",
]
STRATA_COLUMNS = [
    "candidate_set", "canonical_class", "support_stratum", "n_samples_observed", "n_candidates",
    "n_priority_baseline", "n_priority_augmented", "n_unfiltered_absorbed",
    "n_common_all_samples_baseline", "n_common_all_samples_augmented", "n_filtered_unconfirmed",
]
ABSORPTION_COLUMNS = [
    "scope", "total", "in_panel", "absorbed_panel", "absorbed_agg", "absorbed_uniq",
    "absorbed_both", "remaining_panel", "outside_panel_not_screened", "absorbed_pct_of_panel",
    "est_genomewide_absorbed_if_panel_representative", "est_genomewide_remaining_if_panel_representative",
]
BY_SAMPLE_COLUMNS = [
    "sample", "priority_baseline_full", "priority_baseline_panel", "priority_absorbed_panel",
    "priority_remaining_panel", "priority_outside_panel_not_screened", "priority_augmented_partial_full",
    "est_genomewide_absorbed_if_panel_representative", "est_genomewide_remaining_if_panel_representative",
    "panel_priority_pct_of_full", "absorbed_pct_of_panel_priority",
]


def pct(n, d):
    return round(100.0 * n / d, 4) if d else None


def yes(b):
    return "yes" if b else "no"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    gdir = outdir / "gate"
    pdir = pl.ensure_dir(outdir / "priority")
    thr = cfg["thresholds"]
    high = int(thr.get("high_support", 3))
    low_max = int(thr.get("low_support_max", 2))
    canonical_motif = str(thr.get("canonical_motif", "GT-AG"))
    low_label = str(thr.get("low_support_label", "support_1_2"))
    high_label = str(thr.get("high_support_label", "support_ge3"))
    panel = set(cfg["_panel_chroms"])
    sample_order = [s["sample"] for s in cfg["_samples"]]
    n_total_samples = len(sample_order)
    analysis_mode = cfg["_analysis_mode"]

    if analysis_mode != "full_3class":
        notice = cfg["_fallback_notice"]
        for fn in ("priority_candidates.tsv", "priority_common_all_samples.tsv", "priority_strata.tsv"):
            pl.write_tsv(pdir / fn, [], fieldnames=CANDIDATE_COLUMNS if "strata" not in fn else STRATA_COLUMNS)
        if analysis_mode == "annotation_only":
            scope = "annotation_only"
            reason = "No filtered/unfiltered measurement DB configured; annotation-only 2-stage path does not call truly_novel or priority candidates."
        elif analysis_mode == "denovo_shallow":
            scope = "denovo_shallow"
            reason = "No annotation or measurement DB configured; exploratory canonical GT-AG + support>=3 candidates are in gate/denovo_shallow_candidates.tsv and are not public novel-junction claims."
        else:
            scope = "internal_panel"
            reason = "Internal reference panel classification is in gate/internal_panel_summary.tsv; it is not independent validation and does not produce external novelty candidates."
        pl.write_tsv(pdir / "priority_summary.tsv", [
            {"metric": "priority_available", "value": "no", "scope": scope, "note": notice},
        ], fieldnames=["metric", "value", "scope", "note"])
        pl.write_json(pdir / "priority_summary.json", {
            "analysis_mode": analysis_mode, "priority_available": False, "fallback_notice": notice,
            "scope": scope, "reason": reason,
            "reference_status": cfg.get("_reference_status", ""),
            "public_novel_claim_allowed": analysis_mode == "full_3class",
            "independent_validation": analysis_mode not in ("internal_panel",),
        })
        print(f"[06_priority] {notice}", flush=True)
        return

    unf_names = [d["name"] for d in cfg["_unfiltered_dbs"]]
    unf_agg_name = "ncbi_sra_unfiltered_aggregate" if "ncbi_sra_unfiltered_aggregate" in unf_names else (unf_names[0] if unf_names else "")
    unf_uniq_name = "ncbi_sra_unfiltered_unique_hits" if "ncbi_sra_unfiltered_unique_hits" in unf_names else (unf_names[1] if len(unf_names) > 1 else "")
    candidates = {}
    for s in cfg["_samples"]:
        sname = s["sample"]
        cpath = gdir / "junction_classified" / f"{sname}_junction_db_classified.tsv.gz"
        if not cpath.exists():
            raise SystemExit(f"classified junction TSV missing: {cpath}")
        with gzip.open(cpath, "rt", encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("\t")
            idx = {h: i for i, h in enumerate(header)}
            i_ch, i_st, i_en, i_str, i_sup = idx["chrom"], idx["intron_start"], idx["intron_end"], idx["strand"], idx["support"]
            i_motif, i_catb = idx["donor_acceptor"], idx["category_baseline"]
            i_unfagg = idx.get((unf_agg_name + "_primary") if unf_agg_name else "", -1)
            i_unfuniq = idx.get((unf_uniq_name + "_primary") if unf_uniq_name else "", -1)
            i_abs = idx["unfiltered_absorbed"]
            i_fu = idx["filtered_unconfirmed"]
            for line in f:
                if not line.strip():
                    continue
                q = line.rstrip("\n").split("\t")
                if q[i_motif] != canonical_motif or q[i_catb] != "truly_novel":
                    continue
                key = (q[i_ch], int(q[i_st]), int(q[i_en]), q[i_str])
                rec = candidates.get(key)
                if rec is None:
                    rec = {"supports": {}, "observed": set(), "unf_agg": False, "unf_uniq": False,
                           "absorbed": 0, "filtered_unconfirmed": 0}
                    candidates[key] = rec
                sup = int(q[i_sup])
                rec["supports"][sname] = sup
                rec["observed"].add(sname)
                if i_unfagg >= 0 and q[i_unfagg] == "1":
                    rec["unf_agg"] = True
                if i_unfuniq >= 0 and q[i_unfuniq] == "1":
                    rec["unf_uniq"] = True
                if q[i_abs] == "1":
                    rec["absorbed"] = 1
                if q[i_fu] == "1":
                    rec["filtered_unconfirmed"] = 1

    rows = []
    for key, rec in candidates.items():
        chrom, st, en, strand = key
        supports = rec["supports"]
        sup_ge3 = {s: v for s, v in supports.items() if v >= high}
        n_ge3 = len(sup_ge3)
        n_obs = len(rec["observed"])
        max_sup = max(supports.values()) if supports else 0
        total_sup = sum(sup_ge3.values())
        sample_supports = ";".join(f"{s}:{sup_ge3[s]}" for s in sample_order if s in sup_ge3)
        common_base = (n_ge3 == n_total_samples)
        absorbed = bool(rec["absorbed"])
        common_aug = common_base and not absorbed
        is_prio_base = n_ge3 >= 1
        is_prio_aug = is_prio_base and not absorbed
        rows.append({
            "chrom": chrom, "intron_start": st, "intron_end": en, "strand": strand,
            "donor_acceptor": canonical_motif, "canonical_class": "canonical_GT_AG",
            "support_stratum": high_label if max_sup >= high else low_label,
            "n_samples": n_ge3, "n_samples_observed": n_obs,
            "max_support": max_sup, "total_support": total_sup, "sample_supports": sample_supports,
            "recurrence_class": f"{n_ge3}_of_{n_total_samples}_samples_support_ge{high}",
            "common_all_samples_baseline": yes(common_base),
            "common_all_samples_augmented": yes(common_aug),
            "is_priority_baseline": yes(is_prio_base), "is_priority_augmented": yes(is_prio_aug),
            "unfiltered_absorbed": yes(absorbed),
            "filtered_unconfirmed": yes(bool(rec["filtered_unconfirmed"])),
            "_in_panel": chrom in panel, "_unf_agg": rec["unf_agg"], "_unf_uniq": rec["unf_uniq"],
            "_absorbed": absorbed, "_common_base": common_base, "_common_aug": common_aug,
            "_is_prio_base": is_prio_base, "_is_prio_aug": is_prio_aug,
        })
    rows.sort(key=lambda r: (-int(r["n_samples"]), -int(r["max_support"]), -int(r["total_support"]),
                             r["chrom"], int(r["intron_start"]), int(r["intron_end"]), r["strand"]))
    pl.write_tsv(pdir / "priority_candidates.tsv", rows, fieldnames=CANDIDATE_COLUMNS)
    common_rows = [r for r in rows if r["_common_base"]]
    pl.write_tsv(pdir / "priority_common_all_samples.tsv", common_rows, fieldnames=CANDIDATE_COLUMNS)

    # Strata: canonical GT-AG, max-support stratum (1-2 vs >=3), observed recurrence 1..N
    strata = []
    buckets = collections.defaultdict(list)
    for r in rows:
        buckets[(r["support_stratum"], int(r["n_samples_observed"]))].append(r)
    for sup_stratum in (low_label, high_label):
        for n_obs in range(1, n_total_samples + 1):
            b = buckets.get((sup_stratum, n_obs), [])
            strata.append({
                "candidate_set": "baseline_truly_novel_canonical",
                "canonical_class": "canonical_GT_AG",
                "support_stratum": sup_stratum,
                "n_samples_observed": n_obs,
                "n_candidates": len(b),
                "n_priority_baseline": sum(1 for r in b if r["_is_prio_base"]),
                "n_priority_augmented": sum(1 for r in b if r["_is_prio_aug"]),
                "n_unfiltered_absorbed": sum(1 for r in b if r["_absorbed"]),
                "n_common_all_samples_baseline": sum(1 for r in b if r["_common_base"]),
                "n_common_all_samples_augmented": sum(1 for r in b if r["_common_aug"]),
                "n_filtered_unconfirmed": sum(1 for r in b if r["filtered_unconfirmed"] == "yes"),
            })
    pl.write_tsv(pdir / "priority_strata.tsv", strata, fieldnames=STRATA_COLUMNS)

    # Priority summary and sensitivity-compatible absorption tables
    prio_base = [r for r in rows if r["_is_prio_base"]]
    prio_aug = [r for r in rows if r["_is_prio_aug"]]
    common_base_rows = [r for r in rows if r["_common_base"]]
    common_aug_rows = [r for r in rows if r["_common_aug"]]
    share_dist = collections.Counter(int(r["n_samples"]) for r in prio_base)

    def absorption_row(scope, subset):
        total = len(subset)
        in_panel = [r for r in subset if r["_in_panel"]]
        absorbed = [r for r in in_panel if r["_absorbed"]]
        return {
            "scope": scope, "total": total, "in_panel": len(in_panel),
            "absorbed_panel": len(absorbed),
            "absorbed_agg": sum(1 for r in absorbed if r["_unf_agg"]),
            "absorbed_uniq": sum(1 for r in absorbed if r["_unf_uniq"]),
            "absorbed_both": sum(1 for r in absorbed if r["_unf_agg"] and r["_unf_uniq"]),
            "remaining_panel": sum(1 for r in in_panel if not r["_absorbed"]),
            "outside_panel_not_screened": total - len(in_panel),
            "absorbed_pct_of_panel": pct(len(absorbed), len(in_panel)),
            "est_genomewide_absorbed_if_panel_representative": round(total * len(absorbed) / len(in_panel)) if in_panel else 0,
            "est_genomewide_remaining_if_panel_representative": total - (round(total * len(absorbed) / len(in_panel)) if in_panel else 0),
        }

    if cfg["_has_unfiltered"]:
        absorb_rows = [
            absorption_row("all_priority_union", prio_base),
            absorption_row("six_sample_common_candidates", common_base_rows),
        ]
        pl.write_tsv(pdir / "priority_absorption_summary.tsv", absorb_rows, fieldnames=ABSORPTION_COLUMNS)

    # per-sample priority absorption table using gate panel summary
    p5_path = gdir / "panel5_summary.tsv"
    psummary_path = gdir / "per_sample_summary.tsv"
    if cfg["_has_unfiltered"] and p5_path.exists() and psummary_path.exists():
        p5, _ = pl.read_tsv(p5_path)
        ps, _ = pl.read_tsv(psummary_path)
        ps_by = {r["sample"]: r for r in ps}
        by_rows = []
        for r in p5:
            s = r["sample"]
            full = int(ps_by[s]["priority_baseline_n"])
            panel_n = int(r["priority_baseline_panel_n"])
            absorbed = int(r["priority_absorbed_n"])
            remaining = int(r["priority_remaining_panel_n"])
            outside = full - panel_n
            aug_full = full - absorbed
            est_abs = round(full * absorbed / panel_n) if panel_n else 0
            est_rem = full - est_abs
            by_rows.append({
                "sample": s, "priority_baseline_full": full, "priority_baseline_panel": panel_n,
                "priority_absorbed_panel": absorbed, "priority_remaining_panel": remaining,
                "priority_outside_panel_not_screened": outside,
                "priority_augmented_partial_full": aug_full,
                "est_genomewide_absorbed_if_panel_representative": est_abs,
                "est_genomewide_remaining_if_panel_representative": est_rem,
                "panel_priority_pct_of_full": pct(panel_n, full),
                "absorbed_pct_of_panel_priority": pct(absorbed, panel_n),
            })
        pl.write_tsv(pdir / "priority_absorption_by_sample.tsv", by_rows, fieldnames=BY_SAMPLE_COLUMNS)

    cross_rows = [{"n_samples_detected": k, "priority_candidates": share_dist.get(k, 0)} for k in range(1, n_total_samples + 1)]
    pl.write_tsv(pdir / "cross_sample_summary.tsv", cross_rows, fieldnames=["n_samples_detected", "priority_candidates"])

    summary_metrics = [
        {"metric": "candidate_universe_baseline_truly_novel_canonical_support_any", "value": len(rows), "scope": "all_configured_samples"},
        {"metric": "priority_baseline_union", "value": len(prio_base), "scope": "all_configured_samples"},
        {"metric": "priority_baseline_common_all_samples", "value": len(common_base_rows), "scope": "all_configured_samples"},
        {"metric": "priority_augmented_partial_union", "value": len(prio_aug), "scope": "unfiltered_panel_only_screened"},
        {"metric": "priority_augmented_partial_common_all_samples", "value": len(common_aug_rows), "scope": "unfiltered_panel_only_screened"},
        {"metric": "priority_unfiltered_absorbed", "value": sum(1 for r in prio_base if r["_absorbed"]), "scope": "panel"},
        {"metric": "priority_filtered_unconfirmed", "value": sum(1 for r in prio_base if r["filtered_unconfirmed"] == "yes"), "scope": "panel"},
        {"metric": "common_baseline_unfiltered_absorbed", "value": sum(1 for r in common_base_rows if r["_absorbed"]), "scope": "panel"},
        {"metric": "common_baseline_panel_remaining", "value": sum(1 for r in common_base_rows if r["_in_panel"] and not r["_absorbed"]), "scope": "panel"},
        {"metric": "common_baseline_outside_panel_not_screened", "value": sum(1 for r in common_base_rows if not r["_in_panel"]), "scope": "outside_panel"},
    ]
    pl.write_tsv(pdir / "priority_summary.tsv", summary_metrics, fieldnames=["metric", "value", "scope"])
    pl.write_json(pdir / "priority_summary.json", {
        "analysis_mode": analysis_mode,
        "priority_available": True,
        "thresholds": thr,
        "sample_count": n_total_samples,
        "candidate_columns": CANDIDATE_COLUMNS,
        "candidate_universe_count": len(rows),
        "priority_baseline_union": len(prio_base),
        "priority_baseline_common_all_samples": len(common_base_rows),
        "priority_augmented_partial_union": len(prio_aug),
        "priority_augmented_partial_common_all_samples": len(common_aug_rows),
        "priority_baseline_detected_in_n_samples": {str(k): share_dist.get(k, 0) for k in range(1, n_total_samples + 1)},
        "unfiltered_absorbed": sum(1 for r in rows if r["_absorbed"]),
        "filtered_unconfirmed": sum(1 for r in rows if r["filtered_unconfirmed"] == "yes"),
        "common_baseline_unfiltered_absorbed": sum(1 for r in common_base_rows if r["_absorbed"]),
        "unfiltered_scope": "panel_only" if cfg["_has_unfiltered"] else "not_configured",
        "panel_chroms": sorted(panel),
        "unfiltered_scope_note": "Unfiltered NCBI tracks are panel-only; outside-panel counts are NOT screened and are not evidence of truly novel status.",
        "filtered_unconfirmed_note": "unfiltered-only absorbed junctions are tagged filtered_unconfirmed=yes (filtered 미확인) and have lower evidence confidence than filtered-supported known junctions.",
    })
    print(f"[06_priority] candidates={len(rows)} baseline_priority={len(prio_base)} common={len(common_base_rows)} "
          f"augmented_priority={len(prio_aug)} augmented_common={len(common_aug_rows)}", flush=True)


if __name__ == "__main__":
    main()
