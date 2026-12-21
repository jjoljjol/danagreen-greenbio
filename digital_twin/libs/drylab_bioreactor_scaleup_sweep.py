# ponytail:
# Module: drylab_bioreactor_scaleup_sweep
# Purpose: Bioreactor Scale-Up Operating Window Parameter Sweep & Multi-Objective Yield Optimizer
# Status: v1.0 — 2026-09-18
# Integration of workspace Bioreactor Digital Twin & CFD Scale-Up Design Space

from __future__ import annotations

import copy
import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

# Root 및 Libs 경로 동적 설정
DRYLAB_ROOT = Path(os.environ.get("DRYLAB_ROOT", ""))
if not DRYLAB_ROOT or not DRYLAB_ROOT.exists():
    DRYLAB_ROOT = Path(__file__).resolve().parents[2]

LIBS_DIR = DRYLAB_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

import drylab_bioreactor_digital_twin as bdt
import drylab_sim_runner as sim_runner

__all__ = [
    "ScaleUpSweepGrid",
    "ScaleUpSweepPoint",
    "ScaleUpSweepResult",
    "ScaleUpSweepEngine",
    "run_bioreactor_scaleup_sweep",
]


@dataclass
class ScaleUpSweepGrid:
    """스케일업 운전창 파라미터 스윕 격자 정의."""
    scaffold_loading_range_g_l: List[float] = field(
        default_factory=lambda: [5.0, 10.0, 15.0, 20.0, 25.0]
    )
    power_density_range_w_m3: List[float] = field(
        default_factory=lambda: [0.1, 0.5, 1.0, 1.5, 2.0]
    )
    perfusion_rate_range_vvd: List[float] = field(
        default_factory=lambda: [0.5, 1.0, 1.5, 2.0, 3.0]
    )
    duration_h: float = 120.0
    dt_h: float = 1.0


@dataclass
class ScaleUpSweepPoint:
    """단일 스윕 운전점 시뮬레이션 결과."""
    scaffold_loading_g_l: float
    power_density_w_m3: float
    perfusion_rate_vvd: float
    peak_vcd_cells_ml: float
    final_vcd_cells_ml: float
    final_viability_pct: float
    total_cells_harvested: float
    space_time_yield_cells_l_day: float
    medium_consumed_l: float
    kolmogorov_microscale_um: float
    effective_shear_stress_pa: float
    shear_damage_occurred: bool
    hypoxia_occurred: bool
    verdict: str
    optimization_score: float


@dataclass
class ScaleUpSweepResult:
    """스케일업 운전창 스윕 전체 종합 결과."""
    domain: str
    total_points_evaluated: int
    optimal_point: ScaleUpSweepPoint
    sweep_points: List[ScaleUpSweepPoint]
    operational_window: Dict[str, Any]
    sensitivity_analysis: Dict[str, float]
    recommendations: List[str]


