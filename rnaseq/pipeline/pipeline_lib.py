#!/usr/bin/env python3
"""Shared helpers for the standardized GPU hybrid RNA-seq pipeline.

All paths in JSON configs and sample sheets are resolved relative to the
repository root (the parent of this pipeline/ directory) unless absolute.
No third-party Python packages are required for the standard JSON path.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FALLBACK_NOTICE = "DB 없는 종: annotation 기준만 적용, truly novel 판정 불가"
DENOVO_NOTICE = "참조 대비 검증 불가: de novo shallow mode(seeding 기반, canonical GT-AG + support≥3) 결과이며, 신규 junction 공개 주장에 사용하지 않습니다."
INTERNAL_PANEL_NOTICE = ("내부 기준 패널(본인 샘플 반복 관찰) 기준이며 독립 검증이 아닙니다. "
                         "단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다. "
                         "신규 junction 공개 주장에는 사용하지 않습니다.")
PATH_FIELDS = [
    "raw_r1", "raw_r2", "trimmed_r1", "trimmed_r2", "fastp_report",
    "junction_tsv", "bam", "existing_dir",
]
REQUIRED_SAMPLE_COLUMNS = ["sample"] + PATH_FIELDS


def abs_path(path) -> Path:
    p = Path(str(path)).expanduser()
    if p.is_absolute():
        return p
    return (ROOT / p).resolve()


def rel_path(path) -> str:
    p = Path(str(path)).resolve()
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def ensure_dir(path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def sha256_file(path, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def md5_file(path, chunk=1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj, indent=2):
    p = Path(path)
    ensure_dir(p.parent)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=indent, ensure_ascii=False)
        f.write("\n")


def read_tsv(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        r = csv.DictReader(f, delimiter="\t")
        return list(r), r.fieldnames or []


def write_tsv(path, rows, fieldnames=None, newline="\n"):
    p = Path(path)
    ensure_dir(p.parent)
    if fieldnames is None:
        fieldnames = []
        for r in rows:
            for k in (r.keys() if isinstance(r, dict) else []):
                if k not in fieldnames:
                    fieldnames.append(k)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore", lineterminator=newline)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def load_config_file(path):
    p = Path(path)
    if not p.is_absolute():
        p = abs_path(p)
    if not p.exists():
        raise SystemExit(f"config not found: {p}")
    if p.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # optional; JSON configs are dependency-free
        except Exception as e:
            raise SystemExit(f"YAML config requested but PyYAML is unavailable: {e}")
        with open(p, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
    else:
        cfg = read_json(p)
    if not isinstance(cfg, dict):
        raise SystemExit(f"config is not an object: {p}")
    return cfg, p


def load_sample_sheet(path):
    p = abs_path(path)
    if not p.exists():
        raise SystemExit(f"sample sheet not found: {p}")
    rows, fields = read_tsv(p)
    missing = [c for c in REQUIRED_SAMPLE_COLUMNS if c not in fields]
    if missing:
        raise SystemExit(f"sample sheet missing columns {missing}: {p}")
    seen = set()
    out = []
    for r in rows:
        s = (r.get("sample") or "").strip()
        if not s:
            continue
        if s in seen:
            raise SystemExit(f"duplicate sample in sample sheet: {s}")
        seen.add(s)
        rr = dict(r)
        rr["sample"] = s
        for c in PATH_FIELDS:
            v = (rr.get(c) or "").strip()
            rr[c] = v
            rr[c + "_abs"] = str(abs_path(v)) if v else ""
        out.append(rr)
    if not out:
        raise SystemExit(f"sample sheet has no samples: {p}")
    return out, p, fields


def load_context(config_path, outdir=None, mode=None):
    cfg, cfg_path = load_config_file(config_path)
    outdir_abs = abs_path(outdir if outdir else cfg.get("output_dir", "out/standard_check"))
    mode = str(mode or cfg.get("execution", {}).get("mode", "reuse_existing"))
    if mode not in ("full", "reuse_existing"):
        raise SystemExit(f"mode must be full or reuse_existing, got: {mode}")
    cfg["_config_path_abs"] = str(cfg_path)
    cfg["_config_sha256"] = sha256_file(cfg_path)
    cfg["_outdir_abs"] = str(outdir_abs)
    cfg["_mode"] = mode
    cfg["_databases"] = []
    for db in cfg.get("databases", []):
        d = dict(db)
        d["path_abs"] = str(abs_path(d["path"]))
        d["kind"] = str(d.get("kind", "measurement")).lower()
        d["has_strand"] = bool(d.get("has_strand", False))
        d["scope"] = d.get("scope", "genome")
        cfg["_databases"].append(d)
    cfg["_panel_chroms"] = list(cfg.get("panel_chroms", []))
    ann = [d for d in cfg["_databases"] if d["kind"] == "annotation"]
    filtered = [d for d in cfg["_databases"] if d["kind"] == "filtered"]
    unfiltered = [d for d in cfg["_databases"] if d["kind"] == "unfiltered"]
    cfg["_annotation_dbs"] = ann
    cfg["_filtered_dbs"] = filtered
    cfg["_unfiltered_dbs"] = unfiltered
    cfg["_has_filtered"] = len(filtered) > 0
    cfg["_has_unfiltered"] = len(unfiltered) > 0
    plan_b = cfg.get("plan_b") or {}
    try:
        plan_b_tier = int(plan_b.get("tier"))
    except (TypeError, ValueError):
        plan_b_tier = 0
    ir_raw = plan_b.get("internal_reference_panel") or {}
    thresholds = cfg.get("thresholds") or {}
    if plan_b_tier == 3 or ir_raw.get("enabled") is True:
        analysis_mode = "internal_panel"
    elif plan_b_tier == 2:
        analysis_mode = "denovo_shallow"
    elif not (filtered or unfiltered):
        analysis_mode = "annotation_only" if ann else "denovo_shallow"
    else:
        analysis_mode = "full_3class"
    cfg["_analysis_mode"] = analysis_mode
    if analysis_mode == "annotation_only":
        cfg["_fallback_notice"] = FALLBACK_NOTICE
        cfg["_reference_status"] = "annotation_only_unannotated_not_novel"
    elif analysis_mode == "denovo_shallow":
        cfg["_fallback_notice"] = DENOVO_NOTICE
        cfg["_reference_status"] = "참조 대비 검증 불가"
    elif analysis_mode == "internal_panel":
        cfg["_fallback_notice"] = INTERNAL_PANEL_NOTICE
        cfg["_reference_status"] = "internal_reference_panel_not_independent_validation"
    else:
        cfg["_fallback_notice"] = ""
        cfg["_reference_status"] = "external_reference_supported"
    high_support = int(thresholds.get("high_support", 3))
    cfg["_internal_panel_cfg"] = {
        "enabled": analysis_mode == "internal_panel",
        "min_samples_observed": int(ir_raw.get("min_samples_observed", thresholds.get("internal_panel_min_samples_observed", 2))),
        "per_sample_min_support": int(ir_raw.get("per_sample_min_support", high_support)),
        "canonical_motif": str(ir_raw.get("canonical_motif", thresholds.get("canonical_motif", "GT-AG"))),
        "leave_one_sample_out": bool(ir_raw.get("leave_one_sample_out", True)),
        "single_sample_supported": False,
        "independent_validation": False,
        "public_novel_claim": False,
        "require_canonical": bool(ir_raw.get("require_canonical", True)),
    }
    cfg["_plan_b_tier"] = plan_b_tier or {"annotation_only": 1, "denovo_shallow": 2, "internal_panel": 3}.get(analysis_mode)
    sheet_path = cfg.get("sample_sheet") or cfg.get("sample_sheet_path")
    if not sheet_path:
        raise SystemExit("config missing sample_sheet")
    samples, sheet_abs, fields = load_sample_sheet(sheet_path)
    cfg["_samples"] = samples
    cfg["_sample_sheet_abs"] = str(sheet_abs)
    cfg["_sample_sheet_sha256"] = sha256_file(sheet_abs)
    cfg["_sample_fields"] = fields
    return cfg


def decide_outdir(config_path, outdir=None, mode=None):
    cfg, _ = load_config_file(config_path)
    o = outdir if outdir else cfg.get("output_dir", "out/standard_check")
    m = mode or cfg.get("execution", {}).get("mode", "reuse_existing")
    return abs_path(o), str(m), cfg


def detect_has_strand(path):
    found = False
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if not line.strip() or line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if p[0].lower() == "chrom":
                continue
            if len(p) >= 4 and p[3].strip() in ("+", "-"):
                found = True
                break
            if i > 200:
                # Keep scanning: first rows can be malformed or header-only.
                pass
    return found


def scan_chroms(path):
    chroms = set()
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if p[0].lower() == "chrom":
                continue
            if len(p) >= 3:
                chroms.add(p[0])
    return chroms


def gzip_magic(path):
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"\x1f\x8b"
    except OSError:
        return False


def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def script_hash_records(paths):
    rows = []
    for p in paths:
        pp = abs_path(p)
        if pp.exists():
            rows.append({"path": rel_path(pp), "bytes": pp.stat().st_size, "sha256": sha256_file(pp)})
        else:
            rows.append({"path": rel_path(pp), "bytes": "", "sha256": "MISSING"})
    return rows


def pipeline_script_paths():
    files = sorted([p for p in (ROOT / "pipeline").rglob("*") if p.is_file() and p.suffix in (".py", ".json", ".tsv", ".md")])
    return [rel_path(p) for p in files]


def format_cmd(cmd):
    import shlex
    return " ".join(shlex.quote(str(x)) for x in cmd)


def print_stage(title, msg):
    print(f"[{title}] {msg}", flush=True)
