from __future__ import annotations

from typing import Any, Dict

__all__ = [
    "calc_kolmogorov_eddy_length",
    "compare_bioreactor_timescales",
    "calc_bead_to_bead_expansion",
    "calc_perfusion_economics",
]

CARRIER_DC_UM = (150.0, 200.0)


def calc_kolmogorov_eddy_length(
    power_w_m3: float, kinematic_viscosity: float = 1e-6, density: float = 1000.0
) -> Dict[str, Any]:
    # ponytail: 등방성 난류 가정. 비뉴턴/국소분포는 CFD 상위모델 몫.
    if power_w_m3 <= 0 or kinematic_viscosity <= 0 or density <= 0:
        raise ValueError("power/viscosity/density must be positive")
    eps = power_w_m3 / density
    eta_m = (kinematic_viscosity**3 / eps) ** 0.25
    eta_um = eta_m * 1e6
    return {
        "epsilon_m2_s3": eps,
        "eta_um": eta_um,
        "carrier_dc_um": list(CARRIER_DC_UM),
        "shear_damage_risk": eta_um < CARRIER_DC_UM[1],
    }


def compare_bioreactor_timescales(reactor_type: str, volume_m3: float) -> Dict[str, Any]:
    # ponytail: 문헌기반 스케일링 휴리스틱(스크리닝용). 정밀값은 CFD/PIV 몫.
    models = {
        "STR": (25.0, 0.35, 25.0, -0.15),
        "BubbleColumn": (60.0, 0.40, 15.0, -0.10),
        "Airlift": (45.0, 0.38, 18.0, -0.12),
    }
    if reactor_type not in models:
        raise ValueError(f"reactor_type must be one of {sorted(models)}")
    if volume_m3 <= 0:
        raise ValueError("volume_m3 must be positive")
    a, b, c, d = models[reactor_type]
    t_mix = a * volume_m3**b
    kla_h = c * volume_m3**d
    tau = 3600.0 / kla_h
    return {
        "reactor": reactor_type,
        "volume_m3": volume_m3,
        "t_mix_s": t_mix,
        "kLa_per_h": kla_h,
        "tau_OTR_s": tau,
        "hypoxia_risk": t_mix > tau,
    }


def calc_bead_to_bead_expansion(
    initial_cells: float,
    carrier_area_cm2_ml: float,
    days: int = 7,
    expansion_ratio: float = 10.0,
    transfer_eff: float = 0.88,
) -> Dict[str, Any]:
    # ponytail: 체적선형 가정. 합류도 동역학은 상위 모델 몫.
    if initial_cells <= 0 or carrier_area_cm2_ml <= 0 or days <= 0:
        raise ValueError("cells/area/days must be positive")
    final = initial_cells * expansion_ratio * transfer_eff
    enzymatic = initial_cells * expansion_ratio * 0.80
    return {
        "final_cells": final,
        "enzymatic_cells": enzymatic,
        "yield_advantage": final / enzymatic,
        "continuous": carrier_area_cm2_ml >= 20.0,
        "days": days,
    }


def calc_perfusion_economics(
    target_cells: float,
    fed_batch_density: float = 1e7,
    perfusion_density: float = 1e8,
    media_cost_usd_l: float = 2.5,
) -> Dict[str, Any]:
    # ponytail: 배지교환계수 고정(fed-batch 1.5x, perfusion 5x). 플랜트별 원가는 상위 몫.
    if target_cells <= 0:
        raise ValueError("target_cells must be positive")
    v_fb = target_cells / fed_batch_density / 1000.0
    v_pf = target_cells / perfusion_density / 1000.0
    media_fb = v_fb * 1.5
    media_pf = v_pf * 5.0
    return {
        "volume_fb_L": v_fb,
        "volume_perf_L": v_pf,
        "footprint_reduction": 1.0 - v_pf / v_fb,
        "media_fb_L": media_fb,
        "media_perf_L": media_pf,
        "cost_fb_usd": media_fb * media_cost_usd_l,
        "cost_perf_usd": media_pf * media_cost_usd_l,
    }