class ScaleUpSweepEngine:
    """바이오리액터 스케일업 운전창 탐색 및 다목적 최적화 엔진."""

    def __init__(self, domain: str = "cultivated_meat") -> None:
        self.domain = bdt.normalize_domain_name(domain) if hasattr(bdt, "normalize_domain_name") else domain
        self.base_config = bdt.DOMAIN_DEFAULT_CONFIGS.get(
            self.domain, bdt.DOMAIN_DEFAULT_CONFIGS["cultivated_meat"]
        )

    def _compute_optimization_score(
        self,
        summary: Dict[str, Any],
        loading: float,
        power_density: float,
        perfusion: float,
    ) -> float:
        """다목적 목적함수 계산 (수율 극대화 + 전단/저산소 페널티 + 배지 소모비 최적화)."""
        vcd_millions = summary.get("peak_viable_cell_density_cells_ml", 0.0) / 1.0e6
        viability = summary.get("final_viability_pct", 0.0) / 100.0
        sty = summary.get("space_time_yield_cells_l_day", 0.0) / 1.0e6

        score = vcd_millions * 0.45 + (viability * 25.0) + (sty * 0.15)

        # 전단 손상 및 저산소증 감지 시 페널티 부과
        if summary.get("shear_damage_occurred"):
            score -= 50.0
        if summary.get("hypoxia_occurred"):
            score -= 60.0

        # 과도한 관류율 배지 낭비 페널티 (경제성 감점)
        if perfusion > 2.0:
            score -= (perfusion - 2.0) * 5.0

        return max(0.0, round(score, 3))

    def run_sweep(
        self,
        grid: Optional[ScaleUpSweepGrid] = None,
        config_override: Optional[bdt.BioreactorConfig] = None,
    ) -> ScaleUpSweepResult:
        """파라미터 격자 스윕 수행 및 최적 운전점 도출."""
        g = grid or ScaleUpSweepGrid()
        base = config_override or copy.deepcopy(self.base_config)

        sweep_points: List[ScaleUpSweepPoint] = []
        best_point: Optional[ScaleUpSweepPoint] = None
        best_score = -1.0

        for loading in g.scaffold_loading_range_g_l:
            for p_v in g.power_density_range_w_m3:
                for perf in g.perfusion_rate_range_vvd:
                    # 도메인 특화 설정 갱신
                    cfg = copy.deepcopy(base)
                    cfg.scaffold_loading_g_l = loading
                    cfg.power_density_w_m3 = p_v
                    cfg.perfusion_rate_vvd = perf

                    # 디지털 트윈 시뮬레이션 가동
                    sim = bdt.BioreactorDigitalTwin(cfg)
                    res = sim.simulate(duration_h=g.duration_h, dt_h=g.dt_h)
                    summary = res.summary_metrics

                    score = self._compute_optimization_score(summary, loading, p_v, perf)

                    point = ScaleUpSweepPoint(
                        scaffold_loading_g_l=loading,
                        power_density_w_m3=p_v,
                        perfusion_rate_vvd=perf,
                        peak_vcd_cells_ml=summary.get("peak_viable_cell_density_cells_ml", 0.0),
                        final_vcd_cells_ml=summary.get("final_viable_cell_density_cells_ml", 0.0),
                        final_viability_pct=summary.get("final_viability_pct", 0.0),
                        total_cells_harvested=summary.get("total_cells_harvested", 0.0),
                        space_time_yield_cells_l_day=summary.get("space_time_yield_cells_l_day", 0.0),
                        medium_consumed_l=summary.get("cumulative_medium_consumed_l", 0.0),
                        kolmogorov_microscale_um=summary.get("kolmogorov_microscale_um", 0.0),
                        effective_shear_stress_pa=summary.get("effective_shear_stress_pa", 0.0),
                        shear_damage_occurred=summary.get("shear_damage_occurred", False),
                        hypoxia_occurred=summary.get("hypoxia_occurred", False),
                        verdict=res.verdict,
                        optimization_score=score,
                    )
                    sweep_points.append(point)

                    if score > best_score and not point.shear_damage_occurred and not point.hypoxia_occurred:
                        best_score = score
                        best_point = point

        # 최적점이 없을 경우(모두 결함) 최고 점수점 선정
        if best_point is None and sweep_points:
            best_point = max(sweep_points, key=lambda p: p.optimization_score)

        # 운전 안전 영역 (Safe Operating Window) 분석
        safe_points = [p for p in sweep_points if not p.shear_damage_occurred and not p.hypoxia_occurred]
        if safe_points:
            op_window = {
                "safe_scaffold_loading_min_max_g_l": [
                    min(p.scaffold_loading_g_l for p in safe_points),
                    max(p.scaffold_loading_g_l for p in safe_points),
                ],
                "safe_power_density_min_max_w_m3": [
                    min(p.power_density_w_m3 for p in safe_points),
                    max(p.power_density_w_m3 for p in safe_points),
                ],
                "safe_perfusion_rate_min_max_vvd": [
                    min(p.perfusion_rate_vvd for p in safe_points),
                    max(p.perfusion_rate_vvd for p in safe_points),
                ],
                "safe_operating_fraction": round(len(safe_points) / len(sweep_points), 3),
            }
        else:
            op_window = {
                "safe_scaffold_loading_min_max_g_l": [0.0, 0.0],
                "safe_power_density_min_max_w_m3": [0.0, 0.0],
                "safe_perfusion_rate_min_max_vvd": [0.0, 0.0],
                "safe_operating_fraction": 0.0,
            }

        # 파라미터 민감도 분석 (단순 선형 상관도 근사)
        sensitivity = self._compute_sensitivity(sweep_points)

        # 스케일업 권고사항 도출
        recommendations = self._generate_recommendations(best_point, op_window, sensitivity)

        return ScaleUpSweepResult(
            domain=self.domain,
            total_points_evaluated=len(sweep_points),
            optimal_point=best_point,
            sweep_points=sweep_points,
            operational_window=op_window,
            sensitivity_analysis=sensitivity,
            recommendations=recommendations,
        )

    def _compute_sensitivity(self, points: List[ScaleUpSweepPoint]) -> Dict[str, float]:
        """주요 파라미터별 세포 생산 수율 민감도(Slope) 계산."""
        if not points:
            return {}

        avg_yield = sum(p.peak_vcd_cells_ml for p in points) / len(points)
        loading_effect = 0.0
        power_effect = 0.0
        perf_effect = 0.0

        for p in points:
            loading_effect += (p.scaffold_loading_g_l - 15.0) * (p.peak_vcd_cells_ml - avg_yield)
            power_effect += (p.power_density_w_m3 - 1.0) * (p.peak_vcd_cells_ml - avg_yield)
            perf_effect += (p.perfusion_rate_vvd - 1.5) * (p.peak_vcd_cells_ml - avg_yield)

        denom = max(avg_yield, 1.0)
        return {
            "scaffold_loading_sensitivity": round(loading_effect / (len(points) * denom), 4),
            "power_density_sensitivity": round(power_effect / (len(points) * denom), 4),
            "perfusion_rate_sensitivity": round(perf_effect / (len(points) * denom), 4),
        }

    def _generate_recommendations(
        self,
        optimal: ScaleUpSweepPoint,
        op_window: Dict[str, Any],
        sensitivity: Dict[str, float],
    ) -> List[str]:
        """도메인 특화 공정 스케일업 운전 권고사항 도출."""
        recs: List[str] = [
            f"권장 지지체 투입량: {optimal.scaffold_loading_g_l} g/L (최대 세포 농도: {optimal.peak_vcd_cells_ml:.2e} cells/mL)",
            f"권장 교반 동력밀도: {optimal.power_density_w_m3} W/m³ (콜모고로프 마이크로스케일: {optimal.kolmogorov_microscale_um:.1f} μm, 전단 손상 방어)",
            f"권장 관류 교체율: {optimal.perfusion_rate_vvd} VVD (최종 생존율: {optimal.final_viability_pct:.1f}%)",
        ]
        if op_window.get("safe_operating_fraction", 0.0) < 0.50:
            recs.append("⚠️ 운전 안전 영역이 50% 미만이므로 스케일업 시 전단 민감도 및 막 산소화기 유로 정밀 제어 필수")
        else:
            recs.append("✅ 광범위한 안정 운전창 확보 완료: 산업용 1,000L+ 스케일업 적용 적합")
        return recs


