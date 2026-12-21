"""shared-services/libs/virtual_cell/domains/replacement.py — Phase 5 Replacement Benchmark.

PLAN-VCELL-PEPTIDE-REPLACEMENT-PIPELINE-20261021 §Phase 5 + 외부 레퍼런스 vcell_p0_p6.md §7.

Head-to-head "can candidate replace reference?" verdict from two dose-response
vectors measured in the SAME context/grid (our own pipeline output — never
looked-up efficacy numbers):

  efficacy: Emax_c - Emax_r >= -delta_E            (non-inferiority)
  potency : |log10 EC50_c - log10 EC50_r| <= bound (equivalence)
  shape   : cosine(ref_vec, cand_vec) >= cos_min   (direction)
  safety  : TI_c / TI_r >= ti_min_ratio            (only when both TIs exist)

Fail-closed: unconverged fits → "inconclusive" (never "pass"); missing margin →
ValueError. Reference sequences are NEVER invented: the library ships metadata
+ source IDs, and resolution requires an explicit sequence or a live UniProt
fetch (stdlib urllib, cached, timeout-guarded).
"""

from __future__ import annotations

import math
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .dose_time_dynamics import fit_4pl

# --- Reference library: metadata + source IDs only. Sequences resolve via ---
# --- explicit caller input or UniProt fetch. No invented residues.        ---
REFERENCE_PEPTIDE_LIBRARY: Dict[str, Dict[str, Any]] = {
    "REF_bFGF_HUMAN_RECOMBINANT": {
        "name": "human basic FGF (FGF2, 154 aa)",
        "modality": "growth_factor",
        "target_receptors": ["FGFR1", "FGFR2"],
        "source_db": "UniProt",
        "source_id": "P09038",
        "doi_or_url": "https://rest.uniprot.org/uniprotkb/P09038.fasta",
        "sequence": None,
        "origin": "metadata",
    },
    "REF_IGF1_HUMAN": {
        "name": "human IGF-1 (70 aa)",
        "modality": "growth_factor",
        "target_receptors": ["IGF1R"],
        "source_db": "UniProt",
        "source_id": "P05019",
        "doi_or_url": "https://rest.uniprot.org/uniprotkb/P05019.fasta",
        "sequence": None,
        "origin": "metadata",
    },
    "REF_SEMAGLUTIDE": {
        "name": "semaglutide (GLP-1 analogue, modified residues)",
        "modality": "peptide",
        "target_receptors": ["GLP1R"],
        "source_db": "DrugBank",
        "source_id": "DB13928",
        "doi_or_url": "https://go.drugbank.com/drugs/DB13928",
        "sequence": None,
        "origin": "metadata",
        "note": "Aib/DEG-C18 modifications cannot be expressed as standard AA; "
                "sequence resolution requires explicit caller input",
    },
}


def parse_fasta(fasta_text: str) -> str:
    """Parses a UniProt FASTA body into a plain AA string (header dropped)."""
    lines = [(ln.strip().upper()) for ln in fasta_text.splitlines() if ln.strip()]
    seq_lines = [ln for ln in lines if not ln.startswith(">")]
    if not seq_lines:
        raise ValueError("FASTA body contains no sequence lines")
    seq = "".join(seq_lines).replace(" ", "")
    unknown = sorted(set(seq) - set("ACDEFGHIKLMNPQRSTVWY"))
    if unknown:
        raise ValueError(f"FASTA sequence has non-standard residues: {unknown}")
    return seq


