"""shared-services/libs/virtual_cell/domains/dose_time_dynamics.py — Phase 2 Dose/Time Dynamics.

PLAN-VCELL-PEPTIDE-REPLACEMENT-PIPELINE-20261021 §Phase 2.

Sweeps a concentration grid x time axis over the Phase 1 Hill-occupancy bridge and
fits 4-parameter logistic (4PL) dose-response curves to extract EC50/TC50/TI/SM:

    response(d) = bottom + (top - bottom) / (1 + (EC50 / d)^hill)

Time axis (hybrid ODE): `simulate_occupancy_time_course` / `time_course_dose_sweep`
generalize the CRISP-SS-001 catfish RK4 solver
(run_catfish_peptide_dose_optimization.solve_crisp_ss001_pd_td) into a caller-
parameterized proliferation/death ODE driven by the Phase 1 Hill-occupancy θ(C):

    dX/dt = (mu_max_h * θ(C(t)) - k_death_basal_h - k_death_tox(C(t))) * X

so VCell gets the 48h/dt=0.5h trajectory the catfish runner already had, without
hardcoding catfish-specific kinetics onto arbitrary peptides.

PK/PD coupling (WO-VCELL-PK-ODE-20261021): when the caller passes ``adme=<AdmeResult>``,
``C(t)`` is no longer the constant nominal dose but the Phase 3 effective
concentration C_eff(t) = C0·f_u·P_perm·exp(-k_total·t). θ then varies in time, the
net rate is no longer time-invariant, and RK4 stops being a decorative exact
exponential. Passing ``adme=None`` (the default) reproduces the previous
constant-dose trajectory bit-for-bit, so existing evidence artifacts are unchanged.

Design rules (AGENTS.md §9):
- numpy only for numerics (no scipy dependency); deterministic log-grid EC50 search;
  the time-course ODE is integrated with a deterministic fixed-step RK4 (no solver
  nondeterminism).
- Toxicity is NEVER fabricated: TI/SM (dose-response) and the cytotoxic death term
  k_death_tox (time-course) are computed only when the caller supplies a measured
  cytotoxic response vector / verified TC50 + max death rate. Otherwise they are
  None/omitted with a recorded reason (fail-closed, cf. 메기 held-out R2=-10.24 —
  PLAN 부록 B: catfish TC50 extrapolation is a known failure, never reused as a
  default for other peptides).
- Efficacy proxy defaults to bridge occupancy θ(C) itself (fractional engagement).

Dose grid default reuses the 15-level catfish panel
(run_catfish_peptide_dose_optimization.CONCENTRATIONS_NM) so VCell and the
CRISP-SS-001 ODE share one concentration axis (PLAN §Phase 2 수용 기준).
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

import numpy as np

from ..adapters.peptide_to_perturbation import KNOWN_DELTA_G_ORIGINS, hill_occupancy
from .adme_tox import AdmeResult

# Time-course kinetics provenance shares the same closed vocabulary as the
# Phase 1 bridge's delta_g_origin (single source, WO-VCELL-P5-REPLACE-20261021-R2).
KNOWN_KINETICS_ORIGINS = KNOWN_DELTA_G_ORIGINS

# Shared 15-level concentration axis with the catfish PD/TD panel (nM).
DEFAULT_DOSE_GRID_NM: List[float] = [
    0.0, 1.0, 5.0, 10.0, 25.0, 50.0, 100.0, 200.0,
    500.0, 1000.0, 2500.0, 5000.0, 10000.0, 25000.0, 50000.0,
]

MIN_FIT_POINTS = 4

# Catfish fail-closed gate (2026-11-09): the surrogate was only validated
# up to 1000 nM. Held-out >1000 nM evaluation gives R2 = -10.2435, so
# inference above this cap is extrapolated by construction.
MAX_VALIDATED_DOSE_NM = 1000.0


@dataclass
class FourPLFit:
    """4PL fit result. converged=False means fail-closed (do not use ec50)."""

    bottom: float
    top: float
    ec50: Optional[float]
    hill: float
    r_squared: float
    converged: bool
    reason: str = ""


@dataclass
class DoseSweepSummary:
    """Full grid summary for one perturbation x one response channel."""

    doses_nm: List[float]
    responses: List[float]
    fit: FourPLFit
    origin: str = "simulated"


def r_squared(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Coefficient of determination; 0.0 when the truth is flat (fail-closed)."""
    y = np.asarray(list(y_true), dtype=float)
    p = np.asarray(list(y_pred), dtype=float)
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    if ss_tot <= 0.0:
        return 0.0
    ss_res = float(np.sum((y - p) ** 2))
    return max(0.0, 1.0 - ss_res / ss_tot)


