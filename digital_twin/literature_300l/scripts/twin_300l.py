#!/usr/bin/env python3
"""300 L literature-based bioreactor digital twin (11-state vectorized ODE).

Extends the 50 L / pH-extended cultivated-meat twin for a 300 L working volume:
states (0..10): X_att, X_susp, glucose, DO, lactate, ammonia, volume, pH,
CO2_dissolved (mmol/L), temperature (C), lumped amino acids (g/L).
Optional balance accumulators (track_balances=True) add 20 integral states.

Mechanisms:
- Monod + lactate/ammonia/CO2 inhibition + pH growth window + confluence
- macroporous microcarrier attenuation + core-shell necrosis (reused equations)
- dynamic pH deadband / none / fixed_feed control (vectorized substeps)
- perfusion (VVD) or fed-batch (concentrated feed trigger)
- oxygen transfer from 80 L kLa correlation (Gimenez 2013) + pure-O2 driving
  force + membrane oxygenator; CO2 production (RQ) and stripping
- temperature energy balance: agitation heat (P/V) + metabolic heat (OUR x
  460 kJ/mol O2) + feed sensible heat vs jacket heat transfer (UA dT)
- geometry-derived diagnostics: impeller rpm, tip speed, Kolmogorov eddy,
  mixing time, superficial gas velocity, kLa, jacket area/UA/capacity.

All original library/spec/evidence files are read-only imports.
"""
from __future__ import annotations

