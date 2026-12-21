"""Minimal CPU-only smoke tests for the public repository."""
from __future__ import annotations

import json
import math
import py_compile
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in [
    ROOT,
    ROOT / "digital_twin" / "libs",
    ROOT / "digital_twin" / "literature_300l" / "scripts",
    ROOT / "peptide",
    ROOT / "peptide" / "libs",
    ROOT / "virtual_cell",
    ROOT / "assistant" / "modules",
]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

SKIP_DIRS = {".git", "__pycache__", "target", ".pytest_cache"}


def _iter_files(pattern: str):
    for path in ROOT.rglob(pattern):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def test_python_sources_compile():
    files = list(_iter_files("*.py"))
    assert len(files) > 20
    for path in files:
        py_compile.compile(str(path), doraise=True)


def test_json_assets_parse():
    files = list(_iter_files("*.json"))
    assert len(files) > 20
    for path in files:
        with path.open(encoding="utf-8") as fh:
            json.load(fh)


def test_no_personal_or_internal_patterns():
    # Patterns are stored split so scanning this test does not create false hits.
    email = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    home = "/" + "home" + "/"
    mnt = "/" + "mnt" + "/"
    opt = "/" + "opt" + "/"
    ts_token = "tail" + "scale"
    ts_label = "tail" + "scale"
    account = "jjol" + "jjol"
    private_repo_token = "danagreen" + "-digital-twin"
    key_block = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}")
    token_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    ]
    ipv4 = re.compile(
        r"\b(?:10|172\.(?:1[6-9]|2[0-9]|3[01])|192\.168|100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))"
        r"\.[0-9]{1,3}\.[0-9]{1,3}\b"
    )
    hits = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(ROOT)
        for label, token in [
            ("home path", home),
            ("mnt path", mnt),
            ("opt path", opt),
            (ts_label, ts_token),
            ("account id", account),
            ("private repo", private_repo_token),
        ]:
            if token in text:
                hits.append(f"{rel}: {label}")
        if email.search(text):
            hits.append(f"{rel}: email")
        if ipv4.search(text):
            hits.append(f"{rel}: internal ip")
        if key_block.search(text):
            hits.append(f"{rel}: private key block")
        for rx in token_patterns:
            if rx.search(text):
                hits.append(f"{rel}: token-like value")
    assert hits == []


def test_public_scope_and_no_license():
    for rel in [
        "README.md",
        "PUBLIC_SCOPE.md",
        "ASSUMPTIONS.md",
        "VERIFICATION.md",
        "docs/OPERATING-PIPELINE.md",
        "docs/ASSUMPTIONS-SOURCES-RESIDUALS-VERIFICATION.md",
        "docs/GPU-GFX1150.md",
        "docs/THERMAL-GUARD.md",
        "docs/DATA-AND-SECRETS.md",
        "docs/THIRD-PARTY-LICENSES.md",
        "docs/DELIVERABLES.md",
        "rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md",
    ]:
        assert (ROOT / rel).is_file(), rel
    assert not (ROOT / "LICENSE").exists()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for n in [*range(1, 13), 14, 15, 16]:
        assert f"| {n} |" in readme, f"deliverable row {n}"
    assert "별도 라이선스 표기가 없으므로" in readme and "모든 권리 유보" in readme
    scope = (ROOT / "PUBLIC_SCOPE.md").read_text(encoding="utf-8")
    assert "GPU 연산 핵심 구현은 지재권 사유로 비공개" in scope


def test_gpu_core_implementation_absent():
    forbidden = [
        "rnaseq/src/main.cpp",
        "rnaseq/src/gpu_seed.hpp",
        "rnaseq/src/Makefile",
        "gpu_modules/immediate_6",
        "digital_twin/literature_300l/scripts/gpu_300l_engine.py",
        "digital_twin/literature_300l/scripts/hip_300l_kernels.hip",
        "digital_twin/gpu_20261217/scripts/gpu_twin_engine.py",
        "biomass_sim/scripts/biomass_sim_gpu.py",
        "virtual_cell/gpu_20261217/scripts/virtual_cell_gpu.py",
        "virtual_cell/grn_sweep_gpu/scripts/grn_sweep_gpu.py",
        "peptide/uq_mc_gpu/scripts/uq_mc_gpu.py",
        "peptide/binding_gpu/scripts/g1_pairwise_energy_gpu.py",
        "peptide/dynamic_ensemble/dynamic_ensemble_peptide.py",
    ]
    for rel in forbidden:
        assert not (ROOT / rel).exists(), rel
    assert not list(_iter_files("*.hip"))
    assert not (ROOT / "rapipe").exists()
    assert not (ROOT / "assistant" / "dashboard").exists()


