"""shared-services/libs/virtual_cell/domains/organ_panel.py — Phase 4 Multi-Organ Panel.

PLAN-VCELL-PEPTIDE-REPLACEMENT-PIPELINE-20261021 §Phase 4 + 외부 레퍼런스 vcell_p0_p6.md §6.

Cross-doses one peptide perturbation into 5 normal-organ baseline contexts
(liver / heart / kidney / brain / intestine) through the Phase 1 bridge +
ManipulatorVI, and scores off-target toxicity endpoints per organ.

Hardening (WO-VCELL-L3L4-HARDEN-20261021)
-----------------------------------------
L4-1 **No vacuous pass.** The previous null was the genome-wide dispersion of
     the log2FC vector. In this model only the targeted receptor and its cascade
     move, so a non-stress target left the pathway values all-zero and the
     `sd <= 0` short-circuit reported ``z = 0, pass = True`` for every endpoint
     (measured: 20/20 endpoints "safe" for a plain IGF1R peptide). An endpoint
     with no signal is now ``status="uninformative"`` with
     ``pass_flag=None`` — absence of signal is not evidence of safety.

L4-2 **Permutation null.** ``_pathway_stats`` now uses a sign-flip
     randomization null over the pathway's own values instead of a
     genome-wide standard deviation. The old statistic measured *sparsity*
     (BAX/BBC3 hits produced z = 4.403 from two genes); the new one tests
     whether the pathway mean is distinguishable from zero.

L4-3 **ADME coupling.** ``score_organ``/``run_panel`` accept an `AdmeResult`
     plus the nominal dose, and dose each organ with
     ``C_eff = C_nominal · f_u · P_perm · exp(-k_total·t)``. Exposure is
     reported per row (`exposure_nm`, `exposure_model`) so a reader can tell
     whether a row was dosed at the nominal concentration or the effective one.
     Organ-specific uptake is NOT modelled — the exposure model is declared as
     a single plasma effective concentration.

L4-4 **Marker symbol.** Brain marker ``NEUN`` (not an HGNC symbol) -> ``RBFOX3``.

Additional L4 output: `panel_dose_sweep` + `therapeutic_window` derive a margin
(minimum organ-toxicity dose / efficacious dose). When either side is missing
the result is ``status="not_established"`` — a margin is never fabricated.

Honesty rules (AGENTS.md §9):
- v1 organ baselines are seeded synthetic vectors (origin="simulated").
  `organ_baseline_from_values()` accepts caller-supplied real means ONLY with a
  non-empty evidence_sha256, else fail-closed.
- No silent skips: every requested organ yields a scored row or a missing row
  with an explicit reason.
- Every z carries a sign-flip p-value; small gene sets are disclosed in the row
  note. Nothing here is a measured toxicity call.

Units: expression in log2(1+count) space (ManipulatorVI convention);
concentrations in nM (runner convention).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ..instruments.manipulator_vi import ManipulatorVirtualInstrument
from ..types import MolecularPerturbation, VirtualCellState
from .capability_registry import capability

PANEL_ORGANS: List[str] = ["liver", "heart", "kidney", "brain", "intestine"]

# Canonical marker genes per organ (identity) — documented textbook markers.
ORGAN_MARKERS: Dict[str, List[str]] = {
    "liver": ["ALB", "CYP3A4"],
    "heart": ["TNNT2", "MYL2"],
    "kidney": ["SLC34A1", "HAVCR1"],
    # L4-4: NEUN is not an HGNC symbol; RBFOX3 is the current official symbol
    # for the NeuN antigen.
    "brain": ["GFAP", "RBFOX3"],
    "intestine": ["VIL1", "MUC2"],
}

# Shared stress programs scored in every organ (documented gene sets).
STRESS_PROGRAMS: Dict[str, List[str]] = {
    "apoptosis": ["BAX", "CASP3", "BBC3"],
    "unfolded_protein_response": ["HSPA5", "DDIT3"],
    "oxidative_stress": ["NQO1", "HMOX1"],
}

# Organ-specific damage programs (documented markers).
ORGAN_DAMAGE_PROGRAMS: Dict[str, Dict[str, List[str]]] = {
    "liver": {"cholestasis_cyp_induction": ["CYP1A2", "ABCB11"]},
    "heart": {"calcium_handling": ["ATP2A2", "RYR2"]},
    "kidney": {"tubular_injury": ["HAVCR1", "LCN2"]},
    "brain": {"neuroinflammation": ["TNF", "IL6"]},
    "intestine": {"barrier_disruption": ["TJP1", "OCLN"]},
}

HOUSEKEEPING = ["ACTB", "GAPDH"]

#: Two-sided significance level for the endpoint call.
ALPHA = 0.05
#: Sign-flip randomization resamples (seeded → deterministic).
PERMUTATIONS = 2000
#: Minimum pathway members required for a non-degenerate sign-flip null.
MIN_PATHWAY_GENES = 2

#: Exposure models, disclosed per row.
EXPOSURE_NOMINAL = "nominal_dose"
EXPOSURE_ADME = "adme_effective_concentration"

#: Endpoint/row status vocabulary.
STATUS_TESTED = "tested"
STATUS_UNINFORMATIVE = "uninformative"
STATUS_SCORED = "scored"
STATUS_MISSING = "missing"

# vcell.db panel_scores.panel_type enum mapping (Phase 0 store contract).
# Endpoints are measured per organ, so every endpoint of an organ maps to that
# organ's toxicity type — no free-form panel_type strings reach the DB.
ORGAN_TOX_PANEL_TYPE: Dict[str, str] = {
    "liver": "hepatotoxicity",
    "heart": "cardiotoxicity",
    "kidney": "nephrotoxicity",
    "brain": "neurotoxicity",
    "intestine": "gi_toxicity",
}


def panel_gene_symbols() -> List[str]:
    """Union panel gene list (shared across organs → comparable). Deterministic order."""
    genes: List[str] = []
    for organ in PANEL_ORGANS:
        genes.extend(ORGAN_MARKERS[organ])
    for prog in STRESS_PROGRAMS.values():
        genes.extend(prog)
    for damage in ORGAN_DAMAGE_PROGRAMS.values():
        for prog in damage.values():
            genes.extend(prog)
    genes.extend(HOUSEKEEPING)
    seen: List[str] = []
    for g in genes:
        if g not in seen:
            seen.append(g)
    return seen


@dataclass
class OrganPanelRow:
    organ: str
    status: str  # "scored" | "missing"
    endpoint_scores: List[Dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    origin: str = "simulated"
    note: str = ""
    #: True only when at least one endpoint had a non-degenerate null.
    informative: bool = False
    #: Effective concentration actually dosed into this organ (nM), if known.
    exposure_nm: Optional[float] = None
    exposure_model: str = EXPOSURE_NOMINAL


def synthetic_organ_baseline(organ: str, seed: int = 42) -> Dict[str, float]:
    """Seeded synthetic log2 baseline for one organ (origin=simulated).

    Identity markers are expressed higher in their home organ; stress programs
    sit at a low basal level everywhere. Deterministic per (organ, seed).
    """
    if organ not in PANEL_ORGANS:
        raise ValueError(f"unknown organ {organ!r} (panel: {PANEL_ORGANS})")
    rng = np.random.default_rng(seed + PANEL_ORGANS.index(organ))
    genes = panel_gene_symbols()
    baseline: Dict[str, float] = {}
    for g in genes:
        level = 4.0 + rng.normal(0.0, 0.5)
        if g in ORGAN_MARKERS[organ]:
            level += 4.0
        if any(g in prog for prog in STRESS_PROGRAMS.values()):
            level = 2.0 + abs(rng.normal(0.0, 0.3))
        baseline[g] = float(max(0.0, level))
    return baseline


def organ_baseline_from_values(
    organ: str,
    gene_symbols: Sequence[str],
    mean_expression: Sequence[float],
    evidence_sha256: Optional[str] = None,
) -> Dict[str, float]:
    """Caller-supplied (e.g. CELLxGENE-derived) organ baseline.

    origin="real" ONLY with a non-empty evidence_sha256; otherwise fail-closed.
    """
    if organ not in PANEL_ORGANS:
        raise ValueError(f"unknown organ {organ!r} (panel: {PANEL_ORGANS})")
    if not evidence_sha256:
        raise ValueError(
            "real organ baselines require evidence_sha256 "
            "(unprovenanced values must not be tagged real)"
        )
    if len(gene_symbols) != len(mean_expression):
        raise ValueError("gene_symbols and mean_expression length mismatch")
    return {g: float(v) for g, v in zip(gene_symbols, mean_expression)}


def _pathway_stats(
    log2fc: Dict[str, float],
    pathway_genes: Sequence[str],
    rng: np.random.Generator,
    permutations: int = PERMUTATIONS,
) -> Dict[str, Any]:
    """Sign-flip randomization test for one pathway.

    H0: the pathway's mean log2FC is centred on zero. The null is generated by
    randomly flipping the sign of each member's value (a standard small-n
    randomization test); it does NOT use genome-wide dispersion, which in this
    model measures only how many genes were touched.

    Returns ``endpoint_status="uninformative"`` with ``pass_flag=None`` when the
    pathway carries no signal at all — an absent signal is never reported as
    "safe".
    """
    present = [g for g in pathway_genes if g in log2fc]
    if not present:
        return {"endpoint_status": STATUS_UNINFORMATIVE, "z_score": None, "p_value": None,
                    "pass_flag": None, "ci_low": None, "ci_high": None,
                    "effect_size": None,
                    "reason": "pathway genes absent from panel"}
    values = np.array([log2fc[g] for g in present], dtype=float)
    if values.size < MIN_PATHWAY_GENES:
        return {"endpoint_status": STATUS_UNINFORMATIVE, "z_score": None, "p_value": None,
                "pass_flag": None, "ci_low": None, "ci_high": None,
                "effect_size": None,
                "reason": f"pathway has {values.size} scored gene(s) < {MIN_PATHWAY_GENES}"}
    observed = float(values.mean())
    if not np.any(values != 0.0):
        return {"endpoint_status": STATUS_UNINFORMATIVE, "z_score": None, "p_value": None,
                "pass_flag": None, "ci_low": None, "ci_high": None,
                "effect_size": 0.0,
                "reason": "no differential signal in this pathway (not evidence of safety)"}
    signs = rng.choice(np.array([-1.0, 1.0]), size=(permutations, values.size))
    null_means = (signs * values).mean(axis=1)
    sd = float(np.std(null_means, ddof=1))
    if sd <= 0.0:
        return {"endpoint_status": STATUS_UNINFORMATIVE, "z_score": None, "p_value": None,
                "pass_flag": None, "ci_low": None, "ci_high": None,
                "effect_size": None,
                "reason": "degenerate sign-flip null (zero dispersion)"}
    z = observed / sd
    p_value = float((1 + np.sum(np.abs(null_means) >= abs(observed))) / (permutations + 1))
    # CI of the observed mean (normal approximation over pathway members). The
    # permutation null is centred on zero by construction, so it cannot supply a
    # CI for the estimate itself.
    sd_values = float(np.std(values, ddof=1))
    half_width = 1.96 * sd_values / float(np.sqrt(values.size))
    return {
        "endpoint_status": STATUS_TESTED,
        "z_score": float(z),
        "p_value": p_value,
        "pass_flag": bool(p_value > ALPHA),
        "effect_size": observed,
        "ci_low": observed - half_width,
        "ci_high": observed + half_width,
        "reason": "",
        "n_permutations": permutations,
        "spike": float(values[np.argmax(np.abs(values))]) if np.any(values != 0.0) else 0.0,
    }


def _exposure_fraction(
    adme: Optional[Any], dose_nm: Optional[float], time_h: float
) -> tuple[float, Optional[float], str]:
    """Returns (fraction of nominal dose reaching the cell, C_eff nM, model tag)."""
    if adme is None or dose_nm is None:
        return 1.0, (float(dose_nm) if dose_nm is not None else None), EXPOSURE_NOMINAL
    c_eff = float(adme.effective_concentration_nm(float(dose_nm), float(time_h)))
    if dose_nm <= 0.0:
        return 0.0, c_eff, EXPOSURE_ADME
    return max(0.0, min(1.0, c_eff / float(dose_nm))), c_eff, EXPOSURE_ADME


def score_organ(
    organ: str,
    perturbation: MolecularPerturbation,
    baseline: Dict[str, float],
    origin: str = "simulated",
    seed: int = 42,
    *,
    adme: Optional[Any] = None,
    dose_nm: Optional[float] = None,
    time_h: float = 0.0,
    permutations: int = PERMUTATIONS,
) -> OrganPanelRow:
    """Cross-doses one perturbation into one organ baseline via ManipulatorVI.

    When ``adme`` and ``dose_nm`` are supplied the perturbation is scaled by the
    ADME effective concentration before transduction (L4-3).
    """
    if organ not in PANEL_ORGANS:
        raise ValueError(f"unknown organ {organ!r}")
    fraction, exposure_nm, exposure_model = _exposure_fraction(adme, dose_nm, time_h)
    dosed = perturbation
    if fraction != 1.0:
        # Scale the nominal drive by the fraction that survives ADME. Occupancy
        # is a Hill function of the *effective* concentration, so scaling the
        # recorded dose keeps the bridge's occupancy consistent with exposure.
        dosed = replace(
            perturbation,
            dose_or_concentration=float(perturbation.dose_or_concentration) * fraction,
            receptor_occupancy=(
                None if perturbation.receptor_occupancy is None
                else float(perturbation.receptor_occupancy) * fraction
            ),
        )
    genes = panel_gene_symbols()
    base_vec = np.array([baseline.get(g, 0.0) for g in genes], dtype=np.float32)
    base_state = VirtualCellState(
        cell_id=f"base_{organ}", cell_type=f"{organ}_normal",
        expression_vector=base_vec, gene_symbols=genes,
        metadata={"organ": organ, "origin": origin},
    )
    manipulator = ManipulatorVirtualInstrument(genes)
    perturbed = manipulator.apply_intervention(base_state, perturbation=dosed)
    log2fc = {g: float(perturbed.expression_vector[i] - base_vec[i]) for i, g in enumerate(genes)}
    rng = np.random.default_rng(seed)
    endpoints: List[Dict[str, Any]] = []
    programs: Dict[str, List[str]] = dict(STRESS_PROGRAMS)
    programs.update(ORGAN_DAMAGE_PROGRAMS[organ])
    for pathway, members in programs.items():
        stats = _pathway_stats(log2fc, members, rng, permutations=permutations)
        endpoints.append({"panel_type": ORGAN_TOX_PANEL_TYPE[organ],
                          "pathway_name": f"{organ}:{pathway}", **stats})
    informative = any(ep["endpoint_status"] == STATUS_TESTED for ep in endpoints)
    note = (
        "sign-flip randomization null (small gene set, seeded); "
        "no inter-donor variance; synthetic baseline unless origin=real"
        if informative else
        "no modelled signal reaches this organ's scored pathways — "
        "NOT a safety finding (see L4-1)"
    )
    return OrganPanelRow(
        organ=organ, status=STATUS_SCORED, endpoint_scores=endpoints, origin=origin,
        note=note, informative=informative, exposure_nm=exposure_nm,
        exposure_model=exposure_model,
    )


@capability(
    card_id="TOX-ORGAN-DAMAGE-PANEL",
    outputs=("organ_toxicity_scores", "endpoint_scores", "therapeutic_window"),
    inputs=("perturbation", "organs", "baselines"),
    origin="simulated",
    tags=("독성", "장기", "organ", "toxicity", "ADME", "VCC"),
    description="Multi-organ toxicity scoring panel (liver/heart/kidney/brain/intestine)",
    limits=(
        "synthetic baselines unless origin=real with evidence_sha256",
        "no measured toxicity call without wet-lab data",
    ),
    question_patterns=("다장기 독성", "organ toxicity panel", "오프타깃 독성"),
)
def run_panel(
    perturbation: MolecularPerturbation = None,
    organs: Optional[Sequence[str]] = None,
    baselines: Optional[Dict[str, Dict[str, float]]] = None,
    origin: str = "simulated",
    seed: int = 42,
    *,
    adme: Optional[Any] = None,
    dose_nm: Optional[float] = None,
    time_h: float = 0.0,
    permutations: int = PERMUTATIONS,
) -> List[OrganPanelRow]:
    """Scores every requested organ. Unknown organs and empty baselines become
    missing rows with reasons — never silent skips."""
    if perturbation is None:
        perturbation = MolecularPerturbation(perturbation_id="default", target_genes=[])
    requested = list(organs or PANEL_ORGANS)
    rows: List[OrganPanelRow] = []
    for organ in requested:
        if organ not in PANEL_ORGANS:
            rows.append(OrganPanelRow(organ=organ, status=STATUS_MISSING,
                                      reason=f"not in panel {PANEL_ORGANS}",
                                      origin=origin))
            continue
        baseline = (baselines or {}).get(organ)
        if baseline is None:
            try:
                baseline = synthetic_organ_baseline(organ, seed=seed)
                row_origin = "simulated"
            except ValueError as exc:
                rows.append(OrganPanelRow(organ=organ, status=STATUS_MISSING,
                                          reason=str(exc), origin=origin))
                continue
        else:
            row_origin = origin
        rows.append(score_organ(organ, perturbation, baseline,
                                origin=row_origin, seed=seed, adme=adme,
                                dose_nm=dose_nm, time_h=time_h,
                                permutations=permutations))
    return rows


def rows_to_matrix(rows: Sequence[OrganPanelRow]) -> List[Dict[str, Any]]:
    """Evidence-ready matrix (one dict per organ endpoint)."""
    out: List[Dict[str, Any]] = []
    for row in rows:
        if row.status != STATUS_SCORED:
            out.append({"organ": row.organ, "status": row.status,
                        "reason": row.reason, "origin": row.origin})
            continue
        for ep in row.endpoint_scores:
            out.append({"organ": row.organ, "status": row.status,
                        "origin": row.origin, "note": row.note,
                        "informative": row.informative,
                        "exposure_nm": row.exposure_nm,
                        "exposure_model": row.exposure_model, **ep})
    return out


def panel_dose_sweep(
    perturbation: MolecularPerturbation,
    doses_nm: Sequence[float],
    organs: Optional[Sequence[str]] = None,
    baselines: Optional[Dict[str, Dict[str, float]]] = None,
    origin: str = "simulated",
    seed: int = 42,
    *,
    adme: Optional[Any] = None,
    time_h: float = 0.0,
    permutations: int = PERMUTATIONS,
) -> Dict[str, Dict[str, Any]]:
    """Per-organ first dose that produces a significant tox signal (L4 window input).

    A dose counts as toxic when at least one endpoint is ``tested`` with
    ``pass_flag`` False. Doses must be ascending and non-negative (fail-closed).
    """
    doses = [float(d) for d in doses_nm]
    if not doses:
        raise ValueError("doses_nm must be a non-empty ascending sequence")
    if any(d < 0.0 for d in doses):
        raise ValueError("doses_nm must be non-negative")
    if any(b <= a for a, b in zip(doses, doses[1:])):
        raise ValueError("doses_nm must be strictly ascending")

    result: Dict[str, Dict[str, Any]] = {}
    for organ in (organs or PANEL_ORGANS):
        first_toxic: Optional[float] = None
        first_informative: Optional[float] = None
        for dose in doses:
            row = score_organ(organ, perturbation,
                              (baselines or {}).get(organ) or synthetic_organ_baseline(organ, seed=seed),
                              origin=origin, seed=seed, adme=adme, dose_nm=dose,
                              time_h=time_h, permutations=permutations)
            if row.informative and first_informative is None:
                first_informative = dose
            if any(ep["endpoint_status"] == STATUS_TESTED and ep["pass_flag"] is False
                   for ep in row.endpoint_scores):
                first_toxic = dose
                break
        result[organ] = {
            "first_toxic_dose_nm": first_toxic,
            "first_informative_dose_nm": first_informative,
            "tested_range_nm": [doses[0], doses[-1]],
            "origin": origin,
        }
    return result


def therapeutic_window(
    sweep: Dict[str, Dict[str, Any]],
    efficacious_dose_nm: Optional[float],
) -> Dict[str, Any]:
    """Margin = min(organ tox dose) / efficacious dose (L4-3).

    ``status`` is ``"not_established"`` whenever either side is missing: no
    organ crossed the tox threshold inside the swept range, or no efficacious
    dose is known. A margin is never fabricated, and the margin it does report
    is ``uncalibrated`` because the baselines and transduction are.
    """
    if efficacious_dose_nm is None or float(efficacious_dose_nm) <= 0.0:
        return {"status": "not_established",
                "reason": "efficacious_dose_nm missing or non-positive",
                "evidence_status": "uncalibrated"}
    tox = {organ: row["first_toxic_dose_nm"] for organ, row in sweep.items()
           if row.get("first_toxic_dose_nm") is not None}
    if not tox:
        return {"status": "not_established",
                "reason": "no organ reached a significant tox signal within the swept range",
                "evidence_status": "uncalibrated"}
    limiting_organ = min(tox, key=lambda organ: tox[organ])
    min_tox = float(tox[limiting_organ])
    return {
        "status": "estimated",
        "margin": min_tox / float(efficacious_dose_nm),
        "min_toxic_dose_nm": min_tox,
        "efficacious_dose_nm": float(efficacious_dose_nm),
        "limiting_organ": limiting_organ,
        "evidence_status": "uncalibrated",
        "note": "margin derives from uncalibrated transduction and synthetic baselines",
    }
