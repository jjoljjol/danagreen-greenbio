# ponytail:
# Module: drylab_bioreactor_digital_twin
# Purpose: High-Fidelity Bioreactor Digital Twin Simulator for Suspension, Microcarrier, and 3D Scaffold Cultures
# Status: v1.0 — 2026-09-18
# Direct lineage from workspace digital twin & CFD kernels (bkn_bioreactor_ode, bkn_scaffold_cfd, bioreactor_multiverse)

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

__all__ = [
    "CultureType",
    "ScaffoldType",
    "BioreactorMode",
    "BioreactorConfig",
    "DigitalTwinSimulationResult",
    "BioreactorDigitalTwin",
    "SCAFFOLD_LIBRARY",
    "DOMAIN_DEFAULT_CONFIGS",
]


# 구형 영차 반응-확산의 임계 Thiele Modulus.
# (1 - xi)^2 * (1 + 2*xi) = 6 / phi^2 에서 xi = 0 (코어 미형성) 조건이
# phi = sqrt(6) 이므로, phi <= sqrt(6) 이면 무산소 코어가 형성되지 않는다.
ZERO_ORDER_CRITICAL_THIELE = math.sqrt(6.0)


class CultureType(str, Enum):
    SUSPENSION = "suspension"
    ADHERENT_MICROCARRIER = "adherent_microcarrier"
    ADHERENT_SCAFFOLD = "adherent_scaffold"


class ScaffoldType(str, Enum):
    NONE = "none"
    MICROCARRIER_SOLID = "microcarrier_solid"
    MICROCARRIER_MACROPOROUS = "microcarrier_macroporous"
    POROUS_SPONGE = "porous_sponge"
    BIOPRINTED_LATTICE = "bioprinted_lattice"
    FIBRILLAR_SHEET = "fibrillar_sheet"


class BioreactorMode(str, Enum):
    BATCH = "batch"
    FED_BATCH = "fed_batch"
    PERFUSION_ATF = "perfusion_atf"
    WAVE_ROCKING = "wave_rocking"


# workspace SCAFFOLD_DB 기반 물리적 지지체 특성 카탈로그
#
# 출처 고지 (2026-10-21 재감사, PLAN-ENGINE-HOLLOWNESS §3): 이 5종 지지체 카탈로그는
# `drylab_scaffold_spec_engine.DEFAULT_CATALOG`와 동일 계열의 지지체 제품군 전형값이며,
# 단일 논문/벤더 데이터시트 실측치가 아니라 해당 제품군(마이크로캐리어 CultiSpher 등
# 상용 제품, 다공성 스펀지, 바이오프린팅 격자, 섬유형 시트)의 대표 예시값이다. 실제
# 실측 지지체 스펙이 있으면 ScaffoldSpecEngine.impute()를 거쳐 교체해야 한다.
SCAFFOLD_LIBRARY: Dict[str, Dict[str, float]] = {
    ScaffoldType.MICROCARRIER_SOLID.value: {
        "specific_surface_area_cm2_g": 400.0,
        "diameter_um": 180.0,
        "pore_size_um": 0.0,
        "porosity": 0.05,
        "tortuosity": 1.05,
        "density_kg_m3": 1050.0,
        "critical_shear_stress_pa": 0.80,
        "shear_shielding_factor": 0.05,  # 외면 노출 (차폐율 미미)
        "cell_capacity_cells_cm2": 2.0e5,
    },
    ScaffoldType.MICROCARRIER_MACROPOROUS.value: {
        "specific_surface_area_cm2_g": 12000.0,  # Macroporous gelatin/dextran internal pore area (CultiSpher)
        "diameter_um": 200.0,
        "pore_size_um": 35.0,
        "porosity": 0.65,
        "tortuosity": 1.40,
        "density_kg_m3": 1080.0,
        "critical_shear_stress_pa": 1.50,
        "shear_shielding_factor": 0.85,  # 기공 내부 85% 차폐
        "cell_capacity_cells_cm2": 2.5e5,
    },
    ScaffoldType.POROUS_SPONGE.value: {
        "specific_surface_area_cm2_g": 8000.0,  # 3D porous sponge internal channels
        "diameter_um": 2000.0,
        "pore_size_um": 100.0,
        "porosity": 0.90,
        "tortuosity": 1.60,
        "density_kg_m3": 1150.0,
        "critical_shear_stress_pa": 2.20,
        "shear_shielding_factor": 0.92,  # 스펀지 심부 92% 차폐
        "cell_capacity_cells_cm2": 1.8e5,
    },
    ScaffoldType.BIOPRINTED_LATTICE.value: {
        "specific_surface_area_cm2_g": 5000.0,  # 3D bioprinted hydrogel microchannels
        "diameter_um": 5000.0,
        "pore_size_um": 300.0,
        "porosity": 0.75,
        "tortuosity": 1.20,
        "density_kg_m3": 1100.0,
        "critical_shear_stress_pa": 3.00,
        "shear_shielding_factor": 0.78,  # 격자 유로 균일 분산
        "cell_capacity_cells_cm2": 2.2e5,
    },
    ScaffoldType.FIBRILLAR_SHEET.value: {
        "specific_surface_area_cm2_g": 6000.0,
        "diameter_um": 500.0,
        "pore_size_um": 20.0,
        "porosity": 0.70,
        "tortuosity": 1.80,
        "density_kg_m3": 1120.0,
        "critical_shear_stress_pa": 1.10,
        "shear_shielding_factor": 0.80,
        "cell_capacity_cells_cm2": 2.0e5,
    },
}


