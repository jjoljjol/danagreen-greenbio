from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Optional

__all__ = [
    "calculate_kolmogorov_microscale",
    "evaluate_macroporous_shear_protection",
    "calculate_perfusion_oxygen_balance",
    "evaluate_upstream_cell_expansion",
    "evaluate_downstream_perfusion",
    "verify_cell_biomanufacturing",
]


def calculate_kolmogorov_microscale(
    power_density_w_m3: float,
    kinematic_viscosity: float = 1.0e-6,
    density: float = 1000.0,
) -> float:
    # ponytail: 난류 에너지 소산율 epsilon = P / (rho * V) -> 콜모고로프 에디 길이 eta = (nu^3 / epsilon)^(1/4)
    epsilon = max(power_density_w_m3, 1.0e-6) / density
    eta_m = (kinematic_viscosity**3 / epsilon) ** 0.25
    return eta_m * 1.0e6  # um 변환


def evaluate_macroporous_shear_protection(
    power_density_w_m3: float,
    carrier_diameter_um: float = 180.0,
    pore_size_um: float = 35.0,
    shear_sheltering_factor: float = 0.85,
) -> Dict[str, Any]:
    # ponytail: 다공성 비드 내부 세포는 외부 난류 에디로부터 차폐됨 (기공 크기 < 콜모고로프 에디 길이 조건)
    # 기하 모순 가드: 기공이 비드 외경 이상이면 유효 다공 구조가 성립하지 않음 (센서/스펙 오입력 방어)
    geometric_anomaly = bool(pore_size_um >= carrier_diameter_um)

    eta_um = calculate_kolmogorov_microscale(power_density_w_m3)
    raw_shear_risk = eta_um < carrier_diameter_um

    # 기공 내부 세포가 받는 유효 난류 에디 침투율
    # 기하 모순 시 물리적 해석 불가(기공 == 비드 전체) -> pore_protected를 False로 강제하여 안전측 판정
    pore_protected = (eta_um > pore_size_um) and not geometric_anomaly
    effective_shear_risk = (not pore_protected) if raw_shear_risk else False
    sheltered_shear_reduction_pct = 0.0 if geometric_anomaly else shear_sheltering_factor * 100.0

    return {
        "power_density_w_m3": power_density_w_m3,
        "kolmogorov_eddy_um": round(eta_um, 2),
        "carrier_diameter_um": carrier_diameter_um,
        "pore_size_um": pore_size_um,
        "geometric_anomaly": geometric_anomaly,
        "raw_shear_damage_risk": raw_shear_risk,
        "pore_protected": pore_protected,
        "effective_shear_damage_risk": effective_shear_risk,
        "shear_sheltering_factor": shear_sheltering_factor,
        "sheltered_shear_reduction_pct": sheltered_shear_reduction_pct,
    }


def calculate_perfusion_oxygen_balance(
    volume_m3: float,
    power_density_w_m3: float,
    target_cell_density_cells_ml: float = 8.0e7,
    cell_specific_our_mol_cell_s: float = 2.0e-18,  # bSC/MSC 표준 qO2: ~0.17 pmol/(cell*day)
    perfusion_recirculation_rate_vvd: float = 8.0,  # ATF 중공사막 외부 순환율
    membrane_oxygenator_do_mg_l: float = 38.0,      # 순수 산소막 포화 용존산소
) -> Dict[str, Any]:
    # ponytail: 저전단 운전 시 반응기 산소전달(kla)과 ATF 막 산소화기(Membrane Oxygenator) 순환의 통합 물질수지
    volume_l = volume_m3 * 1000.0
    total_cells = target_cell_density_cells_ml * 1000.0 * volume_l  # cells

    # 총 산소 소비율 (OUR: Oxygen Uptake Rate, mmol/h)
    our_mmol_h = total_cells * cell_specific_our_mol_cell_s * 3600.0 * 1000.0

    # 반응기 자체 kla (마이크로스파저 + 저전단 임펠러 결합: kla = 15.0 * (P/V)^0.3)
    # 클램프 가드: 음수 P/V는 (P/V)**0.3 연산에서 복소수를 생성하여 TypeError 크래시 유발 -> 0.0으로 수렴
    p_v_safe = max(0.0, float(power_density_w_m3))
    kla_per_h = max(8.0, 15.0 * (p_v_safe**0.3))
    c_star_mmol_l = 0.218  # 37C 포화 용존산소 농도 ~7.0 mg/L = 0.218 mmol/L
    c_crit_mmol_l = 0.065  # 임계 산소 농도 (~30% 포화)
    otr_reactor_mmol_h = kla_per_h * (c_star_mmol_l - c_crit_mmol_l) * volume_l

    # ATF 외부 막 산소화기(Hollow Fiber Membrane Oxygenator) 순환 공급율 (mmol/h)
    recirc_flow_l_h = (volume_l * perfusion_recirculation_rate_vvd) / 24.0
    membrane_o2_supply_mmol_h = recirc_flow_l_h * (membrane_oxygenator_do_mg_l / 32.0)

    total_o2_supply_mmol_h = otr_reactor_mmol_h + membrane_o2_supply_mmol_h
    oxygen_satisfaction_ratio = total_o2_supply_mmol_h / max(our_mmol_h, 1.0e-6)
    hypoxia_risk = oxygen_satisfaction_ratio < 1.0

    return {
        "reactor_volume_l": volume_l,
        "power_density_w_m3": power_density_w_m3,
        "our_mmol_h": round(our_mmol_h, 2),
        "reactor_otr_mmol_h": round(otr_reactor_mmol_h, 2),
        "perfusion_o2_supply_mmol_h": round(membrane_o2_supply_mmol_h, 2),
        "total_o2_supply_mmol_h": round(total_o2_supply_mmol_h, 2),
        "oxygen_satisfaction_ratio": round(oxygen_satisfaction_ratio, 3),
        "hypoxia_risk": hypoxia_risk,
    }