def fetch_uniprot_sequence(uniprot_id: str, timeout_s: float = 20.0) -> str:
    """Fetches a UniProt FASTA (network; runner-only, never in unit tests)."""
    if not uniprot_id or any(c in uniprot_id for c in " /;"):
        raise ValueError(f"invalid UniProt ID {uniprot_id!r}")
    url = f"https://rest.uniprot.org/uniprotkb/{uniprot_id}.fasta"
    req = urllib.request.Request(url, headers={"User-Agent": "AI-DryResearchLab/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return parse_fasta(resp.read().decode("utf-8", errors="replace"))


def resolve_reference_sequence(
    reference_id: str,
    sequence: Optional[str] = None,
    fetch: bool = False,
) -> str:
    """Resolves a library entry to an explicit sequence (fail-closed).

    Priority: explicit sequence > live UniProt fetch (fetch=True) > ValueError
    with a message telling the caller exactly what to supply.
    """
    entry = REFERENCE_PEPTIDE_LIBRARY.get(reference_id)
    if entry is None:
        raise ValueError(f"unknown reference {reference_id!r} "
                         f"(library: {sorted(REFERENCE_PEPTIDE_LIBRARY)})")
    if sequence:
        return sequence.strip().upper()
    if entry.get("sequence"):
        return str(entry["sequence"])
    if fetch and entry.get("source_db") == "UniProt":
        return fetch_uniprot_sequence(str(entry["source_id"]))
    raise ValueError(
        f"reference {reference_id!r} has no stored sequence (origin=metadata only): "
        f"pass sequence= explicitly or use fetch=True for {entry.get('doi_or_url')}"
    )


def validate_measured_tc50(value: Optional[float], name: str) -> Optional[float]:
    """Runner-supplied measured TC50 guard (SCAN-FIX-20261021).

    None = not supplied (TI path skipped, never fabricated). Supplied values must
    be finite positive — zero/negative/NaN TC50s previously slipped through the
    runner's truthiness check into ti_info display unchallenged.
    """
    if value is None:
        return None
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be finite positive (measured TC50), got {value!r}")
    return float(value)


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 when either vector is all-zero (fail-closed)."""
    va = np.asarray(list(a), dtype=float)
    vb = np.asarray(list(b), dtype=float)
    if va.shape != vb.shape or va.size == 0:
        raise ValueError("vectors must be non-empty and same length")
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


@dataclass
class ReplacementMargins:
    efficacy_non_inferiority_delta: float = 0.10
    log10_ec50_equivalence_bound: float = 0.50
    transcriptomic_cosine_sim_min: float = 0.80
    therapeutic_index_min_ratio: float = 1.20

    def __post_init__(self) -> None:
        if self.efficacy_non_inferiority_delta < 0.0:
            raise ValueError("efficacy margin must be >= 0")
        for name in ("log10_ec50_equivalence_bound", "transcriptomic_cosine_sim_min",
                     "therapeutic_index_min_ratio"):
            if getattr(self, name) <= 0.0:
                raise ValueError(f"{name} must be positive")


@dataclass
class ReplacementVerdict:
    verdict: str  # "non_inferior" | "inferior" | "inconclusive"
    checks: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"verdict": self.verdict, "checks": self.checks, "reasons": self.reasons}


def compare_arms(
    doses: Sequence[float],
    ref_responses: Sequence[float],
    cand_responses: Sequence[float],
    margins: ReplacementMargins,
    ref_ti: Optional[float] = None,
    cand_ti: Optional[float] = None,
) -> ReplacementVerdict:
    """Head-to-head verdict from two same-grid response vectors.

    EC50s come from our own 4PL fits (P2). Unconverged fits → inconclusive.
    Deterministic: identical inputs → identical verdict.
    """
    if len(doses) != len(ref_responses) or len(doses) != len(cand_responses):
        raise ValueError("doses/ref/cand length mismatch")
    checks: Dict[str, Dict[str, Any]] = {}
    reasons: List[str] = []

    # SCAN-FIX-20261021: vacuous-verdict guard. Identical response vectors
    # (e.g. both arms driven by nominal dose alone with no binding evidence)
    # would otherwise score a meaningless "non_inferior" — decline to judge.
    ref_v = np.asarray(list(ref_responses), dtype=float)
    cand_v = np.asarray(list(cand_responses), dtype=float)
    if ref_v.shape == cand_v.shape and bool(np.allclose(ref_v, cand_v, rtol=0.0, atol=0.0)):
        checks["degeneracy"] = {"identical_arms": True,
                                "reason": "ref and candidate response vectors are bit-identical: "
                                          "no comparative verdict possible (inconclusive, not pass)"}
        return ReplacementVerdict(
            "inconclusive", checks,
            ["identical response vectors on both arms (inconclusive): "
             "vacuous non_inferior refused"])

    fit_r = fit_4pl(doses, ref_responses)
    fit_c = fit_4pl(doses, cand_responses)
    checks["ref_fit"] = {"converged": fit_r.converged, "ec50": fit_r.ec50,
                         "r_squared": fit_r.r_squared}
    checks["cand_fit"] = {"converged": fit_c.converged, "ec50": fit_c.ec50,
                          "r_squared": fit_c.r_squared}
    if not (fit_r.converged and fit_c.converged):
        reasons.append("efficacy fit did not converge on one or both arms: "
                       "no verdict can be issued (inconclusive, not pass)")
        return ReplacementVerdict("inconclusive", checks, reasons)

    emax_r = float(np.max(np.asarray(list(ref_responses), dtype=float)))
    emax_c = float(np.max(np.asarray(list(cand_responses), dtype=float)))
    d_emax = emax_c - emax_r
    eff_ok = d_emax >= -margins.efficacy_non_inferiority_delta
    checks["efficacy"] = {"d_emax": d_emax,
                          "margin": -margins.efficacy_non_inferiority_delta,
                          "pass": bool(eff_ok)}
    if not eff_ok:
        reasons.append(f"efficacy inferior: dEmax={d_emax:.4f} below margin")

    if fit_r.ec50 is None or fit_c.ec50 is None:  # defense in depth; converged implies ec50
        reasons.append("EC50 missing despite convergence flag: inconclusive (not pass)")
        return ReplacementVerdict("inconclusive", checks, reasons)
    d_log = abs(math.log10(fit_c.ec50) - math.log10(fit_r.ec50))
    pot_ok = d_log <= margins.log10_ec50_equivalence_bound
    checks["potency"] = {"d_log10_ec50": d_log,
                         "bound": margins.log10_ec50_equivalence_bound,
                         "pass": bool(pot_ok)}
    if not pot_ok:
        reasons.append(f"potency not equivalent: dlog10EC50={d_log:.4f}")

    cos = cosine_similarity(ref_responses, cand_responses)
    cos_ok = cos >= margins.transcriptomic_cosine_sim_min
    checks["direction"] = {"cosine": cos,
                           "min": margins.transcriptomic_cosine_sim_min,
                           "pass": bool(cos_ok)}
    if not cos_ok:
        reasons.append(f"response direction diverged: cosine={cos:.4f}")

    required = [eff_ok, pot_ok, cos_ok]
    if ref_ti is not None and cand_ti is not None and ref_ti > 0.0:
        ti_ratio = cand_ti / ref_ti
        ti_ok = ti_ratio >= margins.therapeutic_index_min_ratio
        checks["safety"] = {"ti_ratio": ti_ratio,
                            "min_ratio": margins.therapeutic_index_min_ratio,
                            "pass": bool(ti_ok)}
        required.append(ti_ok)
        if not ti_ok:
            reasons.append(f"safety bar missed: TI ratio={ti_ratio:.4f}")
    else:
        checks["safety"] = {"pass": None,
                            "reason": "TI absent on >=1 arm: safety check skipped (not passed)"}

    verdict = "non_inferior" if all(required) else "inferior"
    return ReplacementVerdict(verdict, checks, reasons)
