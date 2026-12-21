#!/usr/bin/env python3
"""Verify standard pipeline outputs against existing baseline/sensitivity results and SUMMARY_TABLE.

Exits 0 only if every applicable check passes. Writes:
  <outdir>/verification/reproduction_check.json
  <outdir>/verification/reproduction_check.md

Standalone:
  python3 pipeline/verify_reproduction.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import gzip
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_lib as pl  # noqa: E402


def eq_num(a, b, tol=1e-6):
    if a is None or b is None:
        return a == b
    sa, sb = str(a).strip(), str(b).strip()
    if sa == sb:
        return True
    try:
        fa, fb = float(sa), float(sb)
        if math.isnan(fa) or math.isnan(fb):
            return False
        return abs(fa - fb) <= tol
    except Exception:
        return sa == sb


def add_check(checks, name, passed, detail="", expected=None, actual=None):
    checks.append({"check": name, "status": "PASS" if passed else "FAIL", "detail": detail,
                   "expected": "" if expected is None else str(expected), "actual": "" if actual is None else str(actual)})


def compare_rows(checks, name, expected_rows, actual_rows, key_fn, columns, source_desc=""):
    exp = {key_fn(r): r for r in expected_rows}
    act = {key_fn(r): r for r in actual_rows}
    missing = sorted(set(exp) - set(act), key=str)
    extra = sorted(set(act) - set(exp), key=str)
    mismatches = []
    for k in sorted(set(exp) & set(act), key=str):
        e, a = exp[k], act[k]
        for c in columns:
            if not eq_num(e.get(c, ""), a.get(c, "")):
                mismatches.append(f"{k}:{c} expected={e.get(c)!r} actual={a.get(c)!r}")
    passed = not missing and not extra and not mismatches
    detail = f"rows_expected={len(exp)} rows_actual={len(act)} missing={len(missing)} extra={len(extra)} mismatches={len(mismatches)}"
    if mismatches:
        detail += "; first: " + mismatches[0]
    if missing:
        detail += f"; missing_first={missing[0]}"
    if extra:
        detail += f"; extra_first={extra[0]}"
    if source_desc:
        detail = source_desc + "; " + detail
    add_check(checks, name, passed, detail)


def parse_summary_table(path):
    lines = [ln for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return []
    headers = [x.strip() for x in lines[0].strip().strip("|").split("|")]
    out = []
    for ln in lines[2:]:
        cells = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(cells) != len(headers):
            continue
        out.append(dict(zip(headers, cells)))
    return out


def read_classified_counts(path):
    c = {"total": 0, "annotated": 0, "known": 0, "novel": 0, "novel_sup12": 0, "novel_ge3": 0,
         "novel_canonical": 0, "novel_noncanonical": 0, "annotated_sup12": 0, "annotated_ge3": 0,
         "known_sup12": 0, "known_ge3": 0, "priority": 0}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        ix = {h: i for i, h in enumerate(header)}
        for line in f:
            q = line.rstrip("\n").split("\t")
            cat = q[ix["category_baseline"]]
            sup = int(q[ix["support"]])
            motif = q[ix["donor_acceptor"]]
            c["total"] += 1
            if cat == "annotated":
                c["annotated"] += 1
            elif cat == "known_but_unannotated":
                c["known"] += 1
            elif cat == "truly_novel":
                c["novel"] += 1
            s12 = sup <= 2
            if cat == "truly_novel":
                c["novel_sup12" if s12 else "novel_ge3"] += 1
                c["novel_canonical" if motif == "GT-AG" else "novel_noncanonical"] += 1
                if motif == "GT-AG" and sup >= 3:
                    c["priority"] += 1
            elif cat == "annotated":
                c["annotated_sup12" if s12 else "annotated_ge3"] += 1
            elif cat == "known_but_unannotated":
                c["known_sup12" if s12 else "known_ge3"] += 1
    return c


def verify_fallback(cfg, outdir, checks):
    vpath = outdir / "validation" / "config_resolved.json"
    gpath = outdir / "gate" / "gate_summary.json"
    ppath = outdir / "priority" / "priority_summary.json"
    report_path = outdir / "REPORT.md"
    notice = pl.FALLBACK_NOTICE
    if vpath.exists():
        v = pl.read_json(vpath)
        add_check(checks, "fallback.analysis_mode", v.get("analysis_mode") == "annotation_only", f"analysis_mode={v.get('analysis_mode')}")
        add_check(checks, "fallback.config_notice", v.get("fallback_notice") == notice, f"notice={v.get('fallback_notice')!r}")
        kinds = {d.get("kind") for d in v.get("databases", [])}
        add_check(checks, "fallback.annotation_only_db_list", kinds <= {"annotation"} and "annotation" in kinds, f"db_kinds={sorted(kinds)}")
    else:
        add_check(checks, "fallback.validation_present", False, "validation/config_resolved.json missing")
    if gpath.exists():
        g = pl.read_json(gpath)
        add_check(checks, "fallback.gate_mode", g.get("analysis_mode") == "annotation_only" and g.get("fallback_notice") == notice,
                  f"mode={g.get('analysis_mode')} notice={g.get('fallback_notice')!r}")
    else:
        add_check(checks, "fallback.gate_present", False, "gate/gate_summary.json missing")
    if ppath.exists():
        p = pl.read_json(ppath)
        add_check(checks, "fallback.priority_disabled", p.get("priority_available") is False and p.get("fallback_notice") == notice,
                  f"priority_available={p.get('priority_available')} notice={p.get('fallback_notice')!r}")
    else:
        add_check(checks, "fallback.priority_present", False, "priority/priority_summary.json missing")
    if report_path.exists():
        txt = report_path.read_text(encoding="utf-8")
        add_check(checks, "fallback.report_notice", notice in txt, "exact fallback notice must appear in REPORT.md")
    else:
        add_check(checks, "fallback.report_present", False, "REPORT.md missing")

    base_ps = cfg.get("verification", {}).get("baseline_per_sample_tsv", "out/junctiondb/results/per_sample_summary.tsv")
    p5 = outdir / "gate" / "per_sample_summary.tsv"
    if not Path(pl.abs_path(base_ps)).exists() or not p5.exists():
        add_check(checks, "fallback.baseline_tables_present", False, "baseline or gate per_sample_summary missing")
        return
    base_rows, _ = pl.read_tsv(pl.abs_path(base_ps))
    our_rows, _ = pl.read_tsv(p5)
    base_by = {r["sample"]: r for r in base_rows}
    our_by = {r["sample"]: r for r in our_rows}
    mismatches = []
    for s, b in base_by.items():
        o = our_by.get(s)
        if not o:
            mismatches.append(f"{s}: missing")
            continue
        if not eq_num(o["total_junctions"], b["total_junctions"]):
            mismatches.append(f"{s}: total {o['total_junctions']} != {b['total_junctions']}")
        if not eq_num(o["annotated_baseline_n"], b["annotated_n"]):
            mismatches.append(f"{s}: annotated {o['annotated_baseline_n']} != {b['annotated_n']}")
        unann = int(o["total_junctions"]) - int(o["annotated_baseline_n"])
        if not eq_num(o.get("annotation_only_unannotated_n"), unann):
            mismatches.append(f"{s}: unannotated {o.get('annotation_only_unannotated_n')} != {unann}")
        if not eq_num(o["truly_novel_baseline_n"], ""):
            mismatches.append(f"{s}: truly_novel_baseline_n should be blank in fallback")
    add_check(checks, "fallback.annotated_matches_baseline", not mismatches,
              "annotation-only annotated counts must match baseline 4DB annotated_n; " + ("; ".join(mismatches[:3]) if mismatches else "all 6 samples match"))
    sum_base_ann = sum(int(r["annotated_n"]) for r in base_rows)
    sum_our_ann = sum(int(r["annotated_baseline_n"]) for r in our_rows if r.get("annotated_baseline_n") not in ("", None))
    sum_total = sum(int(r["total_junctions"]) for r in our_rows)
    sum_unann = sum(int(r.get("annotation_only_unannotated_n") or 0) for r in our_rows)
    add_check(checks, "fallback.totals_annotated_unannotated",
              sum_our_ann == sum_base_ann and sum_total == 1186941 and sum_unann == sum_total - sum_our_ann,
              f"total={sum_total} annotated={sum_our_ann} (baseline annotated sum={sum_base_ann}) unannotated={sum_unann}")

    # Verify classified rows never use truly_novel vocabulary in fallback.
    bad_cats = set()
    for s in our_by:
        cpath = outdir / "gate" / "junction_classified" / f"{s}_junction_db_classified.tsv.gz"
        if not cpath.exists():
            bad_cats.add(f"{s}:missing")
            continue
        with gzip.open(cpath, "rt", encoding="utf-8") as f:
            hdr = f.readline().rstrip("\n").split("\t")
            ix = {h: i for i, h in enumerate(hdr)}
            for line in f:
                cat = line.rstrip("\n").split("\t")[ix["category_final"]]
                if cat not in ("annotated", "unannotated"):
                    bad_cats.add(cat)
                    break
    add_check(checks, "fallback.classified_categories", not bad_cats,
              "category_final must contain only annotated/unannotated" + (f"; bad={sorted(bad_cats)}" if bad_cats else ""))
    pcand = outdir / "priority" / "priority_candidates.tsv"
    if pcand.exists():
        with open(pcand, "r", encoding="utf-8") as f:
            header = f.readline()
            n = sum(1 for line in f if line.strip())
        add_check(checks, "fallback.priority_candidates_empty", n == 0, f"rows={n}; header_only expected")
    else:
        add_check(checks, "fallback.priority_candidates_present", False, "priority/priority_candidates.tsv missing")


def verify_full(cfg, outdir, checks):
    ver = cfg.get("verification", {})
    gdir = outdir / "gate"
    pdir = outdir / "priority"
    mdir = outdir / "metrics"
    base_ps_path = pl.abs_path(ver.get("baseline_per_sample_tsv", "out/junctiondb/results/per_sample_summary.tsv"))
    base_alias_path = pl.abs_path(ver.get("baseline_db_alias_tsv", "out/junctiondb/results/db_alias_summary.tsv"))
    base_overlap_path = pl.abs_path(ver.get("baseline_db_overlap_tsv", "out/junctiondb/results/db_overlap_summary.tsv"))
    base_prio_path = pl.abs_path(ver.get("baseline_priority_tsv", "out/junctiondb/results/priority_candidates_truly_novel_canonical_GT-AG_support_ge3.tsv"))
    sdir = pl.abs_path(ver.get("sensitivity_results_dir", "out/junctiondb/sensitivity/results"))
    summary_table_path = pl.abs_path(ver.get("summary_table", "out/full_samples/SUMMARY_TABLE.md"))

    # 1) baseline per-sample 3-class + strata computed from standard classified rows
    our_ps_rows, _ = pl.read_tsv(gdir / "per_sample_summary.tsv")
    our_ps_by = {r["sample"]: r for r in our_ps_rows}
    base_ps_rows, _ = pl.read_tsv(base_ps_path)
    exp_rows = []
    for b in base_ps_rows:
        c = read_classified_counts(gdir / "junction_classified" / f"{b['sample']}_junction_db_classified.tsv.gz")
        exp_rows.append({
            "sample": b["sample"], "total_junctions": c["total"],
            "annotated_n": c["annotated"], "annotated_pct": round(100.0 * c["annotated"] / c["total"], 4),
            "known_but_unannotated_n": c["known"], "known_but_unannotated_pct": round(100.0 * c["known"] / c["total"], 4),
            "truly_novel_n": c["novel"], "truly_novel_pct": round(100.0 * c["novel"] / c["total"], 4),
            "novel_support1_2": c["novel_sup12"], "novel_support_ge3": c["novel_ge3"],
            "novel_canonical": c["novel_canonical"], "novel_noncanonical": c["novel_noncanonical"],
            "annotated_support1_2": c["annotated_sup12"], "annotated_support_ge3": c["annotated_ge3"],
            "known_support1_2": c["known_sup12"], "known_support_ge3": c["known_ge3"],
            "priority_truly_novel_canonical_support_ge3": c["priority"],
            "priority_pct": round(100.0 * c["priority"] / c["total"], 4),
        })
    compare_rows(checks, "baseline.per_sample_3class_and_strata", base_ps_rows, exp_rows,
                 lambda r: r["sample"], list(base_ps_rows[0].keys()) if base_ps_rows else [],
                 "standard gate baseline classification vs out/junctiondb/results/per_sample_summary.tsv")
    # totals
    base_sum = {k: sum(int(r[k]) for r in base_ps_rows) for k in ("total_junctions", "annotated_n", "known_but_unannotated_n", "truly_novel_n", "priority_truly_novel_canonical_support_ge3")}
    our_sum = {k: sum(int(r[k]) for r in our_ps_rows) for k in ("total_junctions", "annotated_baseline_n", "known_baseline_n", "truly_novel_baseline_n", "priority_baseline_n")}
    totals_ok = (base_sum["total_junctions"] == our_sum["total_junctions"] and
                 base_sum["annotated_n"] == our_sum["annotated_baseline_n"] and
                 base_sum["known_but_unannotated_n"] == our_sum["known_baseline_n"] and
                 base_sum["truly_novel_n"] == our_sum["truly_novel_baseline_n"] and
                 base_sum["priority_truly_novel_canonical_support_ge3"] == our_sum["priority_baseline_n"])
    add_check(checks, "baseline.totals", totals_ok,
              f"baseline={base_sum} standard_baseline={our_sum}")

    # 2) baseline alias
    if base_alias_path.exists() and (gdir / "db_alias_summary.tsv").exists():
        base_alias, _ = pl.read_tsv(base_alias_path)
        our_alias_all, _ = pl.read_tsv(gdir / "db_alias_summary.tsv")
        our_alias = {}
        for r in our_alias_all:
            our_alias[(r["sample"], r["db"])] = {
                **r,
                "db_type": r.get("db_type", ""), "has_strand": r.get("has_strand", ""),
                "primary_match_mode": r.get("primary_match_mode", ""),
                "sole_match_n": r.get("sole_match_baseline_n", ""),
                "coordinate_match_strand_mismatch_n": r.get("coordinate_match_strand_mismatch_n", ""),
            }
        exp = []
        for r in base_alias:
            a = our_alias.get((r["sample"], r["db"]))
            exp.append(a if a else {"sample": r["sample"], "db": r["db"]})
        cols = ["sample", "db", "db_type", "has_strand", "primary_match_mode", "matched_primary_n",
                "matched_primary_pct", "matched_agnostic_n", "matched_agnostic_pct", "sole_match_n",
                "coordinate_match_strand_mismatch_n"]
        compare_rows(checks, "baseline.db_alias", base_alias, exp, lambda r: (r["sample"], r["db"]), cols,
                     "baseline 4 DB alias counts vs out/junctiondb/results/db_alias_summary.tsv")
    else:
        add_check(checks, "baseline.db_alias", False, "baseline or standard db_alias_summary missing")

    # 3) baseline overlap
    if base_overlap_path.exists() and (gdir / "baseline_db_overlap_summary.tsv").exists():
        base_ov, _ = pl.read_tsv(base_overlap_path)
        our_ov, _ = pl.read_tsv(gdir / "baseline_db_overlap_summary.tsv")
        cols = list(base_ov[0].keys()) if base_ov else []
        compare_rows(checks, "baseline.db_overlap", base_ov, our_ov, lambda r: r["sample"], cols,
                     "baseline 4 DB overlap vs out/junctiondb/results/db_overlap_summary.tsv")
    else:
        add_check(checks, "baseline.db_overlap", False, "baseline or standard baseline_db_overlap_summary missing")

    # 4) baseline priority table + cross-sample distribution
    if base_prio_path.exists() and (pdir / "priority_candidates.tsv").exists():
        base_prio, _ = pl.read_tsv(base_prio_path)
        ours, _ = pl.read_tsv(pdir / "priority_candidates.tsv")
        our_prio = [r for r in ours if r.get("is_priority_baseline") == "yes"]
        exp_map = {}
        act_map = {}
        for r in base_prio:
            k = (r["chrom"], r["intron_start"], r["intron_end"], r["strand"])
            exp_map[k] = (r["donor_acceptor"], r["n_samples"], r["max_support"], r["total_support"], r["sample_supports"])
        for r in our_prio:
            k = (r["chrom"], r["intron_start"], r["intron_end"], r["strand"])
            act_map[k] = (r["donor_acceptor"], r["n_samples"], r["max_support"], r["total_support"], r["sample_supports"])
        missing = set(exp_map) - set(act_map)
        extra = set(act_map) - set(exp_map)
        mm = [k for k in (set(exp_map) & set(act_map)) if exp_map[k] != act_map[k]]
        detail = f"expected_rows={len(exp_map)} actual_rows={len(act_map)} missing={len(missing)} extra={len(extra)} field_mismatches={len(mm)}"
        if mm:
            k = sorted(mm)[0]
            detail += f"; first={k} expected={exp_map[k]} actual={act_map[k]}"
        add_check(checks, "baseline.priority_candidates", not missing and not extra and not mm, detail)
    else:
        add_check(checks, "baseline.priority_candidates", False, "baseline or standard priority_candidates missing")

    cls_json_path = Path(sdir.parent.parent / "results" / "classification_summary.json")
    if cls_json_path.exists() and (pdir / "cross_sample_summary.tsv").exists():
        cls = pl.read_json(cls_json_path)
        cross = cls.get("cross_sample_priority", {})
        ours_cross, _ = pl.read_tsv(pdir / "cross_sample_summary.tsv")
        ok = True
        details = []
        for r in ours_cross:
            k = str(r["n_samples_detected"])
            exp_n = cross.get("priority_detected_in_n_samples", {}).get(k)
            if exp_n != int(r["priority_candidates"]):
                ok = False
                details.append(f"n={k} expected={exp_n} actual={r['priority_candidates']}")
        if cross.get("priority_shared_all_samples") != sum(1 for r in (pl.read_tsv(pdir / "priority_candidates.tsv")[0]) if r.get("common_all_samples_baseline") == "yes"):
            ok = False
            details.append("shared_all mismatch")
        add_check(checks, "baseline.cross_sample_priority", ok, "; ".join(details) if details else "priority distribution matches classification_summary.json")
    else:
        add_check(checks, "baseline.cross_sample_priority", False, "classification_summary.json or cross_sample_summary missing")

    # 5) sensitivity panel comparison
    sens_checks = [
        ("sensitivity.panel5_summary", Path(ver.get("panel5_summary_tsv", sdir / "panel5_summary.tsv")), gdir / "panel5_summary.tsv", lambda r: r["sample"], None),
        ("sensitivity.panel5_db_alias", Path(ver.get("panel5_db_alias_tsv", sdir / "panel5_db_alias_summary.tsv")), gdir / "panel5_db_alias_summary.tsv", lambda r: (r["sample"], r["db"]), None),
        ("sensitivity.panel5_overlap", sdir / "panel5_db_overlap_summary.tsv", gdir / "panel5_db_overlap_summary.tsv", lambda r: r["sample"], None),
        ("sensitivity.priority_absorption_summary", Path(ver.get("sensitivity_priority_summary_tsv", sdir / "priority_absorption_summary.tsv")), pdir / "priority_absorption_summary.tsv", lambda r: r["scope"], None),
        ("sensitivity.priority_absorption_by_sample", Path(ver.get("sensitivity_priority_by_sample_tsv", sdir / "priority_absorption_by_sample.tsv")), pdir / "priority_absorption_by_sample.tsv", lambda r: r["sample"], None),
    ]
    for name, ep, ap, key_fn, _ in sens_checks:
        ep = pl.abs_path(ep)
        if not ep.exists() or not ap.exists():
            add_check(checks, name, False, f"missing expected({ep.exists()}) or standard({ap.exists()}) file")
            continue
        e_rows, _ = pl.read_tsv(ep)
        a_rows, _ = pl.read_tsv(ap)
        cols = list(e_rows[0].keys()) if e_rows else []
        compare_rows(checks, name, e_rows, a_rows, key_fn, cols, "sensitivity result reproduction")

    # transition matrix
    trans_path = Path(ver.get("panel5_transition_tsv", sdir / "panel5_transition_matrix.tsv"))
    trans_path = pl.abs_path(trans_path)
    if trans_path.exists() and (gdir / "panel5_transition_matrix.tsv").exists():
        e_rows, _ = pl.read_tsv(trans_path)
        a_rows, _ = pl.read_tsv(gdir / "panel5_transition_matrix.tsv")
        exp = {(r["sample"], r["baseline_4db_category"], r["with_unfiltered_panel_category"]): r["n"] for r in e_rows}
        act = {(r["sample"], r["baseline_4db_category"], r["with_unfiltered_panel_category"]): r["n"] for r in a_rows}
        add_check(checks, "sensitivity.panel5_transition_matrix", exp == act,
                  f"expected_entries={len(exp)} actual_entries={len(act)} mismatch={sum(1 for k in set(exp)|set(act) if exp.get(k)!=act.get(k))}")
    else:
        add_check(checks, "sensitivity.panel5_transition_matrix", False, "transition file missing")

    # full-genome partial summary mapping
    part_path = pl.abs_path(sdir / "fullgenome_panel_unfiltered_partial_summary.tsv")
    if part_path.exists() and (gdir / "per_sample_summary.tsv").exists():
        e_rows, _ = pl.read_tsv(part_path)
        ours = {r["sample"]: r for r in our_ps_rows}
        p5_rows = {r["sample"]: r for r in pl.read_tsv(gdir / "panel5_summary.tsv")[0]} if (gdir / "panel5_summary.tsv").exists() else {}
        exp, act = [], []
        mapping = {
            "total_junctions": "total_junctions", "annotated_n": "annotated_standard_n",
            "known_baseline_n": "known_baseline_n", "newly_known_from_panel_n": "newly_known_n",
            "known_augmented_partial_n": "known_standard_n", "novel_baseline_n": "truly_novel_baseline_n",
            "novel_augmented_partial_n": "truly_novel_standard_n", "priority_baseline_n": "priority_baseline_n",
            "priority_absorbed_panel_n": "priority_absorbed_n", "priority_augmented_partial_n": "priority_standard_n",
        }
        mm = []
        for e in e_rows:
            o = ours.get(e["sample"], {})
            for ec, ac in mapping.items():
                if not eq_num(e.get(ec), o.get(ac)):
                    mm.append(f"{e['sample']}:{ec} expected={e.get(ec)} actual={o.get(ac)}")
            p = p5_rows.get(e["sample"], {})
            if not eq_num(e.get("panel_row_pct"), p.get("panel_pct_of_full_rows")):
                mm.append(f"{e['sample']}:panel_row_pct expected={e.get('panel_row_pct')} actual={p.get('panel_pct_of_full_rows')}")
            panel_prio_pct = round(100.0 * int(p.get("priority_baseline_panel_n", 0)) / int(p.get("priority_baseline_full_n", 0)), 4) if p and int(p.get("priority_baseline_full_n", 0) or 0) else None
            if not eq_num(e.get("panel_priority_pct"), panel_prio_pct):
                mm.append(f"{e['sample']}:panel_priority_pct expected={e.get('panel_priority_pct')} actual={panel_prio_pct}")
        add_check(checks, "sensitivity.fullgenome_partial_summary", not mm,
                  f"rows={len(e_rows)} mismatches={len(mm)}" + (f"; first={mm[0]}" if mm else ""))
    else:
        add_check(checks, "sensitivity.fullgenome_partial_summary", False, "sensitivity fullgenome partial or gate summary missing")

    # 6) SUMMARY_TABLE comparison
    metrics_path = mdir / "sample_metrics.tsv"
    if summary_table_path.exists() and metrics_path.exists():
        st = parse_summary_table(summary_table_path)
        met_rows, _ = pl.read_tsv(metrics_path)
        met = {r["sample"]: r for r in met_rows}
        mm = []
        for row in st:
            s = row.get("Sample")
            m = met.get(s)
            if not m:
                mm.append(f"{s}: missing in sample_metrics")
                continue
            mapping = {
                "Align time (min)": ("align_wall_min", 2),
                "Compare time (min)": ("compare_wall_min", 2),
                "Mapped %": ("mapped_pct", 2),
                "SAM recall %": ("sam_recall_pct", 4),
                "SAM precision %": ("sam_precision_pct", 4),
                "SAM F1 %": ("sam_f1_pct", 4),
                "Annotated recall %": ("annotated_recall_pct", 4),
                "Novel recall %": ("novel_recall_pct", 4),
                "STAR support>=10 recall %": ("star_support_ge10_recall_pct", 4),
                "STAR multi recovery %": ("star_multi_recovery_pct", 4),
                "CIGAR repairs": ("cigar_repairs", 0),
            }
            for col, (mcol, nd) in mapping.items():
                if col not in row:
                    continue
                if not eq_num(row[col], m.get(mcol), tol=0.0051 if nd <= 2 else 1e-6):
                    mm.append(f"{s}:{col} SUMMARY_TABLE={row[col]} pipeline={m.get(mcol)}")
            if "Peak Tctl align / sort / compare (C, monitor)" in row:
                parts = [x.strip() for x in row["Peak Tctl align / sort / compare (C, monitor)"].split("/")]
                for pv, mc in zip(parts, ("align_peak_tctl_c", "sort_peak_tctl_c", "compare_peak_tctl_c")):
                    if not eq_num(pv, m.get(mc), tol=0.051):
                        mm.append(f"{s}:peak_tctl expected={pv} pipeline={m.get(mc)}")
        add_check(checks, "summary_table.alignment_metrics", not mm,
                  f"samples_in_table={len(st)} mismatches={len(mm)}" + (f"; first={mm[0]}" if mm else ""))
    else:
        add_check(checks, "summary_table.alignment_metrics", False, "SUMMARY_TABLE.md or metrics/sample_metrics.tsv missing")

    # 7) stage validation status/fallback absence
    vpath = outdir / "validation" / "config_resolved.json"
    if vpath.exists():
        v = pl.read_json(vpath)
        add_check(checks, "validation.status_and_mode", v.get("status") == "PASS" and v.get("analysis_mode") == "full_3class",
                  f"status={v.get('status')} analysis_mode={v.get('analysis_mode')}")
    else:
        add_check(checks, "validation.status_and_mode", False, "validation/config_resolved.json missing")


def verify_denovo_shallow(cfg, outdir, checks):
    thr = cfg.get("thresholds") or {}
    high = int(thr.get("high_support", 3))
    motif = str(thr.get("canonical_motif", "GT-AG"))
    notice = pl.DENOVO_NOTICE
    vpath = outdir / "validation" / "config_resolved.json"
    gpath = outdir / "gate" / "gate_summary.json"
    spath = outdir / "gate" / "denovo_shallow_summary.tsv"
    cpath = outdir / "gate" / "denovo_shallow_candidates.tsv"
    report_path = outdir / "REPORT.md"
    v = pl.read_json(vpath) if vpath.exists() else {}
    dbs = v.get("databases", [])
    add_check(checks, "denovo.validation",
              v.get("status") == "PASS" and v.get("analysis_mode") == "denovo_shallow" and not dbs and not v.get("annotation_sources"),
              f"status={v.get('status')} analysis_mode={v.get('analysis_mode')} databases={len(dbs)}")
    g = pl.read_json(gpath) if gpath.exists() else {}
    add_check(checks, "denovo.gate_contract",
              g.get("analysis_mode") == "denovo_shallow" and g.get("fallback_notice") == notice
              and g.get("reference_status") == "참조 대비 검증 불가"
              and g.get("public_novel_claim_allowed") is False
              and (g.get("thresholds") or {}).get("canonical_motif") == motif
              and int((g.get("thresholds") or {}).get("high_support", 0)) == high,
              f"mode={g.get('analysis_mode')} reference={g.get('reference_status')!r} public_novel_claim_allowed={g.get('public_novel_claim_allowed')}")

    summary_rows, _ = pl.read_tsv(spath) if spath.exists() else ([], [])
    summary_by = {r["sample"]: r for r in summary_rows}
    sample_names = [s["sample"] for s in cfg["_samples"]]
    if not summary_rows:
        add_check(checks, "denovo.classification_rule", False, "gate/denovo_shallow_summary.tsv missing or empty")
    elif set(summary_by) != set(sample_names):
        add_check(checks, "denovo.classification_rule", False, f"summary samples={sorted(summary_by)} expected={sorted(sample_names)}")
    else:
        bad = []
        recomputed = {s: {"total": 0, "candidates": 0, "canonical_lt3": 0, "noncanonical": 0} for s in sample_names}
        for s in sample_names:
            cfile = outdir / "gate" / "junction_classified" / f"{s}_junction_db_classified.tsv.gz"
            if not cfile.exists():
                bad.append(f"{s}: classified missing")
                continue
            with gzip.open(cfile, "rt", encoding="utf-8") as f:
                hdr = f.readline().rstrip("\n").split("\t")
                ix = {h: i for i, h in enumerate(hdr)}
                for line in f:
                    if not line.strip():
                        continue
                    q = line.rstrip("\n").split("\t")
                    sup = int(q[ix["support"]])
                    can = q[ix["donor_acceptor"]] == motif
                    is_cand = can and sup >= high
                    if (q[ix["shallow_candidate"]] == "1") != is_cand:
                        bad.append(f"{s}: candidate flag mismatch support={sup} motif={q[ix['donor_acceptor']]}")
                        break
                    expected_cat = "shallow_candidate" if is_cand else "below_shallow_threshold"
                    if q[ix["category_final"]] != expected_cat:
                        bad.append(f"{s}: category {q[ix['category_final']]} != {expected_cat}")
                        break
                    if q[ix["reference_status"]] != "참조 대비 검증 불가" or q[ix["public_novel_claim_allowed"]] != "no":
                        bad.append(f"{s}: reference/public claim contract mismatch")
                        break
                    if any(x in q[ix["category_final"]] for x in ("truly_novel", "annotated", "known")):
                        bad.append(f"{s}: forbidden category label {q[ix['category_final']]}")
                        break
                    rec = recomputed[s]
                    rec["total"] += 1
                    rec["candidates"] += 1 if is_cand else 0
                    if can and sup < high:
                        rec["canonical_lt3"] += 1
                    if not can:
                        rec["noncanonical"] += 1
        for s in sample_names:
            r = summary_by[s]
            rec = recomputed[s]
            if (int(r["total_junctions"]), int(r["shallow_candidate_n"]), int(r["canonical_support_lt3_n"]),
                int(r["noncanonical_n"]), int(r["filtered_out_n"])) != (rec["total"], rec["candidates"],
                                                                         rec["canonical_lt3"], rec["noncanonical"],
                                                                         rec["total"] - rec["candidates"]):
                bad.append(f"{s}: summary {r} != recomputed {rec}")
        total = sum(v["total"] for v in recomputed.values())
        cand_total = sum(v["candidates"] for v in recomputed.values())
        totals = g.get("totals") or {}
        totals_ok = (int(totals.get("total_junctions", -1)) == total
                     and int(totals.get("shallow_candidate_rows", -1)) == cand_total)
        if not totals_ok:
            bad.append(f"gate totals {totals} != total={total} candidate_rows={cand_total}")
        add_check(checks, "denovo.classification_rule", not bad,
                  f"canonical {motif} & support>={high} rule; total={total} candidate_rows={cand_total}"
                  + (f"; first={bad[0]}" if bad else ""))

    if cpath.exists():
        crows, _ = pl.read_tsv(cpath)
        seen = set()
        bad = []
        for r in crows:
            k = (r["chrom"], r["intron_start"], r["intron_end"], r["strand"])
            if k in seen:
                bad.append(f"duplicate candidate key {k}")
            seen.add(k)
            if r.get("donor_acceptor") != motif or int(r.get("max_support", 0)) < high:
                bad.append(f"candidate threshold mismatch {k}")
            if r.get("reference_status") != "참조 대비 검증 불가" or r.get("public_novel_claim_allowed") != "no":
                bad.append(f"candidate claim contract mismatch {k}")
        exp_n = int((g.get("totals") or {}).get("union_candidates", -1))
        ok = not bad and len(crows) == exp_n
        add_check(checks, "denovo.candidate_table", ok,
                  f"rows={len(crows)} expected_union={exp_n} all_canonical_GT_AG_support_ge{high}=True public_novel_claim_allowed=no"
                  + (f"; first={bad[0]}" if bad else ""))
    else:
        add_check(checks, "denovo.candidate_table", False, "gate/denovo_shallow_candidates.tsv missing")

    if report_path.exists():
        txt = report_path.read_text(encoding="utf-8")
        ok = notice in txt and "참조 대비 검증 불가" in txt and "신규 junction 공개 주장" in txt
        add_check(checks, "denovo.report_notice", ok,
                  "REPORT.md must contain exact DENOVO notice, reference-unverifiable status, no-public-claim statement")
    else:
        add_check(checks, "denovo.report_notice", False, "REPORT.md missing")

    asp = outdir / "align" / "align_status.json"
    if asp.exists():
        a = pl.read_json(asp)
        ok = a.get("mode") == cfg["_mode"] and a.get("analysis_mode") == "denovo_shallow"
        if cfg["_mode"] == "reuse_existing":
            ok = ok and all(v.get("status") == "REUSED_EXISTING" for v in (a.get("samples") or {}).values())
        add_check(checks, "denovo.align_provenance", ok,
                  f"align mode={a.get('mode')} analysis_mode={a.get('analysis_mode')} guide_mode={a.get('guide_mode')!r}")
    else:
        add_check(checks, "denovo.align_provenance", False, "align/align_status.json missing")


def verify_internal_panel(cfg, outdir, checks):
    vpath = outdir / "validation" / "config_resolved.json"
    gpath = outdir / "gate" / "gate_summary.json"
    mpath = outdir / "gate" / "internal_panel_members.tsv"
    spath = outdir / "gate" / "internal_panel_summary.tsv"
    report_path = outdir / "REPORT.md"
    v = pl.read_json(vpath) if vpath.exists() else {}
    g = pl.read_json(gpath) if gpath.exists() else {}
    ip = v.get("internal_reference_panel") or cfg.get("_internal_panel_cfg") or {}
    min_obs = int(ip.get("min_samples_observed", 0) or 0)
    per_min_sup = int(ip.get("per_sample_min_support", 0) or 0)
    motif = str(ip.get("canonical_motif", "GT-AG"))
    sample_names = [s["sample"] for s in cfg["_samples"]]
    n_samples = len(sample_names)
    add_check(checks, "internal_panel.validation",
              v.get("status") == "PASS" and v.get("analysis_mode") == "internal_panel"
              and n_samples >= 2 and min_obs >= 2 and min_obs <= n_samples,
              f"status={v.get('status')} analysis_mode={v.get('analysis_mode')} samples={n_samples} "
              f"min_samples_observed={min_obs} per_sample_min_support={per_min_sup}")
    add_check(checks, "internal_panel.single_sample_unsupported",
              ip.get("single_sample_supported") is False and n_samples >= 2
              and g.get("single_sample_supported") is False,
              f"single_sample_supported={ip.get('single_sample_supported')}; sample_count={n_samples} (>=2 required)")

    members, _ = pl.read_tsv(mpath) if mpath.exists() else ([], [])
    member_keys = set()
    bad_members = []
    for r in members:
        k = (r["chrom"], r["intron_start"], r["intron_end"], r["strand"])
        if k in member_keys:
            bad_members.append(f"duplicate member {k}")
        member_keys.add(k)
        if r.get("donor_acceptor") != motif or int(r.get("n_samples_observed_pass", 0)) < min_obs:
            bad_members.append(f"member threshold mismatch {k}")
        supp = [x for x in (r.get("supporting_samples") or "").split(";") if x]
        if len(supp) != int(r.get("n_samples_observed_pass", 0)):
            bad_members.append(f"supporting_samples count mismatch {k}")
    panel_size = int(g.get("panel_size", -1))
    members_ok = (mpath.exists() and bool(members) and not bad_members and len(member_keys) == panel_size)
    add_check(checks, "internal_panel.panel_members", members_ok,
              f"panel_members={len(member_keys)} panel_size={panel_size} rule>= {min_obs} samples, "
              f"canonical {motif} support>={per_min_sup}" + (f"; first={bad_members[0]}" if bad_members else ""))

    add_check(checks, "internal_panel.gate_contract",
              g.get("analysis_mode") == "internal_panel" and g.get("fallback_notice") == pl.INTERNAL_PANEL_NOTICE
              and g.get("independent_validation") is False and g.get("public_novel_claim_allowed") is False
              and g.get("reference_status") == "internal_reference_panel_not_independent_validation"
              and panel_size > 0,
              f"mode={g.get('analysis_mode')} independent_validation={g.get('independent_validation')} "
              f"panel_size={panel_size} notice_exact={g.get('fallback_notice') == pl.INTERNAL_PANEL_NOTICE}")

    summary_rows, _ = pl.read_tsv(spath) if spath.exists() else ([], [])
    summary_by = {r["sample"]: r for r in summary_rows}
    if not summary_rows or set(summary_by) != set(sample_names):
        add_check(checks, "internal_panel.classification", False, "internal_panel_summary.tsv missing or sample mismatch")
    else:
        bad = []
        recomputed = {s: {"total": 0, "panel_known": 0, "sample_private": 0, "loo_known": 0} for s in sample_names}
        seen_panel = set()
        for s in sample_names:
            cfile = outdir / "gate" / "junction_classified" / f"{s}_junction_db_classified.tsv.gz"
            if not cfile.exists():
                bad.append(f"{s}: classified missing")
                continue
            with gzip.open(cfile, "rt", encoding="utf-8") as f:
                hdr = f.readline().rstrip("\n").split("\t")
                ix = {h: i for i, h in enumerate(hdr)}
                for line in f:
                    if not line.strip():
                        continue
                    q = line.rstrip("\n").split("\t")
                    key = (q[ix["chrom"]], q[ix["intron_start"]], q[ix["intron_end"]], q[ix["strand"]])
                    in_panel = key in member_keys
                    status = q[ix["panel_status"]]
                    if status not in ("panel_known", "sample_private"):
                        bad.append(f"{s}: invalid panel_status {status}")
                        break
                    if (q[ix["panel_member"]] == "1") != in_panel or (status == "panel_known") != in_panel:
                        bad.append(f"{s}: membership mismatch {key}")
                        break
                    if q[ix["independent_validation"]] != "no" or q[ix["public_novel_claim_allowed"]] != "no":
                        bad.append(f"{s}: independent/public-claim contract mismatch")
                        break
                    if in_panel:
                        seen_panel.add(key)
                        recomputed[s]["panel_known"] += 1
                    else:
                        recomputed[s]["sample_private"] += 1
                    recomputed[s]["total"] += 1
                    if q[ix["panel_known_loo"]] == "yes":
                        recomputed[s]["loo_known"] += 1
        for s in sample_names:
            r = summary_by[s]
            rec = recomputed[s]
            if (int(r["total_junctions"]), int(r["panel_known_n"]), int(r["sample_private_n"]),
                int(r["loo_panel_known_n"])) != (rec["total"], rec["panel_known"], rec["sample_private"], rec["loo_known"]):
                bad.append(f"{s}: summary mismatch")
        if seen_panel != member_keys:
            bad.append(f"panel member/classified key mismatch missing={len(member_keys - seen_panel)} extra={len(seen_panel - member_keys)}")
        totals = g.get("totals") or {}
        total = sum(v["total"] for v in recomputed.values())
        panel_total = sum(v["panel_known"] for v in recomputed.values())
        private_total = sum(v["sample_private"] for v in recomputed.values())
        if (int(totals.get("total_junctions", -1)), int(totals.get("panel_known_n", -1)),
            int(totals.get("sample_private_n", -1))) != (total, panel_total, private_total):
            bad.append(f"gate totals mismatch: {totals} vs {total}/{panel_total}/{private_total}")
        add_check(checks, "internal_panel.classification", not bad,
                  f"panel_known/sample_private only; total={total} panel_known={panel_total} sample_private={private_total}"
                  + (f"; first={bad[0]}" if bad else ""))

    if report_path.exists():
        txt = report_path.read_text(encoding="utf-8")
        ok = (pl.INTERNAL_PANEL_NOTICE in txt and "독립 검증이 아닙니다" in txt
              and "단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다" in txt
              and "신규 junction 공개 주장" in txt)
        add_check(checks, "internal_panel.report_notice", ok,
                  "REPORT.md must contain internal-panel notice, non-independent-validation limit, single-sample limit, no-public-claim statement")
    else:
        add_check(checks, "internal_panel.report_notice", False, "REPORT.md missing")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    vdir = pl.ensure_dir(outdir / "verification")
    skip = bool((cfg.get("verification") or {}).get("skip"))
    analysis_mode = cfg["_analysis_mode"]
    vpath = outdir / "validation" / "config_resolved.json"
    if vpath.exists():
        analysis_mode = pl.read_json(vpath).get("analysis_mode", analysis_mode)
    if analysis_mode in ("denovo_shallow", "internal_panel"):
        checks = []
        if skip:
            checks.append({"check": "external_baseline.comparison", "status": "SKIPPED",
                           "detail": "verification.skip=true in config; no external reference baseline comparison exists for this Plan B mode",
                           "expected": "", "actual": ""})
        if analysis_mode == "denovo_shallow":
            verify_denovo_shallow(cfg, outdir, checks)
        else:
            verify_internal_panel(cfg, outdir, checks)
        failed = [c for c in checks if c["status"] == "FAIL"]
        passed = sum(1 for c in checks if c["status"] == "PASS")
        skipped = sum(1 for c in checks if c["status"] == "SKIPPED")
        result = {
            "status": "FAIL" if failed else ("SKIPPED" if skip else "PASS"),
            "analysis_mode": analysis_mode,
            "external_comparison": "SKIPPED" if skip else "NOT_AVAILABLE",
            "self_validation_status": "FAIL" if failed else "PASS",
            "total_checks": len(checks), "passed": passed, "failed": len(failed), "skipped": skipped,
            "checks": checks,
        }
        pl.write_json(vdir / "reproduction_check.json", result)
        lines = ["# Standard pipeline reproduction check", "",
                 f"- Status: **{result['status']}** ({passed}/{len(checks)} checks passed, {skipped} skipped)",
                 f"- Analysis mode: `{analysis_mode}`",
                 f"- Self-validation: **{result['self_validation_status']}**; external comparison: `{result['external_comparison']}`",
                 "", "| check | status | detail |", "|---|---|---|"]
        for c in checks:
            d = str(c["detail"]).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{c['check']}` | {c['status']} | {d} |")
        lines.append("")
        (vdir / "reproduction_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[verify_reproduction] status={result['status']} passed={passed}/{len(checks)} "
              f"{result['self_validation_status']} skipped={skipped}", flush=True)
        if failed:
            for c in failed:
                print(f"  FAIL {c['check']}: {c['detail']}", file=sys.stderr)
            raise SystemExit(1)
        return
    if skip:
        result = {
            "status": "SKIPPED", "analysis_mode": cfg["_analysis_mode"],
            "total_checks": 1, "passed": 0, "failed": 0,
            "checks": [{"check": "verification.skip", "status": "SKIPPED",
                         "detail": "verification.skip=true in config; no reference baseline comparison requested for this species/run",
                         "expected": "", "actual": ""}],
        }
        pl.write_json(vdir / "reproduction_check.json", result)
        (vdir / "reproduction_check.md").write_text(
            "# Standard pipeline reproduction check\n\n- Status: **SKIPPED** (verification.skip=true in config)\n",
            encoding="utf-8")
        print("[verify_reproduction] status=SKIPPED (verification.skip=true)", flush=True)
        return
    checks = []
    if analysis_mode == "annotation_only":
        verify_fallback(cfg, outdir, checks)
    else:
        verify_full(cfg, outdir, checks)
    failed = [c for c in checks if c["status"] != "PASS"]
    result = {
        "status": "PASS" if not failed else "FAIL",
        "analysis_mode": analysis_mode,
        "total_checks": len(checks),
        "passed": len(checks) - len(failed),
        "failed": len(failed),
        "checks": checks,
    }
    pl.write_json(vdir / "reproduction_check.json", result)
    lines = ["# Standard pipeline reproduction check", "",
             f"- Status: **{result['status']}** ({result['passed']}/{result['total_checks']} checks passed)",
             f"- Analysis mode: `{analysis_mode}`", "",
             "| check | status | detail |", "|---|---|---|"]
    for c in checks:
        d = str(c["detail"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{c['check']}` | {c['status']} | {d} |")
    lines.append("")
    (vdir / "reproduction_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[verify_reproduction] status={result['status']} passed={result['passed']}/{result['total_checks']}", flush=True)
    if failed:
        for c in failed:
            print(f"  FAIL {c['check']}: {c['detail']}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
