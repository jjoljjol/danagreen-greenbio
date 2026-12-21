#!/usr/bin/env python3
"""Verification suite for the lightweight Rust candidate separation gate."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
BIN = BASE / "rust_gate" / "target" / "release" / "candidate-gate"
INPUTS = BASE / "inputs"
TESTS = BASE / "results" / "tests"
FIX = BASE / "tests" / "fixtures"


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run_gate(candidates: Path, rules: Path, models: Path, out_dir: Path, pin: bool = True):
    cmd = [str(BIN), "--candidates", str(candidates), "--rules", str(rules), "--models", str(models), "--out-dir", str(out_dir)]
    if pin:
        cmd = ["taskset", "-c", "0"] + cmd
    env = dict(os.environ)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return proc


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main() -> int:
    checks = {}

    def record(name: str, ok: bool, detail):
        checks[name] = {"PASS": bool(ok), "detail": detail}
        if not ok:
            print(f"FAIL {name}: {detail}")

    if not BIN.is_file():
        raise SystemExit(f"binary missing: {BIN} (run cargo build --release --offline)")

    # 1. Real-input run twice and determinism.
    d1, d2 = TESTS / "real_a", TESTS / "real_b"
    for d in (d1, d2):
        if d.exists():
            for p in d.iterdir():
                p.unlink()
    p1 = run_gate(INPUTS / "candidates.json", INPUTS / "rules.json", INPUTS / "models.json", d1)
    p2 = run_gate(INPUTS / "candidates.json", INPUTS / "rules.json", INPUTS / "models.json", d2)
    record("real_run_exit0", p1.returncode == 0 and p2.returncode == 0, {"rc1": p1.returncode, "rc2": p2.returncode, "stderr": p1.stderr})
    if p1.returncode == 0 and p2.returncode == 0:
        b1 = (d1 / "gate_result.json").read_bytes()
        b2 = (d2 / "gate_result.json").read_bytes()
        s1 = (d1 / "SUMMARY.md").read_bytes()
        s2 = (d2 / "SUMMARY.md").read_bytes()
        record("determinism_gate_result_identical", b1 == b2, {"sha256_a": sha256_file(d1 / "gate_result.json"), "sha256_b": sha256_file(d2 / "gate_result.json")})
        record("determinism_summary_identical", s1 == s2, {"sha256_a": sha256_file(d1 / "SUMMARY.md"), "sha256_b": sha256_file(d2 / "SUMMARY.md")})
        res = json.loads(b1)
        state = json.loads((d1 / "state.json").read_text())
        # Input hashes and internal consistency.
        record("input_hashes_match_files",
               res["inputs"]["candidates_sha256"] == sha256_file(INPUTS / "candidates.json")
               and res["inputs"]["rules_sha256"] == sha256_file(INPUTS / "rules.json")
               and res["inputs"]["models_sha256"] == sha256_file(INPUTS / "models.json"),
               res["inputs"])
        record("state_consistency",
               state["status"] == "complete"
               and state["output_payload_sha256"] == res["output_payload_sha256"]
               and state["output_file_sha256"] == sha256_file(d1 / "gate_result.json")
               and state["cpu_affinity"] == "0",
               {k: state[k] for k in ("status", "output_payload_sha256", "output_file_sha256", "cpu_affinity", "peak_rss_kb", "elapsed_ms", "thermal_start_c", "thermal_end_c")})
        record("runtime_small",
               state["peak_rss_kb"] < 64 * 1024 and state["elapsed_ms"] < 1000.0,
               {"peak_rss_kb": state["peak_rss_kb"], "elapsed_ms": state["elapsed_ms"]})
        # Real counts.
        ms = res["summary"]["models"]
        cs = res["summary"]["candidates"]
        record("real_model_counts", ms == {"total": 9, "public": 1, "private_only": 8, "rejected": 0}, ms)
        record("real_candidate_counts",
               cs["total"] == 394 and cs["selected"] == 80 and cs["public"] == 30 and cs["private_only"] == 50 and cs["rejected"] == 314,
               {k: cs[k] for k in ("total", "selected", "public", "private_only", "rejected", "by_kind")})
        models = {m["id"]: m for m in res["model_classification"]["models"]}
        record("license_public_models_only_allowed",
               res["model_classification"]["public_model_ids"] == ["cellgemma-e4b"]
               and models["cellgemma-e4b"]["license_raw"] == "Apache-2.0"
               and models["cellgemma-e4b"]["public_release_allowed"] is True,
               res["model_classification"]["public_model_ids"])
        restricted_ids = ["chemdfm-v1.5-8b", "txgemma-2b-predict", "geneformer-v1-10m", "geneformer-v2-104m", "catfish-cellflow-surrogate-v1", "virtual-cell-transcriptome-diffusion", "ohara-rudy-cipa-v1-2017", "cardiac-electrophysiology"]
        record("restricted_models_private_research_only",
               all(models[i]["public_release_allowed"] is False and models[i]["personal_research_allowed"] is True and len(models[i]["exclusion_reasons"]) >= 1 for i in restricted_ids),
               {i: {"public": models[i]["public_release_allowed"], "research": models[i]["personal_research_allowed"], "reasons": models[i]["exclusion_reasons"]} for i in restricted_ids})
        record("upstream_unknown_propagated",
               any("upstream_public_exclusion:geneformer-v1-10m" in r for r in models["catfish-cellflow-surrogate-v1"]["exclusion_reasons"]),
               models["catfish-cellflow-surrogate-v1"]["exclusion_reasons"])
        record("unknown_requires_legal_review",
               models["geneformer-v1-10m"]["requires_legal_review"] is True
               and models["ohara-rudy-cipa-v1-2017"]["requires_legal_review"] is True
               and models["chemdfm-v1.5-8b"]["requires_legal_review"] is False,
               {i: models[i]["requires_legal_review"] for i in ("geneformer-v1-10m", "ohara-rudy-cipa-v1-2017", "chemdfm-v1.5-8b")})
        cands = res["candidate_classification"]["candidates"]
        pub = [c for c in cands if c["decision"] == "public"]
        priv = [c for c in cands if c["decision"] == "private_only"]
        rej = [c for c in cands if c["decision"] == "rejected"]
        record("public_candidates_all_drug_and_cleared",
               len(pub) == 30 and all(c["kind"] == "drug" and not c["public_exclusion_reasons"] and not c["rejection_reasons"] for c in pub)
               and all("attribution" in c["data_license_obligations"] and "share_alike" in c["data_license_obligations"] for c in pub),
               {"n": len(pub), "kinds": sorted({c["kind"] for c in pub}), "example": pub[0] if pub else None})
        record("private_candidates_all_gene_with_reasons",
               len(priv) == 50 and all(c["kind"] == "gene" and c["public_exclusion_reasons"] and c["personal_research_allowed"] for c in priv)
               and all(any("model_public_exclusion:virtual-cell-transcriptome-diffusion" in r for r in c["public_exclusion_reasons"]) for c in priv),
               {"n": len(priv), "kinds": sorted({c["kind"] for c in priv}), "example_reasons": priv[0]["public_exclusion_reasons"] if priv else []})
        record("rejected_candidates_all_have_reasons",
               len(rej) == 314 and all(len(c["rejection_reasons"]) >= 1 for c in rej),
               {"n": len(rej), "reason_counts": res["summary"]["candidate_rejection_reason_counts"]})
        record("gene_top_k_ranking",
               max(c["rank"] for c in priv) == 50 and min(c["rank"] for c in rej if c["kind"] == "gene" and c["rank"] is not None) == 51,
               {"private_max_rank": max(c["rank"] for c in priv), "first_rejected_gene_rank": min(c["rank"] for c in rej if c["kind"] == "gene" and c["rank"] is not None)})
        record("real_summary_markdown_written", (d1 / "SUMMARY.md").is_file() and "License and release policy" in (d1 / "SUMMARY.md").read_text(), "SUMMARY.md present")
    else:
        for k in ("determinism_gate_result_identical", "determinism_summary_identical", "input_hashes_match_files", "state_consistency", "runtime_small", "real_model_counts", "real_candidate_counts", "license_public_models_only_allowed", "restricted_models_private_research_only", "upstream_unknown_propagated", "unknown_requires_legal_review", "public_candidates_all_drug_and_cleared", "private_candidates_all_gene_with_reasons", "rejected_candidates_all_have_reasons", "gene_top_k_ranking", "real_summary_markdown_written"):
            record(k, False, "skipped because real run failed")

    # 2. Synthetic license/policy fixture tests.
    fixture_models = {
        "schema": "drylab.candidate_gate.models.v1",
        "models": [
            {"id": "m_apache", "name": "Apache model", "repo_id": "test/apache", "license": "Apache-2.0", "upstream_models": []},
            {"id": "m_agpl", "name": "AGPL model", "repo_id": "test/agpl", "license": "AGPL-3.0", "upstream_models": []},
            {"id": "m_unknown", "name": "Unknown model", "repo_id": "test/unknown", "upstream_models": []},
            {"id": "m_upstream", "name": "Apache with unknown upstream", "repo_id": "test/up", "license": "MIT", "upstream_models": ["m_unknown"]},
        ],
    }
    fixture_rules = {
        "schema": "drylab.candidate_gate.rules.v1",
        "license_policy": {
            "public_allowed_licenses": ["Apache-2.0", "MIT"],
            "restricted_license_patterns": ["AGPL", "GPL", "unknown", "unspecified", "internal"],
            "restricted_models": {"personal_research_allowed": True, "public_release_allowed": False},
            "unknown_license": {"personal_research_allowed": True, "public_release_allowed": False},
            "check_upstream_models": True,
            "public_attribution_required": True,
        },
        "data_policy": {
            "public_allowed_data_licenses": ["CC0-1.0"],
            "require_data_license_for_public": True,
            "public_attribution_required": True,
        },
        "perturbation_gates": {
            "x": {
                "required_fields": ["score"],
                "min": {"score": 0.0},
                "max": {"score": 10.0},
                "top_k": 10,
                "rank_by": "score",
                "rank_order": "desc",
                "public_require_data_license_allowed": True,
            }
        },
    }
    fixture_candidates = {
        "schema": "drylab.candidate_gate.candidates.v1",
        "candidates": [
            {"id": "c_public", "kind": "x", "name": "public", "attributes": {"score": 9.0}, "model_refs": ["m_apache"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_agpl", "kind": "x", "name": "agpl", "attributes": {"score": 8.0}, "model_refs": ["m_agpl"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_unknown", "kind": "x", "name": "unknown", "attributes": {"score": 7.0}, "model_refs": ["m_unknown"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_upstream", "kind": "x", "name": "upstream", "attributes": {"score": 6.0}, "model_refs": ["m_upstream"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_below_min", "kind": "x", "name": "below", "attributes": {"score": -1.0}, "model_refs": ["m_apache"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_bad_data_license", "kind": "x", "name": "bad-data", "attributes": {"score": 5.0}, "model_refs": ["m_apache"], "data_licenses": ["unknown-data-license"]},
            {"id": "c_missing_attr", "kind": "x", "name": "missing-attr", "attributes": {}, "model_refs": ["m_apache"], "data_licenses": ["CC0-1.0"]},
            {"id": "c_unknown_kind", "kind": "no_such_kind", "name": "unknown-kind", "attributes": {"score": 4.0}, "model_refs": ["m_apache"], "data_licenses": ["CC0-1.0"]},
        ],
    }
    fm, fr, fc = FIX / "models.json", FIX / "rules.json", FIX / "candidates.json"
    write_json(fm, fixture_models); write_json(fr, fixture_rules); write_json(fc, fixture_candidates)
    fd = TESTS / "fixture_license"
    pf = run_gate(fc, fr, fm, fd)
    record("fixture_exit0", pf.returncode == 0, pf.stderr)
    if pf.returncode == 0:
        fr_res = json.loads((fd / "gate_result.json").read_text())
        mc = {m["id"]: m for m in fr_res["model_classification"]["models"]}
        cc = {c["id"]: c for c in fr_res["candidate_classification"]["candidates"]}
        record("fixture_model_license_rules",
               mc["m_apache"]["public_release_allowed"] is True
               and mc["m_agpl"]["public_release_allowed"] is False and mc["m_agpl"]["personal_research_allowed"] is True
               and mc["m_unknown"]["public_release_allowed"] is False and mc["m_unknown"]["requires_legal_review"] is True
               and mc["m_upstream"]["public_release_allowed"] is False and any("upstream_public_exclusion:m_unknown" in r for r in mc["m_upstream"]["exclusion_reasons"]),
               mc)
        record("fixture_candidate_decisions",
               cc["c_public"]["decision"] == "public"
               and cc["c_agpl"]["decision"] == "private_only" and cc["c_agpl"]["personal_research_allowed"] is True
               and cc["c_unknown"]["decision"] == "private_only"
               and cc["c_upstream"]["decision"] == "private_only"
               and cc["c_below_min"]["decision"] == "rejected" and any(r.startswith("below_min:score") for r in cc["c_below_min"]["rejection_reasons"])
               and cc["c_bad_data_license"]["decision"] == "private_only" and any("data_license_not_public_cleared" in r for r in cc["c_bad_data_license"]["public_exclusion_reasons"])
               and cc["c_missing_attr"]["decision"] == "rejected" and any("missing_attribute:score" in r for r in cc["c_missing_attr"]["rejection_reasons"])
               and cc["c_unknown_kind"]["decision"] == "rejected" and any("no_policy_rule_for_kind:no_such_kind" in r for r in cc["c_unknown_kind"]["rejection_reasons"]),
               {k: {"decision": v["decision"], "public_reasons": v["public_exclusion_reasons"], "reject_reasons": v["rejection_reasons"]} for k, v in cc.items()})
        record("fixture_reason_records_present",
               all(cc[i]["public_exclusion_reasons"] for i in ("c_agpl", "c_unknown", "c_upstream", "c_bad_data_license")),
               {i: cc[i]["public_exclusion_reasons"] for i in ("c_agpl", "c_unknown", "c_upstream", "c_bad_data_license")})
    else:
        for k in ("fixture_model_license_rules", "fixture_candidate_decisions", "fixture_reason_records_present"):
            record(k, False, "skipped because fixture run failed")

    # 3. Input validation negative tests.
    neg_dir = TESTS / "negative"
    neg_dir.mkdir(parents=True, exist_ok=True)
    bad_json = neg_dir / "bad.json"; bad_json.write_text("{not json")
    p = run_gate(bad_json, fr, fm, neg_dir / "o_badjson")
    record("reject_malformed_json", p.returncode == 2 and "JSON" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    dup = json.loads(json.dumps(fixture_candidates))
    dup["candidates"].append(dict(dup["candidates"][0]))
    dup_p = neg_dir / "dup.json"; write_json(dup_p, dup)
    p = run_gate(dup_p, fr, fm, neg_dir / "o_dup")
    record("reject_duplicate_candidate_id", p.returncode == 2 and "duplicate candidate id" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    unk_ref = json.loads(json.dumps(fixture_candidates))
    unk_ref["candidates"][0]["model_refs"] = ["does_not_exist"]
    unk_p = neg_dir / "unk_ref.json"; write_json(unk_p, unk_ref)
    p = run_gate(unk_p, fr, fm, neg_dir / "o_unkref")
    record("reject_unknown_model_ref", p.returncode == 2 and "unknown model" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    bad_schema = json.loads(json.dumps(fixture_candidates)); bad_schema["schema"] = "wrong.schema"
    bs_p = neg_dir / "bad_schema.json"; write_json(bs_p, bad_schema)
    p = run_gate(bs_p, fr, fm, neg_dir / "o_badschema")
    record("reject_bad_schema", p.returncode == 2 and "schema must be" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    bad_rules = json.loads(json.dumps(fixture_rules)); bad_rules["perturbation_gates"]["x"]["top_k"] = 0
    br_p = neg_dir / "bad_rules.json"; write_json(br_p, bad_rules)
    p = run_gate(fc, br_p, fm, neg_dir / "o_badrules")
    record("reject_bad_top_k", p.returncode == 2 and "top_k" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    p = subprocess.run([str(BIN), "--candidates", str(fc)], capture_output=True, text=True)
    record("reject_missing_args", p.returncode == 2 and "missing --rules" in p.stderr, {"rc": p.returncode, "stderr": p.stderr.strip()})

    all_pass = all(v["PASS"] for v in checks.values())
    summary = {
        "binary": str(BIN.relative_to(ROOT)),
        "binary_sha256": sha256_file(BIN),
        "checks": checks,
        "check_count": len(checks),
        "passed": sum(1 for v in checks.values() if v["PASS"]),
        "all_PASS": all_pass,
    }
    out = BASE / "results" / "verification.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"checks": len(checks), "passed": summary["passed"], "all_PASS": all_pass}, indent=2))
    if not all_pass:
        for k, v in checks.items():
            if not v["PASS"]:
                print("FAILED:", k, v["detail"])
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