def generate_sweep_report_markdown(result: ScaleUpSweepResult) -> str:
    """스케일업 스윕 결과 종합 리포트 마크다운 생성."""
    opt = result.optimal_point
    lines = [
        f"# 📊 [바이오리액터 스케일업] `{result.domain}` 운전창 다목적 파라미터 스윕 리포트",
        "",
        f"> **평가 운전점 수**: {result.total_points_evaluated}개 조합 | **안전 운전 비율**: {result.operational_window.get('safe_operating_fraction', 0.0)*100:.1f}%  ",
        f"> **최적 운전점 (Sweet Spot)**: Loading `{opt.scaffold_loading_g_l} g/L`, P/V `{opt.power_density_w_m3} W/m³`, Perfusion `{opt.perfusion_rate_vvd} VVD`  ",
        "",
        "---",
        "",
        "## 1. 최적 운전점 핵심 지표",
        "",
        f"- **최대 생존 세포 밀도 (Peak VCD)**: `{opt.peak_vcd_cells_ml:.2e} cells/mL`",
        f"- **최종 세포 생존율 (Final Viability)**: `{opt.final_viability_pct:.1f}%`",
        f"- **총 수확 세포수 (Harvest Cells)**: `{opt.total_cells_harvested:.2e} cells`",
        f"- **시공간 수율 (Space-Time Yield)**: `{opt.space_time_yield_cells_l_day:.2e} cells/(L·day)`",
        f"- **유효 전단응력**: `{opt.effective_shear_stress_pa:.3f} Pa` (전단 손상: `{opt.shear_damage_occurred}`)",
        f"- **저산소증 발생 여부**: `{opt.hypoxia_occurred}`",
        f"- **최적화 종합 스코어**: `{opt.optimization_score}`",
        "",
        "---",
        "",
        "## 2. 안전 운전 영역 (Safe Operational Window)",
        "",
        f"- **지지체 투입량 범위**: `{result.operational_window.get('safe_scaffold_loading_min_max_g_l', [0,0])[0]} ~ {result.operational_window.get('safe_scaffold_loading_min_max_g_l', [0,0])[1]} g/L`",
        f"- **교반 동력밀도 범위**: `{result.operational_window.get('safe_power_density_min_max_w_m3', [0,0])[0]} ~ {result.operational_window.get('safe_power_density_min_max_w_m3', [0,0])[1]} W/m³`",
        f"- **관류율 범위**: `{result.operational_window.get('safe_perfusion_rate_min_max_vvd', [0,0])[0]} ~ {result.operational_window.get('safe_perfusion_rate_min_max_vvd', [0,0])[1]} VVD`",
        "",
        "---",
        "",
        "## 3. 스케일업 권고사항",
        "",
    ]
    for rec in result.recommendations:
        lines.append(f"- {rec}")
    lines.extend(["", "---", "*workspace Bioreactor Digital Twin Parameter Sweep Engine Completed.*", ""])
    return "\n".join(lines)


