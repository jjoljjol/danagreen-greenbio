#!/usr/bin/env python3
"""Stage 03: run GPU hybrid aligner (full mode) or reuse existing junctions (reuse_existing mode).

Standalone:
  python3 pipeline/stages/03_align.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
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


def _guide_mode(cfg):
    al = cfg.get("alignment") or {}
    gtf = al.get("gtf") or ""
    if cfg.get("_analysis_mode") in ("denovo_shallow", "internal_panel") and not (gtf and pl.abs_path(gtf).exists()):
        return "no_annotation_no_junction_guide_empty_gtf_scaffold"
    return "configured_annotation_and_junction_guide"


def _empty_guide_gtf(out_work):
    p = Path(out_work) / "denovo_shallow_empty_guide.gtf"
    pl.ensure_dir(p.parent)
    if not p.exists():
        p.write_text("# Plan B seeding mode: empty GTF scaffold (no annotation / junction guide)\n", encoding="utf-8")
    return p


def build_aligner_command(cfg, sample, out_work, prepare_guide=True):
    al = cfg["alignment"]
    binary = pl.abs_path(al["aligner_binary"])
    out_work = Path(out_work)
    pl.ensure_dir(out_work)
    sam = out_work / f"{sample['sample']}.sam"
    junc = out_work / f"{sample['sample']}_junctions.tsv"
    stats = out_work / f"{sample['sample']}_stats.json"
    guide_mode = _guide_mode(cfg)
    no_guide = guide_mode.startswith("no_annotation")
    cmd = [
        "taskset", "-c", str(al.get("taskset_cpus", "0")), str(binary),
        "--ref", str(pl.abs_path(al["ref_fasta"])),
        "--r1", str(pl.abs_path(sample["trimmed_r1"])),
        "--r2", str(pl.abs_path(sample["trimmed_r2"])),
        "--index", str(pl.abs_path(al["minimizer_index"])),
    ]
    if no_guide:
        # The aligner needs a GTF only to size its junction/exon tables. An empty GTF scaffold
        # plus no cache files keeps seeding active while splice/chain guide lookup is effectively empty.
        empty = _empty_guide_gtf(out_work) if prepare_guide else (out_work / "denovo_shallow_empty_guide.gtf")
        cmd += ["--gtf", str(empty)]
    else:
        cmd += [
            "--gtf", str(pl.abs_path(al["gtf"])),
            "--junc-cache", str(pl.abs_path(al["junction_cache"])),
            "--exon-cache", str(pl.abs_path(al["exon_cache"])),
        ]
    cmd += [
        "--out", str(sam), "--junctions", str(junc), "--stats", str(stats),
        "--passes", str(al["passes"]),
        "--seed-mode", str(al["seed_mode"]),
        "--go-capture" if al.get("go_capture", True) else "--no-go-capture",
        "--go-capture-min-qgap", str(al["go_capture_min_qgap"]),
        "--go-capture-max-span", str(al["go_capture_max_span"]),
        "--max-cands", str(al["max_cands"]),
        "--max-chain-cands", str(al["max_chain_cands"]),
        "--splice-window", str(al["splice_window"]),
        "--max-split-plans", str(al["max_split_plans"]),
        "--stream" if al.get("stream", True) else "--no-stream",
        "--chunk-reads", str(al["chunk_reads"]),
        "--max-read-len", str(al["max_read_len"]),
        "--thermal-limit-c", str(al["thermal_limit_c"]),
        "--thermal-abort-c", str(al["thermal_abort_c"]),
        "--thermal-sleep-s", str(al["thermal_sleep_s"]),
    ]
    return cmd, {"sam": str(sam), "junctions": str(junc), "stats": str(stats), "guide_mode": guide_mode}


def reuse_sample(cfg, sample):
    name = sample["sample"]
    junc = Path(sample["junction_tsv_abs"])
    row = {
        "sample": name, "analysis_mode": cfg["_analysis_mode"],
        "status": "REUSED_EXISTING", "executed_aligner": False,
        "seeding_basis": "existing seeding-based aligner junction TSV (reuse_existing)",
        "junction_tsv": pl.rel_path(junc), "junction_bytes": pl.file_size(junc),
        "junction_sha256": pl.sha256_file(junc) if junc.exists() else "",
        "rows": "", "stats_json": "", "run_log": "", "monitor_summary": "", "wall_s": "", "peak_tctl_c": "",
        "aligner_command_template": "",
    }
    if not junc.exists():
        row["status"] = "MISSING_JUNCTION_TSV"
        return row
    with open(junc, "r", encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        n = sum(1 for _ in f)
    row["rows"] = n
    if header[:6] != ["chrom", "intron_start", "intron_end", "strand", "support", "donor_acceptor"]:
        row["status"] = "BAD_HEADER"
    exdir = Path(sample["existing_dir_abs"]) if sample.get("existing_dir_abs") else None
    if exdir:
        for key, fn in [
            ("stats_json", f"{name}_stats.json"), ("run_log", "run.log"),
            ("monitor_summary", "monitor.csv.summary.json"),
        ]:
            p = exdir / fn
            if p.exists():
                row[key] = pl.rel_path(p)
        if row["stats_json"]:
            st = pl.read_json(pl.abs_path(row["stats_json"]))
            row["stats_pairs"] = st.get("pairs", "")
            row["stats_passes"] = st.get("passes", "")
            row["stats_seed_mode"] = st.get("seed_mode", "")
            row["stats_go_capture"] = st.get("go_capture", "")
            row["stats_thermal_limit_c"] = st.get("thermal_limit_c", "")
            row["stats_thermal_abort_c"] = st.get("thermal_abort_c", "")
            row["stats_thermal_pause_count"] = st.get("thermal_pause_count", "")
            row["stats_thermal_pause_s"] = st.get("thermal_pause_s", "")
            row["stats_total_wall_s"] = st.get("total_wall_s", "")
        if row["monitor_summary"]:
            ms = pl.read_json(pl.abs_path(row["monitor_summary"]))
            row["wall_s"] = ms.get("wall_s", "")
            row["peak_tctl_c"] = ms.get("tctl", "")
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    adir = pl.ensure_dir(outdir / "align")
    status = {
        "mode": cfg["_mode"],
        "analysis_mode": cfg["_analysis_mode"],
        "guide_mode": _guide_mode(cfg),
        "aligner_binary": pl.rel_path(pl.abs_path(cfg["alignment"]["aligner_binary"])),
        "aligner_sha256": pl.sha256_file(pl.abs_path(cfg["alignment"]["aligner_binary"])),
        "alignment_options": cfg["alignment"],
        "samples": {},
        "commands": [],
        "failures": [],
    }
    cmd_lines = []
    for s in cfg["_samples"]:
        name = s["sample"]
        if cfg["_mode"] == "reuse_existing":
            row = reuse_sample(cfg, s)
            status["samples"][name] = row
            template, tinfo = build_aligner_command(cfg, {**s, "trimmed_r1": s.get("trimmed_r1", "out/full_samples/%s/recovered_input/%s_trimmed_1.fastq.gz" % (name, name)),
                                                       "trimmed_r2": s.get("trimmed_r2", "out/full_samples/%s/recovered_input/%s_trimmed_2.fastq.gz" % (name, name))}, outdir / "work" / name, prepare_guide=False)
            row["aligner_command_template"] = pl.format_cmd(template)
            row["guide_mode"] = tinfo.get("guide_mode", "")
            if row["status"] != "REUSED_EXISTING":
                status["failures"].append(f"{name}: {row['status']}")
            pl.print_stage("03_align", f"{name} {row['status']} rows={row['rows']}")
        else:
            work = outdir / "work" / name
            pl.ensure_dir(work)
            cmd, paths = build_aligner_command(cfg, s, work)
            monitor = [
                sys.executable, str(pl.abs_path((cfg.get("execution") or {}).get("monitor_host_py", "logs/monitor_host.py"))),
                "--out", str(work / "monitor.csv"), "--",
            ] + cmd
            cmd_str = pl.format_cmd(cmd)
            cmd_lines.append(f"{name}\t{cmd_str}")
            log_path = work / "run.log"
            row = {
                "sample": name, "analysis_mode": cfg["_analysis_mode"],
                "status": "ALIGNING", "executed_aligner": True,
                "seeding_basis": "aligner seeding pass in Plan B shallow mode" if cfg["_analysis_mode"] in ("denovo_shallow", "internal_panel") else "standard GPU hybrid alignment",
                "guide_mode": paths.get("guide_mode", ""),
                "junction_tsv": pl.rel_path(paths["junctions"]), "sam": pl.rel_path(paths["sam"]),
                "stats_json": pl.rel_path(paths["stats"]), "run_log": pl.rel_path(log_path),
                "monitor_summary": pl.rel_path(work / "monitor.csv.summary.json"),
                "aligner_command": cmd_str,
            }
            status["samples"][name] = row
            pl.write_json(adir / "align_status.json", status)
            if row["status"] == "ALIGNING":
                with open(log_path, "w", encoding="utf-8") as logf:
                    logf.write("CMD: " + cmd_str + "\n")
                    logf.flush()
                    rc = subprocess.run(monitor, stdout=logf, stderr=subprocess.STDOUT).returncode
                ok = rc == 0 and Path(paths["stats"]).exists() and Path(paths["junctions"]).exists()
                row["status"] = "COMPLETE" if ok else f"ALIGN_FAILED_RC{rc}"
                if not ok:
                    status["failures"].append(f"{name}: {row['status']}; see {log_path}")
                else:
                    st = pl.read_json(paths["stats"])
                    row["rows"] = sum(1 for _ in open(paths["junctions"])) - 1
                    row["junction_sha256"] = pl.sha256_file(paths["junctions"])
                    row["wall_s"] = st.get("total_wall_s", "")
                    row["stats_thermal_pause_count"] = st.get("thermal_pause_count", "")
                    row["stats_thermal_pause_s"] = st.get("thermal_pause_s", "")
                    if Path(work / "monitor.csv.summary.json").exists():
                        ms = pl.read_json(work / "monitor.csv.summary.json")
                        row["wall_s"] = ms.get("wall_s", row["wall_s"])
                        row["peak_tctl_c"] = ms.get("tctl", "")
                pl.write_json(adir / "align_status.json", status)
            pl.print_stage("03_align", f"{name} {row['status']}")

    pl.write_json(adir / "align_status.json", status)
    if cmd_lines:
        (adir / "align_commands.txt").write_text("\n".join(cmd_lines) + "\n", encoding="utf-8")
    else:
        # Keep the exact reproducible template in the reused workflow as well.
        tmpl = []
        for name, row in status["samples"].items():
            if row.get("aligner_command_template"):
                tmpl.append(f"{name}\t{row['aligner_command_template']}")
        (adir / "align_commands.txt").write_text("\n".join(tmpl) + "\n", encoding="utf-8")
    print(f"[03_align] mode={cfg['_mode']} failures={len(status['failures'])}", flush=True)
    if status["failures"]:
        for f in status["failures"]:
            print(f"  ERROR: {f}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
