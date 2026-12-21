#!/usr/bin/env python3
"""Literature parameter DB + assumption registry builder for the 300 L twin.

Reads repo assets read-only (reference-library registry.sqlite, dryalex works DB,
pangasius hazard DB, evidence JSON, control specs, prior 125-point sweep
results) and records curated public-literature values (DOI/URL). Every parameter
has value, unit, conditions, source, confidence, plausible range and class.
Parameters that cannot be sourced from literature are registered as explicit
assumptions with rationale and a plausible range.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
INPUTS = BASE / "inputs"
RESULTS = BASE / "results"
RESULTS.mkdir(parents=True, exist_ok=True)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def collect_repo_sources() -> Dict[str, Any]:
    reg_path = ROOT / "knowledge" / "reference-library" / "registry.sqlite"
    reg_con = sqlite3.connect(f"file:{reg_path}?mode=ro", uri=True)
    reg_total = reg_con.execute("select count(*) from ref_records").fetchone()[0]
    reg_hits: Dict[str, List[Dict[str, Any]]] = {}
    for kw in ["cultivated", "bioreactor", "serum-free", "satellite cell", "growth factor", "perfusion", "techno-economic"]:
        rows = reg_con.execute(
            "select title, doi, year from ref_records where lower(title) like ? limit 6", (f"%{kw}%",)
        ).fetchall()
        reg_hits[kw] = [{"title": r[0], "doi": r[1], "year": r[2]} for r in rows]
    reg_con.close()

    dx_path = ROOT / "shared-services" / "dryalex" / "store" / "dryalex.db"
    dx_con = sqlite3.connect(f"file:{dx_path}?mode=ro", uri=True)
    dx_works = dx_con.execute("select count(*) from works").fetchone()[0]
    dx_cit = dx_con.execute("select count(*) from citations").fetchone()[0]
    dx_hits: Dict[str, List[Dict[str, Any]]] = {}
    for kw in ["cultivated meat", "bovine", "satellite cell", "bioreactor", "oxygen transfer"]:
        rows = dx_con.execute(
            "select title, doi, publication_year from works where lower(title) like ? limit 5", (f"%{kw}%",)
        ).fetchall()
        dx_hits[kw] = [{"title": r[0], "doi": r[1], "year": r[2]} for r in rows]
    dx_con.close()

    pang_path = ROOT / "evidence" / "pangasius_prisma_hazard_db.sqlite"
    pan_con = sqlite3.connect(f"file:{pang_path}?mode=ro", uri=True)
    pan_total = pan_con.execute("select count(*) from identified_records").fetchone()[0]
    pan_core = pan_con.execute("select count(*) from core_studies_42").fetchone()[0]
    pan_kw = 0
    for kw in ["bioreactor", "kla", "oxygen transfer", "perfusion", "cultivated meat"]:
        n = pan_con.execute(
            "select count(*) from identified_records where lower(title) like ? or lower(coalesce(abstract,'')) like ?",
            (f"%{kw}%", f"%{kw}%"),
        ).fetchone()[0]
        pan_kw += n
    pan_con.close()

    evidence_files = sorted((INPUTS).glob("EXP-*.json"))
    evidence_summary = []
    for p in evidence_files:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            evidence_summary.append({
                "file": p.name,
                "id": d.get("id"),
                "grade": d.get("grade"),
                "sha256": sha256_file(p),
            })
        except Exception:
            continue

    spec_files = sorted(INPUTS.glob("*_spec.json")) + sorted(INPUTS.glob("*papers*.json"))
    specs = [{"file": p.name, "sha256": sha256_file(p)} for p in spec_files]

    sweep = json.loads((INPUTS / "scaleup_sweep_125_cpu.json").read_text(encoding="utf-8"))
    media = json.loads((INPUTS / "media_cost_scenarios.json").read_text(encoding="utf-8"))

    return {
        "reference_library": {
            "path": "knowledge/reference-library/registry.sqlite",
            "total_records": reg_total,
            "keyword_hits": reg_hits,
        },
        "dryalex": {
            "path": "shared-services/dryalex/store/dryalex.db",
            "works": dx_works,
            "citations": dx_cit,
            "keyword_hits": dx_hits,
        },
        "pangasius_db": {
            "path": "evidence/pangasius_prisma_hazard_db.sqlite",
            "identified_records": pan_total,
            "core_studies": pan_core,
            "bioreactor_process_keyword_hits": pan_kw,
            "used_for_parameters": False,
            "reason": "fish/contaminant hazard PRISMA database; no 300 L cell-culture process parameters found",
        },
        "repo_evidence": evidence_summary,
        "repo_specs": specs,
        "prior_125pt_scaleup_sweep": {
            "grid": sweep.get("grid"),
            "optimal_point": sweep.get("optimal_point"),
            "operational_window": sweep.get("operational_window"),
            "sensitivity_analysis": sweep.get("sensitivity_analysis"),
            "total_points": sweep.get("total_points_evaluated"),
        },
        "prior_media_cost_scenarios": {
            "optimal_candidate": media.get("optimal_candidate"),
            "baseline": media.get("baseline"),
        },
    }


def collect_public_sources() -> List[Dict[str, Any]]:
    return [
        {
            "id": "stout2022",
            "citation": "Stout et al. 2022, Communications Biology",
            "doi": "10.1038/s42003-022-03423-8",
            "url": "https://www.nature.com/articles/s42003-022-03423-8",
            "used_for": "Beefy-9 serum-free medium, bSC average doubling time 39 h",
        },
        {
            "id": "stout2023",
            "citation": "Stout et al. 2023, Biomaterials 296:122092",
            "doi": "10.1016/j.biomaterials.2023.122092",
            "url": "https://doi.org/10.1016/j.biomaterials.2023.122092",
            "used_for": "Beefy-R medium, bSC average doubling time 26.6 h",
        },
        {
            "id": "gimenez2013",
            "citation": "Gimenez, Simonet, Malphettes 2013, BMC Proceedings 7(Suppl 6):P49",
            "doi": "10.1186/1753-6561-7-S6-P49",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC3980389",
            "used_for": "80 L STR kLa correlation kLa[s^-1]=5.53e-2*(P/V)^0.72*Vs^0.77; OTF scale-up strategy",
        },
        {
            "id": "sartorius2013",
            "citation": "Design space definition for a stirred single-use bioreactor family from 50 to 2000 L, BMC Proceedings 2013",
            "doi": "10.1186/1753-6561-7-S6-P55",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC3980816",
            "used_for": "mammalian cell STR design space: tip speed <2 m/s, kLa>7 h^-1 (pure O2), t_mix<60 s, P/V 10-250 W/m3",
        },
        {
            "id": "pasitka2024",
            "citation": "Pasitka-type continuous TFF cultivated meat, Nature Food 2024",
            "doi": "10.1038/s43016-024-01022-w",
            "url": "https://www.nature.com/articles/s43016-024-01022-w",
            "used_for": "perfusion density up to 130e6 cells/mL, medium $0.63/L, 43% w/v biomass, >20 days harvest",
        },
        {
            "id": "negulescu2023",
            "citation": "Negulescu et al. 2023, Biotechnology and Bioengineering (TEA bioreactor scale)",
            "doi": "10.1002/bit.28324",
            "url": "https://onlinelibrary.wiley.com/doi/10.1002/bit.28324",
            "used_for": "TEA medium cost range $377/L base to $0.24/L best case; high cell density 2e8 cells/mL best case",
        },
        {
            "id": "frontiers2026",
            "citation": "Decoding cultured meat manufacturing: full process model, Frontiers in Nutrition 2026",
            "doi": "10.3389/fnut.2026.1844185",
            "url": "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full",
            "used_for": "max cell density 5e7 cells/mL; 20 h average doubling; 37 C; 50-90% media recycling; cooling demand linked to P/V; 2,000 L seed train",
        },
        {
            "id": "qo2_pmc2011",
            "citation": "Applications of off-gas mass spectrometry in fed-batch mammalian cell culture (PMC7007916)",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC7007916",
            "used_for": "specific qO2 2-20 pmol/cell/day in bioreactors",
        },
        {
            "id": "qo2_pubmed2011",
            "citation": "Estimating cell specific oxygen uptake and CO2 production rates in perfusion culture (PubMed 21626724)",
            "url": "https://pubmed.ncbi.nlm.nih.gov/21626724",
            "used_for": "qO2 5.14-5.77 pmol/cell/day, qCO2 5.31-6.36 pmol/cell/day, RQ 0.98-1.14",
        },
        {
            "id": "musc_bioreactor_2023",
            "citation": "Expansion of bovine skeletal muscle stem cells from spinner flasks to benchtop stirred-tank bioreactors up to 38 days (PMC10442166)",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC10442166",
            "used_for": "bovine MuSC monolayer doubling ~2.2 days; long-term bioreactor maintenance",
        },
        {
            "id": "brorens2025",
            "citation": "Brorens et al. 2026, Biotechnology and Bioengineering (Monte Carlo timescale scale-up)",
            "doi": "10.1002/bit.70308",
            "url": "https://analyticalsciencejournals.onlinelibrary.wiley.com/doi/10.1002/bit.70308",
            "used_for": "mixing/oxygen transfer primary limitations; shear protectant (Pluronic F-68) expands design space",
        },
        {
            "id": "wang2026",
            "citation": "Wang et al. 2026, Bioresource Technology (CFD Kolmogorov scaling review)",
            "url": "repo:papers/cultivated_meat/CULTIVATED_MEAT_SCALEUP_5PAPERS.json",
            "used_for": "Kolmogorov eddy criterion, kLa/multiphase oxygen transfer",
        },
        {
            "id": "bodiou2025",
            "citation": "Bodiou et al. 2025, Biochemical Engineering Journal (bead-to-bead transfer)",
            "url": "repo:papers/cultivated_meat/CULTIVATED_MEAT_SCALEUP_5PAPERS.json",
            "used_for": "confluence window 15,000-25,000 cells/cm2, carrier area up to 80 cm2/mL, ~10x expansion",
        },
    ]


def build_parameters(repo_src: Dict[str, Any]) -> List[Dict[str, Any]]:
    params: List[Dict[str, Any]] = []

    def add(
        pid: str,
        category: str,
        name: str,
        value: Any,
        unit: str,
        range_: Any,
        conditions: str,
        source: str,
        source_ref: str,
        source_type: str,
        evidence_class: str,
        confidence: str,
        used_by: List[str],
        notes: str = "",
    ) -> None:
        params.append({
            "id": pid,
            "category": category,
            "name": name,
            "value": value,
            "unit": unit,
            "plausible_range": range_,
            "conditions": conditions,
            "source": source,
            "source_ref": source_ref,
            "source_type": source_type,
            "evidence_class": evidence_class,
            "confidence": confidence,
            "used_by": used_by,
            "notes": notes,
        })

    # ---------------- Growth and metabolism ----------------
    add("dbl_beefy_r", "growth_metabolism", "Beefy-R bSC doubling time", 26.6, "h", [20.5, 53.0],
        "bSC, Beefy-R serum-free, 37 C, pH 7.2", "Stout et al. 2023 Biomaterials abstract; repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01",
        "doi:10.1016/j.biomaterials.2023.122092", "repo_literature", "literature_measured", "high", ["twin_300l", "scenarios"],
        "Baseline growth parameter; repo evidence repeats 26.6 h")
    add("mu_max_beefy_r", "growth_metabolism", "Maximum specific growth rate (Beefy-R)", round(__import__("math").log(2.0) / 26.6, 6), "h^-1", [0.0131, 0.0338],
        "derived mu=ln2/td, 37 C, pH 7.2", "derived from Stout 2023 doubling 26.6 h", "derived", "repo_literature", "literature_derived", "high", ["twin_300l"])
    add("dbl_beefy_9", "growth_metabolism", "Beefy-9 bSC doubling time", 39.0, "h", [35.0, 41.0],
        "bSC, Beefy-9 serum-free", "Stout et al. 2022 Communications Biology; repo evidence", "doi:10.1038/s42003-022-03423-8",
        "public_literature", "literature_measured", "high", ["parameter_db"])
    add("dbl_autocrine", "growth_metabolism", "Autocrine-stout-2024 doubling time", 22.0, "h", [18.0, 26.0],
        "bSC, autocrine FGF2/Ras medium", "repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "evidence/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "literature_derived", "medium", ["scenarios"])
    add("dbl_beefy_eco", "growth_metabolism", "Beefy-Eco candidate doubling time", 20.5, "h", [16.0, 26.6],
        "bSC, low-cost plant hydrolysate + small-molecule mitogens", "repo evidence FORMULATIONS drylab_beefy_eco", "evidence/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "model_assumption", "low", ["scenarios"], "Internal candidate formulation; not wet-lab validated")
    add("dbl_fbs", "growth_metabolism", "20% FBS standard doubling time", 15.0, "h", [12.0, 20.0],
        "bSC, 20% FBS", "repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "evidence/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "literature_derived", "medium", ["scenarios"])
    add("dbl_musc_monolayer", "growth_metabolism", "Bovine MuSC monolayer doubling time", 52.8, "h", [40.0, 60.0],
        "bovine MuSC, low-serum 2D monolayer", "PMC10442166", "https://pmc.ncbi.nlm.nih.gov/articles/PMC10442166",
        "public_literature", "literature_measured", "medium", ["parameter_db"])
    add("kd_h1", "growth_metabolism", "Natural cell death rate", 0.0015, "h^-1", [0.0005, 0.005],
        "mammalian culture baseline", "drylab_bioreactor_digital_twin.py BioreactorConfig default (uncalibrated example)",
        "shared-services/libs/drylab_bioreactor_digital_twin.py", "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("ks_glucose", "growth_metabolism", "Glucose half-saturation constant", 0.5, "g/L", [0.1, 1.0],
        "bSC Monod glucose uptake", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("ko_oxygen", "growth_metabolism", "Oxygen half-saturation constant", 0.05, "mmol/L", [0.01, 0.1],
        "mammalian culture", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("kl_lactate", "growth_metabolism", "Lactate inhibition constant", 3.5, "g/L", [2.0, 5.0],
        "mammalian culture", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("ka_ammonia", "growth_metabolism", "Ammonia inhibition constant", 0.25, "g/L", [0.1, 0.5],
        "mammalian culture", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("y_xs_cells_g", "growth_metabolism", "Cell yield on glucose", 2.0e9, "cells/g glucose", [5.0e8, 3.0e9],
        "adherent bSC microcarrier growth; corrected unit convention (cells/L)", "assumption derived from cell dry weight (0.3-0.5 ng/cell) and 0.2-0.5 g/g biomass yield; legacy base value 2.5e8", "assumption:GROW-01",
        "assumption", "model_assumption", "low", ["twin_300l"], "Major assumption affecting glucose demand and lactate; legacy value 2.5e8 differs 8x")
    add("y_ls_lactate_g", "growth_metabolism", "Lactate yield on glucose", 0.80, "g/g", [0.40, 1.00],
        "glycolytic metabolism; stoichiometric maximum 1.0 g/g (2 lactate/glucose)", "assumption:GROW-02; corrects legacy 1.25 g/g which exceeds stoichiometry", "assumption:GROW-02",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("y_as_ammonia_g", "growth_metabolism", "Ammonia yield on glucose", 0.025, "g/g", [0.015, 0.05],
        "glutaminolysis proxy", "assumption:GROW-03 (legacy base 0.035)", "assumption:GROW-03",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("aa_per_glucose", "growth_metabolism", "Lumped amino-acid consumption per glucose", 0.10, "g AA/g glucose", [0.05, 0.20],
        "lumped biomass nitrogen demand", "assumption derived from biomass composition (0.4-0.5 g AA/g biomass) and Yxs",
        "assumption:AA-01", "assumption", "model_assumption", "low", ["twin_300l"])
    add("qo2", "growth_metabolism", "Specific oxygen uptake rate (literature baseline)", 5.5, "pmol/cell/day", [2.0, 20.0],
        "mammalian perfusion culture, 37 C, pH ~6.8-7.0", "PubMed 21626724 (5.14-5.77 pmol/cell/day); PMC7007916 (2-20 range)",
        "https://pubmed.ncbi.nlm.nih.gov/21626724", "public_literature", "literature_measured", "medium", ["twin_300l"],
        "Converted to model units 6.366e-17 mol/cell/s; 32x higher than legacy base-twin 2e-18")
    add("qo2_legacy_model", "growth_metabolism", "Legacy base-twin qO2", 2.0e-18, "mol/cell/s", [1.0e-18, 1.0e-17],
        "original 50L/surrogate calibration", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "medium", ["validation_legacy_cross_scale"],
        "0.173 pmol/cell/day, below literature 2-20 pmol/cell/day; kept only for legacy cross-scale check")
    add("rq", "growth_metabolism", "Respiratory quotient", 1.0, "mol CO2/mol O2", [0.85, 1.2],
        "mammalian cell culture, lactate production phase ~1.0", "PubMed 21626724 (RQ 0.98-1.14); PMC7007916",
        "https://pubmed.ncbi.nlm.nih.gov/21626724", "public_literature", "literature_measured", "medium", ["twin_300l"])
    add("fusion_index_baseline", "growth_metabolism", "Fusion index Beefy-R (quality marker)", 0.48, "-", [0.32, 0.55],
        "bSC myotube fusion", "EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "inputs/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "literature_derived", "medium", ["scenarios"])

    # ---------------- pH ----------------
    add("ph_setpoint", "ph_control", "pH setpoint", 7.2, "pH", [7.0, 7.4],
        "mammalian cell culture SOP", "ph_extended_twin / 50L SOP 7.15-7.25", "inputs/ph_extension_scenarios.json",
        "repo_spec_model", "design_target", "medium", ["twin_300l", "scenarios"])
    add("ph_deadband", "ph_control", "pH base-feed deadband", 0.02, "pH", [0.01, 0.05],
        "pH controller hysteresis", "previous pH-extended model (business_plan_gaps_20261217)", "scripts/ph_extended_twin.py",
        "repo_spec_model", "design_target", "medium", ["twin_300l"])
    add("ph_sop_low", "ph_control", "pH lower SOP limit", 7.15, "pH", [7.10, 7.20],
        "bioreactor control range", "business_plan_gaps_20261217 SOP check", "experiments/business_plan_gaps_20261217/results/ph_extension_scenarios.json",
        "repo_evidence", "design_target", "medium", ["validation"])
    add("ph_sop_high", "ph_control", "pH upper SOP limit", 7.25, "pH", [7.20, 7.30],
        "bioreactor control range", "business_plan_gaps_20261217 SOP check", "experiments/business_plan_gaps_20261217/results/ph_extension_scenarios.json",
        "repo_evidence", "design_target", "medium", ["validation"])
    add("acid_gain", "ph_control", "pH drop per lactate produced", 0.15, "pH/(g/L)", [0.05, 0.50],
        "lactate acidification in bicarbonate-buffered medium (~0.3-0.5 pH per few g/L lactate)", "assumption:PH-01; replaces legacy 7.0 pH/(g/L) fitted to unit-inconsistent substrate consumption", "assumption:PH-01",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("base_gain", "ph_control", "Base pump pH correction rate (full pump)", 0.20, "pH/h", [0.05, 0.50],
        "deadband base feed; must exceed max lactate acidification rate", "assumption:PH-02; legacy 0.03 pH/h could not counter corrected lactate flux", "assumption:PH-02",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("ph_sigma", "ph_control", "pH growth-factor width", 0.65, "pH", [0.3, 1.0],
        "growth optimum 7.2", "pH-extended model assumption", "experiments/business_plan_gaps_20261217/scripts/ph_extended_twin.py",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("ph_growth_optimum", "ph_control", "pH growth optimum", 7.2, "pH", [7.0, 7.4],
        "mammalian cells", "bioreactor control standard", "control/bioreactor_digital_twin_spec.json",
        "repo_spec_model", "design_target", "medium", ["twin_300l"])

    # ---------------- O2 / CO2 ----------------
    add("do_star_air", "oxygen_co2", "DO solubility at 37 C, air", 0.22, "mmol/L", [0.18, 0.25],
        "37 C, 1 atm air, medium salinity 9 g/L", "drylab_bioreactor_digital_twin.py default; Henry law", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "literature_derived", "medium", ["twin_300l"])
    add("o2_gas_fraction", "oxygen_co2", "Sparge gas O2 fraction (pure O2)", 1.0, "-", [0.21, 1.0],
        "design space assumes pure O2 supply at high density", "Sartorius 2013 BMC Proc (kLa>7 h^-1, pure O2 assumed)",
        "doi:10.1186/1753-6561-7-S6-P55", "public_literature", "design_target", "medium", ["twin_300l"])
    add("kla_design_min", "oxygen_co2", "Minimum kLa design target", 7.0, "h^-1", [7.0, 20.0],
        "mammalian STR, pure O2", "Sartorius 2013 BMC Proc design space", "doi:10.1186/1753-6561-7-S6-P55",
        "public_literature", "design_target", "high", ["validation"])
    add("kla_floor", "oxygen_co2", "kLa floor used in twin", 8.0, "h^-1", [5.0, 15.0],
        "minimum effective oxygen transfer", "base twin floor", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "design_target", "low", ["twin_300l"])
    add("membrane_ox_q_vvd", "oxygen_co2", "External membrane oxygenator recirculation", 8.0, "VVD", [4.0, 12.0],
        "ATF loop oxygenation", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("membrane_ox_do_mg_l", "oxygen_co2", "Membrane oxygenator outlet DO", 38.0, "mg/L", [30.0, 45.0],
        "oxygenator loop", "drylab_bioreactor_digital_twin.py default", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "low", ["twin_300l"])
    add("co2_kla_ratio", "oxygen_co2", "kLa(CO2)/kLa(O2) ratio", 0.9, "-", [0.7, 1.2],
        "CO2 stripping assumption", "assumption:CO2-01", "assumption:CO2-01",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("co2_star", "oxygen_co2", "Dissolved CO2 at gas equilibrium", 0.02, "mmol/L", [0.01, 0.05],
        "air/pure O2 sparge, low gas pCO2", "assumption:CO2-02", "assumption:CO2-02",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("co2_inhib", "oxygen_co2", "pCO2 growth inhibition midpoint", 5.0, "mmol/L", [2.5, 10.0],
        "~150 mmHg pCO2 (Henry 0.03 mM/mmHg)", "assumption:CO2-03", "assumption:CO2-03",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("min_do_target", "oxygen_co2", "Minimum DO design target", 20.0, "% air saturation", [10.0, 40.0],
        "mammalian culture acceptance", "control/fbs_fedbatch_bioreactor_twin_spec.json acceptance_criteria",
        "inputs/fbs_fedbatch_bioreactor_twin_spec.json", "repo_spec_model", "design_target", "medium", ["validation"])

    # ---------------- Mass transfer / mixing / shear ----------------
    add("kla_corr_coeff", "mass_transfer_mixing_shear", "kLa correlation coefficient C", 5.53e-2, "s^-1 form", [4.0e-2, 7.0e-2],
        "80 L STR, elephant ear impellers, chemically defined medium", "Gimenez 2013 BMC Proc (80 L: kLa[s^-1]=5.53e-2*(P/V)^0.72*Vs^0.77)",
        "doi:10.1186/1753-6561-7-S6-P49", "public_literature", "literature_measured", "medium", ["twin_300l"],
        "correlation measured at 80 L; extrapolated to 300 L")
    add("kla_corr_alpha", "mass_transfer_mixing_shear", "kLa P/V exponent alpha", 0.72, "-", [0.28, 0.77],
        "80 L STR; 2 L=0.28, 10 L=0.55", "Gimenez 2013 BMC Proc", "doi:10.1186/1753-6561-7-S6-P49",
        "public_literature", "literature_measured", "medium", ["twin_300l"])
    add("kla_corr_beta", "mass_transfer_mixing_shear", "kLa superficial velocity exponent beta", 0.77, "-", [0.59, 0.77],
        "80 L STR; 2 L=0.59, 10 L=0.67", "Gimenez 2013 BMC Proc", "doi:10.1186/1753-6561-7-S6-P49",
        "public_literature", "literature_measured", "medium", ["twin_300l"])
    add("working_volume", "mass_transfer_mixing_shear", "300 L train working volume", 300.0, "L", [250.0, 300.0],
        "production/seed bioreactor scale", "user directive 300 L; control scaled from 50L/1000L specs",
        "control/bioreactor_digital_twin_spec.json", "repo_spec_model", "design_target", "high", ["twin_300l", "scenarios"])
    add("vessel_volume", "mass_transfer_mixing_shear", "Vessel volume (300 L working)", 350.0, "L", [340.0, 400.0],
        "working/vessel ratio ~0.86", "assumption:GEOM-01 (fill 80-90% typical)",
        "assumption:GEOM-01", "assumption", "model_assumption", "medium", ["twin_300l"])
    add("aspect_ratio", "mass_transfer_mixing_shear", "Tank height/diameter ratio", 2.0, "-", [1.5, 2.5],
        "stirred tank", "assumption:GEOM-02 typical STR", "assumption:GEOM-02",
        "assumption", "model_assumption", "medium", ["twin_300l"])
    add("impeller_d_ratio", "mass_transfer_mixing_shear", "Impeller/tank diameter ratio", 1.0 / 3.0, "-", [0.25, 0.40],
        "elephant ear low-shear axial impeller", "assumption:GEOM-03", "assumption:GEOM-03",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("impeller_power_number", "mass_transfer_mixing_shear", "Impeller power number Np", 0.5, "-", [0.3, 1.0],
        "axial elephant-ear type impeller", "assumption:GEOM-04 (axial impellers typically 0.3-0.6)",
        "assumption:GEOM-04", "assumption", "model_assumption", "low", ["twin_300l"])
    add("mixing_number", "mass_transfer_mixing_shear", "Mixing number N*t_mix", 30.0, "-", [20.0, 60.0],
        "turbulent STR, decolourization mixing time", "assumption:MIX-01 standard STR range 20-60",
        "assumption:MIX-01", "assumption", "model_assumption", "medium", ["twin_300l"])
    add("gas_flow_vvm", "mass_transfer_mixing_shear", "Sparge gas flow rate", 0.08, "vvm", [0.02, 0.15],
        "300 L STR; Sartorius characterization at 0.1 vvm", "Sartorius 2013; assumption for 300 L",
        "doi:10.1186/1753-6561-7-S6-P55", "public_literature", "design_target", "medium", ["twin_300l"])
    add("power_density_baseline", "mass_transfer_mixing_shear", "Baseline agitation P/V", 15.0, "W/m3", [10.0, 35.0],
        "low-shear elephant ear STR design window", "Sartorius 2013 design space P/V 10-250 W/m3; pilot spec max 35 W/m3",
        "doi:10.1186/1753-6561-7-S6-P55", "public_literature", "design_target", "medium", ["twin_300l", "scenarios"],
        "Lower bound 10 W/m3 from design-space minimum; 15 chosen so tip speed <2 m/s")
    add("pv_design_min", "mass_transfer_mixing_shear", "P/V design lower bound", 10.0, "W/m3", [5.0, 15.0],
        "mammalian STR design space", "Sartorius 2013", "doi:10.1186/1753-6561-7-S6-P55",
        "public_literature", "design_target", "medium", ["validation"])
    add("pv_design_max", "mass_transfer_mixing_shear", "P/V design upper bound", 250.0, "W/m3", [100.0, 300.0],
        "mammalian STR design space", "Sartorius 2013", "doi:10.1186/1753-6561-7-S6-P55",
        "public_literature", "design_target", "medium", ["validation"])
    add("tip_speed_max", "mass_transfer_mixing_shear", "Tip speed design maximum", 2.0, "m/s", [1.5, 2.5],
        "moderate shear design space", "Sartorius 2013", "doi:10.1186/1753-6561-7-S6-P55",
        "public_literature", "design_target", "high", ["validation"])
    add("mixing_time_max", "mass_transfer_mixing_shear", "Mixing time design maximum", 60.0, "s", [30.0, 120.0],
        "homogeneity design space", "Sartorius 2013", "doi:10.1186/1753-6561-7-S6-P55",
        "public_literature", "design_target", "high", ["validation"])
    add("kolmogorov_target", "mass_transfer_mixing_shear", "Kolmogorov eddy target", 300.0, "µm", [200.0, 300.0],
        "pilot blueprint target (carrier 150-200 um)", "control/cultivated_meat_pilot_spec.json",
        "inputs/cultivated_meat_pilot_spec.json", "repo_spec_model", "design_target", "medium", ["validation"],
        "Strict target implies P/V <= ~0.12 W/m3; conflicts with mixing/aeration; resolved by macroporous carrier shielding criterion")
    add("kinematic_viscosity", "mass_transfer_mixing_shear", "Kinematic viscosity of medium", 1.0e-6, "m2/s", [0.7e-6, 1.3e-6],
        "37 C aqueous medium", "assumption:FLUID-01 (water at 37 C ~0.7e-6)",
        "assumption:FLUID-01", "assumption", "model_assumption", "medium", ["twin_300l"])
    add("density_kg_m3", "mass_transfer_mixing_shear", "Medium density", 1000.0, "kg/m3", [990.0, 1030.0],
        "37 C aqueous medium", "assumption:FLUID-02", "assumption:FLUID-02",
        "assumption", "model_assumption", "medium", ["twin_300l"])
    add("carrier_diameter", "mass_transfer_mixing_shear", "Microcarrier diameter", [150.0, 200.0], "µm", [150.0, 200.0],
        "macroporous gelatin microcarrier", "control/cultivated_meat_pilot_spec.json; scaffold library",
        "inputs/cultivated_meat_pilot_spec.json", "repo_spec_model", "design_target", "medium", ["validation"])
    add("carrier_shield", "mass_transfer_mixing_shear", "Macroporous shear shielding factor", 0.85, "-", [0.70, 0.95],
        "macroporous microcarrier", "drylab_bioreactor_digital_twin.py SCAFFOLD_LIBRARY", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "medium", ["twin_300l"])
    add("critical_shear", "mass_transfer_mixing_shear", "Carrier critical shear stress", 1.5, "Pa", [0.8, 2.5],
        "macroporous microcarrier", "drylab_bioreactor_digital_twin.py SCAFFOLD_LIBRARY", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "medium", ["twin_300l"])
    add("scaffold_loading", "mass_transfer_mixing_shear", "Microcarrier loading", 12.0, "g/L", [5.0, 25.0],
        "macroporous carrier 12,000 cm2/g", "drylab_bioreactor_digital_twin.py default; 125-pt sweep range",
        "shared-services/libs/drylab_bioreactor_digital_twin.py", "repo_spec_model", "design_target", "medium", ["twin_300l", "sweep"])
    add("carrier_ssa", "mass_transfer_mixing_shear", "Carrier specific surface area", 12000.0, "cm2/g", [8000.0, 16000.0],
        "macroporous microcarrier", "drylab_bioreactor_digital_twin.py SCAFFOLD_LIBRARY", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "medium", ["twin_300l"])
    add("cell_capacity", "mass_transfer_mixing_shear", "Cell capacity per carrier area", 250000.0, "cells/cm2", [150000.0, 300000.0],
        "macroporous carrier confluence", "drylab_bioreactor_digital_twin.py SCAFFOLD_LIBRARY", "shared-services/libs/drylab_bioreactor_digital_twin.py",
        "repo_spec_model", "model_assumption", "medium", ["twin_300l"])

    # ---------------- Heat transfer ----------------
    add("cp_water", "heat_transfer", "Medium specific heat", 4180.0, "J/kg/K", [3800.0, 4200.0],
        "aqueous medium ~ water", "assumption:HEAT-01", "assumption:HEAT-01",
        "assumption", "model_assumption", "medium", ["twin_300l"])
    add("jacket_U", "heat_transfer", "Jacket overall heat transfer coefficient", 500.0, "W/m2/K", [300.0, 800.0],
        "stainless steel jacket, water coolant", "assumption:HEAT-02 typical mammalian bioreactor jacket",
        "assumption:HEAT-02", "assumption", "model_assumption", "low", ["twin_300l"])
    add("coolant_temp", "heat_transfer", "Coolant temperature", 25.0, "C", [15.0, 30.0],
        "chilled water loop", "assumption:HEAT-03", "assumption:HEAT-03",
        "assumption", "model_assumption", "medium", ["twin_300l"])
    add("heat_per_mol_o2", "heat_transfer", "Metabolic heat per mol O2 consumed", 460000.0, "J/mol", [420000.0, 480000.0],
        "aerobic respiration enthalpy", "literature thermodynamic value ~460 kJ/mol O2 (assumption:HEAT-04)",
        "assumption:HEAT-04", "assumption", "model_assumption", "medium", ["twin_300l"])
    add("temperature", "heat_transfer", "Culture temperature", 37.0, "C", [37.0, 37.0],
        "mammalian cell culture standard", "Frontiers 2026 process model Table; bioreactor specs",
        "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full", "public_literature", "design_target", "high", ["twin_300l", "validation"])
    add("cooling_bottleneck_scale", "heat_transfer", "Cooling duty at large scale", 80.79, "kW", [30.0, 130.0],
        "20,000 L media preparation cooling; agitation heat scales with P/V", "Frontiers 2026 process model results (30.86-80.79 kW cooling)",
        "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full", "public_literature", "literature_model", "medium", ["validation"])

    # ---------------- Media supply / composition / cost ----------------
    add("media_cost_beefy_r", "media_supply_cost", "Beefy-R medium cost", 12.5, "USD/L", [8.0, 20.0],
        "serum-free Beefy-R", "repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "inputs/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "literature_derived", "medium", ["twin_300l", "scenarios"])
    add("media_cost_beefy_eco", "media_supply_cost", "Beefy-Eco candidate medium cost", 2.8, "USD/L", [2.0, 8.0],
        "candidate low-cost SFM", "repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "inputs/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "model_assumption", "low", ["scenarios"], "Internal candidate; not validated")
    add("media_cost_autocrine", "media_supply_cost", "Autocrine medium cost", 8.0, "USD/L", [5.0, 12.5],
        "autocrine FGF2/Ras medium", "repo evidence EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01", "inputs/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json",
        "repo_evidence", "literature_derived", "medium", ["scenarios"])
    add("media_cost_fbs", "media_supply_cost", "20% FBS medium cost", 120.0, "USD/L", [80.0, 377.0],
        "serum-containing medium; TEA base case $377/L", "repo evidence; Negulescu 2023 TEA",
        "inputs/EXP-CULTIVATED-MEAT-MEDIA-OPTIMIZATION-01.json", "repo_evidence", "literature_derived", "medium", ["scenarios"])
    add("media_cost_optimistic", "media_supply_cost", "Optimistic large-scale medium cost", 0.24, "USD/L", [0.24, 2.8],
        "TEA best case 20,000 L; Nature Food demo $0.63/L", "Negulescu 2023; Nature Food 2024",
        "https://www.nature.com/articles/s43016-024-01022-w", "public_literature", "literature_derived", "medium", ["validation"])
    add("media_cost_blend", "media_supply_cost", "Blended media cost from prior feature 4", 10.025, "USD/L", [8.0, 12.5],
        "35% autocrine + 20% component reduction", "business_plan_gaps_20261217 media_cost_scenarios.json",
        "inputs/media_cost_scenarios.json", "repo_evidence", "literature_derived", "medium", ["scenarios"])
    add("media_recycling", "media_supply_cost", "Media recycling ratio (literature range)", 0.50, "-", [0.50, 0.90],
        "TFF/perfusion recycling (literature explored 50-90%)", "Frontiers 2026; pilot spec media_recycling_ratio 0.50",
        "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full", "public_literature", "literature_derived", "medium", ["scenarios"],
        "Baseline uses 0% recycling (conservative); alternative/recycling potential recorded")
    add("perfusion_rate", "media_supply_cost", "Perfusion exchange rate", 1.5, "VVD", [0.5, 3.0],
        "ATF/TFF perfusion", "drylab_bioreactor_digital_twin.py default; 125-pt sweep range",
        "shared-services/libs/drylab_bioreactor_digital_twin.py", "repo_spec_model", "design_target", "medium", ["twin_300l", "scenarios"])
    add("feed_glucose", "media_supply_cost", "Perfusion feed glucose concentration", 4.5, "g/L", [2.0, 10.0],
        "standard high-glucose DMEM (4.5 g/L); concentrated feeds listed separately", "assumption:MEDIA-01; DMEM high glucose 4.5 g/L (legacy twin used 40 g/L)",
        "assumption:MEDIA-01", "public_literature", "literature_derived", "medium", ["twin_300l"])
    add("initial_glucose", "media_supply_cost", "Initial glucose", 4.5, "g/L", [1.0, 6.0],
        "batch medium start", "DMEM high-glucose standard 4.5 g/L (legacy 6.0)", "assumption:MEDIA-01",
        "public_literature", "literature_derived", "medium", ["twin_300l"])
    add("initial_aa", "media_supply_cost", "Initial lumped amino acids", 1.0, "g/L", [0.5, 2.0],
        "medium total free amino acid proxy", "assumption:MEDIA-02", "assumption:MEDIA-02",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("feed_aa", "media_supply_cost", "Feed lumped amino acids", 4.0, "g/L", [1.0, 8.0],
        "concentrated feed stream", "assumption:MEDIA-03", "assumption:MEDIA-03",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("fed_batch_feed_vvd", "media_supply_cost", "Fed-batch feed rate", 0.03, "V/day", [0.015, 0.10],
        "concentrated feed trigger glucose <2 g/L", "assumption:MEDIA-04; base twin 0.015 V/day",
        "assumption:MEDIA-04", "assumption", "model_assumption", "low", ["twin_300l"])
    add("fed_batch_feed_glucose", "media_supply_cost", "Fed-batch feed glucose concentration", 400.0, "g/L", [200.0, 500.0],
        "concentrated feed stream", "assumption:MEDIA-05", "assumption:MEDIA-05",
        "assumption", "model_assumption", "low", ["twin_300l"])
    add("media_recycle_cost_ratio", "media_supply_cost", "Effective media cost with 50% recycling", 6.25, "USD/L", [4.0, 12.5],
        "50% recycling of Beefy-R ($12.5/L)", "Frontiers 2026 recycling 50-90%; pilot spec 50%",
        "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full", "public_literature", "literature_derived", "low", ["sensitivity"],
        "Only permeate/recovered fraction cost credit; not used in baseline")

    # ---------------- Scale-up design targets / literature envelope ----------------
    add("target_cell_density_pilot", "scaleup_design", "Pilot target cell density", 8.0e7, "cells/mL", [1.0e7, 1.3e8],
        "ATF/TFF perfusion target", "control/cultivated_meat_pilot_spec.json; Nature Food 2024 (1.3e8)",
        "inputs/cultivated_meat_pilot_spec.json", "repo_spec_model", "design_target", "medium", ["validation"])
    add("max_cell_density_literature", "scaleup_design", "Literature max cell density", 5.0e7, "cells/mL", [3.5e7, 1.3e8],
        "mammalian culture high density", "Frontiers 2026 baseline 5e7; Nature Food 2024 1.3e8",
        "https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2026.1844185/full", "public_literature", "literature_derived", "medium", ["validation"])
    add("expansion_ratio_pilot", "scaleup_design", "Bead-to-bead expansion ratio", 10.0, "-", [8.0, 12.0],
        "microcarrier bead-to-bead", "Bodiou 2025; pilot spec", "inputs/cultivated_meat_pilot_spec.json",
        "repo_evidence", "literature_derived", "medium", ["validation"])
    add("footprint_reduction_target", "scaleup_design", "Perfusion footprint reduction target", 0.85, "-", [0.80, 0.90],
        "vs fed-batch benchmark", "pilot spec", "inputs/cultivated_meat_pilot_spec.json",
        "repo_spec_model", "design_target", "medium", ["validation"])
    add("media_cost_reduction_target", "scaleup_design", "Media cost reduction target", 0.35, "-", [0.15, 0.50],
        "vs conventional serum medium", "pilot spec", "inputs/cultivated_meat_pilot_spec.json",
        "repo_spec_model", "design_target", "medium", ["validation"])
    add("duration_baseline", "scaleup_design", "Baseline batch duration", 240.0, "h", [120.0, 336.0],
        "7-14 day perfusion production", "Nature Food 2024 >20 days; previous 50L used 240 h",
        "https://www.nature.com/articles/s43016-024-01022-w", "public_literature", "design_target", "medium", ["twin_300l", "scenarios"])
    add("initial_cell_density", "scaleup_design", "Seed cell density", 5.0e5, "cells/mL", [2.0e5, 1.0e7],
        "seed train to production transfer", "base twin 5e5; Frontiers transfer 1e7", "experiments/business_plan_gaps_20261217/scripts/ph_extended_twin.py",
        "repo_spec_model", "design_target", "medium", ["twin_300l"])

    # add legacy sweep findings as reference entries
    add("legacy_sweep_optimal_loading", "scaleup_design", "Prior 125-pt sweep optimal carrier loading", 25.0, "g/L", [5.0, 25.0],
        "50-1000L default twin, 120 h, base model", "digital_twin_gpu_20261217 scaleup sweep CPU",
        "inputs/scaleup_sweep_125_cpu.json", "repo_evidence", "literature_derived", "medium", ["validation"])
    add("legacy_sweep_optimal_perfusion", "scaleup_design", "Prior 125-pt sweep optimal perfusion", 3.0, "VVD", [0.5, 3.0],
        "50-1000L default twin, 120 h", "digital_twin_gpu_20261217 scaleup sweep CPU",
        "inputs/scaleup_sweep_125_cpu.json", "repo_evidence", "literature_derived", "medium", ["validation"])
    return params


def main() -> int:
    repo_src = collect_repo_sources()
    public_src = collect_public_sources()
    params = build_parameters(repo_src)
    by_id = {p["id"]: p for p in params}
    assumptions = [
        {
            "id": p["id"],
            "parameter": p["name"],
            "value": p["value"],
            "unit": p["unit"],
            "rationale": p["source"],
            "confidence": p["confidence"],
            "plausible_range": p["plausible_range"],
            "sensitivity": None,
            "sensitivity_note": "filled by run_300l_scenarios.py",
        }
        for p in params
        if p["source_type"] == "assumption" or p["evidence_class"] == "model_assumption"
    ]
    # Explicit high-impact assumption notes
    impact_notes = {
        "acid_gain": "Controls pH drift and how much base is required; calibrated only in a prior in-silico model.",
        "base_gain": "Controls base pump authority; pH remains within deadband for 0.01-0.05 pH/h.",
        "y_xs_cells_g": "Scales glucose demand and lactate/ammonia accumulation; not measured for bSC in 300 L.",
        "aa_per_glucose": "Lumped nutrient demand; no species-specific amino-acid uptake profile available in repo/public data.",
        "kla_corr_coeff": "Extrapolated from 80 L correlation to 300 L; sensitivity analysis includes +/-20% coefficient.",
        "jacket_U": "Heat transfer coefficient is a typical-range assumption; affects temperature control margin.",
        "qo2": "Literature-measured for CHO/mammalian cells, not bSC; primary oxygen/heat driver.",
        "mixing_number": "Affects mixing time estimate only; not coupled to growth in current model.",
    }
    for a in assumptions:
        if a["id"] in impact_notes:
            a["impact_note"] = impact_notes[a["id"]]

    counts: Dict[str, int] = {}
    for p in params:
        counts[p["evidence_class"]] = counts.get(p["evidence_class"], 0) + 1
    type_counts: Dict[str, int] = {}
    for p in params:
        type_counts[p["source_type"]] = type_counts.get(p["source_type"], 0) + 1
    lit_share = round(
        sum(v for k, v in type_counts.items() if k in ("repo_literature", "repo_evidence", "public_literature")) / len(params), 3
    )
    payload = {
        "schema": "literature_digital_twin.parameter_db.v1",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scope": "300 L cultivated-meat (bovine satellite cell) stirred-tank perfusion/fed-batch bioreactor",
        "parameter_count": len(params),
        "evidence_class_counts": counts,
        "source_type_counts": type_counts,
        "literature_sourced_share": lit_share,
        "assumption_count": len(assumptions),
        "sources": {"repo_assets": repo_src, "public_literature": public_src},
        "parameters": params,
    }
    (RESULTS / "parameter_db.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (RESULTS / "assumptions_registry.json").write_text(
        json.dumps({
            "schema": "literature_digital_twin.assumptions.v1",
            "generated_utc": payload["generated_utc"],
            "count": len(assumptions),
            "assumptions": assumptions,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({
        "parameter_count": len(params),
        "evidence_class_counts": counts,
        "source_type_counts": type_counts,
        "literature_sourced_share": lit_share,
        "assumption_count": len(assumptions),
        "registry_total": repo_src["reference_library"]["total_records"],
        "dryalex_works": repo_src["dryalex"]["works"],
        "pangasius_keyword_hits": repo_src["pangasius_db"]["bioreactor_process_keyword_hits"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
