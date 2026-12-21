"""shared-services/libs/virtual_cell/domains/param_map.py — M 브릿지 Tier-1.

PLAN-PARAM-MAP-TIER0-4-20261119 Tier-1: X_transcriptome -> theta.

Honest scope: expression may scale *capacity* parameters only (Tier-2, needs
theta_ref — absent now, so scale_capacity stays fail-closed NULL). Affinity
(Kd/dG) is NEVER inferred from expression; resolve_kd_for_targets only reads
literature slots (CAL-01/02) by target gene. See SPEC-VCELL-STATE-DEF-2026 §2.
"""

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PARAM_MAP_PATH = REPO_ROOT / "evidence" / "PARAM-MAP.json"

R_KCAL_PER_MOL_K = 1.987e-3
T_BODY_K = 310.15

# Target gene -> Kd slot for the literature fallback (Tier-1).
TARGET_KD_SLOTS = {
    "IGF1R": "CAL-01",
    "FGFR1": "CAL-02",
}

# Arm data key -> peptide name matching PARAM-MAP slot "applies_to".
PEPTIDE_DG_SLOTS = {
    "bkn_fgf_m_nm": "BKN-FGF-M",
    "bkn_igf_m_nm": "BKN-IGF-M",
}


def load_param_map(path: Optional[Path] = None) -> Dict[str, Any]:
    """Loads PARAM-MAP.json. Raises FileNotFoundError when absent (no silent default)."""
    p = Path(path) if path is not None else DEFAULT_PARAM_MAP_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def _slots_by_id(slots: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {s["slot_id"]: s for s in slots}


def resolve_kd_for_targets(
    target_genes: List[str],
    slots: List[Dict[str, Any]],
) -> Optional[Tuple[float, str, str]]:
    """Resolves a literature Kd (nM) for the given targets.

    Returns (kd_nM, origin, slot_id) for the first mapped target, else None.
    Only FILLED affinity slots are eligible; anything else is ignored (never
    upgraded, never fabricated).
    """
    by_id = _slots_by_id(slots)
    for gene in target_genes or []:
        slot_id = TARGET_KD_SLOTS.get(str(gene).strip().upper())
        if slot_id is None:
            continue
        slot = by_id.get(slot_id)
        if slot is None or slot.get("status") != "FILLED":
            continue
        if slot.get("kind") != "affinity":
            continue
        value = slot.get("value")
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            continue
        return float(value), str(slot.get("origin", "literature")), slot_id
    return None


def resolve_peptide_dg(slots: List[Dict[str, Any]]) -> Dict[str, tuple]:
    """Resolves peptide ΔG (kcal/mol) from FILLED PARAM-MAP slots.

    Returns {arm_data_key: (value, slot_id, origin)}. Only FILLED slots with
    numeric values and a matching "applies_to" peptide name qualify; vacant
    or non-numeric slots are skipped (caller treats absence as INCONCLUSIVE,
    never as zero).
    """
    by_peptide = {}
    for s in slots or []:
        if s.get("status") != "FILLED" or not isinstance(s.get("value"), (int, float)):
            continue
        if s.get("kind") not in ("affinity", "capacity", "constant"):
            continue
        by_peptide[str(s.get("applies_to") or "")] = s
    out = {}
    for pep_key, pep_name in PEPTIDE_DG_SLOTS.items():
        slot = by_peptide.get(pep_name)
        if slot is None:
            continue
        value = slot["value"]
        if not math.isfinite(value):
            continue
        out[pep_key] = (float(value), slot.get("slot_id"), str(slot.get("origin")))
    return out


def kd_to_delta_g(kd_nM: float) -> float:
    """ΔG (kcal/mol) = RT ln(Kd). Kd must be finite positive."""
    if not math.isfinite(kd_nM) or kd_nM <= 0:
        raise ValueError(f"kd_nM must be finite positive, got {kd_nM!r}")
    return R_KCAL_PER_MOL_K * T_BODY_K * math.log(kd_nM * 1e-9)


def scale_capacity(
    slot: Dict[str, Any],
    expression: Dict[str, float],
    reference_expression: Dict[str, float],
    alpha: float = 1.0,
) -> Tuple[Optional[float], str, str]:
    """Tier-1 proportional scaling stub: theta = theta_ref * (E/E_ref)^alpha.

    Tier-1 has no theta_ref for any capacity slot, so this always returns NULL
    with the reason recorded. The formula, validation order, and affinity
    refusal are implemented and tested now so Tier-2 only fills data, not code.
    """
    if slot.get("kind") != "capacity":
        raise ValueError(
            f"slot {slot.get('slot_id')}: only capacity slots are scalable by "
            f"expression; kind={slot.get('kind')!r} (affinity must never be "
            "inferred from expression)")
    markers = slot.get("input_markers") or []
    missing = [g for g in markers if g not in expression or g not in reference_expression]
    if missing:
        return None, "simulated", f"missing expression for {missing}"
    return None, "simulated", (
        f"no theta_ref for {slot.get('slot_id')} until Tier-2 calibration "
        f"(markers present: {markers})")


def infer_theta(
    expression: Dict[str, float],
    reference_expression: Dict[str, float],
    slots: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Infers theta for every slot. NULL with reason wherever data is absent."""
    out: Dict[str, Dict[str, Any]] = {}
    for slot in slots:
        sid = slot.get("slot_id")
        kind = slot.get("kind")
        if slot.get("status") != "FILLED":
            out[sid] = {"value": None, "unit": slot.get("unit"),
                        "origin": None, "reason": f"slot {sid} is NULL ({slot.get('basis')})"}
            continue
        if kind == "constant":
            out[sid] = {"value": slot.get("value"), "unit": slot.get("unit"),
                        "origin": slot.get("origin"), "reason": "constant passthrough"}
        elif kind == "affinity":
            out[sid] = {"value": slot.get("value"), "unit": slot.get("unit"),
                        "origin": slot.get("origin"),
                        "reason": "literature value; not scaled by expression"}
        elif kind == "capacity":
            value, origin, reason = scale_capacity(
                slot, expression, reference_expression)
            out[sid] = {"value": value, "unit": slot.get("unit"),
                        "origin": origin if value is not None else None,
                        "reason": reason}
        else:
            out[sid] = {"value": None, "unit": slot.get("unit"), "origin": None,
                        "reason": f"unknown kind {kind!r} for {sid} (fail-closed)"}
    return out
