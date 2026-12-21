#!/usr/bin/env python3
"""Stage 07: final standard report + provenance.

Standalone:
  python3 pipeline/stages/07_report.py --config pipeline/configs/catfish_fPanHyp1.pri.json \
      --mode reuse_existing --outdir out/standard_check
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline_lib as pl  # noqa: E402


def read_tsv_opt(path):
    p = Path(path)
    if not p.exists():
        return []
    try:
        rows, _ = pl.read_tsv(p)
        return rows
    except Exception:
        return []


def read_json_opt(path):
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return pl.read_json(p)
    except Exception:
        return {}


def md_cell(x):
    return str(x).replace("|", "\\|").replace("\n", " ")


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(md_cell(x) for x in r) + " |")
    return out


def fmt(x, nd=None):
    if x in ("", None):
        return ""
    try:
        f = float(x)
        if nd is not None:
            return f"{f:.{nd}f}"
        return str(x)
    except Exception:
        return str(x)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--mode", choices=["full", "reuse_existing"], default=None)
    args = ap.parse_args()

    cfg = pl.load_context(args.config, args.outdir, args.mode)
    outdir = Path(cfg["_outdir_abs"])
    vdir = outdir / "validation"
    gdir = outdir / "gate"
    pdir = outdir / "priority"
    mdir = outdir / "metrics"
    pdir_prov = pl.ensure_dir(outdir / "provenance")

    resolved = read_json_opt(vdir / "config_resolved.json")
    gate_summary = read_json_opt(gdir / "gate_summary.json")
    priority_summary = read_json_opt(pdir / "priority_summary.json")
    repro = read_json_opt(outdir / "verification" / "reproduction_check.json")
    run_manifest = read_json_opt(outdir / "run_manifest.json")
    db_manifest = read_tsv_opt(vdir / "db_manifest.tsv")
    gtf_manifest = read_tsv_opt(vdir / "gtf_manifest.tsv")
    db_alias = read_tsv_opt(gdir / "db_alias_summary.tsv")
    per_sample = read_tsv_opt(gdir / "per_sample_summary.tsv")
    panel_rows = read_tsv_opt(gdir / "panel5_summary.tsv")
    metrics_rows = read_tsv_opt(mdir / "sample_metrics.tsv")
    thermal_rows = read_tsv_opt(mdir / "thermal_provenance.tsv")
    trim_rows = read_tsv_opt(outdir / "trim_qc" / "trim_qc.tsv")
    absorption_rows = read_tsv_opt(pdir / "priority_absorption_summary.tsv")
    absorption_by_sample = read_tsv_opt(pdir / "priority_absorption_by_sample.tsv")
    strata_rows = read_tsv_opt(pdir / "priority_strata.tsv")
    align_status = read_json_opt(outdir / "align" / "align_status.json")
    analysis_mode = resolved.get("analysis_mode", gate_summary.get("analysis_mode", cfg["_analysis_mode"]))
    notice = resolved.get("fallback_notice", cfg["_fallback_notice"])

    # local docker inspect (provenance only; optional)
    docker_info = {}
    try:
        img = (cfg.get("bam_processing") or {}).get("docker_image") or (cfg.get("bam_processing") or {}).get("docker_image_tag")
        if img and subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode == 0:
            r = subprocess.run(["docker", "image", "inspect", img, "--format", "{{.Id}} {{json .RepoDigests}}"],
                               capture_output=True, text=True)
            docker_info = {"configured_image": img, "inspect": r.stdout.strip()}
    except Exception as e:
        docker_info = {"error": str(e)}

    script_rows = pl.script_hash_records(pl.pipeline_script_paths())
    prov = {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "pipeline": "pipeline/run_pipeline.py",
        "mode": cfg["_mode"],
        "analysis_mode": analysis_mode,
        "fallback_notice": notice,
        "config": {"path": pl.rel_path(cfg["_config_path_abs"]), "sha256": cfg["_config_sha256"]},
        "sample_sheet": {"path": pl.rel_path(cfg["_sample_sheet_abs"]), "sha256": cfg["_sample_sheet_sha256"], "samples": [s["sample"] for s in cfg["_samples"]]},
        "species": resolved.get("species", cfg.get("species")),
        "assembly": resolved.get("assembly", cfg.get("assembly")),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "aligner_binary": {
            "path": align_status.get("aligner_binary", (cfg.get("alignment") or {}).get("aligner_binary", "")),
            "sha256": align_status.get("aligner_sha256", ""),
        },
        "alignment_options": cfg.get("alignment", {}),
        "thresholds": cfg.get("thresholds", {}),
        "plan_b": cfg.get("plan_b", {}),
        "reference_status": cfg.get("_reference_status", ""),
        "panel_chroms": cfg["_panel_chroms"],
        "unfiltered_scope_note": gate_summary.get("unfiltered_scope_note", ""),
        "databases": db_manifest,
        "annotation_gtfs": gtf_manifest,
        "docker": docker_info,
        "scripts": script_rows,
        "commands": pl.read_json(run_manifest) if False else run_manifest,
        "align_commands_file": pl.rel_path(outdir / "align" / "align_commands.txt") if (outdir / "align" / "align_commands.txt").exists() else "",
        "thermal": thermal_rows,
        "run_manifest": run_manifest,
        "reproduction_check": {"status": repro.get("status"), "passed": repro.get("passed"), "total": repro.get("total_checks")},
    }
    pl.write_json(pdir_prov / "provenance.json", prov)
    pl.write_tsv(pdir_prov / "script_hashes.tsv", script_rows, fieldnames=["path", "bytes", "sha256"])

    if analysis_mode in ("denovo_shallow", "internal_panel"):
        denovo_rows = read_tsv_opt(gdir / "denovo_shallow_summary.tsv")
        denovo_cands = read_tsv_opt(gdir / "denovo_shallow_candidates.tsv")
        internal_rows = read_tsv_opt(gdir / "internal_panel_summary.tsv")
        internal_members = read_tsv_opt(gdir / "internal_panel_members.tsv")
        internal_json = read_json_opt(gdir / "internal_panel_summary.json")
        L = []
        L.append("# Standard GPU Hybrid RNA-seq Analysis Report (Plan B)")
        L.append("")
        L.append(f"- Generated: {prov['generated_at']}")
        L.append(f"- Profile: `{resolved.get('profile', cfg.get('profile', ''))}`")
        L.append(f"- Species / assembly: {resolved.get('species', {}).get('scientific_name', '')} (taxId {resolved.get('species', {}).get('taxid', '')}) / {resolved.get('assembly', {}).get('refseq_accession', '')} ({resolved.get('assembly', {}).get('name', '')})")
        L.append(f"- Mode: `{cfg['_mode']}`; analysis path: `{analysis_mode}`; config: `{pl.rel_path(cfg['_config_path_abs'])}`")
        L.append(f"- Reference status: `{cfg.get('_reference_status', '')}`; public novel-junction claim: **prohibited**; independent validation: **no**.")
        L.append("")
        L.append(f"> **{notice}**")
        L.append("")
        align_mode = align_status.get("mode", cfg["_mode"])
        executed_aligner = sum(1 for v in (align_status.get("samples") or {}).values() if v.get("executed_aligner"))
        guide_mode = align_status.get("guide_mode", "")
        if analysis_mode == "denovo_shallow":
            total = sum(int(r["total_junctions"]) for r in denovo_rows)
            cand_rows = sum(int(r["shallow_candidate_n"]) for r in denovo_rows)
            union_n = len(denovo_cands)
            lt3 = sum(int(r["canonical_support_lt3_n"]) for r in denovo_rows)
            noncan = sum(int(r["noncanonical_n"]) for r in denovo_rows)
            L.append("## 1. 요약")
            L.append(f"- analysis_mode=`denovo_shallow` (no annotation GTF/DB, no empirical junction DB). Seeding-based junction TSV input; no reference annotation or empirical DB gate was applied.")
            L.append(f"- 6샘플 총 **{total:,}** junction 중 canonical GT-AG & support≥{int(cfg['thresholds']['high_support'])} 후보 **{cand_rows:,}** row / 합집합 **{union_n:,}** junction. canonical support<{int(cfg['thresholds']['high_support'])} **{lt3:,}**, noncanonical **{noncan:,}**.")
            L.append(f"- **{pl.DENOVO_NOTICE}**")
            L.append("- 이 결과는 참조 대비 검증 불가 상태의 탐색용 후보이며, 공개용 신규 junction 주장이나 truly novel 라벨로 사용하지 않습니다.")
            L.append("- 외부 기준 대조는 `verification.skip=true`로 `SKIPPED` 처리하고, 자체 검증 결과를 6절에 기록합니다.")
            L.append("")
            L.append("## 2. 샘플별 결과")
            rows = []
            for r in denovo_rows:
                rows.append([r["sample"], f"{int(r['total_junctions']):,}", f"{int(r['shallow_candidate_n']):,}",
                             fmt(r["shallow_candidate_pct"], 2) + "%", f"{int(r['canonical_support_ge3_n']):,}",
                             f"{int(r['canonical_support_lt3_n']):,}", f"{int(r['noncanonical_n']):,}",
                             r.get("reference_status", ""), r.get("public_novel_claim_allowed", "no")])
            rows.append(["**합계**", f"**{total:,}**", f"**{cand_rows:,}**", "", f"**{cand_rows:,}**", f"**{lt3:,}**",
                         f"**{noncan:,}**", "참조 대비 검증 불가", "no"])
            L += table(["sample", "total", "shallow candidates", "candidate %", "canonical support≥3",
                        "canonical support<3", "noncanonical", "reference status", "public claim allowed"], rows)
            L.append("")
            L.append("## 3. 후보 필터링 규칙과 목록")
            L.append(f"- 후보 규칙: donor_acceptor=`{cfg['thresholds']['canonical_motif']}` AND support≥{int(cfg['thresholds']['high_support'])} (샘플 내). 후보는 탐색용이며 공개 주장 금지입니다.")
            L.append("- 후보 목록: `gate/denovo_shallow_candidates.tsv`; 샘플별 요약: `gate/denovo_shallow_summary.tsv`; junction별 flag: `gate/junction_classified/*.tsv.gz`.")
            L.append("")
            if denovo_cands:
                rows = [[r["chrom"], r["intron_start"], r["intron_end"], r["strand"], r["donor_acceptor"],
                         r["n_samples_support_ge3"], r["max_support"], r["total_support"], r["reference_status"]]
                        for r in denovo_cands[:20]]
                L += table(["chrom", "intron_start", "intron_end", "strand", "motif", "n_samples_support≥3",
                            "max_support", "total_support", "reference_status"], rows)
                if len(denovo_cands) > 20:
                    L.append("")
                    L.append(f"- 상위 20개만 표시했으며 전체 {len(denovo_cands):,}개는 TSV 파일에 있습니다.")
                L.append("")
            L.append("## 4. 우선 후보와 공개 주장 제한")
            L.append("- 우선 후보(truly novel & canonical & support≥3)는 계산하지 않았습니다. `priority/priority_candidates.tsv`는 헤더만 있습니다.")
            L.append("- 신규 junction 공개 주장에 사용하지 않으며, 공개 전 RT-PCR/서열 등 독립 실험 검증이 필요합니다.")
            L.append("")
        else:
            tot = int((internal_json.get("totals") or {}).get("total_junctions", 0) or 0)
            panel_known = int((internal_json.get("totals") or {}).get("panel_known_n", 0) or 0)
            sample_private = int((internal_json.get("totals") or {}).get("sample_private_n", 0) or 0)
            loo_known = int((internal_json.get("totals") or {}).get("loo_panel_known_n", 0) or 0)
            pdef = internal_json.get("panel_definition", {})
            L.append("## 1. 요약")
            L.append(f"- analysis_mode=`internal_panel` (같은 종 샘플 {len(internal_rows)}개). 내부 기준 패널 크기 **{int(internal_json.get('panel_size', 0)):,}** junction.")
            L.append(f"- 패널 규칙: canonical `{pdef.get('canonical_motif', 'GT-AG')}` & support≥{pdef.get('per_sample_min_support', 3)} in ≥{pdef.get('min_samples_observed', 2)} samples. 각 샘플 junction을 panel_known / sample_private로 분류했습니다.")
            L.append(f"- 6샘플 총 **{tot:,}** junction: panel_known **{panel_known:,}**, sample_private **{sample_private:,}**, leave-one-out panel_known **{loo_known:,}**.")
            L.append(f"- **{pl.INTERNAL_PANEL_NOTICE}**")
            L.append("- 내부 기준 패널은 본인 샘플에서 반복 관찰된 junction을 묶은 것으로 **독립 검증이 아닙니다**. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다.")
            L.append("- 외부 기준 대조는 `verification.skip=true`로 `SKIPPED` 처리하고, 자체 검증 결과를 6절에 기록합니다.")
            L.append("")
            L.append("## 2. 샘플별 결과")
            rows = []
            for r in internal_rows:
                rows.append([r["sample"], f"{int(r['total_junctions']):,}", f"{int(r['panel_known_n']):,}",
                             fmt(r["panel_known_pct"], 2) + "%", f"{int(r['sample_private_n']):,}",
                             fmt(r["sample_private_pct"], 2) + "%", f"{int(r['loo_panel_known_n']):,}",
                             fmt(r["loo_panel_known_pct"], 2) + "%", r.get("independent_validation", "no")])
            rows.append(["**합계**", f"**{tot:,}**", f"**{panel_known:,}**", "", f"**{sample_private:,}**", "",
                         f"**{loo_known:,}**", "", "no"])
            L += table(["sample", "total", "panel-known", "panel-known %", "sample-private", "sample-private %",
                        "LOO panel-known", "LOO %", "independent validation"], rows)
            L.append("")
            L.append("## 3. 내부 기준 패널")
            L.append(f"- 패널 정의: {pdef.get('rule', '')}; leave_one_sample_out=`{pdef.get('leave_one_sample_out', True)}`.")
            L.append("- 패널 목록: `gate/internal_panel_members.tsv`; 샘플별 요약: `gate/internal_panel_summary.tsv`; junction별 분류: `gate/junction_classified/*.tsv.gz`.")
            L.append("")
            if internal_members:
                rows = [[r["chrom"], r["intron_start"], r["intron_end"], r["strand"], r["donor_acceptor"],
                         r["n_samples_observed_pass"], r["n_samples_observed_any"], r["total_support"], r["supporting_samples"]]
                        for r in internal_members[:20]]
                L += table(["chrom", "intron_start", "intron_end", "strand", "motif", "n_samples_pass",
                            "n_samples_any", "total_support", "supporting_samples"], rows)
                L.append("")
                if len(internal_members) > 20:
                    L.append(f"- 상위 20개만 표시했으며 전체 {len(internal_members):,}개는 TSV 파일에 있습니다.")
                    L.append("")
            L.append("## 4. 한계와 공개 주장 제한")
            L.append("- **독립 검증이 아닙니다**: 내부 기준 패널은 본인 샘플에서 반복 관찰된 junction을 기준으로 한 내부 비교이며 외부 DB/실험 검증이 아닙니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다.")
            L.append("- 신규 junction 공개 주장에는 사용하지 않으며, 공개 전 RT-PCR/서열 등 독립 실험 검증이 필요합니다.")
            L.append("- 우선 후보(truly novel & canonical & support≥3)는 계산하지 않았습니다. `priority/priority_candidates.tsv`는 헤더만 있습니다.")
            L.append("")
        # shared sections for Plan B modes
        if metrics_rows:
            L.append("## 5. 정렬·BAM 검증 및 열 이력")
            L.append(f"- BAM/alignment mode: `{metrics_rows[0].get('source_mode', cfg['_mode'])}`; align_status mode=`{align_mode}`, guide_mode=`{guide_mode}`, aligner_executed_samples={executed_aligner}.")
            L.append("")
            rows = [[r["sample"], r.get("source_mode", ""), fmt(r.get("align_wall_min"), 2), fmt(r.get("compare_wall_min"), 2),
                     fmt(r.get("mapped_pct"), 2), r.get("bam_records", "")] for r in metrics_rows]
            L += table(["sample", "source_mode", "align min", "compare min", "mapped %", "BAM records"], rows)
            L.append("")
        L.append("## 6. 검증 결과")
        if repro:
            L.append(f"- 검증 상태: **{repro.get('status')}** ({repro.get('passed')}/{repro.get('total_checks')} checks passed), analysis_mode=`{repro.get('analysis_mode')}`; self_validation=`{repro.get('self_validation_status', '')}`, external_comparison=`{repro.get('external_comparison', '')}`.")
            L.append("- 상세: `verification/reproduction_check.json`, `verification/reproduction_check.md`.")
            L.append("")
            rows = [[c["check"], c["status"], c["detail"]] for c in repro.get("checks", [])]
            L += table(["check", "status", "detail"], rows)
        else:
            L.append("- `verification/reproduction_check.json`이 없습니다.")
        L.append("")
        L.append("## 7. Provenance (스크립트·DB·GTF·명령·환경)")
        L.append(f"- Config: `{prov['config']['path']}` sha256 `{prov['config']['sha256']}`")
        L.append(f"- Sample sheet: `{prov['sample_sheet']['path']}` sha256 `{prov['sample_sheet']['sha256']}`")
        L.append(f"- Aligner binary: `{prov['aligner_binary']['path']}` sha256 `{prov['aligner_binary']['sha256']}`")
        L.append(f"- Python {prov['python']}; platform `{prov['platform']}`")
        L.append(f"- Docker 설정 이미지: `{(cfg.get('bam_processing') or {}).get('docker_image', '')}`")
        L.append("- 공개 데이터 약관: NCBI data use policy / Ensembl Rapid Release data use/citation policy.")
        L.append("")
        L.append("### 7.1 실행 명령")
        L.append("```bash")
        L.append(f"python3 pipeline/run_pipeline.py --config {pl.rel_path(cfg['_config_path_abs'])} --mode {cfg['_mode']} --outdir {pl.rel_path(outdir)}")
        L.append("```")
        L.append("- 전체 실행 기록: `logs/commands.log`, `run_manifest.json`; 스크립트 해시: `provenance/script_hashes.tsv`; provenance JSON: `provenance/provenance.json`.")
        L.append("")
        L.append("### 7.2 정렬 옵션 (현행 확정 기본값)")
        al = cfg.get("alignment", {})
        L.append("```")
        L.append(f"passes={al.get('passes')} seed_mode={al.get('seed_mode')} go_capture={al.get('go_capture')} "
                 f"go_capture_min_qgap={al.get('go_capture_min_qgap')} go_capture_max_span={al.get('go_capture_max_span')} "
                 f"max_cands={al.get('max_cands')} max_chain_cands={al.get('max_chain_cands')} "
                 f"splice_window={al.get('splice_window')} max_split_plans={al.get('max_split_plans')} "
                 f"stream={al.get('stream')} chunk_reads={al.get('chunk_reads')} max_read_len={al.get('max_read_len')} "
                 f"thermal_limit_c={al.get('thermal_limit_c')} thermal_abort_c={al.get('thermal_abort_c')} "
                 f"thermal_sleep_s={al.get('thermal_sleep_s')} taskset_cpus={al.get('taskset_cpus')}")
        L.append("```")
        L.append("")
        L.append("## 8. 한계와 남은 점")
        if analysis_mode == "denovo_shallow":
            L.append(f"- **{pl.DENOVO_NOTICE}**")
            L.append("- reference annotation/DB가 없으므로 truly novel 여부, 공개용 신규 junction 주장은 판정 불가입니다. 결과는 탐색용 후보 목록이며 canonical GT-AG + support≥3 필터만 적용했습니다.")
            L.append("- 신규 junction 공개 전 RT-PCR/직접 서열 등 독립 실험 검증이 필요합니다.")
        else:
            L.append(f"- **{pl.INTERNAL_PANEL_NOTICE}**")
            L.append("- **내부 기준 패널은 독립 검증이 아닙니다.** 본인 샘플 반복 관찰에 기반한 내부 비교이며 외부 DB/실험 검증을 대체하지 않습니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다.")
            L.append("- 신규 junction 공개 주장에는 사용하지 않으며, 공개 전 RT-PCR/직접 서열 등 독립 실험 검증이 필요합니다.")
        if executed_aligner == 0:
            L.append("- 이번 검증은 `reuse_existing`으로 기존 seeding 기반 junction TSV를 입력받아 수행했습니다. full 정렬 경로는 구현·컴파일 확인만 했으며 신규 정렬은 실행하지 않았습니다.")
        else:
            L.append(f"- full 정렬 실행 샘플 수={executed_aligner}, guide_mode=`{guide_mode}`. 정렬 옵션을 바꾸면 결과가 달라집니다.")
        L.append("- 현재 검증된 종은 Pangasianodon hypophthalmus 하나이며, 다른 종은 config 교체 후 자체 검증이 필요합니다.")
        L.append("")
        L.append("## 9. 산출물 위치 (`" + pl.rel_path(outdir) + "/`)")
        for line in [
            "- `REPORT.md` — 이 최종 리포트",
            "- `validation/` — config 검증 JSON, manifest·해시",
            "- `align/` — 정렬 상태 JSON, 재현 명령 템플릿/로그",
            "- `metrics/` — BAM 검증 요약과 `sample_metrics.tsv`, `thermal_provenance.tsv`",
            "- `gate/` — junction별 classified TSV.gz, Plan B 모드 요약/후보/내부 패널 표",
            "- `priority/` — Plan B 모드에서는 후보 비활성(헤더만)",
            "- `provenance/` — provenance JSON과 스크립트 해시",
            "- `verification/` — 자체 검증/외부 대조 SKIPPED check JSON·Markdown",
        ]:
            L.append(line)
        L.append("")
        report_path = outdir / "REPORT.md"
        report_path.write_text("\n".join(L) + "\n", encoding="utf-8")
        print(f"[07_report] wrote {report_path} ({report_path.stat().st_size} bytes)", flush=True)
        return

    L = []
    L.append("# Standard GPU Hybrid RNA-seq Analysis Report")
    L.append("")
    L.append(f"- Generated: {prov['generated_at']}")
    L.append(f"- Profile: `{resolved.get('profile', cfg.get('profile', ''))}`")
    L.append(f"- Species / assembly: {resolved.get('species', {}).get('scientific_name', '')} (taxId {resolved.get('species', {}).get('taxid', '')}) / {resolved.get('assembly', {}).get('refseq_accession', '')} ({resolved.get('assembly', {}).get('name', '')})")
    L.append(f"- Mode: `{cfg['_mode']}`; analysis path: `{analysis_mode}`; config: `{pl.rel_path(cfg['_config_path_abs'])}`")
    L.append("- 이 리포트는 표준 파이프라인(`pipeline/run_pipeline.py`)이 생성한 실측/검증 결과이며, 외삽·모델 추정은 별도로 표시합니다.")
    L.append("")
    if analysis_mode == "annotation_only":
        L.append(f"> **{notice}**")
        L.append("> annotation DB만 적용한 2단계 결과입니다. truly novel, 우선 후보, unfiltered 흡수 판정은 산출하지 않았습니다.")
        L.append("")

    # 1. Summary
    L.append("## 1. 요약")
    if analysis_mode == "annotation_only":
        ann = sum(int(r["annotated_baseline_n"]) for r in per_sample if r.get("annotated_baseline_n") not in ("", None))
        unann = sum(int(r.get("annotation_only_unannotated_n") or 0) for r in per_sample)
        tot = sum(int(r["total_junctions"]) for r in per_sample)
        L.append(f"- 6샘플 총 **{tot:,}** junction 중 annotation-matched **{ann:,} ({100*ann/tot:.2f}%)**, annotation-only unannotated **{unann:,} ({100*unann/tot:.2f}%)**.")
        L.append(f"- **{notice}** — 이 모드에서는 unannotated를 truly novel로 해석하지 않습니다.")
    else:
        tot = sum(int(r["total_junctions"]) for r in per_sample)
        A = sum(int(r["annotated_baseline_n"]) for r in per_sample)
        K = sum(int(r["known_baseline_n"]) for r in per_sample)
        N = sum(int(r["truly_novel_baseline_n"]) for r in per_sample)
        Ks = sum(int(r["known_standard_n"]) for r in per_sample)
        Ns = sum(int(r["truly_novel_standard_n"]) for r in per_sample)
        newk = sum(int(r["newly_known_n"]) for r in per_sample)
        unconf = sum(int(r["filtered_unconfirmed_n"]) for r in per_sample)
        pr_base = sum(int(r["priority_baseline_n"]) for r in per_sample)
        pr_std = sum(int(r["priority_standard_n"]) for r in per_sample)
        L.append(f"- 6샘플 총 **{tot:,}** junction: baseline 4DB 기준 annotated **{A:,} ({100*A/tot:.2f}%)**, known-but-unannotated **{K:,} ({100*K/tot:.2f}%)**, truly novel **{N:,} ({100*N/tot:.2f}%)**.")
        L.append(f"- unfiltered panel DB 포함(standard): annotated {A:,} 유지, known-but-unannotated **{Ks:,}**, truly novel **{Ns:,}**; newly known **{newk:,}**; 이 중 `filtered 미확인`(filtered_unconfirmed=yes) **{unconf:,}**.")
        L.append(f"- 우선 후보(샘플 row 합계): baseline **{pr_base:,}** → standard(panel unfiltered 반영) **{pr_std:,}**; 샘플별 3분류·우선 후보 표는 2절.")
        if cfg["_has_unfiltered"]:
            L.append("- unfiltered DB는 5개 chromosome panel에서만 수집되었습니다. Panel 밖 chromosome은 unfiltered 미검증이며, standard 수치는 **partial**입니다(whole-genome exact 아님).")
        L.append("- unfiltered-only 흡수는 `filtered 미확인` 태그로 분리했으며, filtered-supported known보다 근거 신뢰도가 낮습니다.")
    L.append("")

    # 2. Sample table
    L.append("## 2. 샘플별 결과")
    if analysis_mode == "annotation_only":
        rows = [[r["sample"], f"{int(r['total_junctions']):,}", f"{int(r['annotated_baseline_n']):,} ({fmt(r['annotated_baseline_pct'],2)}%)",
                 f"{int(r.get('annotation_only_unannotated_n') or 0):,}"] for r in per_sample]
        rows.append(["**합계**", f"**{sum(int(r['total_junctions']) for r in per_sample):,}**",
                     f"**{sum(int(r['annotated_baseline_n']) for r in per_sample):,}**",
                     f"**{sum(int(r.get('annotation_only_unannotated_n') or 0) for r in per_sample):,}**"])
        L += table(["sample", "total junctions", "annotated n (%)", "annotation-only unannotated n"], rows)
    else:
        rows = []
        for r in per_sample:
            rows.append([
                r["sample"], f"{int(r['total_junctions']):,}",
                f"{int(r['annotated_baseline_n']):,} ({fmt(r['annotated_baseline_pct'],2)}%)",
                f"{int(r['known_baseline_n']):,} ({fmt(r['known_baseline_pct'],2)}%)",
                f"{int(r['truly_novel_baseline_n']):,} ({fmt(r['truly_novel_baseline_pct'],2)}%)",
                f"{int(r['known_standard_n']):,} ({fmt(r['known_standard_pct'],2)}%)",
                f"{int(r['truly_novel_standard_n']):,} ({fmt(r['truly_novel_standard_pct'],2)}%)",
                f"{int(r['priority_baseline_n']):,} → {int(r['priority_standard_n']):,}",
                f"{int(r['newly_known_n']):,}", f"{int(r['filtered_unconfirmed_n']):,}",
            ])
        rows.append([
            "**합계**", f"**{sum(int(r['total_junctions']) for r in per_sample):,}**",
            f"**{sum(int(r['annotated_baseline_n']) for r in per_sample):,}**",
            f"**{sum(int(r['known_baseline_n']) for r in per_sample):,}**",
            f"**{sum(int(r['truly_novel_baseline_n']) for r in per_sample):,}**",
            f"**{sum(int(r['known_standard_n']) for r in per_sample):,}**",
            f"**{sum(int(r['truly_novel_standard_n']) for r in per_sample):,}**",
            f"**{sum(int(r['priority_baseline_n']) for r in per_sample):,} → {sum(int(r['priority_standard_n']) for r in per_sample):,}**",
            f"**{sum(int(r['newly_known_n']) for r in per_sample):,}**",
            f"**{sum(int(r['filtered_unconfirmed_n']) for r in per_sample):,}**",
        ])
        L += table(["sample", "total", "baseline annotated", "baseline known", "baseline truly novel",
                    "standard known (partial)", "standard truly novel (partial)", "priority baseline → standard",
                    "newly known", "filtered_unconfirmed"], rows)
    L.append("")

    if analysis_mode != "annotation_only" and panel_rows:
        L.append("### 2.1 Panel 5 chromosomes exact 결과 (unfiltered 실측 범위)")
        L.append("Panel: `" + ", ".join(cfg["_panel_chroms"]) + "` — unfiltered DB가 실제로 수집된 범위입니다. 표의 unfiltered 열은 이 panel 내 exact 수치입니다.")
        L.append("")
        rows = []
        for r in panel_rows:
            rows.append([
                r["sample"], f"{int(r['panel_rows']):,}", fmt(r["panel_pct_of_full_rows"], 2) + "%",
                f"{int(r['annotated_baseline_n']):,}", f"{int(r['known_baseline_n']):,}", f"{int(r['novel_baseline_n']):,}",
                f"{int(r['known_unfiltered_n']):,}", f"{int(r['novel_unfiltered_n']):,}",
                f"{int(r['newly_known_n']):,}",
                f"{int(r['priority_baseline_panel_n']):,}", f"{int(r['priority_absorbed_n']):,}",
                f"{int(r['priority_remaining_panel_n']):,}",
            ])
        L += table(["sample", "panel rows", "panel % full", "baseline annotated", "baseline known", "baseline novel",
                    "+unfiltered known", "+unfiltered novel", "newly known", "panel priority", "absorbed", "remaining"], rows)
        L.append("")

    # 3. DB aliases
    if db_alias:
        L.append("## 3. DB별 별칭 여부")
        L.append("각 DB에 primary 매칭된 junction 수(%)입니다. Annotation은 strand-aware, NCBI SRA track은 strand-agnostic 기준이며, strand-agnostic 민감도와 sole match는 `gate/db_alias_summary.tsv`에 저장했습니다.")
        L.append("")
        db_names = [d["name"] for d in cfg["_databases"]]
        rows = []
        for s in [x["sample"] for x in cfg["_samples"]]:
            by = {r["db"]: r for r in db_alias if r["sample"] == s}
            row = [s]
            for n in db_names:
                r = by.get(n)
                row.append(f"{int(r['matched_primary_n']):,} ({fmt(r['matched_primary_pct'],2)}%)" if r else "")
            rows.append(row)
        L += table(["sample"] + db_names, rows)
        L.append("")

    # 4. Priority
    L.append("## 4. 우선 후보와 strata")
    if analysis_mode == "annotation_only":
        L.append(f"- **{notice}** — 우선 후보(truly novel & canonical GT-AG & support≥3)는 계산하지 않았습니다. `priority/priority_candidates.tsv`는 헤더만 있습니다.")
    else:
        L.append(f"- 우선 후보 정의: baseline 4DB truly novel & donor_acceptor=`{cfg['thresholds']['canonical_motif']}` & support≥{cfg['thresholds']['high_support']} (샘플 내). 후보 TSV 고정 컬럼은 `priority/priority_candidates.tsv` 첫 줄과 `pipeline/README.md`에 명시했습니다.")
        L.append(f"- 후보 universe(baseline truly novel & canonical, support≥1): **{priority_summary.get('candidate_universe_count', 0):,}**개.")
        L.append(f"- baseline 우선 후보 합집합 **{priority_summary.get('priority_baseline_union', 0):,}**, 6샘플 공통 **{priority_summary.get('priority_baseline_common_all_samples', 0):,}**.")
        if cfg["_has_unfiltered"]:
            L.append(f"- standard unfiltered(panel) 반영 partial: 우선 후보 합집합 **{priority_summary.get('priority_augmented_partial_union', 0):,}**, 6샘플 공통 **{priority_summary.get('priority_augmented_partial_common_all_samples', 0):,}** (panel 밖은 unfiltered 미검증).")
            abs_by_scope = {r["scope"]: r for r in absorption_rows}
            abs_all = abs_by_scope.get("all_priority_union", {})
            abs_com = abs_by_scope.get("six_sample_common_candidates", {})
            if abs_all and abs_com:
                sample_abs_sum = sum(int(r.get("priority_absorbed_panel", 0) or 0) for r in absorption_by_sample)
                L.append(f"- 흡수(합집합 priority 후보): panel 내 실측 **{abs_all['absorbed_panel']}/{abs_all['in_panel']}** ({fmt(abs_all['absorbed_pct_of_panel'],2)}%; unfiltered-only 흡수는 모두 `filtered 미확인` 태그), panel 내 잔여 **{abs_all['remaining_panel']}**, panel 밖 미검증 **{abs_all['outside_panel_not_screened']}**; 샘플 row 합계 흡수는 **{sample_abs_sum:,}**입니다.")
                L.append(f"- 흡수(6샘플 공통 후보): panel 내 실측 **{abs_com['absorbed_panel']}/{abs_com['in_panel']}** ({fmt(abs_com['absorbed_pct_of_panel'],2)}%), panel 내 잔여 **{abs_com['remaining_panel']}**, panel 밖 미검증 **{abs_com['outside_panel_not_screened']}**.")
        if absorption_rows:
            L.append("")
            L.append("### 4.1 우선 후보 흡수 요약 (실측)")
            rows = [[r["scope"], r["total"], r["in_panel"], r["absorbed_panel"], r["absorbed_agg"], r["absorbed_uniq"],
                     r["absorbed_both"], r["remaining_panel"], r["outside_panel_not_screened"],
                     fmt(r["absorbed_pct_of_panel"], 2) + "%" if r["absorbed_pct_of_panel"] not in ("", None) else ""] for r in absorption_rows]
            L += table(["scope", "total", "in_panel", "absorbed_panel", "agg", "uniq", "both", "remaining_panel",
                        "outside_not_screened", "absorbed % panel"], rows)
            L.append("")
            L.append("아래 외삽은 panel을 genome 대표 표본으로 가정한 모델 추정이며 실측이 아닙니다(panel은 random 표본이 아님).")
            for r in absorption_rows:
                L.append(f"- {r['scope']}: 실측 흡수 {r['absorbed_panel']}/{r['in_panel']} ({fmt(r['absorbed_pct_of_panel'],2)}%); panel 대표 가정 외삽 흡수 약 {r['est_genomewide_absorbed_if_panel_representative']}, 잔여 약 {r['est_genomewide_remaining_if_panel_representative']}.")
        if absorption_by_sample:
            L.append("")
            L.append("### 4.2 샘플별 우선 후보 흡수")
            rows = [[r["sample"], r["priority_baseline_full"], r["priority_baseline_panel"], r["priority_absorbed_panel"],
                     r["priority_remaining_panel"], r["priority_outside_panel_not_screened"], r["priority_augmented_partial_full"],
                     fmt(r["absorbed_pct_of_panel_priority"], 2) + "%" if r["absorbed_pct_of_panel_priority"] not in ("", None) else ""] for r in absorption_by_sample]
            L += table(["sample", "priority full", "in panel", "absorbed", "panel remaining", "outside not screened",
                        "augmented partial full", "absorbed % panel"], rows)
        if strata_rows:
            L.append("")
            L.append("### 4.3 후보 strata (canonical GT-AG; max-support 1~2 vs ≥3; 관찰 재현 샘플 수)")
            nz = [r for r in strata_rows if int(r["n_candidates"]) > 0]
            rows = [[r["support_stratum"], r["n_samples_observed"], r["n_candidates"], r["n_priority_baseline"],
                     r["n_priority_augmented"], r["n_unfiltered_absorbed"], r["n_common_all_samples_baseline"],
                     r["n_common_all_samples_augmented"], r["n_filtered_unconfirmed"]] for r in nz]
            L += table(["support_stratum", "observed n_samples", "candidates", "priority baseline", "priority augmented",
                        "absorbed", "common baseline", "common augmented", "filtered_unconfirmed"], rows)
            L.append("")
            L.append("- `n_samples_observed`는 canonical truly-novel junction이 관찰된 샘플 수(1~6)입니다. 우선 후보의 기존 `n_samples` 정의(support≥threshold 샘플 수)에 따른 6샘플 공통 수는 4절의 summary와 `priority/cross_sample_summary.tsv`에 별도 기록했습니다.")
        L.append("- 후보 목록: `priority/priority_candidates.tsv`, `priority/priority_common_all_samples.tsv`, strata `priority/priority_strata.tsv`.")
    L.append("")

    # 5. Alignment/BAM metrics & thermal
    if metrics_rows:
        L.append("## 5. 정렬·BAM 검증 및 열 이력")
        L.append(f"- BAM/alignment mode: `{metrics_rows[0].get('source_mode', cfg['_mode'])}`; 입력 트리밍·정렬·BAM 검증 상세는 `trim_qc/trim_qc.tsv`, `align/align_status.json`, `metrics/sample_metrics.tsv`에 있습니다.")
        L.append("")
        rows = []
        for r in metrics_rows:
            rows.append([r["sample"], fmt(r["align_wall_min"]), fmt(r["compare_wall_min"]), fmt(r["mapped_pct"], 2),
                         fmt(r["sam_recall_pct"], 4), fmt(r["sam_precision_pct"], 4), fmt(r["sam_f1_pct"], 4),
                         fmt(r["annotated_recall_pct"], 4), fmt(r["novel_recall_pct"], 4),
                         f"{fmt(r['align_peak_tctl_c'],1)} / {fmt(r['sort_peak_tctl_c'],1)} / {fmt(r['compare_peak_tctl_c'],1)}",
                         r.get("cigar_repairs", ""), r.get("bam_records", "")])
        L += table(["sample", "align min", "compare min", "mapped %", "SAM recall %", "SAM precision %", "SAM F1 %",
                    "annotated recall %", "novel recall %", "peak Tctl align / sort / compare (C)", "CIGAR repairs", "BAM records"], rows)
        L.append("")
        if thermal_rows:
            L.append("열 가드 이력(실측, monitor CSV 및 guard JSON에서 추출):")
            L.append("")
            trows = [[r["sample"], r["align_wall_s"], r["align_peak_tctl_c"], r["align_thermal_pause_count"],
                      r["align_thermal_pause_s"], r["sort_wall_s"], r["sort_peak_tctl_c"], r["sort_thermal_pause_count"],
                      r["compare_wall_s"], r["compare_peak_tctl_c"], r["compare_thermal_pause_count"]] for r in thermal_rows]
            L += table(["sample", "align wall s", "align peak C", "align pauses", "align pause s", "sort wall s",
                        "sort peak C", "sort pauses", "compare wall s", "compare peak C", "compare pauses"], trows)
            L.append("")
        L.append("- 열 가드 현행 기준: aligner limit 88°C / abort 95°C / sleep 10s, `taskset -c 0` 1코어·샘플 순차 실행; sort/compare Docker guard 82/76/95°C(compare 80/74/95°C)는 기존 실행 이력에서 기록했습니다.")
        L.append("")

    # 6. Reproduction check
    L.append("## 6. 기존 결과 대조")
    if repro:
        L.append(f"- 검증 상태: **{repro.get('status')}** ({repro.get('passed')}/{repro.get('total_checks')} checks passed), analysis_mode=`{repro.get('analysis_mode')}`.")
        L.append(f"- 상세: `verification/reproduction_check.json`, `verification/reproduction_check.md`.")
        L.append("")
        rows = [[c["check"], c["status"], c["detail"]] for c in repro.get("checks", [])]
        L += table(["check", "status", "detail"], rows)
    else:
        L.append("- `verification/reproduction_check.json`이 없습니다. `python3 pipeline/verify_reproduction.py ...`를 먼저 실행하세요.")
    L.append("")

    # 7. Provenance
    L.append("## 7. Provenance (스크립트·DB·GTF·명령·환경)")
    L.append(f"- Config: `{prov['config']['path']}` sha256 `{prov['config']['sha256']}`")
    L.append(f"- Sample sheet: `{prov['sample_sheet']['path']}` sha256 `{prov['sample_sheet']['sha256']}`")
    L.append(f"- Aligner binary: `{prov['aligner_binary']['path']}` sha256 `{prov['aligner_binary']['sha256']}`")
    L.append(f"- Python {prov['python']}; platform `{prov['platform']}`")
    L.append(f"- Docker 설정 이미지: `{(cfg.get('bam_processing') or {}).get('docker_image', '')}`; inspect: `{docker_info.get('inspect', docker_info.get('error', 'not checked'))}`")
    L.append("- 공개 라이선스/약관: NCBI RefSeq/GDV 공개 데이터(NCBI data use policy), Ensembl Rapid Release 공개 FTP 데이터(Ensembl data use/citation policy). 별도 라이선스 파일은 동봉되지 않았으며, human/mouse 대용량 DB는 다운로드하지 않았습니다.")
    L.append("")
    L.append("### 7.1 사용 DB")
    rows = [[r["name"], r["kind"], r["has_strand_config"], r["scope"], r["version"], r["bytes"],
             r["sha256_actual"], r["sha256_match"]] for r in db_manifest]
    L += table(["name", "kind", "has_strand", "scope", "version/source", "bytes", "sha256", "match"], rows)
    L.append("")
    if gtf_manifest:
        L.append("### 7.2 Annotation GTF")
        rows = [[r["name"], r["version"], r["gtf_path"], r["bytes"], r["gtf_sha256_actual"], r["sha256_match"]] for r in gtf_manifest]
        L += table(["name", "version", "path", "bytes", "sha256", "match"], rows)
        L.append("")
    L.append("### 7.3 실행 명령")
    L.append("```bash")
    L.append(f"python3 pipeline/run_pipeline.py --config {pl.rel_path(cfg['_config_path_abs'])} --mode {cfg['_mode']} --outdir {pl.rel_path(outdir)}")
    L.append("```")
    L.append(f"- 전체 실행 기록: `logs/commands.log`, `run_manifest.json`" + (f" (wall {run_manifest.get('wall_s')}s, status {run_manifest.get('status')})" if run_manifest else ""))
    if (outdir / "align" / "align_commands.txt").exists():
        L.append("- 정렬 명령 템플릿/실행 기록: `align/align_commands.txt`")
    L.append("- 스크립트 해시 목록: `provenance/script_hashes.tsv`; 전체 provenance JSON: `provenance/provenance.json`")
    L.append("")
    L.append("### 7.4 정렬 옵션 (현행 확정 기본값)")
    al = cfg.get("alignment", {})
    L.append("```")
    L.append(f"passes={al.get('passes')} seed_mode={al.get('seed_mode')} go_capture={al.get('go_capture')} "
             f"go_capture_min_qgap={al.get('go_capture_min_qgap')} go_capture_max_span={al.get('go_capture_max_span')} "
             f"max_cands={al.get('max_cands')} max_chain_cands={al.get('max_chain_cands')} "
             f"splice_window={al.get('splice_window')} max_split_plans={al.get('max_split_plans')} "
             f"stream={al.get('stream')} chunk_reads={al.get('chunk_reads')} max_read_len={al.get('max_read_len')} "
             f"thermal_limit_c={al.get('thermal_limit_c')} thermal_abort_c={al.get('thermal_abort_c')} "
             f"thermal_sleep_s={al.get('thermal_sleep_s')} taskset_cpus={al.get('taskset_cpus')}")
    L.append("```")
    L.append("- 옵션을 바꾸면 결과가 달라집니다(특히 go-capture, min-qgap/max-span, passes, max-read-len). 현재 값은 기존 6샘플 실행과 동일하게 고정한 값입니다.")
    L.append("")

    # 8. Limitations
    L.append("## 8. 한계와 남은 점")
    if analysis_mode == "annotation_only":
        L.append(f"- **{notice}** — annotation-only 2단계 결과이며 truly novel/우선 후보/unfiltered 흡수는 판정 불가입니다. DB를 꾸미지 않았고 config의 DB 목록만 annotation으로 제한했습니다.")
    else:
        if cfg["_has_unfiltered"]:
            L.append(f"- Unfiltered T2670728/T2670729는 panel 5개 chromosome(`{', '.join(cfg['_panel_chroms'])}`)만 수집했습니다. Whole-genome unfiltered는 약 8,000–10,000페이지·약 480만 features 추정으로 수집하지 않았고, panel 밖 후보는 unfiltered 미검증입니다.")
            L.append("- Panel은 random 표본이 아니라 aligner junction/우선 후보가 많은 상위 chromosome이므로 panel 흡수율의 genome 외삽은 참고용 모델 추정입니다.")
            L.append("- Unfiltered-only 흡수는 `filtered_unconfirmed=yes`(`filtered 미확인`)로 태깅했습니다. unfiltered는 filtered보다 많은 저부하/retained-intron feature를 포함할 수 있어 근거 신뢰도가 낮습니다.")
        L.append("- 추가 catfish 전용 독립 DB는 발견되지 않았습니다. 동일 assembly의 RefSeq RS_2023_02 / Ensembl Rapid Release 2023_04와 NCBI GDV filtered/unfiltered track이 현재 근거의 전부이며, FishGET/다른 assembly/T2T는 좌표계 불일치(liftOver chain 없음)로 제외했습니다.")
        L.append("- Strand가 없는 NCBI DB는 strand-agnostic으로 매칭하고 strand-agnostic 민감도를 병기했습니다. NCBI track은 support를 제공하지 않아 support는 aligner TSV 값을 사용합니다.")
    L.append("- RT-PCR/직접 서열 등 독립 실험 검증은 이 파이프라인의 별도 다음 단계이며 여기 포함되지 않았습니다.")
    L.append("- STAR 비교는 표준 게이트의 필수 단계가 아니라 기존 감사 산출물(`out/full_samples`, `out/audit`)에서 metrics를 재사용해 대조했습니다. 새 정렬 full mode에서는 STAR 비교 JSON이 없으면 compare 관련 컬럼은 비워집니다.")
    L.append("- 새 정렬 full mode는 fastp/Docker samtools 환경과 GPU/HIP aligner가 필요합니다. 정렬 옵션을 바꾸면 3분류·우선 후보 수가 달라질 수 있으므로 config 버전을 고정하고 재검증해야 합니다.")
    L.append("- 이 파이프라인은 설정 기반으로 다른 종에도 쓸 수 있지만, 현재 검증된 종은 Pangasianodon hypophthalmus 하나입니다. 종을 바꿀 때는 assembly, GTF, DB 좌표계·해시, panel을 반드시 교체해야 합니다.")
    L.append("")

    # 9. Output files
    L.append("## 9. 산출물 위치 (`" + pl.rel_path(outdir) + "/`)")
    for line in [
        "- `REPORT.md` — 이 최종 리포트",
        "- `validation/` — config 검증 JSON, DB/GTF manifest와 해시",
        "- `trim_qc/` — fastp/trailing input 확인 표와 로그",
        "- `align/` — 정렬 상태 JSON, 재현 명령 템플릿/로그",
        "- `metrics/` — BAM 검증 요약과 `sample_metrics.tsv`, `thermal_provenance.tsv`",
        "- `gate/` — junction별 classified TSV.gz, 샘플별 3분류/별칭/overlap/panel/transition 표",
        "- `priority/` — 고정 컬럼 후보 TSV, 공통 후보, strata, 흡수 요약",
        "- `provenance/` — provenance JSON과 스크립트 해시",
        "- `verification/` — 기존 결과 대조 check JSON/Markdown",
    ]:
        L.append(line)
    L.append("")

    report_path = outdir / "REPORT.md"
    report_path.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[07_report] wrote {report_path} ({report_path.stat().st_size} bytes)", flush=True)


if __name__ == "__main__":
    main()