def run_bioreactor_scaleup_sweep(
    domain: str = "cultivated_meat",
    grid: Optional[ScaleUpSweepGrid] = None,
    output_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """스케일업 스윕 실행 및 evidence 잠금 원스톱 함수."""
    engine = ScaleUpSweepEngine(domain=domain)
    res = engine.run_sweep(grid=grid)

    report_md = generate_sweep_report_markdown(res)

    # evidence JSON 저장
    payload = {
        "domain": res.domain,
        "total_points": res.total_points_evaluated,
        "optimal_point": asdict(res.optimal_point),
        "operational_window": res.operational_window,
        "sensitivity": res.sensitivity_analysis,
        "recommendations": res.recommendations,
    }

    out_name = Path(output_path).name if output_path else f"EXP-SCALEUP-SWEEP-{domain.upper()}.json"
    ev = sim_runner.save_evidence_artifact(
        payload,
        out_name,
        evidence_dir=Path(output_path).parent if output_path else None,
    )

    return {
        "ok": True,
        "domain": res.domain,
        "optimal_point": asdict(res.optimal_point),
        "operational_window": res.operational_window,
        "sensitivity": res.sensitivity_analysis,
        "recommendations": res.recommendations,
        "report_markdown": report_md,
        "evidence": ev,
        "evidence_sha256": ev.get("sha256", "N/A"),
    }