def _fourpl(doses: np.ndarray, bottom: float, top: float, ec50: float, hill: float) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(doses > 0.0, ec50 / np.maximum(doses, 1e-300), np.inf)
        return bottom + (top - bottom) / (1.0 + np.power(ratio, hill))


def fit_4pl(
    doses: Sequence[float],
    responses: Sequence[float],
    *,
    hill_grid: Sequence[float] = (0.5, 1.0, 1.5, 2.0, 3.0),
    ec50_grid_points: int = 200,
) -> FourPLFit:
    """Fits a 4PL curve by deterministic log-grid search (no scipy).

    Fail-closed: <4 points, non-positive dose span, or flat response all return
    converged=False instead of a fabricated EC50.
    """
    d = np.asarray(list(doses), dtype=float)
    r = np.asarray(list(responses), dtype=float)
    if d.shape != r.shape or d.size < MIN_FIT_POINTS:
        return FourPLFit(0.0, 0.0, None, 1.0, 0.0, False,
                         f"need >={MIN_FIT_POINTS} paired points, got {d.size}")
    if np.any(d < 0.0):
        return FourPLFit(0.0, 0.0, None, 1.0, 0.0, False, "negative dose")
    pos = d[d > 0.0]
    if pos.size < 2:
        return FourPLFit(0.0, 0.0, None, 1.0, 0.0, False, "no positive dose span")
    if float(np.max(r) - np.min(r)) <= 0.0:
        return FourPLFit(float(np.min(r)), float(np.max(r)), None, 1.0, 0.0, False,
                         "flat response (no dose dependence)")

    bottom, top = float(np.min(r)), float(np.max(r))
    lo_log, hi_log = math.log10(float(np.min(pos))), math.log10(float(np.max(pos)))
    # Extend one decade each side so EC50 near the edge is still reachable.
    candidates = np.logspace(lo_log - 1.0, hi_log + 1.0, ec50_grid_points)

    best = FourPLFit(bottom, top, None, 1.0, -1.0, False, "no candidate beat baseline")
    for hill in hill_grid:
        for ec50 in candidates:
            pred = _fourpl(d, bottom, top, float(ec50), float(hill))
            score = r_squared(r, pred)
            if score > best.r_squared:
                best = FourPLFit(bottom, top, float(ec50), float(hill), score, True, "")
    if not best.converged:
        best.reason = "grid search failed to explain variance"
    return best


def occupancy_sweep(
    doses_nm: Sequence[float],
    kd_nm: float,
    hill_coefficient: float = 1.0,
) -> List[float]:
    """θ(C) per grid dose. kd_nm must be finite positive (fail-closed otherwise)."""
    if not math.isfinite(kd_nm) or kd_nm <= 0.0:
        raise ValueError(f"kd_nm must be finite positive, got {kd_nm!r}")
    kd_m = float(kd_nm) * 1e-9
    return [hill_occupancy(float(c) * 1e-9, kd_m, hill_coefficient) for c in doses_nm]


DEFAULT_TIME_END_HOURS = 48.0
DEFAULT_TIME_STEP_HOURS = 0.5


class TimeCoursePoint(NamedTuple):
    """One RK4 grid point of a time-course trajectory."""

    hours: float
    relative_density: float


@dataclass(frozen=True)
class TimeCourseResult:
    """Hybrid-ODE time-course for one dose. relative_density is X(t)/X(0) (dimensionless).

    PK/PD coupling fields are None on the uncoupled path; they are recorded rather
    than inferred so the artifact states whether clearance drove the trajectory.
    """

    dose_nm: float
    kd_nm: float
    mu_max_h: float
    occupancy: float
    kinetics_origin: str
    points: List[TimeCoursePoint]
    fold_change_final: float
    tox_applied: bool
    tox_tc50_nm: Optional[float]
    tox_origin: str
    tox_reason: str
    pk_coupled: bool = False
    pk_k_total_per_h: Optional[float] = None
    pk_half_life_h: Optional[float] = None
    c_eff_initial_nm: Optional[float] = None
    c_eff_final_nm: Optional[float] = None
    occupancy_final: Optional[float] = None