def evaluate_upstream_cell_expansion(
    surface_area_cm2_ml: float = 80.0,
    confluence_trigger_cells_cm2: tuple[float, float] = (15000.0, 25000.0),
    expansion_ratio: float = 10.0,
    transfer_efficiency: float = 0.88,
    continuous_operation: bool = True,
) -> Dict[str, Any]:
    # ponytail: 무탈착 Bead-to-Bead 확장 vs 트립신 효소 탈착 수율 비교
    # 엄밀한 수치 클램프: 전이 효율은 물리적으로 [0.0, 1.0] 범위 (1.0 초과는 음수 손실률, 음수는 >100% 손실)
    eff_safe = min(1.0, max(0.0, float(transfer_efficiency)))
    enzymatic_loss_rate = 0.25
    bead_transfer_loss_rate = 1.0 - eff_safe

    yield_advantage = (1.0 - bead_transfer_loss_rate) / (1.0 - enzymatic_loss_rate)
    return {
        "surface_area_cm2_ml": surface_area_cm2_ml,
        "confluence_trigger_cells_cm2": list(confluence_trigger_cells_cm2),
        "expansion_ratio": expansion_ratio,
        "transfer_efficiency": eff_safe,
        "transfer_efficiency_input": transfer_efficiency,
        "yield_advantage": round(yield_advantage, 3),
        "continuous_operation": continuous_operation,
        "yield_advantage_pass": yield_advantage >= 1.05,
    }


def evaluate_downstream_perfusion(
    target_density_cells_ml: float = 8.0e7,
    benchmark_batch_density: float = 1.0e7,
    media_recycling_ratio: float = 0.50,
    target_footprint_reduction_min: float = 0.85,
    media_cost_reduction_min: float = 0.35,
) -> Dict[str, Any]:
    # ponytail: ATF 초고밀도 관류 풋프린트 절감 및 나노여과 배지 재활용 비용 절감
    footprint_reduction = 1.0 - (benchmark_batch_density / max(target_density_cells_ml, 1.0))
    media_cost_reduction = media_recycling_ratio * 0.85 * 0.92

    return {
        "target_density_cells_ml": target_density_cells_ml,
        "benchmark_batch_density": benchmark_batch_density,
        "footprint_reduction": round(footprint_reduction, 3),
        "media_recycling_ratio": media_recycling_ratio,
        "media_cost_reduction": round(media_cost_reduction, 3),
        "footprint_reduction_pass": footprint_reduction >= target_footprint_reduction_min,
        "media_cost_reduction_pass": media_cost_reduction >= media_cost_reduction_min,
    }


