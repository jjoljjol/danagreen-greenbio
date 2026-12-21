"""shared-services/libs/virtual_cell/domains/phenotype_readout.py — L3 phenotype readout.

WO-VCELL-L3L4-HARDEN-20261021 (L3-4 readout abstraction).

Why this module exists
----------------------
The L3 (functional phenotype) layer previously had no representation of its own:
`ManipulatorVirtualInstrument` wrote receptor->intermediate->marker effects into
`expression_vector` and any consumer could read those numbers as a *prediction*.
They are not. They are a **defined transduction** — a documented linear/Hill
cascade with coefficients chosen by hand — that has never been anchored to a
measured proliferation/apoptosis endpoint.

This module makes that distinction a type-level property instead of a prose
footnote:

* every readout carries ``evidence_status`` — ``"uncalibrated"`` by default,
  ``"calibrated"`` ONLY when a caller supplies a `CalibrationAnchor` that carries
  a real ``evidence_sha256``;
* ``require_calibrated()`` raises for uncalibrated readouts, so a report path
  that needs a validated value fails closed instead of silently quoting one;
* ``to_report(require_calibrated=True)`` refuses to serialise uncalibrated
  readouts at all.

The calibration input contract already exists in
``spec/calibration_points_schema.json`` (currently "real measurements pending").
Until real anchors exist, every L3 number this repository can emit is
``uncalibrated``, and that is the honest label.

Units: expression in log2(1+count) space (ManipulatorVI convention); readout
deltas are log2 differences of the gene-set mean.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..types import VirtualCellState

CALIBRATED = "calibrated"
UNCALIBRATED = "uncalibrated"
EVIDENCE_STATUSES = (UNCALIBRATED, CALIBRATED)

#: Phenotype programs scored by the L3 readout layer.
#: These are documented marker sets (textbook proliferation / apoptosis /
#: myogenic-differentiation markers), not fitted weights.
PHENOTYPE_PROGRAMS: Dict[str, Tuple[str, ...]] = {
    "proliferation": ("MKI67", "CCND1", "PCNA"),
    "apoptosis": ("BAX", "CASP3", "BBC3"),
    "myogenic_differentiation": ("MYOG", "MYOD1"),
}

#: Provenance string attached to every readout this module computes.
DEFINED_TRANSDUCTION_PROVENANCE = (
    "manipulator_vi defined transduction (documented cascade coefficients); "
    "no measured phenotype anchor"
)

_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class CalibrationAnchor:
    """A *measured* phenotype point that licenses the ``calibrated`` label.

    ``evidence_sha256`` must be the real hash of the measurement artifact. An
    anchor without one is rejected here rather than downstream (fail-closed).
    """

    readout: str
    condition_id: str
    measured_delta: float
    evidence_sha256: str
    assay: str = ""

    def __post_init__(self) -> None:
        if self.readout not in PHENOTYPE_PROGRAMS:
            raise ValueError(
                f"unknown readout {self.readout!r} "
                f"(programs: {sorted(PHENOTYPE_PROGRAMS)})"
            )
        if not str(self.condition_id or "").strip():
            raise ValueError("calibration anchors require a non-empty condition_id")
        digest = str(self.evidence_sha256 or "").strip().lower()
        if not _SHA256_HEX.fullmatch(digest):
            raise ValueError(
                "calibration anchors require a 64-hex evidence_sha256 "
                "(unprovenanced measurements must not be tagged calibrated)"
            )
        # Frozen dataclass: store the canonical lower-case form.
        object.__setattr__(self, "evidence_sha256", digest)

    @property
    def reference(self) -> str:
        return f"{self.condition_id}:{self.evidence_sha256[:12]}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "readout": self.readout,
            "condition_id": self.condition_id,
            "measured_delta": float(self.measured_delta),
            "evidence_sha256": self.evidence_sha256,
            "assay": self.assay,
        }


@dataclass(frozen=True)
class PhenotypeReadout:
    """One L3 phenotype value plus the evidence status that licenses its use."""

    name: str
    genes_measured: Tuple[str, ...]
    delta_log2: float
    direction: str
    normalization: str
    evidence_status: str
    provenance: str
    calibration_ref: str = ""
    calibration_sha256: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if self.evidence_status not in EVIDENCE_STATUSES:
            raise ValueError(
                f"evidence_status must be one of {EVIDENCE_STATUSES}, "
                f"got {self.evidence_status!r}"
            )
        if self.evidence_status == CALIBRATED and not self.calibration_ref:
            raise ValueError("calibrated readouts require a calibration_ref")

    @property
    def is_calibrated(self) -> bool:
        return self.evidence_status == CALIBRATED

    def require_calibrated(self) -> "PhenotypeReadout":
        """Returns self, or raises — never lets an unanchored value pass as measured."""
        if not self.is_calibrated:
            raise ValueError(
                f"readout {self.name!r} is {self.evidence_status} "
                f"({self.provenance}); a calibrated anchor is required for this use"
            )
        return self

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "genes_measured": list(self.genes_measured),
            "delta_log2": float(self.delta_log2),
            "direction": self.direction,
            "normalization": self.normalization,
            "evidence_status": self.evidence_status,
            "evidence_sha256": self.calibration_sha256 or None,
            "calibration_ref": self.calibration_ref,
            "provenance": self.provenance,
            "note": self.note,
        }


def _index_of(state: VirtualCellState) -> Dict[str, int]:
    return {symbol: index for index, symbol in enumerate(state.gene_symbols)}


def _direction(value: float, dead_band: float = 0.0) -> str:
    if value > dead_band:
        return "increase"
    if value < -dead_band:
        return "decrease"
    return "unchanged"


def _anchor_for(readout: str, anchors: Sequence[CalibrationAnchor]) -> Optional[CalibrationAnchor]:
    for anchor in anchors:
        if anchor.readout == readout:
            return anchor
    return None


def read_phenotype(
    baseline: VirtualCellState,
    perturbed: VirtualCellState,
    anchors: Sequence[CalibrationAnchor] = (),
) -> List[PhenotypeReadout]:
    """Computes L3 phenotype readouts from a (baseline, perturbed) state pair.

    A readout with no measured anchor is returned with ``evidence_status``
    ``"uncalibrated"``. This function never invents a calibration.
    """
    base_index = _index_of(baseline)
    pert_index = _index_of(perturbed)
    readouts: List[PhenotypeReadout] = []

    for name, program in PHENOTYPE_PROGRAMS.items():
        measured = tuple(
            gene for gene in program
            if gene in base_index and gene in pert_index
        )
        if not measured:
            readouts.append(PhenotypeReadout(
                name=name,
                genes_measured=(),
                delta_log2=0.0,
                direction="unchanged",
                normalization="mean log2 difference over program genes",
                evidence_status=UNCALIBRATED,
                provenance=DEFINED_TRANSDUCTION_PROVENANCE,
                note="no program gene present in the state vector",
            ))
            continue
        deltas = [
            float(perturbed.expression_vector[pert_index[gene]]
                  - baseline.expression_vector[base_index[gene]])
            for gene in measured
        ]
        delta = sum(deltas) / len(deltas)
        anchor = _anchor_for(name, anchors)
        if anchor is not None:
            note = (
                f"anchored to measured condition {anchor.condition_id} "
                f"(delta {anchor.measured_delta:+.3f}); "
                f"model/measurement delta {delta - anchor.measured_delta:+.3f}"
            )
            status, reference = CALIBRATED, anchor.reference
            provenance = f"measured anchor {anchor.assay or 'unspecified assay'}"
            calibration_sha = anchor.evidence_sha256
        else:
            note = (
                "defined transduction only — this number is NOT a validated "
                "phenotype prediction"
            )
            status, reference = UNCALIBRATED, ""
            provenance = DEFINED_TRANSDUCTION_PROVENANCE
            calibration_sha = ""
        readouts.append(PhenotypeReadout(
            name=name,
            genes_measured=measured,
            delta_log2=delta,
            direction=_direction(delta),
            normalization="mean log2 difference over program genes",
            evidence_status=status,
            provenance=provenance,
            calibration_ref=reference,
            calibration_sha256=calibration_sha,
            note=note,
        ))
    return readouts


def to_report(
    readouts: Iterable[PhenotypeReadout],
    *,
    require_calibrated: bool = False,
) -> List[Dict[str, Any]]:
    """Serialises readouts. With ``require_calibrated`` an unanchored readout raises."""
    payload: List[Dict[str, Any]] = []
    for readout in readouts:
        if require_calibrated:
            readout.require_calibrated()
        payload.append(readout.to_dict())
    return payload


def uncalibrated_names(readouts: Iterable[PhenotypeReadout]) -> List[str]:
    """Names still lacking a measured anchor (for disclosure lines in reports)."""
    return [r.name for r in readouts if not r.is_calibrated]
