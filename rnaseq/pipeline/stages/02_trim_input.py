#!/usr/bin/env python3
"""Stage 02: verify fastp-trimmed inputs (or run fastp in full mode when needed).

Standalone:
  python3 pipeline/stages/02_trim_input.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402


def verify_fastp_report(path, cfg):
    d = pl.read_json(path)
    summary = d.get("summary", {})
    actual_version = str(summary.get("fastp_version", ""))
    expected_version = str((cfg.get("fastp") or {}).get("version", ""))
    before = summary.get("before_filtering", {}).get("total_reads")
    after = summary.get("after_filtering", {}).get("total_reads")
    if after is None:
        after = int(d.get("read1_after_filtering", {}).get("total_reads", 0)) + int(d.get("read2_after_filtering", {}).get("total_reads", 0))
    if before is None:
        before = int(d.get("read1_before_filtering", {}).get("total_reads", 0)) + int(d.get("read2_before_filtering", {}).get("total_reads", 0))
    return {
        "fastp_version": actual_version,
        "version_match": (actual_version == expected_version) if expected_version else "",
        "reads_before": before,
        "reads_after": after,
        "pairs_after": (after // 2) if after else 0,
    }


def build_trim_command(cfg, sample):
    fp = cfg.get("fastp", {})
    out_work = pl.abs_path(os.path.join(cfg["_outdir_abs"], "work", sample["sample"]))
    pl.ensure_dir(out_work)
    raw1 = Path(sample["raw_r1_abs"])
    raw2 = Path(sample["raw_r2_abs"])
    if not raw1.exists() or not raw2.exists():
        raise SystemExit(f"{sample['sample']}: raw_r1/raw_r2 missing for fastp")
    name = f"hn_trim_{sample['sample']}".replace(".", "_").replace("-", "_")
    out1 = out_work / f"{sample['sample']}_trimmed_1.fastq.gz"
    out2 = out_work / f"{sample['sample']}_trimmed_2.fastq.gz"
    js = out_work / "fastp_report.json"
    html = out_work / "fastp_report.html"
    docker = [
        "docker", "run", "--rm", "--name", name, "--user", f"{os.getuid()}:{os.getgid()}",
        "--cpuset-cpus", str((cfg.get("execution") or {}).get("taskset_cpus", "0")),
        "-v", f"{raw1.parent}:/in_r1:ro", "-v", f"{raw2.parent}:/in_r2:ro", "-v", f"{out_work}:/out",
        fp.get("docker_image", fp.get("docker_image_tag", "rnaseq-tools:local")),
        "fastp", "-i", f"/in_r1/{raw1.name}", "-I", f"/in_r2/{raw2.name}",
        "-o", f"/out/{out1.name}", "-O", f"/out/{out2.name}",
        "--detect_adapter_for_pe" if fp.get("detect_adapter_for_pe", True) else "--disable_adapter_trimming",
        "--thread", str(fp.get("threads", 8)), "--json", "/out/fastp_report.json", "--html", "/out/fastp_report.html",
    ]
    guard = fp.get("thermal_guard") or {}
    wrapper = [
        sys.executable, str(pl.abs_path((cfg.get("execution") or {}).get("monitor_host_py", "logs/monitor_host.py"))),
        "--out", str(out_work / "trim_monitor.csv"), "--",
        sys.executable, str(pl.abs_path((cfg.get("execution") or {}).get("thermal_guard_py", "scripts/thermal_guard_run.py"))),
        "--limit", str(guard.get("limit_c", 75)), "--resume", str(guard.get("resume_c", 70)),
        "--abort", str(guard.get("abort_c", 95)), "--docker-name", name,
        "--summary", str(out_work / "trim_thermal.json"),
    ] + docker
    return wrapper, {"raw1": str(raw1), "raw2": str(raw2), "out1": str(out1), "out2": str(out2), "json": str(js), "html": str(html)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    ap.add_argument("--run-trim", action="store_true", help="full mode: run fastp even if trimmed files exist")
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    tdir = pl.ensure_dir(Path(cfg["_outdir_abs"]) / "trim_qc")
    rows, failures = [], []
    for s in cfg["_samples"]:
        name = s["sample"]
        trimmed_ok = all(s.get(f + "_abs") and Path(s[f + "_abs"]).exists() for f in ("trimmed_r1", "trimmed_r2"))
        status = ""
        outputs = {"r1": s.get("trimmed_r1_abs", ""), "r2": s.get("trimmed_r2_abs", "")}
        report = s.get("fastp_report_abs", "")
        if cfg["_mode"] == "full" and (args.run_trim or not trimmed_ok or not report or not Path(report).exists()):
            cmd, paths = build_trim_command(cfg, s)
            log_path = tdir / f"{name}.trim.log"
            with open(log_path, "w", encoding="utf-8") as logf:
                logf.write("CMD: " + pl.format_cmd(cmd) + "\n")
                logf.flush()
                rc = subprocess.run(cmd, stdout=logf, stderr=subprocess.STDOUT).returncode
            if rc != 0:
                status = f"TRIM_FAILED_RC{rc}"
                failures.append(f"{name}: fastp rc={rc}; see {log_path}")
            outputs = {"r1": paths["out1"], "r2": paths["out2"]}
            report = paths["json"]
            if Path(paths["json"]).exists():
                pl.write_json(Path(paths["json"]).with_name("fastp_command.json"), {"cmd": pl.format_cmd(cmd), "paths": paths})
        elif trimmed_ok and report and Path(report).exists():
            status = "REUSED_EXISTING" if cfg["_mode"] == "reuse_existing" else "VERIFIED_EXISTING"
        else:
            status = "MISSING_INPUT"
            failures.append(f"{name}: trimmed FASTQ or fastp report missing")

        r1_magic = pl.gzip_magic(outputs["r1"]) if outputs["r1"] else False
        r2_magic = pl.gzip_magic(outputs["r2"]) if outputs["r2"] else False
        if status in ("REUSED_EXISTING", "VERIFIED_EXISTING", "TRIMMED") and not (r1_magic and r2_magic):
            status = "GZIP_MAGIC_FAIL"
            failures.append(f"{name}: trimmed FASTQ gzip magic check failed")
        info = {}
        if report and Path(report).exists():
            info = verify_fastp_report(report, cfg)
        row = {
            "sample": name,
            "status": status if status else ("TRIMMED" if cfg["_mode"] == "full" else "OK"),
            "fastp_version": info.get("fastp_version", ""),
            "fastp_version_match": info.get("version_match", ""),
            "reads_before": info.get("reads_before", ""),
            "reads_after_filter": info.get("reads_after", ""),
            "pairs_after_filter": info.get("pairs_after", ""),
            "trimmed_r1": pl.rel_path(outputs["r1"]) if outputs["r1"] else "",
            "trimmed_r2": pl.rel_path(outputs["r2"]) if outputs["r2"] else "",
            "r1_gzip_magic": str(bool(r1_magic)).lower(),
            "r2_gzip_magic": str(bool(r2_magic)).lower(),
            "r1_bytes": pl.file_size(outputs["r1"]) if outputs["r1"] else "",
            "r2_bytes": pl.file_size(outputs["r2"]) if outputs["r2"] else "",
            "fastp_report": pl.rel_path(report) if report else "",
        }
        if info and info.get("version_match") is False:
            failures.append(f"{name}: fastp version {info['fastp_version']} != config {cfg.get('fastp', {}).get('version')}")
            row["status"] = "VERSION_MISMATCH"
        rows.append(row)
        pl.write_tsv(tdir / "trim_qc.tsv", rows, fieldnames=list(rows[0].keys()))
    pl.write_json(tdir / "trim_qc.json", {
        "mode": cfg["_mode"], "failures": failures,
        "note": "Existing trimmed FASTQs and fastp reports are verified by gzip magic and report counts only; full FASTQ re-scan is not performed on reused inputs.",
        "samples": rows,
    })
    print(f"[02_trim_input] mode={cfg['_mode']} samples={len(rows)} failures={len(failures)}", flush=True)
    if failures:
        for f in failures:
            print(f"  ERROR: {f}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
