#!/usr/bin/env python3
"""90-dev-tools/drylab_reflib_sync.py — Scheduled reference-library synchronization.

Runs unattended (systemd timer, 10:00 KST) and mutates four things:

  1. harvest      reviewed reports -> registry (abstracts already on disk)
  2. expand       OpenAlex 1-hop neighbours -> registry (candidates)
  3. enrich       Crossref/EuropePMC abstracts -> registry (candidates promoted)
  4. dedupe       same title, two keys -> one row
  5. push-zotero  registry -> Zotero   (DRY-RUN unless --apply-zotero)
  6. export-ris   registry -> papers/researchrabbit/reflib-master.ris
  7. wire-neural  registry -> Motherbox nodes/edges
  8. stats        read-only summary

Operational contract (2026-11-11 audit):
  * A required step that fails makes the whole run exit non-zero. Before this,
    run_step() returned a code that nobody looked at and the pipeline always
    returned 0, so a fully broken night was recorded as "Result=success".
  * Per-step timeouts sum below the unit's TimeoutStartSec: 8 steps x 240s is
    32 min of worst case, and the unit allows 45 min.
  * Every run writes evidence/audits/REFLIB-SYNC-LATEST.json with per-step
    return codes, durations and the aggregate verdict, so a silent failure is
    visible without reading the journal.
  * Logs live in knowledge/logs/ instead of /tmp, which is wiped on reboot.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "knowledge" / "logs" / "reflib-sync.log"
STATUS_PATH = REPO_ROOT / "evidence" / "audits" / "REFLIB-SYNC-LATEST.json"
LOCK_PATH = REPO_ROOT / "knowledge" / "logs" / ".reflib-sync.lock"
DEFAULT_STEP_TIMEOUT_S = 240


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log(msg: str) -> None:
    line = f"[{_now()}] {msg}"
    print(line)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def run_step(
    name: str,
    cmd: List[str],
    *,
    required: bool = True,
    timeout_s: int = DEFAULT_STEP_TIMEOUT_S,
) -> Dict[str, Any]:
    """Runs one stage and returns its record. Never raises; the caller aggregates."""
    _log(f"=== STEP: {name} ===")
    _log(f"Running: {' '.join(cmd)}")
    started = time.time()
    record: Dict[str, Any] = {"step": name, "required": required, "returncode": None,
                              "duration_s": 0.0, "timed_out": False}
    try:
        proc = subprocess.run(
            cmd, cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=timeout_s,
        )
        for line in (proc.stdout or "").strip().splitlines():
            _log(f"  [{name}] {line}")
        record["returncode"] = proc.returncode
    except subprocess.TimeoutExpired:
        record["timed_out"] = True
        record["returncode"] = 124
        _log(f"Step {name} timed out after {timeout_s}s")
    except Exception as exc:  # missing script, permission, etc.
        record["returncode"] = 1
        record["error"] = f"{type(exc).__name__}: {exc}"
        _log(f"Step {name} failed: {exc}")
    record["duration_s"] = round(time.time() - started, 2)
    _log(f"Step {name} finished in {record['duration_s']}s (rc={record['returncode']})")
    return record


def sync_pipeline(
    *,
    seeds: int = 20,
    per_seed: int = 5,
    enrich_limit: int = 50,
    harvest_limit: int = 40,
    allow_cloud: bool = False,
    push_zotero: bool = True,
    apply_zotero: bool = False,
    step_timeout_s: int = DEFAULT_STEP_TIMEOUT_S,
) -> int:
    started = _now()
    _log(f"Starting DryLab Reference Library Sync Pipeline (step_timeout={step_timeout_s}s)")
    py = sys.executable
    results: List[Dict[str, Any]] = []

    def step(name: str, cmd: List[str], *, required: bool = True) -> None:
        results.append(run_step(name, cmd, required=required, timeout_s=step_timeout_s))

    # Harvest fetches an abstract for every DOI it finds; unbounded it does not finish
    # inside any sane slot (measured: still running at 240s). Bound the batch.
    results.append(run_step(
        "harvest",
        [py, "90-dev-tools/harvest_reviewed_abstracts.py", "--limit", str(harvest_limit)],
        required=False,
        timeout_s=max(step_timeout_s, 420),
    ))
    step("expand", [py, "90-dev-tools/reflib.py", "expand",
                    "--seeds", str(seeds), "--per-seed", str(per_seed)])
    enrich_cmd = [py, "90-dev-tools/reflib.py", "enrich", "--limit", str(enrich_limit)]
    if allow_cloud:
        enrich_cmd.append("--cloud")
    step("enrich", enrich_cmd, required=False)
    step("dedupe", [py, "90-dev-tools/reflib.py", "dedupe"])
    if push_zotero:
        push_cmd = [py, "90-dev-tools/reflib.py", "push-zotero"]
        if apply_zotero:
            push_cmd.append("--apply")
        step("push-zotero", push_cmd, required=False)
    step("export-ris", [py, "90-dev-tools/reflib.py", "export-ris"])
    step("wire-neural-edges", [py, "90-dev-tools/wire_neural_reference_edges.py"], required=False)
    step("stats", [py, "90-dev-tools/reflib.py", "stats"], required=False)

    failed = [r["step"] for r in results if r["required"] and r["returncode"] != 0]
    verdict = "FAIL" if failed else "PASS"
    status = {
        "pipeline": "reflib-sync",
        "started_utc": started,
        "finished_utc": _now(),
        "verdict": verdict,
        "failed_required_steps": failed,
        "zotero_mode": "apply" if apply_zotero else "dry-run",
        "config": {"seeds": seeds, "per_seed": per_seed, "enrich_limit": enrich_limit,
                   "harvest_limit": harvest_limit,
                   "allow_cloud": allow_cloud, "step_timeout_s": step_timeout_s},
        "steps": results,
        "total_duration_s": round(sum(r["duration_s"] for r in results), 2),
    }
    try:
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATUS_PATH.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass

    if failed:
        _log(f"Pipeline finished with FAILED required steps: {', '.join(failed)}")
    else:
        _log("DryLab Reference Library Sync Pipeline Completed")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="DryLab reference library sync pipeline")
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--per-seed", type=int, default=5)
    parser.add_argument("--enrich-limit", type=int, default=50)
    parser.add_argument("--harvest-limit", type=int, default=40)
    parser.add_argument("--cloud", action="store_true", help="Allow gsk cloud search in enrich")
    parser.add_argument("--skip-zotero", action="store_true", help="Skip the Zotero stage entirely")
    parser.add_argument("--apply-zotero", action="store_true",
                        help="Actually write to Zotero (default: dry-run)")
    parser.add_argument("--step-timeout", type=int, default=DEFAULT_STEP_TIMEOUT_S)
    args = parser.parse_args()

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            _log("Another sync run holds the lock; exiting without change.")
            return 0

        return sync_pipeline(
            seeds=args.seeds,
            per_seed=args.per_seed,
            enrich_limit=args.enrich_limit,
            harvest_limit=args.harvest_limit,
            allow_cloud=args.cloud,
            push_zotero=not args.skip_zotero,
            apply_zotero=args.apply_zotero,
            step_timeout_s=args.step_timeout,
        )


if __name__ == "__main__":
    sys.exit(main())