def verify_cell_biomanufacturing(
    spec: Optional[Dict[str, Any] | str | Path] = None,
    domain: str = "cultivated_meat",
) -> Dict[str, Any]:
    # ponytail: 범용 세포 대량생산 7대 공학 지표 검증기
    if spec is None:
        spec_path = Path(__file__).resolve().parents[2] / "control/cell_biomanufacturing_spec.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    elif isinstance(spec, (str, Path)):
        spec = json.loads(Path(spec).read_text(encoding="utf-8"))

    profiles = spec.get("domain_profiles", {})
    domain_alias = {
        "biologics_cho": "cho_biologics",
        "regenerative_organoid": "hiPSC_organoid",
        "hipsc_organoid": "hiPSC_organoid",
    }
    canon_domain = domain_alias.get(domain, domain)
    profile = profiles.get(canon_domain) or profiles.get(domain)
    if not profile:
        raise ValueError(f"지원되지 않는 세포 생산 도메인입니다: {domain}")

    up_cfg = profile.get("upstream_seed_train", {})
    mid_cfg = profile.get("midstream_production_bioreactor", {})
    down_cfg = profile.get("downstream_perfusion_harvest", {})

    # 1. 상류 검증
    up_res = evaluate_upstream_cell_expansion(
        surface_area_cm2_ml=up_cfg.get("carrier_surface_cm2_ml", 80.0),
        confluence_trigger_cells_cm2=tuple(up_cfg.get("confluence_trigger_cells_cm2", [15000.0, 25000.0])),
        expansion_ratio=up_cfg.get("expansion_ratio", 10.0),
        transfer_efficiency=up_cfg.get("transfer_efficiency_min", 0.85),
        continuous_operation=up_cfg.get("continuous_operation", True),
    )

    # 2. 중류 검증 (다공성 비드 전단 차폐 + ATF 용존산소 보충)
    p_v = mid_cfg.get("operating_power_density_w_m3", 1.0)
    shear_res = evaluate_macroporous_shear_protection(
        power_density_w_m3=p_v,
        carrier_diameter_um=mid_cfg.get("carrier_diameter_um", 180.0),
        pore_size_um=mid_cfg.get("pore_size_um", 35.0),
        shear_sheltering_factor=mid_cfg.get("shear_sheltering_factor", 0.85),
    )
    o2_res = calculate_perfusion_oxygen_balance(
        volume_m3=mid_cfg.get("volume_m3", 1.0),
        power_density_w_m3=p_v,
        target_cell_density_cells_ml=down_cfg.get("target_cell_density_cells_ml_min", 8.0e7),
        cell_specific_our_mol_cell_s=mid_cfg.get("cell_specific_our_mol_cell_s", 2.0e-18),
        perfusion_recirculation_rate_vvd=mid_cfg.get("perfusion_recirculation_rate_vvd", 8.0),
        membrane_oxygenator_do_mg_l=mid_cfg.get("membrane_oxygenator_do_mg_l", 38.0),
    )

    # 3. 하류 검증
    down_res = evaluate_downstream_perfusion(
        target_density_cells_ml=down_cfg.get("target_cell_density_cells_ml_min", 8.0e7),
        benchmark_batch_density=down_cfg.get("benchmark_batch_density", 1.0e7),
        media_recycling_ratio=down_cfg.get("media_recycling_ratio", 0.50),
        target_footprint_reduction_min=down_cfg.get("target_footprint_reduction_min", 0.85),
        media_cost_reduction_min=down_cfg.get("media_cost_reduction_min", 0.35),
    )

    # 7대 체크리스트
    # ponytail: 하류 판정은 스펙별 임계값(target_footprint_reduction_min/media_cost_reduction_min) 준수
    footprint_min = down_cfg.get("target_footprint_reduction_min", 0.85)
    media_cost_min = down_cfg.get("media_cost_reduction_min", 0.35)
    footprint_pass = down_res["footprint_reduction"] >= footprint_min
    media_cost_pass = down_res["media_cost_reduction"] >= media_cost_min
    checks = [
        {"name": "upstream_yield_advantage", "pass": up_res["yield_advantage_pass"], "value": up_res["yield_advantage"]},
        {"name": "upstream_continuous_operation", "pass": up_res["continuous_operation"], "value": up_res["continuous_operation"]},
        {"name": "midstream_effective_shear_protection", "pass": not shear_res["effective_shear_damage_risk"] and not shear_res.get("geometric_anomaly", False), "value": shear_res["pore_protected"]},
        {"name": "midstream_oxygen_balance_no_hypoxia", "pass": not o2_res["hypoxia_risk"], "value": o2_res["oxygen_satisfaction_ratio"]},
        {"name": "downstream_high_density_perfusion", "pass": down_res["target_density_cells_ml"] >= 5.0e7, "value": down_res["target_density_cells_ml"]},
        {"name": "downstream_footprint_reduction", "pass": footprint_pass, "value": down_res["footprint_reduction"]},
        {"name": "downstream_media_cost_reduction", "pass": media_cost_pass, "value": down_res["media_cost_reduction"]},
    ]

    passed_count = sum(1 for c in checks if c["pass"])
    total_count = len(checks)
    pass_rate = passed_count / total_count
    overall_grade = "A" if pass_rate >= 0.95 else ("B" if pass_rate >= 0.70 else "F")

    return {
        "domain": canon_domain,
        "target_organism": profile.get("target_organism"),
        "primary_cell_line": profile.get("primary_cell_line"),
        "overall_grade": overall_grade,
        "total_checks": total_count,
        "passed_checks": passed_count,
        "pass_rate": round(pass_rate, 3),
        "checks": checks,
        "upstream": up_res,
        "midstream": {
            "shear": shear_res,
            "oxygen": o2_res,
        },
        "downstream": down_res,
    }
