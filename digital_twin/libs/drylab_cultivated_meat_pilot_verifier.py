from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Union

try:
    from .drylab_cultivated_meat_sim import (
        calc_bead_to_bead_expansion,
        calc_kolmogorov_eddy_length,
        calc_perfusion_economics,
        compare_bioreactor_timescales,
    )
except (ImportError, ValueError):
    from drylab_cultivated_meat_sim import (
        calc_bead_to_bead_expansion,
        calc_kolmogorov_eddy_length,
        calc_perfusion_economics,
        compare_bioreactor_timescales,
    )

__all__ = [
    "verify_upstream_seed_train",
    "verify_midstream_bioreactor",
    "verify_downstream_perfusion",
    "run_pilot_verification",
]


def _root() -> Path:
    # ponytail: DRYLAB_ROOT 환경변수 우선. 하드코딩 금지.
    return Path(os.environ.get("DRYLAB_ROOT", Path(__file__).resolve().parents[2]))


def _load_spec(spec: Optional[Union[Dict[str, Any], str, Path]] = None) -> Dict[str, Any]:
    if isinstance(spec, dict):
        return spec
    p = Path(spec) if spec else _root() / "control/cultivated_meat_pilot_spec.json"
    return json.loads(p.read_text(encoding="utf-8"))


def verify_upstream_seed_train(spec: Optional[Union[Dict[str, Any], str, Path]] = None) -> Dict[str, Any]:
    # ponytail: 판정은 sim 모듈 재사용. 임계값만 스펙에서 읽음.
    s = _load_spec(spec)["stages"]["upstream_seed_train"]
    m = calc_bead_to_bead_expansion(1e6, s["initial_carrier_area_cm2_ml"], expansion_ratio=s["expansion_ratio"], transfer_eff=0.88)
    checks = {
        "yield_advantage>=min": m["yield_advantage"] >= s["yield_advantage_min"],
        "continuous": m["continuous"] is True,
    }
    return {"metrics": m, "checks": checks, "passed": all(checks.values())}


def verify_midstream_bioreactor(
    spec: Optional[Union[Dict[str, Any], str, Path]] = None, power_w_m3: Optional[float] = None
) -> Dict[str, Any]:
    # ponytail: eta 물리식은 sim에 위임. 본 함수는 스펙 임계값 대조만.
    s = _load_spec(spec)["stages"]["midstream_production_bioreactor"]
    p = power_w_m3 if power_w_m3 is not None else s["max_power_density_w_m3"]
    k = calc_kolmogorov_eddy_length(p)
    t = compare_bioreactor_timescales("STR", s["volume_m3"])
    checks = {
        "eta>=min": k["eta_um"] >= s["target_kolmogorov_eddy_um_min"],
        "shear_risk==allowed": k["shear_damage_risk"] == s["shear_damage_risk_allowed"],
        "no_hypoxia": t["hypoxia_risk"] == s["hypoxia_risk_allowed"],
    }
    return {"metrics": {"kolmogorov": k, "timescales": t, "power_w_m3": p}, "checks": checks, "passed": all(checks.values())}


def verify_downstream_perfusion(spec: Optional[Union[Dict[str, Any], str, Path]] = None) -> Dict[str, Any]:
    # ponytail: 재순환 효과는 비용식에 승수로만 반영. 플랜트 원가는 상위 몫.
    s = _load_spec(spec)["stages"]["downstream_perfusion_harvest"]
    e = calc_perfusion_economics(1e12, fed_batch_density=s["benchmark_fed_batch_density"], perfusion_density=s["target_cell_density_cells_ml_min"])
    recycled_cost = e["cost_perf_usd"] * (1.0 - s["media_recycling_ratio"])
    reduction = 1.0 - recycled_cost / e["cost_fb_usd"]
    checks = {
        "footprint>=min": e["footprint_reduction"] >= s["target_footprint_reduction_min"],
        "cost_reduction>=min": reduction >= s["media_cost_reduction_min"],
    }
    return {"metrics": {**e, "recycled_cost_usd": recycled_cost, "cost_reduction": reduction}, "checks": checks, "passed": all(checks.values())}


def run_pilot_verification(spec_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    # ponytail: 3단계 호출+집계만. Grade 정책은 스펙 acceptance 그대로.
    spec = _load_spec(spec_path)
    stages = {
        "upstream": verify_upstream_seed_train(spec),
        "midstream": verify_midstream_bioreactor(spec),
        "downstream": verify_downstream_perfusion(spec),
    }
    total = sum(len(v["checks"]) for v in stages.values())
    passed = sum(sum(1 for c in v["checks"].values() if c) for v in stages.values())
    rate = passed / total if total else 0.0
    acc = spec.get("acceptance_criteria", {})
    grade = "A" if rate >= acc.get("pass_threshold", 1.0) else ("B" if rate >= 0.7 else "F")
    return {"overall_grade": grade, "total_checks": total, "passed_checks": passed, "pass_rate": rate, "stages": stages}
