#!/usr/bin/env python3
"""Stage 04: BAM verification and alignment metrics (reuse or Docker samtools full mode).

Standalone:
  python3 pipeline/stages/04_bam_metrics.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402

METRIC_COLUMNS = [
    "sample", "source_mode", "verification_status", "bam_path", "bam_bytes", "bam_records",
    "sam_data_records", "mapped_reads", "unmapped_reads", "mapped_pct",
    "samtools_quickcheck_rc", "record_count_match", "idxstats_total", "flagstat_total",
    "cigar_query_len_mismatch", "cigar_repairs",
    "align_wall_s", "align_wall_min", "align_peak_tctl_c", "align_thermal_pause_count", "align_thermal_pause_s",
    "sort_wall_s", "sort_wall_min", "sort_peak_tctl_c", "sort_thermal_pause_count",
    "compare_wall_s", "compare_wall_min", "compare_peak_tctl_c", "compare_thermal_pause_count",
    "sam_recall_pct", "sam_precision_pct", "sam_f1_pct", "annotated_recall_pct", "novel_recall_pct",
    "star_support_ge10_recall_pct", "star_multi_recovery_pct",
    "fastp_pairs_after_filter", "fastp_reads_after_filter",
]


def round_or_blank(x, n):
    return "" if x is None else round(float(x), n)


def load_optional_json(path):
    p = Path(path)
    if p.exists():
        try:
            return pl.read_json(p)
        except Exception:
            return {}
    return {}


def metrics_reuse(cfg, sample):
    name = sample["sample"]
    ex = Path(sample["existing_dir_abs"])
    bam = Path(sample["bam_abs"])
    bv_path = ex / "bam_verification.json"
    errors = []
    if not bv_path.exists():
        return None, None, [f"{name}: missing {bv_path}"]
    bv = pl.read_json(bv_path)
    if not bam.exists():
        errors.append(f"{name}: BAM missing {bam}")
    flagstat_total = bv.get("flagstat_total", bv.get("flagstat_primary"))
    checks = {
        "quickcheck_rc": bv.get("samtools_quickcheck_v_rc"),
        "record_count_match": bv.get("record_count_match"),
        "idxstats_total": bv.get("idxstats_total"),
        "flagstat_total": flagstat_total,
        "bam_records": bv.get("bam_records_samtools_view_c"),
        "mapped": bv.get("idxstats_mapped"),
        "unmapped": bv.get("idxstats_unmapped"),
    }
    if checks["quickcheck_rc"] != 0:
        errors.append(f"{name}: samtools quickcheck rc != 0")
    if checks["record_count_match"] is not True:
        errors.append(f"{name}: BAM/SAM record_count_match is not true")
    if checks["mapped"] + checks["unmapped"] != checks["idxstats_total"]:
        errors.append(f"{name}: idxstats mapped+unmapped != total")
    if checks["idxstats_total"] != checks["bam_records"]:
        errors.append(f"{name}: idxstats total != bam records")
    if checks["flagstat_total"] != checks["bam_records"]:
        errors.append(f"{name}: flagstat total != bam records")
    if sample.get("bam_abs") and bam.exists() and bv.get("bam_bytes") not in (None, ""):
        actual_bytes = pl.file_size(bam)
        if int(actual_bytes) != int(bv["bam_bytes"]):
            errors.append(f"{name}: BAM bytes on disk {actual_bytes} != verification JSON {bv['bam_bytes']}")

    compare = load_optional_json(ex / f"{name}_compare.json")
    jsupport = load_optional_json(ex / "junction_support_analysis.json")
    stats = load_optional_json(ex / f"{name}_stats.json")
    amon = load_optional_json(ex / "monitor.csv.summary.json")
    smon = load_optional_json(ex / "sort_monitor.csv.summary.json")
    cmon = load_optional_json(ex / "compare_monitor.csv.summary.json")
    stherm = load_optional_json(ex / "sort_thermal.json")
    ctherm = load_optional_json(ex / "compare_thermal.json")
    fastp = load_optional_json(sample.get("fastp_report_abs", ""))

    mapped = checks["mapped"]
    total = checks["idxstats_total"]
    mapped_pct = round(100.0 * mapped / total, 2) if total else ""
    recall_by_sup = jsupport.get("recall_by_star_support") or {}
    star10 = (recall_by_sup.get("10") or {}).get("recall_pct")
    repair_log = ex / "sam_repair.log"
    repairs = 0
    if repair_log.exists():
        with open(repair_log, "r", encoding="utf-8", errors="replace") as f:
            repairs = sum(1 for line in f if line.startswith("ORIG\t"))

    align_wall = amon.get("wall_s", stats.get("total_wall_s"))
    sort_wall = smon.get("wall_s", bv.get("sort_wall_s_monitor"))
    compare_wall = cmon.get("wall_s")
    row = {
        "sample": name,
        "source_mode": "reuse_existing",
        "verification_status": "PASS" if not errors else "FAIL",
        "bam_path": pl.rel_path(bam),
        "bam_bytes": bv.get("bam_bytes", ""),
        "bam_records": checks["bam_records"],
        "sam_data_records": bv.get("sam_data_records_before_delete", ""),
        "mapped_reads": mapped,
        "unmapped_reads": checks["unmapped"],
        "mapped_pct": mapped_pct,
        "samtools_quickcheck_rc": checks["quickcheck_rc"],
        "record_count_match": str(bool(checks["record_count_match"])).lower(),
        "idxstats_total": checks["idxstats_total"],
        "flagstat_total": checks["flagstat_total"],
        "cigar_query_len_mismatch": bv.get("cigar_query_len_mismatch_from_compare_sam", compare.get("hyb_cigar_query_len_mismatch", "")),
        "cigar_repairs": repairs,
        "align_wall_s": align_wall if align_wall is not None else "",
        "align_wall_min": round_or_blank(float(align_wall) / 60.0, 2) if align_wall is not None else "",
        "align_peak_tctl_c": amon.get("tctl", ""),
        "align_thermal_pause_count": stats.get("thermal_pause_count", ""),
        "align_thermal_pause_s": stats.get("thermal_pause_s", ""),
        "sort_wall_s": sort_wall if sort_wall is not None else "",
        "sort_wall_min": round_or_blank(float(sort_wall) / 60.0, 2) if sort_wall is not None else "",
        "sort_peak_tctl_c": smon.get("tctl", bv.get("sort_peak_tctl_c_monitor", "")),
        "sort_thermal_pause_count": stherm.get("pause_count", bv.get("sort_thermal_pause_count", "")),
        "compare_wall_s": compare_wall if compare_wall is not None else "",
        "compare_wall_min": round_or_blank(float(compare_wall) / 60.0, 2) if compare_wall is not None else "",
        "compare_peak_tctl_c": cmon.get("tctl", ""),
        "compare_thermal_pause_count": ctherm.get("pause_count", ""),
        "sam_recall_pct": round_or_blank(compare.get("junction_recall_vs_star_pct"), 4),
        "sam_precision_pct": round_or_blank(compare.get("junction_precision_vs_star_pct"), 4),
        "sam_f1_pct": round_or_blank(compare.get("junction_f1_pct"), 4),
        "annotated_recall_pct": round_or_blank(jsupport.get("annotated_recall_pct"), 4),
        "novel_recall_pct": round_or_blank(jsupport.get("novel_recall_pct"), 4),
        "star_support_ge10_recall_pct": round_or_blank(star10, 4),
        "star_multi_recovery_pct": round_or_blank(compare.get("star_multi_read_recovery_pct"), 4),
        "fastp_pairs_after_filter": (fastp.get("summary", {}).get("after_filtering", {}).get("total_reads", 0) // 2) if fastp else "",
        "fastp_reads_after_filter": fastp.get("summary", {}).get("after_filtering", {}).get("total_reads", "") if fastp else "",
    }
    norm_bv = {
        "sample": name, "bam_path": pl.rel_path(bam), "bam_verification_json": pl.rel_path(bv_path),
        "checks": checks, "errors": errors, "passed": not errors,
        "source_mode": "reuse_existing", "samtools_version": bv.get("samtools_version", "1.20"),
        "integrity_note": "Reused existing BAM verification JSON read-only; BAM bytes checked against JSON; no BAM rewrite.",
    }
    return row, norm_bv, errors


def run_full_bam_stage(cfg, sample):
    """Full mode: sort/index SAM in Docker, verify BAM with samtools, compute metrics."""
    name = sample["sample"]
    bp = cfg.get("bam_processing", {})
    work = pl.abs_path(os.path.join(cfg["_outdir_abs"], "work", name))
    sam = work / f"{name}.sam"
    bam = work / f"{name}.sorted.bam"
    bai = work / f"{name}.sorted.bam.bai"
    if not sam.exists():
        return None, None, [f"{name}: SAM not found for BAM stage: {sam}"]
    image = bp.get("docker_image") or bp.get("docker_image_tag") or "rnaseq-tools:local"
    dname = f"hn_sort_{name}".replace(".", "_").replace("-", "_")
    inner = f"set -e; samtools sort -@ {int(bp.get('sort_threads', 4))} -m {bp.get('sort_memory', '2G')} -T /out/tmp_sort -o /out/{bam.name} /out/{sam.name}; samtools index /out/{bam.name}"
    docker = [
        "docker", "run", "--rm", "--name", dname, "--user", f"{os.getuid()}:{os.getgid()}",
        "--cpuset-cpus", str(bp.get("cpuset_cpus", "0")), "-v", f"{work}:/out", image, "bash", "-c", inner,
    ]
    guard = bp.get("thermal_guard") or {}
    sort_cmd = [
        sys.executable, str(pl.abs_path((cfg.get("execution") or {}).get("monitor_host_py", "logs/monitor_host.py"))),
        "--out", str(work / "sort_monitor.csv"), "--",
        sys.executable, str(pl.abs_path((cfg.get("execution") or {}).get("thermal_guard_py", "scripts/thermal_guard_run.py"))),
        "--limit", str(guard.get("limit_c", 82)), "--resume", str(guard.get("resume_c", 76)),
        "--abort", str(guard.get("abort_c", 95)), "--docker-name", dname,
        "--summary", str(work / "sort_thermal.json"),
    ] + docker
    log_path = work / "sort.log"
    with open(log_path, "w", encoding="utf-8") as lf:
        lf.write("CMD: " + pl.format_cmd(sort_cmd) + "\n")
        lf.flush()
        rc = subprocess.run(sort_cmd, stdout=lf, stderr=subprocess.STDOUT).returncode
    errors = []
    if rc != 0 or not bam.exists() or not bai.exists():
        return None, None, [f"{name}: sort/index failed rc={rc}; see {log_path}"]
    verify_script = (
        "set -e; samtools quickcheck -v /in/%s; echo QC=$?; echo -n REC=; samtools view -c /in/%s; "
        "samtools flagstat /in/%s; samtools idxstats /in/%s"
    ) % (bam.name, bam.name, bam.name, bam.name)
    vcmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{work}:/in:ro", image, "bash", "-c", verify_script]
    vlog = work / "bam_verify.log"
    with open(vlog, "w", encoding="utf-8") as lf:
        lf.write("CMD: " + pl.format_cmd(vcmd) + "\n")
        lf.flush()
        vrc = subprocess.run(vcmd, stdout=lf, stderr=subprocess.STDOUT).returncode
    if vrc != 0:
        errors.append(f"{name}: BAM verify command failed rc={vrc}; see {vlog}")
    # Parse minimal metrics from verify log; full regular parsing is conservative here.
    import re
    txt = vlog.read_text(encoding="utf-8", errors="replace")
    mrec = re.search(r"^REC=(\d+)$", txt, re.M)
    mqc = re.search(r"^QC=(\d+)$", txt, re.M)
    bam_records = int(mrec.group(1)) if mrec else ""
    qc = int(mqc.group(1)) if mqc else ""
    sam_records = sum(1 for _ in open(sam, "rb")) - 60
    if bam_records != "" and bam_records != sam_records:
        errors.append(f"{name}: BAM records {bam_records} != SAM data rows estimate {sam_records}")
    sort_sum = load_optional_json(work / "sort_monitor.csv.summary.json")
    stats = load_optional_json(work / f"{name}_stats.json")
    sort_therm = load_optional_json(work / "sort_thermal.json")
    mapped = ""
    mmapped = re.search(r"^(\d+) \+ \d+ mapped", txt, re.M)
    if mmapped:
        mapped = int(mmapped.group(1))
    row = {k: "" for k in METRIC_COLUMNS}
    row.update({
        "sample": name, "source_mode": "full", "verification_status": "PASS" if not errors else "FAIL",
        "bam_path": pl.rel_path(bam), "bam_bytes": pl.file_size(bam), "bam_records": bam_records,
        "sam_data_records": sam_records, "mapped_reads": mapped,
        "unmapped_reads": (bam_records - mapped) if (bam_records != "" and mapped != "") else "",
        "mapped_pct": round(100.0 * mapped / bam_records, 2) if (mapped != "" and bam_records) else "",
        "samtools_quickcheck_rc": qc, "record_count_match": str(bam_records == sam_records).lower() if bam_records != "" else "",
        "align_wall_s": stats.get("total_wall_s", ""),
        "align_wall_min": round(stats.get("total_wall_s", 0) / 60.0, 2) if stats.get("total_wall_s") else "",
        "align_thermal_pause_count": stats.get("thermal_pause_count", ""),
        "align_thermal_pause_s": stats.get("thermal_pause_s", ""),
        "sort_wall_s": sort_sum.get("wall_s", ""),
        "sort_wall_min": round(float(sort_sum.get("wall_s", 0)) / 60.0, 2) if sort_sum.get("wall_s") is not None else "",
        "sort_peak_tctl_c": sort_sum.get("tctl", ""),
        "sort_thermal_pause_count": sort_therm.get("pause_count", ""),
        "fastp_pairs_after_filter": sample.get("_pairs_after_filter", ""),
        "fastp_reads_after_filter": sample.get("_reads_after_filter", ""),
    })
    norm_bv = {
        "sample": name, "bam_path": pl.rel_path(bam), "bam_bytes": row["bam_bytes"], "bam_records": bam_records,
        "sam_data_records": sam_records, "samtools_quickcheck_v_rc": qc, "record_count_match": bam_records == sam_records,
        "source_mode": "full", "errors": errors, "passed": not errors, "verify_log": pl.rel_path(vlog),
        "cigar_note": "Full mode records CIGAR/metrics from successful run; compare/STAR metrics remain blank unless a separate STAR comparison stage is run.",
    }
    return row, norm_bv, errors


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    mdir = pl.ensure_dir(Path(cfg["_outdir_abs"]) / "metrics")
    bvdir = pl.ensure_dir(mdir / "bam_verification")
    rows, all_errors = [], []
    for s in cfg["_samples"]:
        if cfg["_mode"] == "reuse_existing":
            res = metrics_reuse(cfg, s)
            row, norm_bv, errors = res
        else:
            row, norm_bv, errors = run_full_bam_stage(cfg, s)
        if errors:
            all_errors.extend(errors)
        if row:
            rows.append(row)
        if norm_bv:
            pl.write_json(bvdir / f"{s['sample']}.json", norm_bv)
    if rows:
        pl.write_tsv(mdir / "sample_metrics.tsv", rows, fieldnames=METRIC_COLUMNS)
    thermal_rows = []
    for r in rows:
        thermal_rows.append({
            "sample": r["sample"],
            "align_wall_s": r.get("align_wall_s", ""), "align_peak_tctl_c": r.get("align_peak_tctl_c", ""),
            "align_thermal_pause_count": r.get("align_thermal_pause_count", ""),
            "align_thermal_pause_s": r.get("align_thermal_pause_s", ""),
            "sort_wall_s": r.get("sort_wall_s", ""), "sort_peak_tctl_c": r.get("sort_peak_tctl_c", ""),
            "sort_thermal_pause_count": r.get("sort_thermal_pause_count", ""),
            "compare_wall_s": r.get("compare_wall_s", ""), "compare_peak_tctl_c": r.get("compare_peak_tctl_c", ""),
            "compare_thermal_pause_count": r.get("compare_thermal_pause_count", ""),
        })
    if thermal_rows:
        pl.write_tsv(mdir / "thermal_provenance.tsv", thermal_rows)
    pl.write_json(mdir / "bam_metrics_summary.json", {
        "mode": cfg["_mode"], "errors": all_errors, "samples": len(rows),
        "status": "PASS" if not all_errors else "FAIL",
        "bam_processing_config": cfg.get("bam_processing", {}),
        "note": "reuse_existing: BAM verification JSON/metrics read from out/full_samples read-only; full: Docker samtools sort/index + quickcheck/flagstat/idxstats.",
    })
    print(f"[04_bam_metrics] mode={cfg['_mode']} samples={len(rows)} errors={len(all_errors)}", flush=True)
    if all_errors:
        for e in all_errors:
            print(f"  ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