def test_candidate_gate_assets_and_history():
    gate = ROOT / "virtual_cell" / "candidate_gate"
    candidates = json.loads((gate / "inputs" / "candidates.json").read_text(encoding="utf-8"))
    models = json.loads((gate / "inputs" / "models.json").read_text(encoding="utf-8"))
    verification = json.loads((gate / "results" / "verification.json").read_text(encoding="utf-8"))
    assert len(candidates["candidates"]) == 394
    assert len(models["models"]) == 9
    assert verification.get("all_PASS") is True
    assert (gate / "rust_gate" / "src" / "main.rs").is_file()
    assert (gate / "results" / "real_run1" / "gate_result.json").is_file()


def test_rust_candidate_gate_binary():
    cargo = subprocess.run(["cargo", "--version"], capture_output=True, text=True)
    if cargo.returncode != 0:
        pytest.skip("cargo not installed")
    gate = ROOT / "virtual_cell" / "candidate_gate" / "rust_gate"
    proc = subprocess.run(
        ["cargo", "test", "--offline", "-q"],
        cwd=gate,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    build = subprocess.run(
        ["cargo", "build", "--release", "--offline", "-q"],
        cwd=gate,
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr[-2000:]


def test_ai_m_ledger_append_only_chain(tmp_path):
    from virtual_cell.domains.ai_m_ledger import ensure_ledger, record_pick, verify_chain

    ledger = tmp_path / "AI-M-LEDGER.jsonl"
    ensure_ledger(ledger)
    entry_id, entry = record_pick(
        "smoke question",
        {"cell_id": "c1", "dose_nM": 100.0},
        "ODE-GROWTH-GENERIC",
        gates={"schema": {"pass": True}, "evidence": {"pass": True}},
        path=ledger,
    )
    assert entry_id == "AI-M-LEDGER-0001"
    assert entry["chosen_card"] == "ODE-GROWTH-GENERIC"
    ok, msg = verify_chain(ledger)
    assert ok, msg


def test_agent_cli_detection_override():
    from virtual_cell.domains.agent_cli import detect_active_agent

    assert detect_active_agent(
        environ={"DRYLAB_CARD_BUILDER_AGENT": "opencode"},
        process_argv=["/usr/bin/claude"],
    ) == "opencode"
    assert detect_active_agent(
        environ={"DRYLAB_CARD_BUILDER_AGENT": "none"},
        process_argv=["/usr/bin/claude"],
    ) is None


def test_nanopeptide_designer_deterministic_helpers():
    from drylab_nanopeptide_designer import calculate_mw, evaluate_nanopeptide_properties

    assert math.isclose(calculate_mw("YYVGRKPK"), 1050.25, rel_tol=1e-6)
    cand = evaluate_nanopeptide_properties("YYVGRKPK", "TGF-beta", ["TGFBR2"], "YYVGR")
    assert cand.code == "YYVGRKPK"
    assert len(cand.code) == 8
    assert cand.length == 5
    assert cand.molecular_weight > 0


def test_e2e_mc_uq_quantile_bands():
    from drylab_e2e_mc_uq import quantile_bands

    bands = quantile_bands([1.0, 2.0, 3.0, 4.0, 5.0])
    assert bands["n"] == 5
    assert math.isclose(bands["mean"], 3.0)
    assert bands["p5"] <= bands["p50"] <= bands["p95"]
    assert len(bands["ci90"]) == 2


def test_cpu_twin_and_parameter_db_import():
    import parameter_db
    import twin_300l

    assert hasattr(twin_300l, "simulate_batch") or hasattr(twin_300l, "simulate")
    assert hasattr(parameter_db, "build_parameters")


def test_rnaseq_planb_configs_and_docs():
    cfg_dir = ROOT / "rnaseq" / "pipeline" / "configs"
    for tier in (1, 2, 3):
        files = list(cfg_dir.glob(f"planb_tier{tier}_*.example.json"))
        assert files, f"planb tier {tier} config missing"
        cfg = json.loads(files[0].read_text(encoding="utf-8"))
        assert cfg.get("verification", {}).get("skip") is True
    readme = (ROOT / "rnaseq" / "pipeline" / "README.md").read_text(encoding="utf-8")
    assert "category_standard" in readme
    assert "annotation_only" in readme and "denovo_shallow" in readme and "internal_panel" in readme


def test_no_oversized_files_committed():
    limit = 8 * 1024 * 1024
    oversized = []
    for path in ROOT.rglob("*"):
        if path.is_file() and ".git" not in path.parts and path.stat().st_size > limit:
            oversized.append(str(path.relative_to(ROOT)))
    assert oversized == []
