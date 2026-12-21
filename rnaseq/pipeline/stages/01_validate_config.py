#!/usr/bin/env python3
"""Stage 01: validate config, DB files, hashes, sample sheet and mode.

Standalone:
  python3 pipeline/stages/01_validate_config.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402


def norm_sample(s):
    return {
        k: (pl.rel_path(s[k + "_abs"]) if k in pl.PATH_FIELDS and s.get(k) else s.get(k, ""))
        for k in ["sample", "condition", "timepoint", "replicate", *pl.PATH_FIELDS]
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    ap.add_argument("--skip-gtf-hash", action="store_true", help="provenance-only shortcut; default verifies GTF hashes")
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    vdir = pl.ensure_dir(outdir / "validation")
    errors, warnings = [], []

    species = cfg.get("species") or {}
    assembly = cfg.get("assembly") or {}
    for k in ("scientific_name", "taxid"):
        if not species.get(k):
            errors.append(f"species.{k} missing")
    for k in ("name", "refseq_accession", "fasta_path"):
        if not assembly.get(k):
            errors.append(f"assembly.{k} missing")

    thresholds = cfg.get("thresholds") or {}
    for k in ("high_support", "low_support_max", "canonical_motif"):
        if k not in thresholds:
            errors.append(f"thresholds.{k} missing")
    if int(thresholds.get("high_support", 3)) <= int(thresholds.get("low_support_max", 2)):
        errors.append("threshold high_support must be > low_support_max")

    # Annotation GTF metadata and hashes
    gtf_rows = []
    for src in cfg.get("annotation_sources", []):
        gp = pl.abs_path(src.get("gtf_path", ""))
        row = {
            "name": src.get("name", ""),
            "version": src.get("version", ""),
            "gtf_path": pl.rel_path(gp),
            "gtf_sha256_expected": src.get("gtf_sha256", ""),
            "gtf_md5_expected": src.get("gtf_md5", ""),
            "exists": gp.exists(),
            "gtf_sha256_actual": "",
            "gtf_md5_actual": "",
            "sha256_match": False,
            "bytes": pl.file_size(gp),
            "license": src.get("license", ""),
            "source_url": src.get("source_url", ""),
        }
        if not gp.exists():
            errors.append(f"annotation GTF missing: {gp}")
        else:
            actual_sha = pl.sha256_file(gp)
            row["gtf_sha256_actual"] = actual_sha
            row["gtf_md5_actual"] = pl.md5_file(gp)
            if src.get("gtf_sha256"):
                row["sha256_match"] = (actual_sha == src["gtf_sha256"])
                if not row["sha256_match"]:
                    errors.append(f"GTF sha256 mismatch for {src.get('name')}: expected {src['gtf_sha256']} got {actual_sha}")
            else:
                warnings.append(f"no expected sha256 in config for GTF {src.get('name')}; recorded actual hash")
        gtf_rows.append(row)

    # DB files and hashes
    db_rows = []
    names = []
    for db in cfg["_databases"]:
        name = db["name"]
        if name in names:
            errors.append(f"duplicate DB name: {name}")
        names.append(name)
        if db["kind"] not in ("annotation", "filtered", "unfiltered"):
            errors.append(f"DB {name} kind must be annotation|filtered|unfiltered, got {db['kind']}")
        p = Path(db["path_abs"])
        row = {
            "name": name,
            "kind": db["kind"],
            "has_strand_config": str(db["has_strand"]).lower(),
            "has_strand_actual": "",
            "scope": db.get("scope", "genome"),
            "path": pl.rel_path(p),
            "bytes": pl.file_size(p),
            "version": db.get("version", ""),
            "license": db.get("license", ""),
            "source": db.get("source", ""),
            "sha256_expected": db.get("sha256", ""),
            "sha256_actual": "",
            "sha256_match": False,
            "chrom_count": "",
            "limited_scope_note": db.get("limited_scope_note", ""),
        }
        if not p.exists():
            errors.append(f"DB file missing: {name} {p}")
            db_rows.append(row)
            continue
        actual = pl.sha256_file(p)
        row["sha256_actual"] = actual
        if not db.get("sha256"):
            errors.append(f"DB {name} missing required config sha256")
        else:
            row["sha256_match"] = (actual == db["sha256"])
            if not row["sha256_match"]:
                errors.append(f"DB sha256 mismatch {name}: expected {db['sha256']} got {actual}")
        has_strand = pl.detect_has_strand(p)
        row["has_strand_actual"] = str(has_strand).lower()
        if has_strand != db["has_strand"]:
            errors.append(f"DB {name} has_strand mismatch: config={db['has_strand']} actual={has_strand}")
        chroms = pl.scan_chroms(p)
        row["chrom_count"] = len(chroms)
        if db["kind"] == "unfiltered":
            panel = set(db.get("panel_chroms") or cfg["_panel_chroms"])
            if not panel:
                errors.append(f"unfiltered DB {name} requires panel_chroms or scope note")
            extra = sorted(chroms - panel)
            if extra:
                errors.append(f"unfiltered DB {name} contains chromosomes outside panel: {extra[:5]}")
            row["chrom_count"] = len(chroms)
        db_rows.append(row)

    analysis_mode = cfg["_analysis_mode"]
    if analysis_mode in ("annotation_only", "full_3class") and not cfg["_annotation_dbs"]:
        errors.append("at least one annotation DB is required")
    if analysis_mode == "denovo_shallow":
        if cfg["_databases"]:
            errors.append("denovo_shallow mode requires databases=[] (no annotation/empirical junction DB)")
        if cfg.get("annotation_sources"):
            errors.append("denovo_shallow mode requires annotation_sources=[] (no annotation GTF)")
    if analysis_mode == "internal_panel":
        ip = cfg["_internal_panel_cfg"]
        n_samples = len(cfg["_samples"])
        min_obs = int(ip["min_samples_observed"])
        if n_samples < 2:
            errors.append("internal_panel requires at least 2 same-species samples; single sample unsupported")
        if min_obs < 2:
            errors.append(f"internal_panel min_samples_observed must be >= 2, got {min_obs}")
        if min_obs > n_samples:
            errors.append(f"internal_panel min_samples_observed={min_obs} exceeds sample count {n_samples}")
        if int(ip["per_sample_min_support"]) < 1:
            errors.append("internal_panel per_sample_min_support must be >= 1")
        if cfg["_has_filtered"] or cfg["_has_unfiltered"]:
            errors.append("internal_panel mode should not configure filtered/unfiltered measurement DBs")
    if cfg["_has_unfiltered"] and not cfg["_panel_chroms"]:
        errors.append("unfiltered DB present but panel_chroms is empty")
    if analysis_mode == "annotation_only":
        warnings.append(pl.FALLBACK_NOTICE)
    elif analysis_mode == "denovo_shallow":
        warnings.append(pl.DENOVO_NOTICE)
    elif analysis_mode == "internal_panel":
        warnings.append(pl.INTERNAL_PANEL_NOTICE)

    # Alignment config sanity
    al = cfg.get("alignment") or {}
    required_al = ["aligner_binary", "ref_fasta", "minimizer_index",
                   "passes", "seed_mode", "go_capture", "go_capture_min_qgap", "go_capture_max_span",
                   "max_cands", "max_chain_cands", "splice_window", "max_split_plans", "stream",
                   "chunk_reads", "max_read_len", "thermal_limit_c", "thermal_abort_c", "thermal_sleep_s",
                   "taskset_cpus"]
    if analysis_mode not in ("denovo_shallow", "internal_panel"):
        required_al += ["gtf", "junction_cache", "exon_cache"]
    for k in required_al:
        if k not in al:
            errors.append(f"alignment.{k} missing")
    path_keys = ["aligner_binary", "ref_fasta", "minimizer_index"]
    if analysis_mode not in ("denovo_shallow", "internal_panel"):
        path_keys += ["gtf", "junction_cache", "exon_cache"]
    else:
        # Plan B seeding modes can run without annotation/cache; only check paths when explicitly configured.
        path_keys += [k for k in ("gtf", "junction_cache", "exon_cache") if al.get(k)]
    for k in path_keys:
        if al.get(k) and not pl.abs_path(al[k]).exists():
            errors.append(f"alignment.{k} path missing: {pl.abs_path(al[k])}")
    if al.get("aligner_binary_sha256"):
        ab = pl.abs_path(al["aligner_binary"])
        if ab.exists():
            actual = pl.sha256_file(ab)
            if actual != al["aligner_binary_sha256"]:
                errors.append(f"aligner binary sha256 mismatch: expected {al['aligner_binary_sha256']} got {actual}")

    # Sample sheet validation by mode
    mode = cfg["_mode"]
    sample_rows = []
    for s in cfg["_samples"]:
        row = norm_sample(s)
        row["sample_status"] = "OK"
        if mode == "reuse_existing":
            need = ["trimmed_r1", "trimmed_r2", "fastp_report", "junction_tsv", "bam", "existing_dir"]
            for f in need:
                if not s.get(f + "_abs") or not Path(s[f + "_abs"]).exists():
                    errors.append(f"{s['sample']}: missing {f} ({s.get(f)})")
                    row["sample_status"] = "MISSING_INPUT"
            bv = pl.abs_path(os.path.join(s.get("existing_dir_abs", ""), "bam_verification.json"))
            if s.get("existing_dir_abs") and not bv.exists():
                errors.append(f"{s['sample']}: missing existing bam_verification.json: {bv}")
                row["sample_status"] = "MISSING_INPUT"
        else:
            trimmed_ok = all(s.get(f + "_abs") and Path(s[f + "_abs"]).exists() for f in ("trimmed_r1", "trimmed_r2"))
            raw_ok = all(s.get(f + "_abs") and Path(s[f + "_abs"]).exists() for f in ("raw_r1", "raw_r2"))
            if not (trimmed_ok or raw_ok):
                errors.append(f"{s['sample']}: full mode needs existing trimmed_r1/r2 or raw_r1/r2")
                row["sample_status"] = "MISSING_INPUT"
        sample_rows.append(row)

    status = "PASS" if not errors else "FAIL"
    resolved = {
        "profile": cfg.get("profile"),
        "status": status,
        "mode": mode,
        "analysis_mode": cfg["_analysis_mode"],
        "plan_b_tier": cfg.get("_plan_b_tier"),
        "reference_status": cfg.get("_reference_status"),
        "fallback_notice": cfg["_fallback_notice"],
        "plan_b": cfg.get("plan_b", {}),
        "internal_reference_panel": cfg.get("_internal_panel_cfg", {}),
        "warnings": warnings,
        "errors": errors,
        "source_config": pl.rel_path(cfg["_config_path_abs"]),
        "config_sha256": cfg["_config_sha256"],
        "outdir": pl.rel_path(outdir),
        "sample_sheet": pl.rel_path(cfg["_sample_sheet_abs"]),
        "sample_sheet_sha256": cfg["_sample_sheet_sha256"],
        "species": species,
        "assembly": assembly,
        "panel_chroms": cfg["_panel_chroms"],
        "thresholds": thresholds,
        "alignment": al,
        "fastp": cfg.get("fastp", {}),
        "bam_processing": cfg.get("bam_processing", {}),
        "execution": cfg.get("execution", {}),
        "databases": [
            {k: d.get(k) for k in ("name", "kind", "has_strand", "scope", "path", "sha256", "version", "license", "source")}
            for d in cfg["_databases"]
        ],
        "samples": sample_rows,
    }
    pl.write_json(vdir / "config_resolved.json", resolved)
    pl.write_json(vdir / "config_validation.json", {
        "status": status, "mode": mode, "analysis_mode": cfg["_analysis_mode"],
        "plan_b_tier": cfg.get("_plan_b_tier"), "reference_status": cfg.get("_reference_status"),
        "fallback_notice": cfg["_fallback_notice"], "errors": errors, "warnings": warnings,
        "checked_at_kst": None,
    })
    pl.write_tsv(vdir / "db_manifest.tsv", db_rows, fieldnames=[
        "name", "kind", "has_strand_config", "has_strand_actual", "scope", "path", "bytes",
        "version", "license", "source", "sha256_expected", "sha256_actual", "sha256_match",
        "chrom_count", "limited_scope_note",
    ])
    pl.write_tsv(vdir / "gtf_manifest.tsv", gtf_rows, fieldnames=[
        "name", "version", "gtf_path", "gtf_sha256_expected", "gtf_sha256_actual",
        "gtf_md5_expected", "gtf_md5_actual", "sha256_match", "bytes", "exists", "license", "source_url",
    ])
    print(f"[01_validate_config] mode={mode} analysis_mode={cfg['_analysis_mode']} status={status} "
          f"dbs={len(db_rows)} samples={len(sample_rows)} errors={len(errors)}", flush=True)
    if cfg["_analysis_mode"] == "annotation_only":
        print(f"[01_validate_config] {pl.FALLBACK_NOTICE}", flush=True)
    elif cfg["_analysis_mode"] == "denovo_shallow":
        print(f"[01_validate_config] {pl.DENOVO_NOTICE}", flush=True)
    elif cfg["_analysis_mode"] == "internal_panel":
        print(f"[01_validate_config] {pl.INTERNAL_PANEL_NOTICE}", flush=True)
    if errors:
        for e in errors:
            print(f"  ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
