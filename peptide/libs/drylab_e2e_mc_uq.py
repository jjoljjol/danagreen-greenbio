#!/usr/bin/env python3
"""drylab_e2e_mc_uq.py — [F40] E2E Monte Carlo UQ 파동 전파 엔진 (샘플링·통계 계층).

입력 불확실성 → 최종 생체반응 신뢰구간 전파:
  ΔG_bind (MMPBSA CI90 → 정규) ─→ K_D → potency 인자 PF=KD_ref/KD_s ─┐
  Two-Pore r_s (로그정규, 기하σ=1.15) ─→ 노출 인자 E (AUC 로그민감도 1차) ─┼→ (러너) QSP-ODE 전표본 RK4 → peak 분포 → 분위수 밴드
  QSP k_act (정규 ±10%, 0 절단) ────────────────────────────────────────┘

역할 분담 (SSOT: PLAN-F40-V301-F42-20261012 §1, AGY 승인 ①):
  - 본 lib: 입력 분포 정의·결정론 샘플링·분위수 밴드·WLO 병기·순수 게이트(M2–M4)
  - 전파 적분: run_e2e_mc_uq_pipeline이 run_qsp_ode_pipeline의 검증된
    solver(deriv+rk4_step)를 직접 재사용 — 물리 코드 복제 0건, 충실도는 구성상 보장
  - r_s는 전표본 Two-Pore 재계산 대신 AUC 로그민감도 1차 섭동
    (민감도는 full simulate() 유한차분으로 1회 계산)
  - 시드: sha256("F40:"+candidate_id) 결정론 스트림 (M1 재현성)

표준라이브러리만 사용 (libs 관례). numpy 금지.

공개 심볼 (Stage 4c 감사 대상):
  sample_inputs, quantile_bands, upgrade_wlo_pass_band,
  check_m2_convergence, check_m3_monotonicity, check_m4_phys_range
"""

from __future__ import annotations

import copy
import hashlib
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "CANDIDATES",
    "VIAGA",
    "K_NOMINAL",
    "RS_PARAMS",
    "RT_KCAL_MOL",
    "sample_inputs",
    "quantile_bands",
    "upgrade_wlo_pass_band",
    "check_m2_convergence",
    "check_m3_monotonicity",
    "check_m4_phys_range",
    "rs_log_sensitivities",
]

# --- 후보별 QSP 입력 곡선 해석식 계수 (run_qsp_ode_pipeline.py:211-214와 동일) ---
# C(t) = A·(exp(-k_el·t) − exp(-k_a·t))·scale
BASELINE_CURVES: Dict[str, tuple] = {
    "BKN-VIAGA-V1": (0.0628, 0.15, 1.8, 8.0),
    "BKN-VIAGA-C8": (0.2031, 0.08, 1.4, 8.0),
    "BKN-IGF-M": (0.0632, 0.12, 1.5, 7.5),
    "BKN-FGF-M": (0.0715, 0.10, 1.4, 7.5),
}
CANDIDATES = list(BASELINE_CURVES)
VIAGA = ("BKN-VIAGA-V1", "BKN-VIAGA-C8")

# --- 활성화 상수 정격 (run_qsp_ode_pipeline.py:217/236-238과 동일) ---
K_NOMINAL: Dict[str, float] = {
    "BKN-VIAGA-C8": 0.45, "BKN-VIAGA-V1": 0.38,
    "BKN-IGF-M": 0.55, "BKN-FGF-M": 0.62,
}
KACT_REL_SIGMA = 0.10      # OPERATIONAL (원장 f40_kact_rel_sigma)
RS_GEOMETRIC_SIGMA = 1.15  # OPERATIONAL (원장 f40_rs_geometric_sigma)
RS_PARAMS = ("PS_s_L_h_kg", "sigma_s", "Jv_L_h_kg")
RT_KCAL_MOL = 0.0019872041 * 298.15  # ≈ 0.59248 (심볼 F-15)

DT_HOURS = 0.05
T_MAX_HOURS = 24.0
N_STEPS = int(T_MAX_HOURS / DT_HOURS) + 1  # while t<=24 → 481 노드
SEED_SALT = "F40"