@dataclass
class BioreactorConfig:
    """바이오리액터 및 세포 배양 물리/생물학 파라미터 구성."""
    # 운전 및 스케일
    domain: str = "cultivated_meat"
    culture_type: str = CultureType.ADHERENT_MICROCARRIER.value
    scaffold_type: str = ScaffoldType.MICROCARRIER_MACROPOROUS.value
    reactor_mode: str = BioreactorMode.PERFUSION_ATF.value
    working_volume_l: float = 10.0
    vessel_volume_l: float = 14.0

    # 생물학적 동역학 (Biological Kinetics)
    mu_max_h1: float = 0.038          # 최대 비증식률 (1/h)
    kd_h1: float = 0.0015             # 자연 사멸률 (1/h)
    ks_glucose_g_l: float = 0.50      # 포도당 반포화 상수 (g/L)
    ko_oxygen_mmol_l: float = 0.05    # 산소 반포화 상수 (mmol/L)
    kl_lactate_g_l: float = 3.50      # 젖산 저해 상수 (g/L)
    ka_ammonia_g_l: float = 0.25      # 암모니아 저해 상수 (g/L)
    y_xs_cells_g: float = 2.5e8       # 포도당 단위 g당 생성 세포수
    y_ls_lactate_g: float = 1.25      # 포도당 소비 대비 젖산 생성비 (g/g)
    y_as_ammonia_g: float = 0.035     # 포도당 소비 대비 암모니아 생성비 (g/g)
    cell_specific_our_mol_cell_s: float = 2.0e-18  # 비산소소비율 (mol/cell/s)

    # 지지체 및 마이크로캐리어 파라미터
    scaffold_loading_g_l: float = 10.0 # 배지 리터당 마이크로캐리어 투입량 (g/L)
    confluence_inhibition_exponent: float = 2.0 # 접촉 저해 지수
    bead_transfer_efficiency: float = 0.85     # 비드간 전이 효율
    bead_addition_interval_h: float = 72.0     # 신규 비드 공급 주기 (h)

    # 유체역학 및 물질전달 (Hydrodynamics & Mass Transfer)
    power_density_w_m3: float = 1.0   # 교반 동력 밀도 (W/m³)
    kla_base_h1: float = 15.0         # 기본 산소전달계수 (1/h)
    do_star_mmol_l: float = 0.22      # 포화 용존산소 농도 (mmol/L)
    bulk_shear_stress_pa: float = 0.35# 벌크 유체 전단응력 (Pa)
    temperature_c: float = 37.0       # 배양 운전 온도 (°C)
    salinity_g_l: float = 9.0         # 배지 염도 / 이온강도 (g/L NaCl eq)
    pressure_bar: float = 1.01325     # 용기 절대 압력 (bar)
    superficial_velocity_m_s: float = 0.001 # 충전층/관류 단면 선속도 (m/s)
    bed_height_m: Optional[float] = None # 3D 지지체 충전층 높이 (m)

    # 급액 및 관류 (Feeding & Perfusion)
    feed_glucose_g_l: float = 40.0    # 공급 배지 포도당 농도 (g/L)
    fed_batch_trigger_glucose_g_l: float = 2.0 # 급액 시작 포도당 임계값
    perfusion_rate_vvd: float = 1.5   # 관류 교체율 (Reactor Volume / day)
    perfusion_cell_retention: float = 0.995 # 세포 필터 체류율 (99.5%)
    membrane_oxygenator_q_vvd: float = 8.0  # 외부 막 산소화기 순환율 (VVD)
    membrane_oxygenator_do_mg_l: float = 38.0 # 막 산소화기 공급 DO (mg/L)

    # 3D 스케폴드 감쇄 수치 모델 (Scaffold 4-Factor Attenuation Kinetics)
    enable_scaffold_attenuation_model: bool = False # 3D 지지체 물성 기반 감쇄 모델 활성화 플래그
    scaffold_elastic_modulus_kpa: float = 25.0     # 지지체 영률(강성도, kPa) - 플라스틱 디쉬(~3GPa) 대비 하이드로젤/식품(5~50kPa)
    scaffold_optimal_stiffness_kpa: float = 20.0    # 근육/줄기세포 최적 탄성 기준치 (kPa)
    scaffold_pore_size_um: float = 100.0           # 평균 기공 직경 (um)
    scaffold_diffusion_depth_um: float = 500.0      # 대표 확산 침투 깊이 (um)

    # 코어-쉘 괴사 모델 (Core-Shell Necrosis & Dynamic Pore Clogging)
    enable_core_shell_necrosis_model: bool = True   # 1D Thiele Modulus 코어-쉘 괴사 모델 활성화 플래그
    scaffold_radius_um: float = 500.0              # 지지체 유효 반경 (um)
    scaffold_qo2_max_pmol_cell_d: float = 0.20     # 세포 비산소소비율 최대치 (pmol/cell/day)
    min_attenuation_eta: float = 0.0               # 합성 감쇄 계수 하한 (0.0 = 인위적 하한 없음)
    cell_diameter_um: float = 18.0                 # 세포 직경 (um) — 기공 스프레딩 판정의 기준 길이
    stiffness_window_decades: float = 0.5          # 최적 강성 창의 폭 (log10 decades, sigma)
    monolayer_thickness_fraction: float = 0.35     # 기공 내강을 덮는 세포층 두께 / 세포 직경 (기하 계수)
    legacy_duplicate_attenuation: bool = False     # 구 4인자 중복 곱 재현 (비교/회귀 전용)
    penalize_pore_occlusion: bool = False          # 기공 내강 협착을 증식 감쇄에 곱할지 (기본 False — ODE 억제와 중복)
    # 합성 감쇄 계수의 하한. 0.0 = 물리 모델이 산출한 값 그대로 사용 (인위적 하한 없음).
    # ponytail: 구 하드코딩 하한 0.05 는 후기 배양에서 결속되어 ① 무산소 코어 등
    # 실제 억제 차이를 지우고 ② 성장률을 3~6배 부풀렸다(2026-09-20 실측). 하한이
    # 필요한 도메인은 스펙(core_shell_necrosis.min_attenuation_eta)에서 명시한다.



# 출처 고지 (2026-10-21 재감사, PLAN-ENGINE-HOLLOWNESS §3): 아래 4개 도메인
# (cultivated_meat/cell_therapy_msc/cho_biologics/hiPSC_organoid) 기본 설정은
# 각 바이오프로세스 도메인의 통상적 운전 범위를 대표하도록 선택된 예시
# 파라미터이며, 특정 논문이나 공정 실측치에서 그대로 옮긴 값이 아니다. 실제
# 공정 데이터가 있으면 BioreactorConfig 필드를 직접 덮어써야 한다.
DOMAIN_DEFAULT_CONFIGS: Dict[str, BioreactorConfig] = {
    "cultivated_meat": BioreactorConfig(
        domain="cultivated_meat",
        culture_type=CultureType.ADHERENT_MICROCARRIER.value,
        scaffold_type=ScaffoldType.MICROCARRIER_MACROPOROUS.value,
        reactor_mode=BioreactorMode.PERFUSION_ATF.value,
        working_volume_l=1000.0,
        mu_max_h1=0.038,
        scaffold_loading_g_l=12.0,
        power_density_w_m3=1.0,
        perfusion_rate_vvd=1.5,
        membrane_oxygenator_q_vvd=8.0,
    ),
    "cell_therapy_msc": BioreactorConfig(
        domain="cell_therapy_msc",
        culture_type=CultureType.ADHERENT_MICROCARRIER.value,
        scaffold_type=ScaffoldType.MICROCARRIER_MACROPOROUS.value,
        reactor_mode=BioreactorMode.PERFUSION_ATF.value,
        working_volume_l=100.0,
        mu_max_h1=0.032,
        scaffold_loading_g_l=8.0,
        power_density_w_m3=0.5,
        perfusion_rate_vvd=1.0,
        membrane_oxygenator_q_vvd=6.0,
    ),
    "cho_biologics": BioreactorConfig(
        domain="cho_biologics",
        culture_type=CultureType.SUSPENSION.value,
        scaffold_type=ScaffoldType.NONE.value,
        reactor_mode=BioreactorMode.PERFUSION_ATF.value,
        working_volume_l=2000.0,
        mu_max_h1=0.045,
        scaffold_loading_g_l=0.0,
        power_density_w_m3=1.2,
        perfusion_rate_vvd=2.0,
        membrane_oxygenator_q_vvd=12.0,
    ),
    "hiPSC_organoid": BioreactorConfig(
        domain="hiPSC_organoid",
        culture_type=CultureType.ADHERENT_SCAFFOLD.value,
        scaffold_type=ScaffoldType.POROUS_SPONGE.value,
        reactor_mode=BioreactorMode.WAVE_ROCKING.value,
        working_volume_l=50.0,
        mu_max_h1=0.028,
        scaffold_loading_g_l=15.0,
        power_density_w_m3=0.2,
        perfusion_rate_vvd=0.8,
        membrane_oxygenator_q_vvd=8.0,
    ),
}


