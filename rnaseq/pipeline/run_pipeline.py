#!/usr/bin/env python3
"""One-command standard pipeline runner.

Examples:
  # Reuse existing 6-sample outputs (gate + report validation; no new alignment)
  python3 pipeline/run_pipeline.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check

  # Annotation-only fallback check (config-only change)
  python3 pipeline/run_pipeline.py --config pipeline/configs/annotation_only.example.json \
      --mode reuse_existing --outdir out/standard_check/annotation_only

  # Plan B tier 2 de novo shallow (no annotation/DB; reuse existing seeding junction TSVs)
  python3 pipeline/run_pipeline.py --config pipeline/configs/planb_tier2_denovo_shallow.example.json \
      --mode reuse_existing --outdir out/standard_check/planb_tier2_denovo_shallow

  # Plan B tier 3 same-species multi-sample internal reference panel
  python3 pipeline/run_pipeline.py --config pipeline/configs/planb_tier3_internal_panel.example.json \
      --mode reuse_existing --outdir out/standard_check/planb_tier3_internal_panel

  # Full run for new samples (config execution.mode=full; trim/align/sort/BAM verify/gate/report)
  python3 pipeline/run_pipeline.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --outdir out/<new_run>
"""
from __future__ import annotations

import argparse
import datetime
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_lib as pl  # noqa: E402

STAGES = [
    "01_validate_config.py",
    "02_trim_input.py",
    "03_align.py",
    "04_bam_metrics.py",
    "05_junction_gate.py",
    "06_priority.py",
]
VERIFY = "verify_reproduction.py"
REPORT = "07_report.py"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    ap.add_argument("--run-trim", action="store_true", help="full mode: force fastp trim")
    ap.add_argument("--skip-verify", action="store_true", help="skip reproduction verification before final report")
    ap.add_argument("--start-stage", default="01_validate_config.py",
                    help="resume at a stage filename (01..06, verify_reproduction.py, or 07_report.py)")
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    logs_dir = pl.ensure_dir(outdir / "logs")
    cmd_log = logs_dir / "commands.log"
    t0 = time.time()
    started = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    records = []
    ok = True
    all_names = STAGES + [VERIFY, REPORT]

    def run_one(fn, phase=""):
        nonlocal ok
        if fn == VERIFY:
            script = pl.ROOT / "pipeline" / VERIFY
        else:
            script = pl.ROOT / "pipeline" / "stages" / fn
        cmd = [sys.executable, str(script), "--config", str(cfg["_config_path_abs"]),
               "--outdir", str(outdir), "--mode", cfg["_mode"]]
        if fn == "02_trim_input.py" and args.run_trim:
            cmd.append("--run-trim")
        cmd_str = pl.format_cmd(cmd)
        with open(cmd_log, "a", encoding="utf-8") as lf:
            lf.write((f"# phase={phase} " if phase else "") + cmd_str + "\n")
        label = f"{fn}" + (f" ({phase})" if phase else "")
        print(f"[run_pipeline] >>> {label}", flush=True)
        ts = time.time()
        proc = subprocess.run(cmd, cwd=str(pl.ROOT))
        dt = round(time.time() - ts, 3)
        rec = {"stage": fn, "phase": phase, "rc": proc.returncode, "wall_s": dt, "command": cmd_str}
        records.append(rec)
        print(f"[run_pipeline] <<< {label} rc={proc.returncode} wall_s={dt}", flush=True)
        if proc.returncode != 0:
            ok = False
        return proc.returncode

    if args.start_stage not in all_names:
        raise SystemExit(f"unknown --start-stage {args.start_stage}; choose from {all_names}")

    with open(cmd_log, "a", encoding="utf-8") as lf:
        lf.write(f"\n=== run {started} config={pl.rel_path(cfg['_config_path_abs'])} mode={cfg['_mode']} outdir={pl.rel_path(outdir)} ===\n")

    if args.start_stage == REPORT:
        run_one(REPORT)
    elif args.start_stage == VERIFY:
        if not args.skip_verify:
            if run_one(VERIFY) == 0:
                run_one(REPORT)
        else:
            run_one(REPORT)
    else:
        idx = STAGES.index(args.start_stage)
        for fn in STAGES[idx:]:
            if not ok:
                break
            run_one(fn)
        if ok:
            if args.skip_verify:
                run_one(REPORT)
            else:
                # Preliminary report exists before verification so fallback/report checks can inspect it,
                # then verification runs, then the final report embeds the reproduction check table.
                run_one(REPORT, "preliminary")
                if ok and run_one(VERIFY) == 0:
                    run_one(REPORT, "final")

    finished = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    manifest = {
        "status": "COMPLETE" if (ok and records and all(r["rc"] == 0 for r in records)) else "FAILED",
        "started_at": started, "finished_at": finished,
        "wall_s": round(time.time() - t0, 2),
        "config": pl.rel_path(cfg["_config_path_abs"]), "config_sha256": cfg["_config_sha256"],
        "mode": cfg["_mode"], "outdir": pl.rel_path(outdir),
        "command": pl.format_cmd([sys.executable] + sys.argv),
        "start_stage": args.start_stage,
        "skip_verify": args.skip_verify,
        "stages": records,
    }
    pl.write_json(outdir / "run_manifest.json", manifest)
    print(f"[run_pipeline] status={manifest['status']} wall_s={manifest['wall_s']}", flush=True)
    if manifest["status"] != "COMPLETE":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