def _seed_rng(candidate_id: str, salt: str = SEED_SALT) -> random.Random:
    h = hashlib.sha256(f"{salt}:{candidate_id}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def rs_log_sensitivities() -> Dict[str, float]:
    """Two-Pore AUC의 로그민감도 ∂lnAUC/∂lnp (1회 계산, full simulate 유한차분)."""
    import sys
    libs = str(Path(__file__).resolve().parent)
    if libs not in sys.path:
        sys.path.insert(0, libs)
    import drylab_peptide_twopore_fcrn as tp

    def auc(pore=None):
        return tp.simulate(1.0, 1.1, 0.16, 0.05, 0.7, pore=pore)["auc_h_ug_ml"]

    out: Dict[str, float] = {}
    for p in RS_PARAMS:
        up = dict(tp.PORE_DEFAULTS); up[p] *= 1.01
        dn = dict(tp.PORE_DEFAULTS); dn[p] *= 0.99
        out[p] = (math.log(auc(up)) - math.log(auc(dn))) / (math.log(1.01) - math.log(0.99))
    return out


def sample_inputs(candidate_id: str, n: int,
                  dg_mean: float, dg_sigma: float,
                  kd_reference_uM: float,
                  sens: Dict[str, float],
                  salt: str = SEED_SALT) -> List[Dict[str, float]]:
    """입력 표본: ΔG 정규 / r_s 로그정규(노출인자 E로 축약) / k 정규(0 절단).

    potency_factor = KD_ref/KD_s — KD_ref는 증거 기반 고정 nominal
    (표본분포 자체 정규화 금지 — 방향성 보존).
    """
    rng = _seed_rng(candidate_id, salt)
    k_nom = K_NOMINAL[candidate_id]
    sig_ln = math.log(RS_GEOMETRIC_SIGMA)
    out = []
    for _ in range(n):
        dg = rng.gauss(dg_mean, dg_sigma)
        kd = math.exp(dg / RT_KCAL_MOL) * 1e6
        pf = kd_reference_uM / kd if kd > 0 else 1.0
        ln_e = sum(s * rng.gauss(0.0, sig_ln) for s in sens.values())
        k = max(rng.gauss(k_nom, KACT_REL_SIGMA * k_nom), 1e-9)
        out.append({"delta_g": dg, "kd_uM": kd, "potency_factor": pf,
                    "exposure": math.exp(ln_e), "k_act": k})
    return out


def quantile_bands(samples: List[float]) -> Dict[str, Any]:
    """P5/P25/P50/P75/P95 + 평균·SD + 90% CI."""
    s = sorted(samples)
    n = len(s)
    def q(p):
        k = (n - 1) * p
        f = math.floor(k)
        return s[f] + (s[min(f + 1, n - 1)] - s[f]) * (k - f)
    mean = sum(s) / n
    var = sum((v - mean) ** 2 for v in s) / n
    return {"n": n, "mean": round(mean, 4), "sd": round(math.sqrt(var), 4),
            "p5": round(q(0.05), 4), "p25": round(q(0.25), 4),
            "p50": round(q(0.50), 4), "p75": round(q(0.75), 4),
            "p95": round(q(0.95), 4),
            "ci90": [round(q(0.05), 4), round(q(0.95), 4)]}


def upgrade_wlo_pass_band(wlo_sidecar: Dict[str, Any],
                          bands: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """사이드카 복사본에 template별 quantile_band 병기 (원본 무결성 — M5).

    bands: {template: quantile_bands 출력}. 기존 필드 일절 변경 없음.
    """
    patched = copy.deepcopy(wlo_sidecar)
    for assay in patched.get("assays", []):
        tmpl = assay.get("template", "")
        if tmpl in bands:
            assay["quantile_band"] = {"source": "EXP-E2E-MC-UQ-01 (F40)",
                                      **bands[tmpl]}
    return patched


def check_m2_convergence(peaks: List[float]) -> Dict[str, Any]:
    """M2: 전반/전체 P50 차이 < CI폭의 5%."""
    full = quantile_bands(peaks)
    half = quantile_bands(peaks[:len(peaks) // 2])
    width = full["ci90"][1] - full["ci90"][0]
    gap = abs(half["p50"] - full["p50"])
    tol = 0.05 * width if width > 0 else 1e-9
    return {"pass": gap < tol, "gap": round(gap, 6), "tol": round(tol, 6)}


def check_m3_monotonicity(inputs: List[Dict[str, float]], peaks: List[float]) -> Dict[str, Any]:
    """M3: 총 구동력 D=k·PF·E 십분위 평균 peak의 Spearman ρ > 0.9 (QSP Q2 승계)."""
    drive = [s["k_act"] * s["potency_factor"] * s["exposure"] for s in inputs]
    order = sorted(range(len(drive)), key=lambda i: drive[i])
    nb = 10
    means = [sum(peaks[i] for i in order[j::nb]) / len(order[j::nb]) for j in range(nb)]
    rx = sorted(range(nb), key=lambda i: means[i])
    rank = [0] * nb
    for r, i in enumerate(rx):
        rank[i] = r
    d2 = sum((i - rank[i]) ** 2 for i in range(nb))
    rho = 1 - 6 * d2 / (nb * (nb * nb - 1))
    return {"pass": rho > 0.9, "spearman_rho": round(rho, 4)}


def check_m4_phys_range(candidate_id: str, peaks: List[float]) -> Dict[str, Any]:
    """M4: VIAGA peak ∈ [0.20, 1.00], CATFISH 직경 > 0 (QSP Q4 승계)."""
    if candidate_id in VIAGA:
        ok = all(0.20 <= v <= 1.00 for v in peaks)
        detail = f"range [{min(peaks)}, {max(peaks)}] ⊂ [0.20, 1.00]"
    else:
        ok = all(v > 0 for v in peaks)
        detail = f"min {min(peaks)} > 0"
    return {"pass": ok, "detail": detail}