def simulate_occupancy_time_course(
    dose_nm: float,
    kd_nm: float,
    mu_max_h: float,
    *,
    hill_coefficient: float = 1.0,
    t_end_hours: float = DEFAULT_TIME_END_HOURS,
    dt_hours: float = DEFAULT_TIME_STEP_HOURS,
    k_death_basal_h: float = 0.0,
    tox_tc50_nm: Optional[float] = None,
    tox_hill: float = 3.0,
    k_death_tox_max_h: Optional[float] = None,
    kinetics_origin: str = "simulated",
    adme: Optional[AdmeResult] = None,
    max_validated_dose_nm: float = MAX_VALIDATED_DOSE_NM,
    strict: bool = False,
) -> TimeCourseResult:
    """Hybrid ODE: Phase 1 Hill-occupancy θ(C) drives a generic proliferation/death ODE,

        dX/dt = (mu_max_h * θ(C(t)) - k_death_basal_h - k_death_tox(C(t))) * X,  X(0) = 1

    integrated with the same fixed-step RK4 scheme as the CRISP-SS-001 catfish solver
    (run_catfish_peptide_dose_optimization.solve_crisp_ss001_pd_td), generalized to take
    mu_max_h/k_death_basal_h/tox terms from the caller instead of catfish-specific
    constants.

    ``adme`` (WO-VCELL-PK-ODE-20261021) is what makes the trajectory non-exponential:
    when supplied, C(t) is Phase 3's effective concentration C_eff(t) rather than the
    constant nominal dose, so θ — and therefore the net rate — changes over the
    integration. When None, the rate is time-invariant and the trajectory is exactly
    the previous constant-dose one.

    Fail-closed on cytotoxicity: the k_death_tox(C) term is included ONLY when the
    caller supplies BOTH tox_tc50_nm and k_death_tox_max_h (a verified or explicitly
    simulated cytotoxic dose-response + its max death rate). Supplying one without the
    other is a caller error (ambiguous magnitude), not a silent default. When omitted,
    tox_applied=False and tox_reason records that no cytotoxicity data drove the
    trajectory — the catfish TC50 (5800 nM, held-out R2=-10.24, PLAN 부록 B) is never
    substituted as a default for other peptides.
    """
    if not math.isfinite(dose_nm) or dose_nm < 0.0:
        raise ValueError(f"dose_nm must be finite >= 0, got {dose_nm!r}")
    if not math.isfinite(kd_nm) or kd_nm <= 0.0:
        raise ValueError(f"kd_nm must be finite positive, got {kd_nm!r}")
    if not math.isfinite(mu_max_h):
        raise ValueError(f"mu_max_h must be finite, got {mu_max_h!r}")
    if not math.isfinite(k_death_basal_h) or k_death_basal_h < 0.0:
        raise ValueError(f"k_death_basal_h must be finite >= 0, got {k_death_basal_h!r}")
    if not math.isfinite(t_end_hours) or t_end_hours <= 0.0:
        raise ValueError(f"t_end_hours must be finite positive, got {t_end_hours!r}")
    if not math.isfinite(dt_hours) or dt_hours <= 0.0 or dt_hours > t_end_hours:
        raise ValueError(
            f"dt_hours must be finite, positive, and <= t_end_hours, got {dt_hours!r}")
    if kinetics_origin not in KNOWN_KINETICS_ORIGINS:
        raise ValueError(
            f"kinetics_origin must be one of {list(KNOWN_KINETICS_ORIGINS)}, "
            f"got {kinetics_origin!r}")
    if (tox_tc50_nm is None) != (k_death_tox_max_h is None):
        raise ValueError(
            "tox_tc50_nm and k_death_tox_max_h must be supplied together or not at all "
            "(ambiguous cytotoxic magnitude otherwise, fail-closed)")
    if not math.isfinite(max_validated_dose_nm) or max_validated_dose_nm <= 0.0:
        raise ValueError(
            f"max_validated_dose_nm must be finite positive, got {max_validated_dose_nm!r}")
    if float(dose_nm) > float(max_validated_dose_nm):
        msg = (
            f"Extrapolation beyond validated range (>{max_validated_dose_nm}nM): "
            f"dose_nm={dose_nm!r} exceeds the catfish surrogate validated "
            "range (held-out >1000nM R2=-10.2435; PLAN 부록 B). "
            "Result is extrapolated and must not be treated as calibrated."
        )
        if strict:
            raise ValueError(msg + " (strict=True fail-closed)")
        warnings.warn(msg, UserWarning, stacklevel=2)

    kd_m = float(kd_nm) * 1e-9

    def concentration_at(t_h: float) -> float:
        """Constant nominal dose when uncoupled; Phase-3 C_eff(t) when coupled.

        The coupled branch delegates to ``AdmeResult.effective_concentration_nm``
        rather than re-deriving the exponential, so the clearance formula exists in
        exactly one place (WO-VCELL-PK-ODE-20261021).
        """
        if adme is None:
            return float(dose_nm)
        return adme.effective_concentration_nm(float(dose_nm), t_h)

    def occupancy_at(t_h: float) -> float:
        return hill_occupancy(concentration_at(t_h) * 1e-9, kd_m, hill_coefficient)

    tox_applied = tox_tc50_nm is not None
    if tox_applied:
        if not math.isfinite(tox_tc50_nm) or tox_tc50_nm <= 0.0:
            raise ValueError(f"tox_tc50_nm must be finite positive, got {tox_tc50_nm!r}")
        if not math.isfinite(k_death_tox_max_h) or k_death_tox_max_h < 0.0:
            raise ValueError(
                f"k_death_tox_max_h must be finite >= 0, got {k_death_tox_max_h!r}")

        def tox_death_at(t_h: float) -> float:
            """Hill cytotoxicity driven by the concentration actually present at t."""
            conc = concentration_at(t_h)
            tox_ratio = (conc / tox_tc50_nm) ** tox_hill if conc > 0.0 else 0.0
            return k_death_tox_max_h * (tox_ratio / (1.0 + tox_ratio))

        tox_origin = "simulated"
        tox_reason = (
            "cytotoxic death term active from caller-supplied tox_tc50_nm/"
            "k_death_tox_max_h; mark tox_origin='real' at the call site only if those "
            "values are verified measurements")
    else:
        def tox_death_at(t_h: float) -> float:
            return 0.0

        tox_origin = "none"
        tox_reason = "no tox_tc50_nm/k_death_tox_max_h supplied: cytotoxic term omitted (fail-closed)"

    theta = occupancy_at(0.0)

    def derivative(x: float, t_h: float) -> float:
        """dX/dt = (mu·θ(C(t)) − k_death_basal − k_death_tox(C(t)))·X."""
        net_rate = mu_max_h * occupancy_at(t_h) - k_death_basal_h - tox_death_at(t_h)
        return net_rate * x

    x = 1.0
    t = 0.0
    total_steps = round(t_end_hours / dt_hours)
    points: List[TimeCoursePoint] = [TimeCoursePoint(hours=0.0, relative_density=x)]
    for _ in range(total_steps):
        k1 = derivative(x, t)
        k2 = derivative(x + 0.5 * dt_hours * k1, t + 0.5 * dt_hours)
        k3 = derivative(x + 0.5 * dt_hours * k2, t + 0.5 * dt_hours)
        k4 = derivative(x + dt_hours * k3, t + dt_hours)
        x += (dt_hours / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        t += dt_hours
        points.append(TimeCoursePoint(hours=round(t, 6), relative_density=max(0.0, x)))

    return TimeCourseResult(
        dose_nm=float(dose_nm),
        kd_nm=float(kd_nm),
        mu_max_h=float(mu_max_h),
        occupancy=theta,
        kinetics_origin=kinetics_origin,
        points=points,
        fold_change_final=points[-1].relative_density,
        tox_applied=tox_applied,
        tox_tc50_nm=tox_tc50_nm,
        tox_origin=tox_origin,
        tox_reason=tox_reason,
        pk_coupled=adme is not None,
        pk_k_total_per_h=adme.elimination_rate_per_h if adme is not None else None,
        pk_half_life_h=adme.half_life_h if adme is not None else None,
        c_eff_initial_nm=concentration_at(0.0) if adme is not None else None,
        c_eff_final_nm=concentration_at(t) if adme is not None else None,
        occupancy_final=occupancy_at(t),
    )


def time_course_dose_sweep(
    doses_nm: Sequence[float],
    kd_nm: float,
    mu_max_h: float,
    *,
    hill_coefficient: float = 1.0,
    t_end_hours: float = DEFAULT_TIME_END_HOURS,
    dt_hours: float = DEFAULT_TIME_STEP_HOURS,
    k_death_basal_h: float = 0.0,
    tox_tc50_nm: Optional[float] = None,
    tox_hill: float = 3.0,
    k_death_tox_max_h: Optional[float] = None,
    kinetics_origin: str = "simulated",
    adme: Optional[AdmeResult] = None,
    max_validated_dose_nm: float = MAX_VALIDATED_DOSE_NM,
    strict: bool = False,
) -> List[TimeCourseResult]:
    """Runs simulate_occupancy_time_course across a concentration grid (PLAN §Phase 2:
    concentration grid x time axis). Shares DEFAULT_DOSE_GRID_NM with the dose-response
    sweep when the caller passes that grid in. ``adme`` is forwarded unchanged so the
    whole grid is integrated under the same PK parameters (WO-VCELL-PK-ODE-20261021).
    ``strict`` / ``max_validated_dose_nm`` are forwarded to the same fail-closed
    >1000 nM extrapolation gate per dose."""
    return [
        simulate_occupancy_time_course(
            float(dose),
            kd_nm,
            mu_max_h,
            hill_coefficient=hill_coefficient,
            t_end_hours=t_end_hours,
            dt_hours=dt_hours,
            k_death_basal_h=k_death_basal_h,
            tox_tc50_nm=tox_tc50_nm,
            tox_hill=tox_hill,
            k_death_tox_max_h=k_death_tox_max_h,
            kinetics_origin=kinetics_origin,
            adme=adme,
            max_validated_dose_nm=max_validated_dose_nm,
            strict=strict,
        )
        for dose in doses_nm
    ]


def summarize_sweep(
    doses_nm: Sequence[float],
    responses: Sequence[float],
    *,
    tox_tc50_nm: Optional[float] = None,
    tox_origin: str = "simulated",
    origin: str = "simulated",
) -> Dict[str, Any]:
    """Builds the evidence-ready sweep summary.

    TI = TC50/EC50 and SM are populated ONLY when tox_tc50_nm is supplied by the
    caller (measured cytotoxicity or verified prior). Otherwise None + reason —
    toxicity must never be synthesized (PLAN 부록 B 메기 외삽 실패 전례).
    """
    fit = fit_4pl(doses_nm, responses)
    out: Dict[str, Any] = {
        "doses_nm": list(doses_nm),
        "responses": list(responses),
        "efficacy": {
            "ec50_nm": fit.ec50,
            "hill": fit.hill,
            "r_squared": fit.r_squared,
            "converged": fit.converged,
            "reason": fit.reason,
            "origin": origin,
        },
        "therapeutic_index": None,
        "safety_margin": None,
        "tox_origin": tox_origin,
    }
    if tox_tc50_nm is None:
        out["tox_reason"] = (
            "no measured cytotoxic response supplied: TI/SM left NULL (fail-closed)"
        )
        return out
    if not fit.converged or fit.ec50 is None or fit.ec50 <= 0.0:
        out["tox_reason"] = "efficacy EC50 did not converge: TI/SM left NULL"
        return out
    if tox_tc50_nm <= 0.0:
        out["tox_reason"] = f"invalid tox_tc50_nm={tox_tc50_nm!r}"
        return out
    out["therapeutic_index"] = float(tox_tc50_nm) / float(fit.ec50)
    # SCAN-FIX-20261021: safety_margin spec = TC10/EC90 (외부 레퍼런스 vcell_p0_p6 §2.3).
    # v1 입력은 단일 스칼라 TC50뿐이라 TC10을 유도할 수 없음 — 발명 대신 NULL 유지와
    # 사유를 명시한다 (이전에는 빈 문자열 reason과 함께 조용히 NULL이었음).
    out["safety_margin"] = None
    out["tox_reason"] = ("TI computed from scalar TC50; safety_margin (spec: TC10/EC90) "
                         "left NULL: v1 has no cytotoxicity curve for TC10 (fail-closed)")
    return out