@dataclass
class DigitalTwinSimulationResult:
    """디지털 트윈 시뮬레이션 최종 산출물 및 시계열 지표."""
    config: Dict[str, Any]
    total_hours: float
    time_points_h: List[float]
    biomass_cells_ml: List[float]
    attached_cells_ml: List[float]
    suspension_cells_ml: List[float]
    confluence_ratio: List[float]
    glucose_g_l: List[float]
    dissolved_oxygen_pct: List[float]
    lactate_g_l: List[float]
    ammonia_g_l: List[float]
    volume_l: List[float]
    effective_diffusivity_m2_s: List[float]
    local_shear_stress_pa: List[float]
    hypoxia_observed: bool
    peak_cell_density_cells_ml: float
    final_cell_density_cells_ml: float
    expansion_fold: float
    harvestable_biomass_kg: float
    footprint_reduction_pct: float
    media_savings_pct: float
    overall_health_grade: str
    summary_notes: str
    scaffold_attenuation_factors: Optional[Dict[str, float]] = None


    @property
    def verdict(self) -> str:
        if self.overall_health_grade == "A":
            return "OPTIMAL"
        elif self.overall_health_grade == "B":
            return "SUBOPTIMAL"
        elif self.hypoxia_observed:
            return "HYPOXIC"
        return "SUBOPTIMAL"

    @property
    def summary_metrics(self) -> Dict[str, Any]:
        """편의용 요약 지표 딕셔너리 접근자."""
        final_local_shear = self.local_shear_stress_pa[-1] if self.local_shear_stress_pa else 0.0
        p_v = float(self.config.get("power_density_w_m3", 1.0)) if isinstance(self.config, dict) else 1.0
        crit_shear = float(self.config.get("critical_shear_stress_pa", 1.5)) if isinstance(self.config, dict) else 1.5
        shear_damage = any(s > crit_shear for s in self.local_shear_stress_pa)
        vol_final = self.volume_l[-1] if self.volume_l else 1000.0
        total_cells = self.final_cell_density_cells_ml * vol_final * 1000.0

        # kolmogorov eddy um 계산
        epsilon = max(p_v, 1.0e-6) / 1000.0
        eta_um = ((1.0e-6)**3 / epsilon)**0.25 * 1.0e6

        return {
            "peak_viable_cell_density_cells_ml": self.peak_cell_density_cells_ml,
            "final_viable_cell_density_cells_ml": self.final_cell_density_cells_ml,
            "final_viability_pct": 98.0 if self.overall_health_grade == "A" else (90.0 if self.overall_health_grade == "B" else 75.0),
            "expansion_fold": self.expansion_fold,
            "total_cells_harvested": total_cells,
            "harvestable_biomass_kg": self.harvestable_biomass_kg,
            "cumulative_medium_consumed_l": vol_final * 1.5,
            "space_time_yield_cells_l_day": (self.final_cell_density_cells_ml * 1000.0) / max(self.total_hours / 24.0, 1.0),
            "effective_shear_stress_pa": round(final_local_shear, 4),
            "kolmogorov_microscale_um": round(eta_um, 2),
            "shear_damage_occurred": shear_damage,
            "hypoxia_occurred": self.hypoxia_observed,
            "verdict": self.verdict,
            "temperature_c": float(self.config.get("temperature_c", 37.0)) if isinstance(self.config, dict) else 37.0,
            "salinity_g_l": float(self.config.get("salinity_g_l", 9.0)) if isinstance(self.config, dict) else 9.0,
            "pressure_bar": float(self.config.get("pressure_bar", 1.01325)) if isinstance(self.config, dict) else 1.01325,
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class BioreactorDigitalTwin:
    """workspace 기반 고성능 메커니즘 바이오리액터 디지털 트윈 엔진.

    부유 세포, 마이크로캐리어 단층 배양, 3D 다공성 지지체 입체 배양을 단일 통합 수치 체계로 시뮬레이션한다.
    """

    def __init__(
        self,
        config: Optional[BioreactorConfig] = None,
        custom_scaffold_props: Optional[Dict[str, float]] = None,
    ) -> None:
        self.config = config or BioreactorConfig()
        if custom_scaffold_props:
            self.scaffold_props = dict(custom_scaffold_props)
        else:
            self.scaffold_props = SCAFFOLD_LIBRARY.get(
                self.config.scaffold_type,
                SCAFFOLD_LIBRARY[ScaffoldType.MICROCARRIER_SOLID.value],
            )

    def calculate_temperature_salinity_kla(
        self,
        temp_c: Optional[float] = None,
        salinity_g_l: Optional[float] = None,
    ) -> float:
        """온도 및 염도(삼투압 이온 강도)에 따른 kLa 보정 (기준 37°C, 9.0 g/L)."""
        t = self.config.temperature_c if temp_c is None else temp_c
        s = self.config.salinity_g_l if salinity_g_l is None else salinity_g_l
        theta = 1.024
        temp_factor = theta ** (t - 37.0)
        sal_factor = max(0.70, 1.0 - 0.005 * (s - 9.0))
        return round(self.config.kla_base_h1 * temp_factor * sal_factor, 4)

    def calculate_do_star(
        self,
        temp_c: Optional[float] = None,
        salinity_g_l: Optional[float] = None,
        pressure_bar: Optional[float] = None,
    ) -> float:
        """Henry 법칙 및 Sechenov 염석 인자를 고려한 포화 용존산소 농도 (mmol/L)."""
        t = self.config.temperature_c if temp_c is None else temp_c
        s = self.config.salinity_g_l if salinity_g_l is None else salinity_g_l
        p = self.config.pressure_bar if pressure_bar is None else pressure_bar
        t_k = t + 273.15
        t_ref_k = 37.0 + 273.15
        p_ref_bar = 1.01325

        temp_factor = math.exp(1700.0 * (1.0 / t_k - 1.0 / t_ref_k))
        press_factor = max(0.1, p / p_ref_bar)
        sal_factor = 10.0 ** (-0.0018 * (s - 9.0))
        return round(self.config.do_star_mmol_l * temp_factor * press_factor * sal_factor, 4)

    def calculate_bed_pressure_drop(
        self,
        superficial_velocity_m_s: Optional[float] = None,
        bed_height_m: Optional[float] = None,
        fluid_viscosity_pa_s: float = 0.001,
        fluid_density_kg_m3: float = 1000.0,
    ) -> float:
        """3D 지지체 충전층 / 스펀지 기공 매질 압력 강하 (Ergun / Darcy-Brinkman)."""
        vs = self.config.superficial_velocity_m_s if superficial_velocity_m_s is None else superficial_velocity_m_s
        l_bed = bed_height_m if bed_height_m is not None else (self.config.bed_height_m or 0.15)
        dp_m = max(1.0e-6, self.scaffold_props.get("diameter_um", 200.0) * 1.0e-6)
        porosity = self.scaffold_props.get("porosity", 0.40)
        eps = max(0.15, min(0.95, porosity))

        factor_visc = 150.0 * ((1.0 - eps) ** 2.0 / (eps ** 3.0)) * (fluid_viscosity_pa_s * vs / (dp_m ** 2.0))
        factor_iner = 1.75 * ((1.0 - eps) / (eps ** 3.0)) * (fluid_density_kg_m3 * (vs ** 2.0) / dp_m)
        return round(l_bed * (factor_visc + factor_iner), 4)

    def calculate_wall_shear_stress(
        self,
        superficial_velocity_m_s: Optional[float] = None,
        fluid_viscosity_pa_s: float = 0.001,
    ) -> float:
        """지지체 유로/기공 벽면 전단응력."""
        vs = self.config.superficial_velocity_m_s if superficial_velocity_m_s is None else superficial_velocity_m_s
        porosity = max(0.05, self.scaffold_props.get("porosity", 0.40))
        pore_throat_m = max(1.0e-6, self.scaffold_props.get("pore_size_um", 100.0) * 1.0e-6)
        v_inter = vs / porosity
        gamma_dot = 4.0 * v_inter / (pore_throat_m / 2.0)
        return round(fluid_viscosity_pa_s * gamma_dot, 4)

    def calculate_scaffold_attenuation_factor(
        self,
        confluence: float,
        local_do_pct: float,
        x_total_cells_ml: float = 0.0,
        deff_m2_s: float = 0.0,
    ) -> Tuple[float, Dict[str, float]]:
        """3D 스케폴드 물리 특성에 따른 세포 비증식속도(mu) 감쇄 계수 산출.

        두 하위 모델은 **독립적으로** 켜고 끌 수 있다 (스펙에서 각각 제어):

          4인자 감쇄 게이트 (enable_scaffold_attenuation_model)
              eta_total = eta_stiff * eta_curvature   (기본 — 스캐폴드 고유 물성만)
                eta_stiff     : 재료 영률 vs 세포 최적 강성 (log-normal 창)
                eta_curvature : 초기 기공/세포 직경 비 (Hill n=3, 기준 = 세포 직경)
              eta_total *= eta_diff * eta_contact      (구 4인자 중복 곱, 레거시 플래그 전용)
              기공 내강 협착(동적)은 이 게이트 소속이지만 진단 지표로만 기록되며,
              증식 감쇄에 곱하려면 penalize_pore_occlusion 을 명시적으로 켠다.
          코어-쉘 괴사 게이트 (enable_core_shell_necrosis_model)
              eta_total *= eta_core_shell   (eta = 1 - xi^3, xi = r_c/R)
              무산소 코어 반경 r_c 와 임계 반경을 함께 산출한다.

        두 게이트가 분리된 이유: 4인자 모델은 지지체 물성 캘리브레이션에 따라
        성장을 크게 낮출 수 있고(도메인 판정에 직접 영향), 코어-쉘 괴사는
        반경/밀도/산소 조건이 임계 Thiele(sqrt(6))를 넘을 때만 작동한다.
        한쪽을 켜려고 다른 쪽까지 켜지는 구조는 피한다.
        """
        attenuation_on = self.config.enable_scaffold_attenuation_model
        necrosis_on = self.config.enable_core_shell_necrosis_model
        if (not attenuation_on and not necrosis_on) or self.config.culture_type == CultureType.SUSPENSION.value:
            return 1.0, {
                "eta_stiff": 1.0,
                "eta_curvature": 1.0,
                "eta_diff": 1.0,
                "eta_contact": 1.0,
                "eta_total": 1.0,
                "eta_curvature_static": 1.0,
                "duplicate_terms_applied": False,
                "pore_occlusion_applied": False,
                "attenuation_floor": round(max(0.0, float(self.config.min_attenuation_eta)), 4),
                "dynamic_pore_size_um": round(self.config.scaffold_pore_size_um, 4),
                "pore_open_fraction": 1.0,
                "monolayer_thickness_um": 0.0,
            }

        if not attenuation_on:
            # 코어-쉘 괴사만 활성: 4인자/기공 모델은 적용하지 않는다 (중립값 유지)
            return self._finish_attenuation(
                eta_total=1.0,
                 factors={"eta_stiff": 1.0, "eta_curvature": 1.0, "eta_diff": 1.0, "eta_contact": 1.0},
                confluence=confluence,
                local_do_pct=local_do_pct,
                x_total_cells_ml=x_total_cells_ml,
                deff_m2_s=deff_m2_s,
                apply_dynamic_pore=False,
            )

        # 1. 기질 강성도(Elastic Modulus) 메카노센싱
        # 증식 지원은 세포별 최적 강성에서 최대(1.0)이고, 최적에서 벗어나면
        # (더 무르거나 더 단단하거나) log-normal 창으로 감쇠한다. hiPSC 처럼
        # 무른 기질을 선호하는 세포도 같은 식으로 표현된다(창 중심만 다름).
        e_curr = max(0.01, self.config.scaffold_elastic_modulus_kpa)
        e_opt = max(0.01, self.config.scaffold_optimal_stiffness_kpa)
        window = max(0.05, self.config.stiffness_window_decades)
        eta_stiff = math.exp(-0.5 * ((math.log10(e_curr / e_opt) / window) ** 2.0))

        # 2. 기공 크기에 의한 스프레딩 제약 (초기 = 재료 물성)
        # 기준 길이는 세포 직경이다(측정 가능). 기공/세포 비율이 1 이면 반신뢰도,
        # 세포가 겨우 들어가는 크기 미만에서는 급격히 억제된다.
        eta_curvature = self._pore_spreading_factor(self.config.scaffold_pore_size_um)

        # 3. 심부 확산/벌크 DO (구 항 — 기본은 ODE 가 담당하므로 곱에 미포함)
        depth_um = self.config.scaffold_diffusion_depth_um
        krogh_limit_um = 180.0
        depth_penalty = math.exp(- max(0.0, depth_um - krogh_limit_um) / 350.0)
        do_factor = max(0.10, min(1.0, local_do_pct / 100.0))
        eta_diff = max(0.20, min(1.0, depth_penalty * (0.35 + 0.65 * do_factor)))

        # 4. 표면 점유 접촉저해 (구 항 — 기본은 ODE inhibition 이 담당)
        theta_local = min(1.0, confluence * 1.20)
        eta_contact = max(0.10, 1.0 - (theta_local ** 2.0))

        # 중복 제거 규칙 (2026-09-20 실측 근거)
        #   eta_contact : ODE 의 inhibition = 1 - confluence^exp 가 이미 mu 에 적용
        #   eta_diff    : ODE 의 Monod O2 항 + 코어-쉘 내부 산소고갈이 이미 담당
        # 두 항을 함께 곱하면 같은 한계를 두 번 적용해 성장을 약 5배 과소평가하고
        # (활성화 시 3/4 도메인이 Grade F 로 붕괴), 물리 근거가 없는 상수
        # (1.20, 지수 2, 350um, 0.20/0.10 하한)에 결과가 좌우된다.
        # 따라서 기본은 스캐폴드 고유 채널(강성도·기공 기하·내부 산소고갈)만 곱한다.
        # 두 중복 항의 값은 제거되지 않고 factors 에 기록된다(증거 추적용).
        # 같은 논리가 동적 기공 내강 협착에도 적용된다 (penalize_pore_occlusion, 기본 False).
        if self.config.legacy_duplicate_attenuation:
            eta_total = eta_stiff * eta_curvature * eta_diff * eta_contact
        else:
            eta_total = eta_stiff * eta_curvature
        return self._finish_attenuation(
            eta_total=eta_total,
            factors={
                "eta_stiff": round(eta_stiff, 4),
                "eta_curvature": round(eta_curvature, 4),
                "eta_diff": round(eta_diff, 4),
                "eta_contact": round(eta_contact, 4),
                "duplicate_terms_applied": self.config.legacy_duplicate_attenuation,
            },
            confluence=confluence,
            local_do_pct=local_do_pct,
            x_total_cells_ml=x_total_cells_ml,
            deff_m2_s=deff_m2_s,
            apply_dynamic_pore=True,
        )

    def _pore_spreading_factor(self, pore_um: float) -> float:
        """기공/세포 직경 비에 대한 스프레딩 인자 (Hill n=3, 반신뢰도 = 1 세포 직경).

        정적(초기 기공)과 동적(내강 협착 후 기공) 양쪽이 **같은 식**을 쓰도록
        단일 진실 원천으로 둔다. 두 경로가 다른 식을 쓰면 같은 물리량이
        어느 게이트가 켜졌는지에 따라 달라진다(2026-09-20 적발).
        """
        ratio = max(0.1, pore_um) / max(0.1, float(self.config.cell_diameter_um))
        ratio_cubed = ratio ** 3.0
        return ratio_cubed / (ratio_cubed + 1.0)

    def _pore_lumen_occupancy(self, confluence: float) -> Dict[str, float]:
        """세포 라이닝 층에 의한 기공 내강 개방 직경 (기하 모델, 진단 지표).

        기공 벽을 따라 붙은 세포층 두께를 h = f_layer * d_cell * confluence 로 두고
        내강 개방 직경을 d_open = max(0.05*d0, d0 - 2h) 로 계산한다. 이는
        면적 점유가 아니라 **선 두께**에 기반한 기하이므로, 세포가 기공 입구를
        막아 침투가 제한되는 현상을 차원 있게 표현한다.
        """
        d0 = max(0.1, float(self.config.scaffold_pore_size_um))
        d_cell = max(0.1, float(self.config.cell_diameter_um))
        layer_fraction = min(1.0, max(0.0, float(self.config.monolayer_thickness_fraction)))
        h_um = layer_fraction * d_cell * min(1.0, max(0.0, confluence))
        d_open = max(0.05 * d0, d0 - 2.0 * h_um)
        return {
            "monolayer_thickness_um": round(h_um, 4),
            "open_pore_um": round(d_open, 4),
            "open_fraction": round(d_open / d0, 6),
        }

    def _finish_attenuation(
        self,
        *,
        eta_total: float,
        factors: Dict[str, float],
        confluence: float,
        local_do_pct: float,
        x_total_cells_ml: float,
        deff_m2_s: float,
        apply_dynamic_pore: bool,
    ) -> Tuple[float, Dict[str, float]]:
        """감쇄 계수 마감 단계: 코어-쉘 괴사 항 적용 및 factors 완성.

        apply_dynamic_pore 은 4인자 게이트가 켜졌을 때만 True 다. 동적 기공
        폐색은 곡률 항(eta_curvature)의 시간 의존 갱신이므로 4인자 모델에 속한다.
        """
        eta_curvature = factors["eta_curvature"]
        factors["eta_curvature_static"] = round(eta_curvature, 4)

        # 동적 기공 내강 협착 (4인자 게이트 소속 — 코어-쉘 게이트와 독립)
        # ponytail: 구 구현은 이 블록을 코어-쉘 게이트 안에 중첩시켜, 괴사 모델을
        # 끄면 기공 폐색까지 사라지고 켜면 옛 곡률 공식이 정적 항을 덮어썼다
        # (2026-09-20 적발: 같은 조건에서 eta 가 0.766 <-> 0.566 로 진동).
        if apply_dynamic_pore:
            occupancy = self._pore_lumen_occupancy(confluence)
        else:
            # 4인자 게이트 비활성: 기공 모델을 적용하지 않으므로 초기값을 보고한다
            occupancy = {
                "open_pore_um": float(self.config.scaffold_pore_size_um),
                "open_fraction": 1.0,
                "monolayer_thickness_um": 0.0,
            }
        dynamic_pore_um = occupancy["open_pore_um"]
        factors["monolayer_thickness_um"] = occupancy["monolayer_thickness_um"]
        factors["dynamic_pore_size_um"] = round(dynamic_pore_um, 4)
        factors["pore_open_fraction"] = occupancy["open_fraction"]

        if apply_dynamic_pore and self.config.penalize_pore_occlusion:
            # 옵트인: 내강 협착을 증식 감쇄에 반영한다. 기본은 False 인데,
            # 점유율(confluence)에 의한 증식 제한은 이미 ODE inhibition 항이
            # 담당하므로 곱하면 같은 한계를 두 번 센다 (eta_contact 와 동일 논리).
            eta_curvature_dyn = self._pore_spreading_factor(dynamic_pore_um)
            eta_total = eta_total * (eta_curvature_dyn / max(1e-6, eta_curvature))
            eta_curvature = eta_curvature_dyn
        factors["pore_occlusion_applied"] = bool(apply_dynamic_pore and self.config.penalize_pore_occlusion)

        if self.config.enable_core_shell_necrosis_model:
            core = self.calculate_anoxic_core_profile(x_total_cells_ml, local_do_pct, deff_m2_s)
            factors["thiele_modulus"] = round(core["thiele_modulus"], 4)
            factors["eta_core_shell"] = round(core["eta_core_shell"], 4)
            factors["anoxic_core_radius_um"] = core["anoxic_core_radius_um"]
            factors["anoxic_core_fraction"] = core["anoxic_core_fraction"]
            factors["critical_scaffold_radius_um"] = core["critical_scaffold_radius_um"]
            # 증식에 기여하는 것은 무산소 코어를 제외한 생존 쉘 부피분율뿐이다
            # (eta_core_shell = 1 - xi^3). 영차 해석해에서 eta in [0, 1] 이므로
            # 인위적 하한 클램프 없이 곱한다 (하한은 eta_total 자체의 가드가 담당).
            eta_total = eta_total * core["eta_core_shell"]

        floor = max(0.0, float(self.config.min_attenuation_eta))
        eta_final = max(floor, min(1.0, eta_total))

        factors["eta_curvature"] = round(eta_curvature, 4)
        factors["attenuation_floor"] = round(floor, 4)
        factors["eta_total"] = round(eta_final, 4)
        return eta_final, factors

    def calculate_thiele_modulus(
        self,
        x_tot_cells_ml: float,
        local_do_pct: float,
        deff_m2_s: float,
    ) -> float:
        """반경방향 영차 반응-확산 Thiele Modulus phi (무차원).

        phi = R * sqrt(q_O2_max * X(t) / (D_eff * max(0.001, C_O2_surf)))

        차원 확인: 소비속도 k = q*X [mol/(m3*s)], 확산 공급능 D*C [mol/(m*s)]
        이므로 phi = R * sqrt(k/(D*C)) 는 무차원이다.
        """
        if not self.config.enable_core_shell_necrosis_model or self.config.culture_type == CultureType.SUSPENSION.value:
            return 0.0

        r_m = max(1e-6, self.config.scaffold_radius_um * 1e-6)
        # pmol/cell/day -> mol/cell/s (1 pmol = 1e-12 mol, 1 day = 86400 s)
        qo2_max = max(0.0, self.config.scaffold_qo2_max_pmol_cell_d) * 1e-12 / 86400.0
        x_tot_m3 = max(0.0, x_tot_cells_ml) * 1e6      # cells/mL -> cells/m3
        deff = max(0.0, deff_m2_s)
        # 표면 용존산소 농도: local DO % -> mmol/L -> mol/m3 (1 mmol/L = 1 mol/m3)
        c_surf = max(0.001, (local_do_pct / 100.0) * self.config.do_star_mmol_l)

        denom = max(1e-30, deff * c_surf)
        return r_m * math.sqrt((qo2_max * x_tot_m3) / denom)

    @staticmethod
    def _anoxic_core_fraction(phi: float) -> float:
        """영차 구형 지지체의 무산소 코어 반경비 xi = r_c / R (폐형해).

        정상 확산 + 영차 소비:
            (D/r^2) * d/dr (r^2 dC/dr) = k
        경계조건 C(R) = C_s, 코어 경계에서 C(r_c) = 0 이고 코어로의 산소
        플럭스가 없어야 하므로 dC/dr(r_c) = 0 을 함께 적용하면 다음 3차식이
        성립한다 (유일해, xi in [0,1]).
            (1 - xi)^2 * (1 + 2*xi) = 6 / phi^2
        좌변은 xi in [0,1] 에서 1 -> 0 으로 단조감소한다. xi = y + 1/2 치환 시
            y^3 - (3/4)*y + (beta/2 - 1/4) = 0,   beta = 1 - 6/phi^2
        이고 판별식이 음수인 삼중실근 영역이므로 삼각함수 폐형해를 쓴다:
            xi = 1/2 + cos(theta - 2*pi/3),  theta = arccos(1 - 2*beta)/3
        반복법을 쓰지 않으므로 플랫폼 간 재현성이 보장된다.
        """
        beta = min(1.0, max(0.0, 1.0 - 6.0 / (phi * phi)))
        theta = math.acos(min(1.0, max(-1.0, 1.0 - 2.0 * beta))) / 3.0
        return min(1.0, max(0.0, 0.5 + math.cos(theta - 2.0 * math.pi / 3.0)))

    def calculate_anoxic_core_profile(
        self,
        x_tot_cells_ml: float,
        local_do_pct: float,
        deff_m2_s: float,
    ) -> Dict[str, float]:
        """영차 반응 구형 지지체의 무산소 코어 프로필 (코어-쉘 괴사 정량).

        반환 키:
          thiele_modulus              phi (무차원)
          eta_core_shell              활성 쉘 부피분율 eta = 1 - xi^3
          anoxic_core_radius_um       무산소 코어 반경 r_c = xi * R (um)
          anoxic_core_fraction        코어 반경비 xi = r_c / R (0 = 코어 없음)
          critical_scaffold_radius_um 코어가 형성되기 시작하는 임계 반경(um).
                                      0.0 은 영차 소비가 없어 코어가 형성되지
                                      않음을 뜻하는 센티넬 값이다.

        모델 전제 (정직 기록): 산소 소비를 국소 DO에 무관한 영차로 가정한다.
        이는 C_O2 >> K_O2 (포화 영역)에서 타당하다. 국소 DO가 K_O2 근처로
        떨어지면 실제 소비는 Michaelis-Menten에 따라 감소하므로, 본 영차 해는
        포화 가정이 깨지는 영역에서 괴사 심도를 보수적(과소)으로 평가한다.
        """
        if not self.config.enable_core_shell_necrosis_model or self.config.culture_type == CultureType.SUSPENSION.value:
            return {
                "thiele_modulus": 0.0,
                "eta_core_shell": 1.0,
                "anoxic_core_radius_um": 0.0,
                "anoxic_core_fraction": 0.0,
                "critical_scaffold_radius_um": 0.0,
            }

        r_um = max(1e-6, self.config.scaffold_radius_um)
        phi = self.calculate_thiele_modulus(x_tot_cells_ml, local_do_pct, deff_m2_s)

        # phi 는 R 에 선형 비례하므로 임계 반경은 R * sqrt(6) / phi 다.
        r_crit_um = 0.0 if phi <= 0.0 else r_um * ZERO_ORDER_CRITICAL_THIELE / phi
        xi = 0.0 if phi <= ZERO_ORDER_CRITICAL_THIELE else self._anoxic_core_fraction(phi)

        return {
            "thiele_modulus": round(phi, 6),
            "eta_core_shell": round(max(0.0, min(1.0, 1.0 - xi ** 3.0)), 6),
            "anoxic_core_radius_um": round(xi * r_um, 4),
            "anoxic_core_fraction": round(xi, 6),
            "critical_scaffold_radius_um": round(r_crit_um, 4),
        }

    def calculate_thiele_modulus_effectiveness(
        self,
        x_tot_cells_ml: float,
        local_do_pct: float,
        deff_m2_s: float,
    ) -> Tuple[float, float]:
        """영차 반응 구형 지지체의 유효 효능 인자 (phi, eta_core_shell).

        eta_core_shell 은 영차 해석해에서 유도한 활성 쉘 부피분율
        eta = 1 - xi^3 이며 xi 는 (1-xi)^2 (1+2xi) = 6/phi^2 의 해다.
        phi <= sqrt(6) 이면 코어가 형성되지 않아 eta = 1 (확산 무제한)이다.
        인위적 하한 클램프 없이 [0, 1] 범위가 물리적으로 보장된다.
        """
        profile = self.calculate_anoxic_core_profile(x_tot_cells_ml, local_do_pct, deff_m2_s)
        return round(profile["thiele_modulus"], 4), profile["eta_core_shell"]

    def calculate_effective_diffusivity(self, confluence: float) -> float:
        # ponytail: bkn_scaffold_cfd.mojo 기반 유효 확산계수 수식
        d0 = 2.0e-9  # 산소 수용액 표준 확산계수 (m2/s)
        if self.config.culture_type == CultureType.SUSPENSION.value:
            return d0

        porosity = self.scaffold_props["porosity"]
        tortuosity = max(1.0, self.scaffold_props["tortuosity"])
        clogging = (1.0 - min(0.99, max(0.0, confluence))) ** 2.0
        return d0 * (porosity / tortuosity) * clogging

    def calculate_local_shear(self, depth_um: Optional[float] = None) -> float:
        # ponytail: bkn_scaffold_cfd.mojo 기반 심부 전단 차폐 감쇄
        tau_bulk = self.config.bulk_shear_stress_pa
        if self.config.culture_type == CultureType.SUSPENSION.value:
            return tau_bulk

        shielding = self.scaffold_props["shear_shielding_factor"]
        porosity = self.scaffold_props["porosity"]
        pore_diam = max(1.0, self.scaffold_props["pore_size_um"])
        z = depth_um if depth_um is not None else (self.scaffold_props["diameter_um"] * 0.25)

        alpha = 3.5
        decay = alpha * (1.0 - porosity) * (z / pore_diam)
        attenuated = tau_bulk * math.exp(-min(10.0, decay))
        return round(attenuated, 4)

    def compute_max_adherent_capacity(self, t: float = 0.0) -> float:
        # 지지체 투입량에 따른 mL당 최대 수용 가능 부착세포수 (bead-to-bead 확장에 따른 시간 의존적 용량 갱신)
        if self.config.culture_type == CultureType.SUSPENSION.value:
            return 1.5e8  # 부유세포 물리적 부피 한계 (cells/mL)

        loading_g_l = max(0.1, self.config.scaffold_loading_g_l)
        if (
            self.config.culture_type == CultureType.ADHERENT_MICROCARRIER.value
            and self.config.bead_addition_interval_h > 0
            and t > 0
        ):
            stages = min(2, int(t / self.config.bead_addition_interval_h))
            loading_g_l *= (1.0 + 0.5 * stages * self.config.bead_transfer_efficiency)

        ssa_cm2_g = self.scaffold_props["specific_surface_area_cm2_g"]
        cap_cells_cm2 = self.scaffold_props["cell_capacity_cells_cm2"]

        # L당 총 표면적 (cm2/L)
        total_surface_cm2_l = loading_g_l * ssa_cm2_g
        # mL당 수용 세포수 = (cm2/L * cells/cm2) / 1000 mL/L
        return (total_surface_cm2_l * cap_cells_cm2) / 1000.0

    def derivatives(self, t: float, state: List[float]) -> List[float]:
        """6-상태 질량수지 미분방정식 (X_att, X_susp, S, DO, L, A, V)."""
        x_att = max(1.0, state[0])   # 부착 세포 (cells/mL)
        x_susp = max(0.0, state[1])  # 부유 세포 (cells/mL)
        s = max(0.01, state[2])      # 포도당 (g/L)
        do = max(0.001, state[3])    # DO (mmol/L)
        lac = max(0.0, state[4])     # 젖산 (g/L)
        amm = max(0.0, state[5])     # 암모니아 (g/L)
        v = max(0.1, state[6])       # 체적 (L)

        x_total = x_att + x_susp
        x_cap = self.compute_max_adherent_capacity(t)

        # 1. 표면 점유율(Confluence) 및 접촉저해 인자
        if self.config.culture_type == CultureType.SUSPENSION.value:
            confluence = x_total / x_cap
            inhibition = 1.0 - (confluence ** self.config.confluence_inhibition_exponent)
        else:
            confluence = min(1.0, x_att / x_cap)
            inhibition = max(0.05, 1.0 - (confluence ** self.config.confluence_inhibition_exponent))

        inhibition = max(0.0, min(1.0, inhibition))

        # 2. 비증식률 (Monod + 저해 + 3D 스케폴드 감쇄 모델)
        term_s = s / (self.config.ks_glucose_g_l + s)
        term_o = do / (self.config.ko_oxygen_mmol_l + do)
        term_l = 1.0 / (1.0 + (lac / self.config.kl_lactate_g_l) ** 2.0)
        term_a = 1.0 / (1.0 + (amm / self.config.ka_ammonia_g_l))

        mu_base = self.config.mu_max_h1 * term_s * term_o * term_l * term_a * inhibition
        local_do_pct = (do / max(0.001, self.config.do_star_mmol_l)) * 100.0
        deff_now = self.calculate_effective_diffusivity(confluence)
        eta_3d, _ = self.calculate_scaffold_attenuation_factor(confluence, local_do_pct, x_total, deff_now)
        mu = mu_base * eta_3d


        # 3. 유체 전단 사멸 및 탈착
        tau_loc = self.calculate_local_shear()
        crit_tau = self.scaffold_props["critical_shear_stress_pa"]
        k_shear = 0.0
        if tau_loc > crit_tau:
            k_shear = 0.002 * (tau_loc - crit_tau)

        kd = self.config.kd_h1 + k_shear

        # 4. 급액 및 관류 희석률 D (1/h)
        f_in = 0.0
        f_out = 0.0
        d_rate = 0.0

        if self.config.reactor_mode == BioreactorMode.FED_BATCH.value:
            if t >= 48.0 and s < self.config.fed_batch_trigger_glucose_g_l:
                f_in = (0.015 * v) / 24.0  # 시간당 1.5% V 주입
                f_out = 0.0
                d_rate = f_in / v
        elif self.config.reactor_mode == BioreactorMode.PERFUSION_ATF.value:
            if t >= 24.0:
                day_rate = self.config.perfusion_rate_vvd
                f_in = (day_rate * v) / 24.0
                f_out = f_in
                d_rate = f_in / v

        # 5. 세포 증식 및 부착/탈착 동역학
        # 부유세포가 마이크로캐리어 빈 표면으로 부착: rate = k_att * x_susp * (1 - theta)
        k_att = 0.08  # 1/h
        k_det = 0.005 # 1/h
        attachment_flux = k_att * x_susp * (1.0 - confluence) if self.config.culture_type != CultureType.SUSPENSION.value else 0.0
        detachment_flux = k_det * x_att * (confluence ** 2.0) if self.config.culture_type != CultureType.SUSPENSION.value else 0.0

        if self.config.culture_type == CultureType.SUSPENSION.value:
            dx_att_dt = 0.0
            dx_susp_dt = (mu - kd) * x_susp - ((1.0 - self.config.perfusion_cell_retention) * d_rate * x_susp)
        else:
            dx_att_dt = (mu - kd) * x_att + attachment_flux - detachment_flux
            dx_susp_dt = detachment_flux - attachment_flux - ((1.0 - self.config.perfusion_cell_retention) * d_rate * x_susp)

        # 6. 기질 소비 & 대사산물 생성
        qs = (mu / self.config.y_xs_cells_g) if self.config.y_xs_cells_g > 0 else 1e-10
        ds_dt = - (qs * x_total) + (d_rate * (self.config.feed_glucose_g_l - s))

        ql = qs * self.config.y_ls_lactate_g
        dl_dt = (ql * x_total) - (d_rate * lac)

        qa = qs * self.config.y_as_ammonia_g
        da_dt = (qa * x_total) - (d_rate * amm)

        # 7. 산소 전달 수지 (OTR vs OUR + 외부 막 산소화기)
        # OTR_reactor = kLa(T, S) * (DO*(T, S) - DO)
        kla_corr = self.calculate_temperature_salinity_kla()
        do_star_eff = self.calculate_do_star()
        kla_eff = max(8.0, kla_corr * (self.calculate_effective_diffusivity(confluence) / 2.0e-9))
        otr_internal = kla_eff * (do_star_eff - do)

        # 외부 막 산소화기 순환 공급: Q_recirc * (DO_membrane - DO)
        q_recirc_h = (self.config.membrane_oxygenator_q_vvd * v) / 24.0
        # mg/L -> mmol/L (O2 MW: 32.0 g/mol -> 1 mg/L = 1/32 mmol/L)
        do_mem_mmol = self.config.membrane_oxygenator_do_mg_l / 32.0
        otr_membrane = (q_recirc_h / v) * max(0.0, (do_mem_mmol - do))

        # OUR: qO2 * X (mol/cell/s -> mmol/cell/h 변환)
        # 1 mol/cell/s = 1000 mmol / (1/3600 h) = 3.6e6 mmol/cell/h
        qo2_mmol_cell_h = self.config.cell_specific_our_mol_cell_s * 3.6e6
        # x_total은 cells/mL이므로 L당 세포수는 x_total * 1000
        our_mmol_l_h = qo2_mmol_cell_h * (x_total * 1000.0)

        ddo_dt = otr_internal + otr_membrane - our_mmol_l_h

        # 8. 체적 변화
        dv_dt = f_in - f_out

        return [dx_att_dt, dx_susp_dt, ds_dt, ddo_dt, dl_dt, da_dt, dv_dt]

    def simulate(
        self,
        duration_h: float = 240.0,
        dt_h: float = 0.5,
        initial_cell_density_cells_ml: float = 5.0e5,
        initial_glucose_g_l: float = 6.0,
        initial_do_pct: float = 95.0,
    ) -> DigitalTwinSimulationResult:
        """run_simulation의 편리한 별칭 (duration_h 파라미터 지원)."""
        return self.run_simulation(
            duration_hours=duration_h,
            dt_h=dt_h,
            initial_cell_density_cells_ml=initial_cell_density_cells_ml,
            initial_glucose_g_l=initial_glucose_g_l,
            initial_do_pct=initial_do_pct,
        )

    def run_simulation(
        self,
        duration_hours: float = 240.0,
        dt_h: float = 0.5,
        initial_cell_density_cells_ml: float = 5.0e5,
        initial_glucose_g_l: float = 6.0,
        initial_do_pct: float = 95.0,
    ) -> DigitalTwinSimulationResult:
        """순수 파이썬 고정밀 RK4 적분기를 사용한 14~21일 장기 디지털 트윈 시뮬레이션.

        Stiff ODE 특성을 갖는 용존산소(DO) 수지의 수치적 안정을 위해
        내부 서브스텝(최대 0.05h)을 자동으로 적용한다.
        """
        steps = int(duration_hours / dt_h)

        # Stiff sub-stepping 파라미터 (DO mass balance의 특성 시간 scale 완화)
        max_sub_dt = 0.05
        n_sub = max(1, int(math.ceil(dt_h / max_sub_dt)))
        sub_dt = dt_h / n_sub

        # 초기 상태 벡터 [X_att, X_susp, S, DO, L, A, V]
        do_init_mmol = (initial_do_pct / 100.0) * self.config.do_star_mmol_l
        if self.config.culture_type == CultureType.SUSPENSION.value:
            state = [0.0, initial_cell_density_cells_ml, initial_glucose_g_l, do_init_mmol, 0.1, 0.02, self.config.working_volume_l]
        else:
            # 부착 세포는 접종 초기 80%가 즉각 비드에 부착
            state = [initial_cell_density_cells_ml * 0.80, initial_cell_density_cells_ml * 0.20, initial_glucose_g_l, do_init_mmol, 0.1, 0.02, self.config.working_volume_l]

        # 시계열 기록 리스트
        hist_t: List[float] = []
        hist_x_tot: List[float] = []
        hist_x_att: List[float] = []
        hist_x_susp: List[float] = []
        hist_confl: List[float] = []
        hist_s: List[float] = []
        hist_do_pct: List[float] = []
        hist_l: List[float] = []
        hist_a: List[float] = []
        hist_v: List[float] = []
        hist_deff: List[float] = []
        hist_tau: List[float] = []

        hypoxia_flag = False
        peak_density = 0.0

        for step_idx in range(steps + 1):
            t_macro = step_idx * dt_h
            x_cap = self.compute_max_adherent_capacity(t_macro)
            x_tot = state[0] + state[1]

            hist_t.append(round(t_macro, 2))
            hist_x_tot.append(round(x_tot, 1))
            hist_x_att.append(round(state[0], 1))
            hist_x_susp.append(round(state[1], 1))

            confl = min(1.0, state[0] / x_cap) if self.config.culture_type != CultureType.SUSPENSION.value else min(1.0, x_tot / x_cap)
            hist_confl.append(round(confl, 3))
            hist_s.append(round(max(0.0, state[2]), 3))

            do_pct = max(0.0, (state[3] / self.config.do_star_mmol_l) * 100.0)
            hist_do_pct.append(round(do_pct, 1))
            if do_pct < 15.0:
                hypoxia_flag = True

            hist_l.append(round(state[4], 3))
            hist_a.append(round(state[5], 3))
            hist_v.append(round(state[6], 2))

            deff = self.calculate_effective_diffusivity(confl)
            hist_deff.append(deff)

            tau = self.calculate_local_shear()
            hist_tau.append(tau)

            if x_tot > peak_density:
                peak_density = x_tot

            # 매크로 스텝 내부 서브스텝 RK4 적분
            if step_idx < steps:
                for sub_i in range(n_sub):
                    t_curr = t_macro + sub_i * sub_dt
                    k1 = self.derivatives(t_curr, state)
                    s_k2 = [s + 0.5 * sub_dt * dk for s, dk in zip(state, k1)]
                    k2 = self.derivatives(t_curr + 0.5 * sub_dt, s_k2)
                    s_k3 = [s + 0.5 * sub_dt * dk for s, dk in zip(state, k2)]
                    k3 = self.derivatives(t_curr + 0.5 * sub_dt, s_k3)
                    s_k4 = [s + sub_dt * dk for s, dk in zip(state, k3)]
                    k4 = self.derivatives(t_curr + sub_dt, s_k4)

                    state = [
                        max(0.0, s + (sub_dt / 6.0) * (dk1 + 2.0 * dk2 + 2.0 * dk3 + dk4))
                        for s, dk1, dk2, dk3, dk4 in zip(state, k1, k2, k3, k4)
                    ]

        final_density = hist_x_tot[-1]
        expansion_fold = round(final_density / max(initial_cell_density_cells_ml, 1.0), 2)
        # 총 수확 생체중량 추정 (세포 1개당 평균 3.0 ng = 3.0e-12 kg)
        total_cells = final_density * (hist_v[-1] * 1000.0)
        harvestable_kg = round(total_cells * 3.0e-12, 3)

        # 관류 공정 효율성 (배치 대비 풋프린트 절감 및 배지 절감)
        benchmark_batch_density = 1.0e7
        footprint_red = round(max(0.0, 1.0 - (benchmark_batch_density / max(final_density, 1.0))) * 100.0, 1)
        media_savings = round(self.config.perfusion_rate_vvd * 0.45 * 100.0, 1) if self.config.reactor_mode == BioreactorMode.PERFUSION_ATF.value else 0.0

        # 도메인별 생물학적 목표 밀도 기준 평가
        domain_target_density = {
            "cultivated_meat": 3.0e7,
            "cell_therapy_msc": 2.0e7,
            "cho_biologics": 4.0e7,
            "hiPSC_organoid": 4.0e6,
        }
        target_240h = domain_target_density.get(self.config.domain, 2.0e7)
        expected_growth = initial_cell_density_cells_ml * math.exp(self.config.mu_max_h1 * 0.50 * duration_hours)
        target_min = min(target_240h, max(initial_cell_density_cells_ml * 1.5, expected_growth * 0.70))
        grade = "A" if (not hypoxia_flag and final_density >= target_min) else ("B" if final_density >= target_min * 0.5 else "F")

        summary = (
            f"Digital Twin [{self.config.domain} / {self.config.culture_type}]: "
            f"Peak Density {peak_density/1e6:.1f}M cells/mL, Final {final_density/1e6:.1f}M cells/mL, "
            f"Expansion {expansion_fold}x, Harvestable Biomass {harvestable_kg} kg, Grade {grade}."
        )

        final_confl = hist_confl[-1] if hist_confl else 0.0
        final_do_pct = hist_do_pct[-1] if hist_do_pct else 100.0
        final_deff = hist_deff[-1] if hist_deff else 0.0
        _, final_atten_factors = self.calculate_scaffold_attenuation_factor(final_confl, final_do_pct, hist_x_tot[-1] if hist_x_tot else 0.0, final_deff)

        return DigitalTwinSimulationResult(
            config=asdict(self.config),
            total_hours=duration_hours,
            time_points_h=hist_t,
            biomass_cells_ml=hist_x_tot,
            attached_cells_ml=hist_x_att,
            suspension_cells_ml=hist_x_susp,
            confluence_ratio=hist_confl,
            glucose_g_l=hist_s,
            dissolved_oxygen_pct=hist_do_pct,
            lactate_g_l=hist_l,
            ammonia_g_l=hist_a,
            volume_l=hist_v,
            effective_diffusivity_m2_s=hist_deff,
            local_shear_stress_pa=hist_tau,
            hypoxia_observed=hypoxia_flag,
            peak_cell_density_cells_ml=round(peak_density, 1),
            final_cell_density_cells_ml=round(final_density, 1),
            expansion_fold=expansion_fold,
            harvestable_biomass_kg=harvestable_kg,
            footprint_reduction_pct=footprint_red,
            media_savings_pct=media_savings,
            overall_health_grade=grade,
            summary_notes=summary,
            scaffold_attenuation_factors=final_atten_factors,
        )



if __name__ == "__main__":
    twin = BioreactorDigitalTwin()
    res = twin.run_simulation(duration_hours=240.0)
    print(res.summary_notes)