import copy
import dataclasses
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
for p in (ROOT / "shared-services" / "libs", ROOT / "shared-services" / "runners", ROOT / "90-dev-tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import drylab_bioreactor_digital_twin as bdt  # noqa: E402

CORE_STATES = 11
BALANCE_NAMES = [
    "cum_media_in_l",
    "cum_glucose_consumed_g",
    "cum_glucose_fed_g",
    "cum_glucose_out_g",
    "cum_lactate_produced_g",
    "cum_lactate_out_g",
    "cum_ammonia_produced_g",
    "cum_ammonia_out_g",
    "cum_aa_consumed_g",
    "cum_aa_fed_g",
    "cum_aa_out_g",
    "cum_o2_transfer_mmol",
    "cum_o2_consumed_mmol",
    "cum_co2_prod_mmol",
    "cum_co2_strip_mmol",
    "cum_co2_out_mmol",
    "cum_heat_generated_j",
    "cum_heat_jacket_j",
    "cum_heat_feed_j",
    "cum_enthalpy_in_j",
]
N_BAL = len(BALANCE_NAMES)

QO2_LITERATURE_MOL_CELL_S = 5.5e-12 / 86400.0  # 5.5 pmol/cell/day -> mol/cell/s


def base_config_dict(**overrides: Any) -> Dict[str, Any]:
    """300 L baseline config: existing twin kinetics + literature overrides."""
    cfg = copy.deepcopy(bdt.DOMAIN_DEFAULT_CONFIGS["cultivated_meat"])
    d = dataclasses.asdict(cfg)
    d.update({
        "working_volume_l": 300.0,
        "vessel_volume_l": 350.0,
        "mu_max_h1": math.log(2.0) / 26.6,
        "kd_h1": 0.0015,
        "y_xs_cells_g": 2.0e9,
        "y_ls_lactate_g": 0.80,
        "y_as_ammonia_g": 0.025,
        "cell_specific_our_mol_cell_s": QO2_LITERATURE_MOL_CELL_S,
        "scaffold_loading_g_l": 12.0,
        "power_density_w_m3": 15.0,
        "kla_base_h1": 8.0,
        "bulk_shear_stress_pa": 0.35,
        "perfusion_rate_vvd": 1.5,
        "feed_glucose_g_l": 4.5,
        "fed_batch_trigger_glucose_g_l": 2.0,
        "membrane_oxygenator_q_vvd": 8.0,
        "membrane_oxygenator_do_mg_l": 38.0,
        "temperature_c": 37.0,
        "reactor_operation": "perfusion",
        # 300 L geometry / mixing / mass transfer extras
        "aspect_ratio": 2.0,
        "impeller_d_ratio": 1.0 / 3.0,
        "impeller_power_number": 0.5,
        "mixing_number": 30.0,
        "gas_flow_vvm": 0.08,
        "o2_gas_fraction": 1.0,
        "kla_corr_coeff": 5.53e-2,
        "kla_corr_alpha": 0.72,
        "kla_corr_beta": 0.77,
        "kla_floor_h1": 8.0,
        "medium_density_kg_m3": 1000.0,
        "kinematic_viscosity_m2_s": 1.0e-6,
        # pH extras
        "ph_setpoint": 7.2,
        "ph_control_mode": "deadband",
        "ph_deadband": 0.02,
        "acid_gain": 0.15,
        "base_gain": 0.20,
        "ph_sigma": 0.65,
        # CO2 extras
        "rq": 1.0,
        "co2_kla_ratio": 0.9,
        "co2_star_mmol_l": 0.02,
        "co2_inhib_mmol_l": 5.0,
        # heat extras
        "jacket_u_w_m2_k": 500.0,
        "coolant_temp_c": 25.0,
        "heat_per_mol_o2_j": 460000.0,
        "medium_cp_j_kg_k": 4180.0,
        "feed_temp_c": 25.0,
        # media/nutrient extras
        "feed_aa_g_l": 4.0,
        "fed_batch_feed_vvd": 0.03,
        "fed_batch_feed_glucose_g_l": 400.0,
        "fed_batch_feed_aa_g_l": 20.0,
        "fed_batch_continuous_feed": 0.0,
        "aa_per_glucose_g_g": 0.10,
        "media_cost_usd_l": 12.5,
        "media_doubling_time_h": 26.6,
        "media_fusion_index": 0.48,
        "media_recycling_fraction": 0.0,
    })
    d.update(overrides)
    return d


def geometry_metrics(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Scale-up geometry, mixing, shear, kLa and jacket diagnostics."""
    working_l = float(cfg["working_volume_l"])
    vessel_l = float(cfg.get("vessel_volume_l", working_l * 1.16))
    v_m3 = working_l / 1000.0
    vv_m3 = vessel_l / 1000.0
    aspect = float(cfg.get("aspect_ratio", 2.0))
    rho = float(cfg.get("medium_density_kg_m3", 1000.0))
    nu = float(cfg.get("kinematic_viscosity_m2_s", 1.0e-6))
    pv = max(float(cfg["power_density_w_m3"]), 1.0e-9)
    d_tank = (4.0 * vv_m3 / (math.pi * aspect)) ** (1.0 / 3.0)
    height = aspect * d_tank
    liquid_height = min(height, 4.0 * v_m3 / (math.pi * d_tank ** 2))
    impeller_d = float(cfg.get("impeller_d_ratio", 1.0 / 3.0)) * d_tank
    np_power = float(cfg.get("impeller_power_number", 0.5))
    p_ag_w = pv * v_m3
    n_rps = (p_ag_w / max(1e-12, np_power * rho * impeller_d ** 5)) ** (1.0 / 3.0)
    tip_speed = math.pi * n_rps * impeller_d
    epsilon = pv / rho
    eta_um = ((nu ** 3 / epsilon) ** 0.25) * 1.0e6
    t_mix_s = float(cfg.get("mixing_number", 30.0)) / max(1e-9, n_rps)
    area_m2 = math.pi * d_tank ** 2 / 4.0
    gas_vvm = float(cfg.get("gas_flow_vvm", 0.08))
    gas_m3_s = gas_vvm * working_l / 1000.0 / 60.0
    vs_m_s = gas_m3_s / area_m2
    kla_air_h = (
        float(cfg.get("kla_corr_coeff", 5.53e-2))
        * (pv ** float(cfg.get("kla_corr_alpha", 0.72)))
        * (max(vs_m_s, 1e-12) ** float(cfg.get("kla_corr_beta", 0.77)))
        * 3600.0
    )
    kla_eff_h = max(float(cfg.get("kla_floor_h1", 8.0)), kla_air_h)
    o2_frac = float(cfg.get("o2_gas_fraction", 1.0))
    jacket_area = math.pi * d_tank * liquid_height
    ua = float(cfg.get("jacket_u_w_m2_k", 500.0)) * jacket_area
    cooling_capacity_w = ua * max(0.0, float(cfg.get("temperature_c", 37.0)) - float(cfg.get("coolant_temp_c", 25.0)))
    # carrier-protected local shear (macroporous shielding, same formula as base twin)
    props = bdt.SCAFFOLD_LIBRARY.get(cfg.get("scaffold_type", "microcarrier_macroporous"), {})
    tau_bulk = rho * math.sqrt(epsilon * nu)
    porosity = float(props.get("porosity", 0.65))
    pore = max(1.0, float(props.get("pore_size_um", 35.0)))
    z = float(props.get("diameter_um", 200.0)) * 0.25
    decay = 3.5 * (1.0 - porosity) * (z / pore)
    tau_local = tau_bulk * math.exp(-min(10.0, decay))
    crit = float(props.get("critical_shear_stress_pa", 1.5))
    return {
        "working_volume_l": working_l,
        "vessel_volume_l": vessel_l,
        "tank_diameter_m": round(d_tank, 4),
        "tank_height_m": round(height, 4),
        "liquid_height_m": round(liquid_height, 4),
        "impeller_diameter_m": round(impeller_d, 4),
        "agitation_power_w": round(p_ag_w, 4),
        "impeller_speed_rps": round(n_rps, 4),
        "impeller_speed_rpm": round(n_rps * 60.0, 2),
        "tip_speed_m_s": round(tip_speed, 4),
        "energy_dissipation_m2_s3": round(epsilon, 6),
        "kolmogorov_eddy_um": round(eta_um, 2),
        "mixing_time_s": round(t_mix_s, 2),
        "superficial_gas_velocity_m_s": round(vs_m_s, 6),
        "kla_air_h1": round(kla_air_h, 3),
        "kla_effective_h1": round(kla_eff_h, 3),
        "o2_gas_fraction": o2_frac,
        "jacket_area_m2": round(jacket_area, 4),
        "jacket_ua_w_k": round(ua, 2),
        "jacket_cooling_capacity_w": round(cooling_capacity_w, 2),
        "bulk_shear_pa": round(tau_bulk, 4),
        "carrier_local_shear_pa": round(tau_local, 6),
        "carrier_critical_shear_pa": crit,
        "carrier_shear_risk": bool(tau_local > crit),
    }


def _pack(configs: Sequence[Dict[str, Any]]) -> Dict[str, np.ndarray]:
    n = len(configs)

    def arr(key: str, default: float = 0.0) -> np.ndarray:
        return np.asarray([float(c.get(key, default)) for c in configs], dtype=np.float64)

    public_props = bdt.SCAFFOLD_LIBRARY
    props = [
        public_props.get(c.get("scaffold_type", "microcarrier_macroporous"),
                         public_props.get("microcarrier_solid", {}))
        for c in configs
    ]
    p: Dict[str, np.ndarray] = {}
    p["susp"] = np.asarray([1.0 if c.get("culture_type") == bdt.CultureType.SUSPENSION.value else 0.0 for c in configs])
    for key in [
        "working_volume_l", "mu_max_h1", "kd_h1", "ks_glucose_g_l", "ko_oxygen_mmol_l",
        "kl_lactate_g_l", "ka_ammonia_g_l", "y_xs_cells_g", "y_ls_lactate_g", "y_as_ammonia_g",
        "cell_specific_our_mol_cell_s", "scaffold_loading_g_l", "confluence_inhibition_exponent",
        "bead_transfer_efficiency", "bead_addition_interval_h", "power_density_w_m3",
        "temperature_c", "salinity_g_l", "pressure_bar", "feed_glucose_g_l",
        "fed_batch_trigger_glucose_g_l", "perfusion_rate_vvd", "perfusion_cell_retention",
        "membrane_oxygenator_q_vvd", "membrane_oxygenator_do_mg_l",
        "enable_scaffold_attenuation_model", "enable_core_shell_necrosis_model", "scaffold_elastic_modulus_kpa",
        "scaffold_optimal_stiffness_kpa", "scaffold_pore_size_um", "scaffold_diffusion_depth_um",
        "scaffold_radius_um", "scaffold_qo2_max_pmol_cell_d", "min_attenuation_eta",
        "cell_diameter_um", "stiffness_window_decades", "monolayer_thickness_fraction",
        "legacy_duplicate_attenuation", "penalize_pore_occlusion",
        "aspect_ratio", "impeller_d_ratio", "impeller_power_number", "mixing_number",
        "gas_flow_vvm", "o2_gas_fraction", "kla_corr_coeff", "kla_corr_alpha", "kla_corr_beta",
        "kla_floor_h1", "medium_density_kg_m3", "kinematic_viscosity_m2_s",
        "ph_setpoint", "ph_deadband", "acid_gain", "base_gain", "ph_sigma",
        "rq", "co2_kla_ratio", "co2_star_mmol_l", "co2_inhib_mmol_l",
        "jacket_u_w_m2_k", "coolant_temp_c", "heat_per_mol_o2_j", "medium_cp_j_kg_k",
        "feed_temp_c", "feed_aa_g_l", "fed_batch_feed_vvd", "fed_batch_feed_glucose_g_l",
        "fed_batch_feed_aa_g_l", "fed_batch_continuous_feed", "aa_per_glucose_g_g", "media_cost_usd_l",
        "media_recycling_fraction", "do_star_mmol_l",
    ]:
        p[key] = arr(key, 0.0)
    p["perf"] = np.asarray([1.0 if c.get("reactor_operation", "perfusion") == "perfusion" else 0.0 for c in configs])
    p["fed"] = np.asarray([1.0 if c.get("reactor_operation") == "fed_batch" else 0.0 for c in configs])
    for key in ["specific_surface_area_cm2_g", "diameter_um", "pore_size_um", "porosity", "tortuosity",
                "critical_shear_stress_pa", "cell_capacity_cells_cm2"]:
        p["prop_" + key] = np.asarray([float(pr.get(key, 0.0)) for pr in props])
    return p


def _pore_spreading(pore_um: np.ndarray, cell_d: np.ndarray) -> np.ndarray:
    ratio = np.maximum(0.1, pore_um) / np.maximum(0.1, cell_d)
    r3 = ratio ** 3.0
    return r3 / (r3 + 1.0)


def _capacity(p: Dict[str, np.ndarray], t: float) -> np.ndarray:
    cap = np.where(p["susp"] > 0.5, 1.5e8, 0.0)
    loading = np.maximum(0.1, p["scaffold_loading_g_l"])
    bead = (p["susp"] < 0.5) & (p["bead_addition_interval_h"] > 0.0) & (t > 0.0)
    stages = np.minimum(2.0, np.floor(t / np.maximum(1e-9, p["bead_addition_interval_h"])))
    loading = np.where(bead, loading * (1.0 + 0.5 * stages * p["bead_transfer_efficiency"]), loading)
    cap_att = (loading * p["prop_specific_surface_area_cm2_g"] * p["prop_cell_capacity_cells_cm2"]) / 1000.0
    return np.where(p["susp"] > 0.5, cap, cap_att)


def _eff_diff(p: Dict[str, np.ndarray], confl: np.ndarray) -> np.ndarray:
    porosity = p["prop_porosity"]
    tort = np.maximum(1.0, p["prop_tortuosity"])
    clog = (1.0 - np.clip(confl, 0.0, 0.99)) ** 2.0
    return np.where(p["susp"] > 0.5, 2.0e-9, 2.0e-9 * (porosity / tort) * clog)


def _local_shear(p: Dict[str, np.ndarray]) -> np.ndarray:
    porosity = p["prop_porosity"]
    pore = np.maximum(1.0, p["prop_pore_size_um"])
    z = p["prop_diameter_um"] * 0.25
    decay = 3.5 * (1.0 - porosity) * (z / pore)
    rho = p["medium_density_kg_m3"]
    nu = p["kinematic_viscosity_m2_s"]
    eps = np.maximum(p["power_density_w_m3"], 1e-9) / rho
    tau_bulk = rho * np.sqrt(eps * nu)
    att = np.round(tau_bulk * np.exp(-np.minimum(10.0, decay)), 5)
    return np.where(p["susp"] > 0.5, tau_bulk, att)


def _do_star_eff(p: Dict[str, np.ndarray]) -> np.ndarray:
    tk = p["temperature_c"] + 273.15
    tref = 37.0 + 273.15
    tf = np.exp(1700.0 * (1.0 / tk - 1.0 / tref))
    pf = np.maximum(0.1, p["pressure_bar"] / 1.01325)
    sf = 10.0 ** (-0.0018 * (p["salinity_g_l"] - 9.0))
    return p["do_star_mmol_l"] * tf * pf * sf


def _core_shell_eta(p: Dict[str, np.ndarray], x_tot: np.ndarray, do_v: np.ndarray, deff: np.ndarray) -> np.ndarray:
    active = (p["enable_core_shell_necrosis_model"] > 0.5) & (p["susp"] < 0.5)
    r_m = np.maximum(1e-6, p["scaffold_radius_um"] * 1e-6)
    qo2 = np.maximum(0.0, p["scaffold_qo2_max_pmol_cell_d"]) * 1e-12 / 86400.0
    x_m3 = np.maximum(0.0, x_tot) * 1e6
    c_surf = np.maximum(0.001, (do_v / np.maximum(1e-9, p["do_star_mmol_l"])) * p["do_star_mmol_l"])
    phi = r_m * np.sqrt((qo2 * x_m3) / np.maximum(1e-30, deff * c_surf))
    crit = math.sqrt(6.0)
    phi_safe = np.where(active & (phi > crit), phi, 10.0)
    beta = np.clip(1.0 - 6.0 / (phi_safe ** 2), 0.0, 1.0)
    theta = np.arccos(np.clip(1.0 - 2.0 * beta, -1.0, 1.0)) / 3.0
    xi = np.clip(0.5 + np.cos(theta - 2.0 * math.pi / 3.0), 0.0, 1.0)
    xi = np.where(active & (phi > crit), xi, 0.0)
    eta = np.clip(1.0 - xi ** 3, 0.0, 1.0)
    return np.where(active, np.round(eta, 6), 1.0)


def _attenuation(p: Dict[str, np.ndarray], confl: np.ndarray, do_v: np.ndarray, x_tot: np.ndarray, deff: np.ndarray) -> np.ndarray:
    att_on = p["enable_scaffold_attenuation_model"] > 0.5
    necro_on = p["enable_core_shell_necrosis_model"] > 0.5
    susp = p["susp"] > 0.5
    eta_total = np.ones_like(confl)
    e_curr = np.maximum(0.01, p["scaffold_elastic_modulus_kpa"])
    e_opt = np.maximum(0.01, p["scaffold_optimal_stiffness_kpa"])
    window = np.maximum(0.05, p["stiffness_window_decades"])
    eta_stiff = np.exp(-0.5 * ((np.log10(e_curr / e_opt) / window) ** 2.0))
    eta_curv = _pore_spreading(p["scaffold_pore_size_um"], p["cell_diameter_um"])
    depth = p["scaffold_diffusion_depth_um"]
    depth_pen = np.exp(-np.maximum(0.0, depth - 180.0) / 350.0)
    local_do_pct = (do_v / np.maximum(1e-9, p["do_star_mmol_l"])) * 100.0
    do_factor = np.maximum(0.10, np.minimum(1.0, local_do_pct / 100.0))
    eta_diff = np.maximum(0.20, np.minimum(1.0, depth_pen * (0.35 + 0.65 * do_factor)))
    theta_local = np.minimum(1.0, confl * 1.20)
    eta_contact = np.maximum(0.10, 1.0 - theta_local ** 2.0)
    eta_att = np.where(
        p["legacy_duplicate_attenuation"] > 0.5,
        eta_stiff * eta_curv * eta_diff * eta_contact,
        eta_stiff * eta_curv,
    )
    eta_curv_r = np.round(eta_curv, 4)
    d0 = np.maximum(0.1, p["scaffold_pore_size_um"])
    dcell = np.maximum(0.1, p["cell_diameter_um"])
    layer = np.clip(p["monolayer_thickness_fraction"], 0.0, 1.0)
    h_um = layer * dcell * np.clip(confl, 0.0, 1.0)
    d_open = np.maximum(0.05 * d0, d0 - 2.0 * h_um)
    dyn_curv = _pore_spreading(d_open, p["cell_diameter_um"])
    eta_att_pen = eta_att * (dyn_curv / np.maximum(1e-6, eta_curv_r))
    eta_att = np.where(att_on & (p["penalize_pore_occlusion"] > 0.5), eta_att_pen, eta_att)
    eta_total = np.where(att_on & ~susp, eta_att, eta_total)
    if np.any(necro_on & ~susp):
        core_eta = _core_shell_eta(p, x_tot, do_v, deff)
        eta_total = np.where(necro_on & ~susp, eta_total * core_eta, eta_total)
    floor = np.maximum(0.0, p["min_attenuation_eta"])
    return np.clip(eta_total, floor, 1.0)


def _deriv(
    t: float,
    st: np.ndarray,
    p: Dict[str, np.ndarray],
    *,
    pump_on: np.ndarray,
    track_balances: bool,
) -> np.ndarray:
    x_att = np.maximum(1.0, st[0])
    x_susp = np.maximum(0.0, st[1])
    s = np.maximum(0.01, st[2])
    do_v = np.maximum(0.001, st[3])
    lac = np.maximum(0.0, st[4])
    amm = np.maximum(0.0, st[5])
    v = np.maximum(0.1, st[6])
    ph = st[7]
    co2 = np.maximum(0.0, st[8])
    temp_c = st[9]
    aa = np.maximum(0.0, st[10])
    x_total = x_att + x_susp
    susp = p["susp"] > 0.5
    x_cap = _capacity(p, t)
    confl_susp = x_total / x_cap
    confl_att = np.minimum(1.0, x_att / x_cap)
    confl = np.where(susp, confl_susp, confl_att)
    inhib_susp = 1.0 - confl_susp ** p["confluence_inhibition_exponent"]
    inhib_att = np.maximum(0.05, 1.0 - confl_att ** p["confluence_inhibition_exponent"])
    inhibition = np.clip(np.where(susp, inhib_susp, inhib_att), 0.0, 1.0)
    term_s = s / (p["ks_glucose_g_l"] + s)
    term_o = do_v / (p["ko_oxygen_mmol_l"] + do_v)
    term_l = 1.0 / (1.0 + (lac / p["kl_lactate_g_l"]) ** 2.0)
    term_a = 1.0 / (1.0 + amm / p["ka_ammonia_g_l"])
    term_co2 = 1.0 / (1.0 + (co2 / np.maximum(1e-9, p["co2_inhib_mmol_l"])) ** 2.0)
    ph_factor = np.exp(-0.5 * ((ph - 7.2) / np.maximum(1e-6, p["ph_sigma"])) ** 2.0)
    mu_base = p["mu_max_h1"] * ph_factor * term_co2 * term_s * term_o * term_l * term_a * inhibition
    deff_now = _eff_diff(p, confl)
    eta_3d = _attenuation(p, confl, do_v, x_total, deff_now)
    mu = mu_base * eta_3d
    tau_loc = _local_shear(p)
    k_shear = np.where(tau_loc > p["prop_critical_shear_stress_pa"],
                       0.002 * (tau_loc - p["prop_critical_shear_stress_pa"]), 0.0)
    kd = p["kd_h1"] + k_shear

    feed_gluc = p["feed_glucose_g_l"]
    feed_aa = p["feed_aa_g_l"]
    f_in = np.zeros_like(v)
    f_out = np.zeros_like(v)
    d_rate = np.zeros_like(v)
    perf = p["perf"] > 0.5
    fed = p["fed"] > 0.5
    perf_on = perf & (t >= 24.0)
    f_perf = np.where(perf_on, (p["perfusion_rate_vvd"] * v) / 24.0, 0.0)
    f_in = np.where(perf_on, f_perf, f_in)
    f_out = np.where(perf_on, f_perf, f_out)
    d_rate = np.where(perf_on, f_perf / v, d_rate)
    fed_on = fed & (t >= 48.0) & (s < p["fed_batch_trigger_glucose_g_l"])
    if bool(np.all(p.get("fed_batch_continuous_feed", np.zeros_like(v)) > 0.5)):
        fed_on = fed & (t >= 48.0)
    f_fed = np.where(fed_on, (p["fed_batch_feed_vvd"] * v) / 24.0, 0.0)
    f_in = np.where(fed_on, f_fed, f_in)
    d_rate = np.where(fed_on, f_fed / v, d_rate)
    feed_gluc = np.where(fed, p["fed_batch_feed_glucose_g_l"], feed_gluc)
    feed_aa = np.where(fed, p["fed_batch_feed_aa_g_l"], feed_aa)

    attachment = np.where(~susp, 0.08 * x_susp * (1.0 - confl), 0.0)
    detachment = np.where(~susp, 0.005 * x_att * confl ** 2.0, 0.0)
    dx_att = np.where(susp, 0.0, (mu - kd) * x_att + attachment - detachment)
    dx_susp = np.where(
        susp,
        (mu - kd) * x_susp - ((1.0 - p["perfusion_cell_retention"]) * d_rate * x_susp),
        detachment - attachment - ((1.0 - p["perfusion_cell_retention"]) * d_rate * x_susp),
    )
    x_l = x_total * 1000.0  # cells per litre (x_total is cells/mL)
    qs = np.where(p["y_xs_cells_g"] > 0.0, mu / p["y_xs_cells_g"], 1e-10)
    ds_dt = -(qs * x_l) + d_rate * (feed_gluc - s)
    ql = qs * p["y_ls_lactate_g"]
    dl_dt = ql * x_l - d_rate * lac
    qa = qs * p["y_as_ammonia_g"]
    da_dt = qa * x_l - d_rate * amm
    qaa = qs * p["aa_per_glucose_g_g"]
    daa_dt = -(qaa * x_l) + d_rate * (feed_aa - aa)

    do_star_eff = _do_star_eff(p)
    # superficial gas velocity per config from geometry
    vv_m3 = np.where(p["working_volume_l"] > 0, 1.16 * p["working_volume_l"] / 1000.0, 0.2)
    d_tank = (4.0 * vv_m3 / (math.pi * np.maximum(0.5, p["aspect_ratio"]))) ** (1.0 / 3.0)
    area = math.pi * d_tank ** 2 / 4.0
    vs = (p["gas_flow_vvm"] * v / 1000.0 / 60.0) / np.maximum(1e-9, area)
    kla_air = p["kla_corr_coeff"] * (np.maximum(p["power_density_w_m3"], 1e-9) ** p["kla_corr_alpha"]) * (np.maximum(vs, 1e-12) ** p["kla_corr_beta"]) * 3600.0
    # bulk gas-liquid kLa is not reduced by carrier pore diffusivity (pore
    # limitation enters through attenuation/core-shell); legacy model coupled it.
    kla_eff = np.maximum(p["kla_floor_h1"], kla_air)
    do_star_gas = do_star_eff * (p["o2_gas_fraction"] / 0.21)
    otr_internal = kla_eff * (do_star_gas - do_v)
    q_recirc_h = (p["membrane_oxygenator_q_vvd"] * v) / 24.0
    do_mem = p["membrane_oxygenator_do_mg_l"] / 32.0
    otr_membrane = (q_recirc_h / v) * np.maximum(0.0, do_mem - do_v)
    our_mmol_l_h = p["cell_specific_our_mol_cell_s"] * 3.6e6 * (x_total * 1000.0)
    ddo_dt = otr_internal + otr_membrane - our_mmol_l_h

    cer_mmol_l_h = p["rq"] * our_mmol_l_h
    kla_co2_h = p["co2_kla_ratio"] * kla_eff
    dco2_dt = cer_mmol_l_h - kla_co2_h * (co2 - p["co2_star_mmol_l"]) - d_rate * co2

    acid_flux = p["acid_gain"] * np.maximum(0.0, ql * x_l)
    base_flux = 0.15 * np.maximum(0.0, qa * x_l)
    dph_dt = -acid_flux + base_flux + p["base_gain"] * pump_on

    # thermal energy balance
    rho = p["medium_density_kg_m3"]
    cp = p["medium_cp_j_kg_k"]
    p_ag_w = p["power_density_w_m3"] * (v / 1000.0)
    our_mol_l_s = our_mmol_l_h / 3.6e6
    q_met_w = our_mol_l_s * v * p["heat_per_mol_o2_j"]
    rho_kg_l = rho / 1000.0
    q_feed_w = (f_in * rho_kg_l * cp * (p["feed_temp_c"] - temp_c)) / 3600.0
    vv = 1.16 * p["working_volume_l"] / 1000.0
    d_t = (4.0 * vv / (math.pi * np.maximum(0.5, p["aspect_ratio"]))) ** (1.0 / 3.0)
    liquid_h = np.minimum(p["aspect_ratio"] * d_t, 4.0 * (v / 1000.0) / (math.pi * np.maximum(0.1, d_t) ** 2))
    jacket_area = math.pi * d_t * liquid_h
    ua = p["jacket_u_w_m2_k"] * jacket_area
    q_jacket_w = ua * (temp_c - p["temperature_c"])  # positive = cooling
    dtemp_dt = 3600.0 * (p_ag_w + q_met_w + q_feed_w - q_jacket_w) / np.maximum(1.0, rho * cp * (v / 1000.0))

    dv_dt = f_in - f_out

    n_states = CORE_STATES + (N_BAL if track_balances else 0)
    out = np.empty((n_states, st.shape[1]), dtype=np.float64)
    out[0], out[1], out[2], out[3], out[4], out[5], out[6] = dx_att, dx_susp, ds_dt, ddo_dt, dl_dt, da_dt, dv_dt
    out[7], out[8], out[9], out[10] = dph_dt, dco2_dt, dtemp_dt, daa_dt
    if track_balances:
        o = CORE_STATES
        out[o + 0] = f_in
        out[o + 1] = qs * x_l * v
        out[o + 2] = f_in * feed_gluc
        out[o + 3] = f_out * s
        out[o + 4] = ql * x_l * v
        out[o + 5] = f_out * lac
        out[o + 6] = qa * x_l * v
        out[o + 7] = f_out * amm
        out[o + 8] = qaa * x_l * v
        out[o + 9] = f_in * feed_aa
        out[o + 10] = f_out * aa
        out[o + 11] = (otr_internal + otr_membrane) * v + do_v * (f_in - f_out)
        out[o + 12] = our_mmol_l_h * v
        out[o + 13] = cer_mmol_l_h * v
        out[o + 14] = kla_co2_h * (co2 - p["co2_star_mmol_l"]) * v
        out[o + 15] = f_out * co2
        out[o + 16] = (p_ag_w + q_met_w) * 3600.0
        out[o + 17] = q_jacket_w * 3600.0
        out[o + 18] = q_feed_w * 3600.0
        out[o + 19] = rho_kg_l * cp * temp_c * (f_in - f_out)
    return out


def simulate_batch(
    configs: Sequence[Dict[str, Any]],
    *,
    duration_hours: float = 240.0,
    dt_h: float = 1.0,
    initial_cell_density_cells_ml: float = 5.0e5,
    initial_glucose_g_l: float = 4.5,
    initial_do_pct: float = 95.0,
    initial_ph: Optional[Sequence[float]] = None,
    initial_aa_g_l: float = 1.0,
    initial_co2_mmol_l: float = 0.05,
    initial_temperature_c: float = 37.0,
    return_history: bool = False,
    history_stride: int = 1,
    track_balances: bool = False,
    max_substep_h: float = 0.05,
    start_time_h: float = 0.0,
    initial_state: Optional[Sequence[Sequence[float]]] = None,
    return_state: bool = False,
) -> List[Dict[str, Any]]:
    B = len(configs)
    p = _pack(configs)
    n_states = CORE_STATES + (N_BAL if track_balances else 0)
    st = np.zeros((n_states, B), dtype=np.float64)
    susp = p["susp"] > 0.5
    st[0] = np.where(susp, 0.0, initial_cell_density_cells_ml * 0.80)
    st[1] = np.where(susp, initial_cell_density_cells_ml, initial_cell_density_cells_ml * 0.20)
    gluc0 = np.broadcast_to(np.asarray(initial_glucose_g_l, dtype=np.float64), (B,))
    do0 = np.broadcast_to(np.asarray(initial_do_pct, dtype=np.float64), (B,))
    st[2] = gluc0
    st[3] = (do0 / 100.0) * p["do_star_mmol_l"]
    st[4] = 0.1
    st[5] = 0.02
    st[6] = p["working_volume_l"]
    st[7] = np.broadcast_to(np.asarray(initial_ph if initial_ph is not None else np.full(B, 7.2), dtype=np.float64), (B,))
    st[8] = initial_co2_mmol_l
    st[9] = initial_temperature_c
    st[10] = np.broadcast_to(np.asarray(initial_aa_g_l, dtype=np.float64), (B,))
    if initial_state is not None:
        ist = np.asarray(initial_state, dtype=np.float64)
        if ist.shape != (n_states, B):
            raise ValueError(f"initial_state must have shape ({n_states}, {B}), got {ist.shape}")
        st = ist.copy()

    # per-config static arrays for control modes and geometry
    modes = np.asarray([str(c.get("ph_control_mode", "deadband")) for c in configs], dtype=object)
    deadband_mask = modes == "deadband"
    fixed_mask = modes == "fixed_feed"
    none_mask = modes == "none"
    sp = p["ph_setpoint"]
    pump_on = np.zeros(B, dtype=np.float64)
    pump_hours = np.zeros(B, dtype=np.float64)
    n_steps = int(round(duration_hours / dt_h))
    n_sub = max(1, int(math.ceil(dt_h / max(1e-4, max_substep_h))))
    sub_dt = dt_h / n_sub

    peak = np.zeros(B)
    hyp = np.zeros(B, dtype=bool)
    min_do = np.full(B, 100.0)
    max_lac = np.zeros(B)
    max_amm = np.zeros(B)
    max_co2 = np.zeros(B)
    min_aa = np.full(B, 1e9)
    min_gluc = np.full(B, 1e9)
    ph_min = st[7].copy()
    ph_max = st[7].copy()
    t_min = st[9].copy()
    t_max = st[9].copy()
    peak_heat_w = np.zeros(B)
    hist_t: List[float] = []
    hist: Dict[str, List[np.ndarray]] = {
        "x": [], "att": [], "susp": [], "lac": [], "amm": [], "do": [], "ph": [], "gluc": [],
        "co2": [], "temp": [], "aa": [], "vol": [],
    }

    for step in range(n_steps + 1):
        t_macro = step * dt_h
        x_tot = st[0] + st[1]
        do_pct = np.maximum(0.0, (st[3] / p["do_star_mmol_l"]) * 100.0)
        peak = np.maximum(peak, x_tot)
        hyp |= do_pct < 15.0
        min_do = np.minimum(min_do, do_pct)
        max_lac = np.maximum(max_lac, st[4])
        max_amm = np.maximum(max_amm, st[5])
        max_co2 = np.maximum(max_co2, st[8])
        min_aa = np.minimum(min_aa, st[10])
        min_gluc = np.minimum(min_gluc, st[2])
        ph_min = np.minimum(ph_min, st[7])
        ph_max = np.maximum(ph_max, st[7])
        t_min = np.minimum(t_min, st[9])
        t_max = np.maximum(t_max, st[9])
        # instantaneous heat load estimate for peak metric
        our_mmol_l_h = p["cell_specific_our_mol_cell_s"] * 3.6e6 * (x_tot * 1000.0)
        q_met_w = (our_mmol_l_h / 3.6e6) * st[6] * p["heat_per_mol_o2_j"]
        q_ag_w = p["power_density_w_m3"] * (st[6] / 1000.0)
        peak_heat_w = np.maximum(peak_heat_w, q_met_w + q_ag_w)
        if return_history and step % history_stride == 0:
            hist_t.append(round(t_macro, 2))
            hist["x"].append(x_tot.copy())
            hist["att"].append(st[0].copy())
            hist["susp"].append(st[1].copy())
            hist["lac"].append(st[4].copy())
            hist["amm"].append(st[5].copy())
            hist["do"].append(do_pct.copy())
            hist["ph"].append(st[7].copy())
            hist["gluc"].append(st[2].copy())
            hist["co2"].append(st[8].copy())
            hist["temp"].append(st[9].copy())
            hist["aa"].append(st[10].copy())
            hist["vol"].append(st[6].copy())
        if step < n_steps:
            for sub in range(n_sub):
                low = st[7] < sp - p["ph_deadband"]
                high = st[7] > sp + p["ph_deadband"]
                pump_on = np.where(deadband_mask, np.where(low, 1.0, np.where(high, 0.0, pump_on)), pump_on)
                pump_on = np.where(fixed_mask, 1.0, pump_on)
                pump_on = np.where(none_mask, 0.0, pump_on)
                pump_hours += pump_on * sub_dt
                t_curr = start_time_h + t_macro + sub * sub_dt
                k1 = _deriv(t_curr, st, p, pump_on=pump_on, track_balances=track_balances)
                k2 = _deriv(t_curr + 0.5 * sub_dt, st + 0.5 * sub_dt * k1, p, pump_on=pump_on, track_balances=track_balances)
                k3 = _deriv(t_curr + 0.5 * sub_dt, st + 0.5 * sub_dt * k2, p, pump_on=pump_on, track_balances=track_balances)
                k4 = _deriv(t_curr + sub_dt, st + sub_dt * k3, p, pump_on=pump_on, track_balances=track_balances)
                st = st + (sub_dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
                # physical guards on core states
                st[0] = np.maximum(0.0, st[0])
                st[1] = np.maximum(0.0, st[1])
                st[2] = np.maximum(0.0, st[2])
                st[3] = np.maximum(0.0001, st[3])
                st[4] = np.maximum(0.0, st[4])
                st[5] = np.maximum(0.0, st[5])
                st[6] = np.maximum(0.1, st[6])
                st[7] = np.clip(st[7], 4.0, 10.0)
                st[8] = np.maximum(0.0, st[8])
                st[9] = np.clip(st[9], 10.0, 60.0)
                st[10] = np.maximum(0.0, st[10])

    duration = duration_hours
    out: List[Dict[str, Any]] = []
    for i, cfg in enumerate(configs):
        geom = geometry_metrics(cfg)
        x_final = float(st[0, i] + st[1, i])
        peak_vcd = float(peak[i])
        v_final = float(st[6, i])
        total_cells = x_final * v_final * 1000.0
        initial_media_l = float(cfg["working_volume_l"])
        if track_balances:
            bal = {name: float(st[CORE_STATES + j, i]) for j, name in enumerate(BALANCE_NAMES)}
            media_fed = bal["cum_media_in_l"]
        else:
            perf = bool(cfg.get("reactor_operation", "perfusion") == "perfusion")
            if perf:
                perf_h = max(0.0, duration - 24.0)
                media_fed = float(cfg["perfusion_rate_vvd"]) * float(cfg["working_volume_l"]) * perf_h / 24.0
            else:
                media_fed = v_final - initial_media_l
            bal = {}
        recycle = float(cfg.get("media_recycling_fraction", 0.0))
        effective_media_l = initial_media_l + media_fed * (1.0 - recycle)
        media_cost_batch = effective_media_l * float(cfg.get("media_cost_usd_l", 12.5))
        cost_per_1e9 = media_cost_batch / max(1e-9, total_cells / 1.0e9)
        rec: Dict[str, Any] = {
            "domain": cfg.get("domain", "cultivated_meat"),
            "duration_hours": duration,
            "final_vcd_cells_ml": x_final,
            "peak_vcd_cells_ml": peak_vcd,
            "expansion_fold": round(x_final / max(initial_cell_density_cells_ml, 1.0), 3),
            "total_cells_harvested": total_cells,
            "harvestable_biomass_kg": round(total_cells * 3.0e-12, 4),
            "space_time_yield_cells_l_day": x_final * 1000.0 / max(duration / 24.0, 1e-9),
            "volumetric_productivity_cells_ml_h": x_final / max(duration, 1e-9),
            "min_do_pct": float(min_do[i]),
            "final_do_pct": float(max(0.0, (st[3, i] / p["do_star_mmol_l"][i]) * 100.0)),
            "hypoxia_observed": bool(hyp[i]),
            "final_glucose_g_l": float(st[2, i]),
            "min_glucose_g_l": float(min_gluc[i]),
            "final_lactate_g_l": float(st[4, i]),
            "max_lactate_g_l": float(max_lac[i]),
            "final_ammonia_g_l": float(st[5, i]),
            "max_ammonia_g_l": float(max_amm[i]),
            "final_aa_g_l": float(st[10, i]),
            "min_aa_g_l": float(min_aa[i]),
            "ph_min": float(ph_min[i]),
            "ph_max": float(ph_max[i]),
            "final_ph": float(st[7, i]),
            "base_pump_hours": float(pump_hours[i]),
            "max_co2_mmol_l": float(max_co2[i]),
            "final_co2_mmol_l": float(st[8, i]),
            "temperature_min_c": float(t_min[i]),
            "temperature_max_c": float(t_max[i]),
            "final_temperature_c": float(st[9, i]),
            "peak_heat_load_w": float(peak_heat_w[i]),
            "peak_heat_load_w_m3": float(peak_heat_w[i] / max(1e-9, float(cfg["working_volume_l"]) / 1000.0)),
            "media_initial_l": initial_media_l,
            "media_fed_l": media_fed,
            "media_recycling_fraction": recycle,
            "effective_media_l": effective_media_l,
            "media_cost_usd_l": float(cfg.get("media_cost_usd_l", 12.5)),
            "media_cost_per_batch_usd": media_cost_batch,
            "media_cost_per_1e9_cells_usd": cost_per_1e9,
            "media_cost_per_kg_biomass_usd": media_cost_batch / max(1e-9, total_cells * 3.0e-12),
            "viability_pct_proxy": 98.0 if (not hyp[i] and float(min_do[i]) >= 15.0) else 75.0,
            "final_volume_l": v_final,
            "geometry": geom,
            "balance_accumulators": bal,
            "config_summary": {
                "mu_max_h1": float(cfg.get("mu_max_h1", 0.0)),
                "doubling_time_h": round(math.log(2.0) / max(1e-12, float(cfg.get("mu_max_h1", 1.0))), 3),
                "power_density_w_m3": float(cfg.get("power_density_w_m3", 0.0)),
                "perfusion_rate_vvd": float(cfg.get("perfusion_rate_vvd", 0.0)),
                "reactor_operation": cfg.get("reactor_operation", "perfusion"),
                "ph_control_mode": cfg.get("ph_control_mode", "deadband"),
                "ph_setpoint": float(cfg.get("ph_setpoint", 7.2)),
                "scaffold_loading_g_l": float(cfg.get("scaffold_loading_g_l", 0.0)),
                "media_cost_usd_l": float(cfg.get("media_cost_usd_l", 0.0)),
                "qo2_pmol_cell_day": float(cfg.get("cell_specific_our_mol_cell_s", 0.0)) * 1e12 * 86400.0,
            },
        }
        if return_state:
            rec["final_state"] = [float(v) for v in st[:, i]]
        if return_history:
            rec["history"] = {
                "time_points_h": hist_t,
                "biomass_cells_ml": [float(x[i]) for x in hist["x"]],
                "attached_cells_ml": [float(x[i]) for x in hist["att"]],
                "suspension_cells_ml": [float(x[i]) for x in hist["susp"]],
                "lactate_g_l": [float(x[i]) for x in hist["lac"]],
                "ammonia_g_l": [float(x[i]) for x in hist["amm"]],
                "dissolved_oxygen_pct": [float(x[i]) for x in hist["do"]],
                "ph": [float(x[i]) for x in hist["ph"]],
                "glucose_g_l": [float(x[i]) for x in hist["gluc"]],
                "co2_mmol_l": [float(x[i]) for x in hist["co2"]],
                "temperature_c": [float(x[i]) for x in hist["temp"]],
                "amino_acids_g_l": [float(x[i]) for x in hist["aa"]],
                "volume_l": [float(x[i]) for x in hist["vol"]],
            }
        out.append(rec)
    return out


def scenario_configs() -> Dict[str, Dict[str, Any]]:
    """Baseline 300 L run + alternatives (media swap, feed strategy, pH control)."""
    base = base_config_dict()
    eco = base_config_dict(
        media_cost_usd_l=2.8,
        mu_max_h1=math.log(2.0) / 20.5,
        media_doubling_time_h=20.5,
        media_fusion_index=0.50,
    )
    blend = base_config_dict(
        media_cost_usd_l=10.025,
        mu_max_h1=math.log(2.0) / 25.74,
        media_doubling_time_h=25.74,
        media_fusion_index=0.404,
        media_recycling_fraction=0.50,
    )
    fed = base_config_dict(
        reactor_operation="fed_batch",
        feed_glucose_g_l=400.0,
        feed_aa_g_l=20.0,
        perfusion_rate_vvd=0.0,
        fed_batch_continuous_feed=1.0,
    )
    no_ph = base_config_dict(ph_control_mode="none")
    ph_deadband_wide = base_config_dict(ph_deadband=0.10)
    return {
        "baseline_perfusion": base,
        "alt_media_beefy_eco": eco,
        "alt_media_blend_recycle50": blend,
        "alt_fed_batch": fed,
        "alt_no_ph_control": no_ph,
        "alt_wide_ph_deadband_0.10": ph_deadband_wide,
    }


def sweep_configs_base_hip() -> List[Dict[str, Any]]:
    """125-point 300 L operating-window grid for the accelerated 7-state engine (GPU implementation not included).

    Grid matches the prior 125-point scale-up sweep structure:
    scaffold loading x power density x perfusion (5 x 5 x 5).
    """
    items: List[Dict[str, Any]] = []
    loadings = [5.0, 10.0, 15.0, 20.0, 25.0]
    pvs = [0.5, 5.0, 10.0, 20.0, 35.0]
    perfs = [0.5, 1.0, 1.5, 2.0, 3.0]
    for ld in loadings:
        for pv in pvs:
            for pf in perfs:
                cfg_dict = base_config_dict(
                    working_volume_l=300.0,
                    vessel_volume_l=350.0,
                    scaffold_loading_g_l=ld,
                    power_density_w_m3=pv,
                    perfusion_rate_vvd=pf,
                    # legacy engine uses its own 7-state flags; keep base kinetics
                    mu_max_h1=float(bdt.DOMAIN_DEFAULT_CONFIGS["cultivated_meat"].mu_max_h1),
                    cell_specific_our_mol_cell_s=float(bdt.DOMAIN_DEFAULT_CONFIGS["cultivated_meat"].cell_specific_our_mol_cell_s),
                )
                cfg_obj = bdt.BioreactorConfig(**{k: v for k, v in cfg_dict.items() if k in {f.name for f in dataclasses.fields(bdt.BioreactorConfig)}})
                items.append({
                    "id": f"{ld}|{pv}|{pf}",
                    "loading": ld,
                    "pv": pv,
                    "perf": pf,
                    "cfg": cfg_obj,
                })
    return items


if __name__ == "__main__":
    import json
    cfgs = scenario_configs()
    base = cfgs["baseline_perfusion"]
    print(json.dumps(geometry_metrics(base), indent=2))
    res = simulate_batch([base], duration_hours=24.0, dt_h=1.0, track_balances=True)[0]
    print(json.dumps({k: res[k] for k in ["final_vcd_cells_ml", "final_ph", "min_do_pct", "final_temperature_c", "media_fed_l"]}, indent=2))
