#!/usr/bin/env python3
"""Separate pH-extended bioreactor ODE model (8 states, vectorized NumPy).

Base 7-state physics mirrors drylab_bioreactor_digital_twin.py; pH is the 8th
state. The original library is never modified. With `enable_ph=False` the base
7-state trajectory must match the original CPU model (checked in tests).

pH model (lumped, documented assumptions):
  d(pH)/dt = -acid_gain * max(0, q_l * X_total) + base_gain * pump_on
  pump_on via dead-band controller: on below setpoint-deadband, off above
  setpoint+deadband (hysteresis state held per macro step).
  growth multiplier = exp(-0.5*((pH-7.2)/ph_sigma)^2) * media_growth_scale.
  Media composition affect growth via media_growth_scale (optional).
pH control modes: none (no base), deadband (base feed hysteresis), fixed_feed (constant base).
"""
from __future__ import annotations

import copy
import dataclasses
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
for p in (ROOT / "shared-services" / "libs", ROOT / "shared-services" / "runners", ROOT / "90-dev-tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import drylab_bioreactor_digital_twin as bdt  # noqa: E402


def _prop(cfg: Any) -> Dict[str, float]:
    return bdt.SCAFFOLD_LIBRARY.get(
        cfg.scaffold_type, bdt.SCAFFOLD_LIBRARY[bdt.ScaffoldType.MICROCARRIER_SOLID.value]
    )


def _pack_configs(configs: Sequence[Any]) -> Dict[str, np.ndarray]:
    n = len(configs)

    def arr(name: str, default: Any = 0.0) -> np.ndarray:
        return np.asarray([float(getattr(c, name, default)) for c in configs], dtype=np.float64)

    props = [_prop(c) for c in configs]
    d: Dict[str, np.ndarray] = {}
    d["susp"] = np.asarray([1.0 if c.culture_type == bdt.CultureType.SUSPENSION.value else 0.0 for c in configs])
    d["micro"] = np.asarray([1.0 if c.culture_type == bdt.CultureType.ADHERENT_MICROCARRIER.value else 0.0 for c in configs])
    d["fed"] = np.asarray([1.0 if c.reactor_mode == bdt.BioreactorMode.FED_BATCH.value else 0.0 for c in configs])
    d["perf"] = np.asarray([1.0 if c.reactor_mode == bdt.BioreactorMode.PERFUSION_ATF.value else 0.0 for c in configs])
    d["atten"] = np.asarray([1.0 if c.enable_scaffold_attenuation_model else 0.0 for c in configs])
    d["necro"] = np.asarray([1.0 if c.enable_core_shell_necrosis_model else 0.0 for c in configs])
    d["legacy"] = np.asarray([1.0 if c.legacy_duplicate_attenuation else 0.0 for c in configs])
    d["penalize"] = np.asarray([1.0 if c.penalize_pore_occlusion else 0.0 for c in configs])
    for name in [
        "working_volume_l", "mu_max_h1", "kd_h1", "ks_glucose_g_l", "ko_oxygen_mmol_l",
        "kl_lactate_g_l", "ka_ammonia_g_l", "y_xs_cells_g", "y_ls_lactate_g", "y_as_ammonia_g",
        "cell_specific_our_mol_cell_s", "scaffold_loading_g_l", "confluence_inhibition_exponent",
        "bead_transfer_efficiency", "bead_addition_interval_h", "kla_base_h1", "do_star_mmol_l",
        "bulk_shear_stress_pa", "temperature_c", "salinity_g_l", "pressure_bar", "feed_glucose_g_l",
        "fed_batch_trigger_glucose_g_l", "perfusion_rate_vvd", "perfusion_cell_retention",
        "membrane_oxygenator_q_vvd", "membrane_oxygenator_do_mg_l", "scaffold_elastic_modulus_kpa",
        "scaffold_optimal_stiffness_kpa", "scaffold_pore_size_um", "scaffold_diffusion_depth_um",
        "scaffold_radius_um", "scaffold_qo2_max_pmol_cell_d", "min_attenuation_eta",
        "cell_diameter_um", "stiffness_window_decades", "monolayer_thickness_fraction",
    ]:
        d[name] = arr(name)
    for key in ["specific_surface_area_cm2_g", "diameter_um", "pore_size_um", "porosity", "tortuosity", "critical_shear_stress_pa", "cell_capacity_cells_cm2"]:
        d["prop_" + key] = np.asarray([float(pr.get(key, 0.0)) for pr in props])
    return d


def _pore_spreading(pore_um: np.ndarray, cell_d: np.ndarray) -> np.ndarray:
    ratio = np.maximum(0.1, pore_um) / np.maximum(0.1, cell_d)
    r3 = ratio ** 3.0
    return r3 / (r3 + 1.0)


def _capacity(p: Dict[str, np.ndarray], t: float) -> np.ndarray:
    cap = np.where(p["susp"] > 0.5, 1.5e8, 0.0)
    loading = np.maximum(0.1, p["scaffold_loading_g_l"])
    bead = (p["micro"] > 0.5) & (p["bead_addition_interval_h"] > 0.0) & (t > 0.0)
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
    att = np.round(p["bulk_shear_stress_pa"] * np.exp(-np.minimum(10.0, decay)), 4)
    return np.where(p["susp"] > 0.5, p["bulk_shear_stress_pa"], att)


def _kla_corr(p: Dict[str, np.ndarray]) -> np.ndarray:
    tf = 1.024 ** (p["temperature_c"] - 37.0)
    sf = np.maximum(0.70, 1.0 - 0.005 * (p["salinity_g_l"] - 9.0))
    return np.round(p["kla_base_h1"] * tf * sf, 4)


def _do_star(p: Dict[str, np.ndarray]) -> np.ndarray:
    tk = p["temperature_c"] + 273.15
    tref = 37.0 + 273.15
    tf = np.exp(1700.0 * (1.0 / tk - 1.0 / tref))
    pf = np.maximum(0.1, p["pressure_bar"] / 1.01325)
    sf = 10.0 ** (-0.0018 * (p["salinity_g_l"] - 9.0))
    return np.round(p["do_star_mmol_l"] * tf * pf * sf, 4)


def _core_shell_eta(p: Dict[str, np.ndarray], x_tot: np.ndarray, do_v: np.ndarray, deff: np.ndarray) -> np.ndarray:
    active = (p["necro"] > 0.5) & (p["susp"] < 0.5)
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
    att_on = p["atten"] > 0.5
    necro_on = p["necro"] > 0.5
    susp = p["susp"] > 0.5
    eta_total = np.ones_like(confl)
    eta_curv = np.ones_like(confl)
    apply_dyn = np.zeros_like(att_on, dtype=bool)
    # Full attenuation gate (only used if enabled in configs)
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
    eta_att = np.where(p["legacy"] > 0.5, eta_stiff * eta_curv * eta_diff * eta_contact, eta_stiff * eta_curv)
    eta_curv_r = np.round(eta_curv, 4)
    # dynamic pore occlusion
    d0 = np.maximum(0.1, p["scaffold_pore_size_um"])
    dcell = np.maximum(0.1, p["cell_diameter_um"])
    layer = np.clip(p["monolayer_thickness_fraction"], 0.0, 1.0)
    h_um = layer * dcell * np.clip(confl, 0.0, 1.0)
    d_open = np.maximum(0.05 * d0, d0 - 2.0 * h_um)
    dyn_curv = _pore_spreading(d_open, p["cell_diameter_um"])
    eta_att_pen = eta_att * (dyn_curv / np.maximum(1e-6, eta_curv_r))
    eta_att = np.where(att_on & (p["penalize"] > 0.5), eta_att_pen, eta_att)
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
    enable_ph: bool,
    ph_sigma: float,
    acid_gain: float,
    base_gain: float,
    pump_on: np.ndarray,
    media_growth_scale: np.ndarray,
) -> np.ndarray:
    x_att = np.maximum(1.0, st[0])
    x_susp = np.maximum(0.0, st[1])
    s = np.maximum(0.01, st[2])
    do_v = np.maximum(0.001, st[3])
    lac = np.maximum(0.0, st[4])
    amm = np.maximum(0.0, st[5])
    v = np.maximum(0.1, st[6])
    ph = st[7] if enable_ph else np.full_like(x_att, 7.2)
    x_total = x_att + x_susp
    x_cap = _capacity(p, t)
    susp = p["susp"] > 0.5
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
    ph_factor = np.exp(-0.5 * ((ph - 7.2) / ph_sigma) ** 2.0) if enable_ph else np.ones_like(x_att)
    mu_max_eff = p["mu_max_h1"] * media_growth_scale * ph_factor
    mu_base = mu_max_eff * term_s * term_o * term_l * term_a * inhibition
    deff_now = _eff_diff(p, confl)
    eta_3d = _attenuation(p, confl, do_v, x_total, deff_now)
    mu = mu_base * eta_3d
    tau_loc = _local_shear(p)
    k_shear = np.where(tau_loc > p["prop_critical_shear_stress_pa"], 0.002 * (tau_loc - p["prop_critical_shear_stress_pa"]), 0.0)
    kd = p["kd_h1"] + k_shear
    f_in = np.zeros_like(v)
    f_out = np.zeros_like(v)
    d_rate = np.zeros_like(v)
    fed = p["fed"] > 0.5
    perf = p["perf"] > 0.5
    fed_on = fed & (t >= 48.0) & (s < p["fed_batch_trigger_glucose_g_l"])
    f_in = np.where(fed_on, (0.015 * v) / 24.0, f_in)
    d_rate = np.where(fed_on, f_in / v, d_rate)
    perf_on = perf & (t >= 24.0)
    f_perf = np.where(perf_on, (p["perfusion_rate_vvd"] * v) / 24.0, 0.0)
    f_in = np.where(perf_on, f_perf, f_in)
    f_out = np.where(perf_on, f_perf, f_out)
    d_rate = np.where(perf_on, f_perf / v, d_rate)
    attachment = np.where(~susp, 0.08 * x_susp * (1.0 - confl), 0.0)
    detachment = np.where(~susp, 0.005 * x_att * confl ** 2.0, 0.0)
    dx_att = np.where(
        susp,
        0.0,
        (mu - kd) * x_att + attachment - detachment,
    )
    dx_susp = np.where(
        susp,
        (mu - kd) * x_susp - ((1.0 - p["perfusion_cell_retention"]) * d_rate * x_susp),
        detachment - attachment - ((1.0 - p["perfusion_cell_retention"]) * d_rate * x_susp),
    )
    qs = np.where(p["y_xs_cells_g"] > 0.0, mu / p["y_xs_cells_g"], 1e-10)
    ds_dt = -(qs * x_total) + d_rate * (p["feed_glucose_g_l"] - s)
    ql = qs * p["y_ls_lactate_g"]
    dl_dt = ql * x_total - d_rate * lac
    qa = qs * p["y_as_ammonia_g"]
    da_dt = qa * x_total - d_rate * amm
    kla_corr = _kla_corr(p)
    do_star_eff = _do_star(p)
    kla_eff = np.maximum(8.0, kla_corr * (deff_now / 2.0e-9))
    otr_internal = kla_eff * (do_star_eff - do_v)
    q_recirc_h = (p["membrane_oxygenator_q_vvd"] * v) / 24.0
    do_mem = p["membrane_oxygenator_do_mg_l"] / 32.0
    otr_membrane = (q_recirc_h / v) * np.maximum(0.0, do_mem - do_v)
    qo2_h = p["cell_specific_our_mol_cell_s"] * 3.6e6
    our = qo2_h * (x_total * 1000.0)
    ddo = otr_internal + otr_membrane - our
    dv = f_in - f_out
    out = np.empty((8 if enable_ph else 7, st.shape[1]), dtype=np.float64)
    out[0], out[1], out[2], out[3], out[4], out[5], out[6] = dx_att, dx_susp, ds_dt, ddo, dl_dt, da_dt, dv
    if enable_ph:
        # acid from lactate production (positive only) plus base feed; pH control state is pump_on
        acid_flux = acid_gain * np.maximum(0.0, ql * x_total)
        # ammonia is a weak base; small neutralisation term
        base_flux = 0.15 * np.maximum(0.0, qa * x_total)
        out[7] = -acid_flux + base_flux + base_gain * pump_on
    return out


def simulate_batch(
    configs: Sequence[Any],
    *,
    duration_hours: float = 120.0,
    dt_h: float = 1.0,
    initial_cell_density_cells_ml: float = 5.0e5,
    initial_glucose_g_l: float = 6.0,
    initial_do_pct: float = 95.0,
    initial_ph: Optional[np.ndarray] = None,
    ph_setpoint: Optional[np.ndarray] = None,
    ph_control_mode: Optional[Sequence[str]] = None,
    ph_deadband: float = 0.02,
    enable_ph: bool = True,
    ph_sigma: float = 0.65,
    acid_gain: float = 7.0,
    base_gain: float = 0.03,
    media_growth_scale: Optional[np.ndarray] = None,
    return_history: bool = False,
    history_stride: int = 1,
    start_time_h: float = 0.0,
    initial_state: Optional[Sequence[Sequence[float]]] = None,
    return_state: bool = False,
) -> List[Dict[str, Any]]:
    """Vectorized batch simulation of the 8-state pH-extended ODE."""
    B = len(configs)
    p = _pack_configs(configs)
    st = np.zeros((8 if enable_ph else 7, B), dtype=np.float64)
    susp = p["susp"] > 0.5
    st[0] = np.where(susp, 0.0, initial_cell_density_cells_ml * 0.80)
    st[1] = np.where(susp, initial_cell_density_cells_ml, initial_cell_density_cells_ml * 0.20)
    gluc0 = np.broadcast_to(np.asarray(initial_glucose_g_l, dtype=np.float64), (B,))
    do0 = np.broadcast_to(np.asarray(initial_do_pct, dtype=np.float64), (B,))
    st[2] = gluc0
    do_init_mmol = (do0 / 100.0) * p["do_star_mmol_l"]
    st[3] = do_init_mmol
    st[4] = 0.1
    st[5] = 0.02
    st[6] = p["working_volume_l"]
    if enable_ph:
        st[7] = np.asarray(initial_ph if initial_ph is not None else np.full(B, 7.2), dtype=np.float64)
    if initial_state is not None:
        ist = np.asarray(initial_state, dtype=np.float64)
        expected_rows = 8 if enable_ph else 7
        if ist.shape != (expected_rows, B):
            raise ValueError(f"initial_state must have shape ({expected_rows}, {B}), got {ist.shape}")
        st = ist.copy()
    sp = np.asarray(ph_setpoint if ph_setpoint is not None else np.full(B, 7.2), dtype=np.float64)
    modes = list(ph_control_mode) if ph_control_mode is not None else ["deadband"] * B
    if media_growth_scale is None:
        media_growth_scale = np.ones(B)
    else:
        media_growth_scale = np.asarray(media_growth_scale, dtype=np.float64)
    pump_on = np.zeros(B, dtype=np.float64)
    pump_hours = np.zeros(B, dtype=np.float64)
    n_steps = int(duration_hours / dt_h)
    n_sub = max(1, int(math.ceil(dt_h / 0.05)))
    sub_dt = dt_h / n_sub
    peak = np.zeros(B)
    hyp = np.zeros(B, dtype=bool)
    min_do = np.full(B, 100.0)
    max_lac = np.zeros(B)
    max_amm = np.zeros(B)
    ph_min = st[7].copy() if enable_ph else np.full(B, 7.2)
    ph_max = st[7].copy() if enable_ph else np.full(B, 7.2)
    hist_t: List[float] = []
    hist: Dict[str, List[np.ndarray]] = {"x": [], "lac": [], "amm": [], "do": [], "ph": [], "gluc": []}
    for step in range(n_steps + 1):
        t_macro = step * dt_h
        x_tot = st[0] + st[1]
        do_pct = np.maximum(0.0, (st[3] / p["do_star_mmol_l"]) * 100.0)
        peak = np.maximum(peak, x_tot)
        hyp |= do_pct < 15.0
        min_do = np.minimum(min_do, do_pct)
        max_lac = np.maximum(max_lac, st[4])
        max_amm = np.maximum(max_amm, st[5])
        if enable_ph:
            ph_min = np.minimum(ph_min, st[7])
            ph_max = np.maximum(ph_max, st[7])
        if return_history and step % history_stride == 0:
            hist_t.append(round(t_macro, 2))
            hist["x"].append(x_tot.copy())
            hist["lac"].append(st[4].copy())
            hist["amm"].append(st[5].copy())
            hist["do"].append(do_pct.copy())
            hist["ph"].append(st[7].copy() if enable_ph else np.full(B, 7.2))
            hist["gluc"].append(st[2].copy())
        if step < n_steps:
            if enable_ph:
                modes_arr = np.asarray(modes, dtype=object)
                deadband_mask = modes_arr == "deadband"
                fixed_mask = modes_arr == "fixed_feed"
                none_mask = modes_arr == "none"
            for sub in range(n_sub):
                if enable_ph:
                    # substep controller update (vectorized): pH stays within setpoint +/- deadband + one substep dose
                    low = st[7] < sp - ph_deadband
                    high = st[7] > sp + ph_deadband
                    pump_on = np.where(deadband_mask, np.where(low, 1.0, np.where(high, 0.0, pump_on)), pump_on)
                    pump_on = np.where(fixed_mask, 1.0, pump_on)
                    pump_on = np.where(none_mask, 0.0, pump_on)
                    pump_hours += pump_on * sub_dt
                t_curr = start_time_h + t_macro + sub * sub_dt
                k1 = _deriv(t_curr, st, p, enable_ph=enable_ph, ph_sigma=ph_sigma, acid_gain=acid_gain,
                            base_gain=base_gain, pump_on=pump_on, media_growth_scale=media_growth_scale)
                k2 = _deriv(t_curr + 0.5 * sub_dt, st + 0.5 * sub_dt * k1, p, enable_ph=enable_ph, ph_sigma=ph_sigma,
                            acid_gain=acid_gain, base_gain=base_gain, pump_on=pump_on, media_growth_scale=media_growth_scale)
                k3 = _deriv(t_curr + 0.5 * sub_dt, st + 0.5 * sub_dt * k2, p, enable_ph=enable_ph, ph_sigma=ph_sigma,
                            acid_gain=acid_gain, base_gain=base_gain, pump_on=pump_on, media_growth_scale=media_growth_scale)
                k4 = _deriv(t_curr + sub_dt, st + sub_dt * k3, p, enable_ph=enable_ph, ph_sigma=ph_sigma,
                            acid_gain=acid_gain, base_gain=base_gain, pump_on=pump_on, media_growth_scale=media_growth_scale)
                st = np.maximum(0.0, st + (sub_dt / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4))
                if enable_ph:
                    st[7] = np.clip(st[7], 4.0, 10.0)
    out: List[Dict[str, Any]] = []
    for i, cfg in enumerate(configs):
        rec: Dict[str, Any] = {
            "domain": cfg.domain,
            "peak_vcd_cells_ml": float(peak[i]),
            "final_vcd_cells_ml": float(st[0, i] + st[1, i]),
            "min_do_pct": float(min_do[i]),
            "final_do_pct": float(max(0.0, (st[3, i] / p["do_star_mmol_l"][i]) * 100.0)),
            "max_lactate_g_l": float(max_lac[i]),
            "max_ammonia_g_l": float(max_amm[i]),
            "final_lactate_g_l": float(st[4, i]),
            "final_ammonia_g_l": float(st[5, i]),
            "final_glucose_g_l": float(st[2, i]),
            "hypoxia_observed": bool(hyp[i]),
            "ph_min": float(ph_min[i]),
            "ph_max": float(ph_max[i]),
            "final_ph": float(st[7, i]) if enable_ph else 7.2,
            "base_pump_hours": float(pump_hours[i]),
        }
        if return_state:
            rec["final_state"] = [float(v) for v in st[:, i]]
        if return_history:
            rec["history"] = {
                "time_points_h": hist_t,
                "biomass_cells_ml": [float(x[i]) for x in hist["x"]],
                "lactate_g_l": [float(x[i]) for x in hist["lac"]],
                "ammonia_g_l": [float(x[i]) for x in hist["amm"]],
                "dissolved_oxygen_pct": [float(x[i]) for x in hist["do"]],
                "ph": [float(x[i]) for x in hist["ph"]],
                "glucose_g_l": [float(x[i]) for x in hist["gluc"]],
            }
        out.append(rec)
    return out


def simulated_control_scenarios(duration_hours: float = 120.0, dt_h: float = 1.0) -> Dict[str, Any]:
    """Deterministic pH-control scenarios for feature 1 validation."""
    base = copy.deepcopy(bdt.DOMAIN_DEFAULT_CONFIGS["cultivated_meat"])
    specs = [
        ("no_control", 7.2, "none", 7.2),
        ("deadband_7.2", 7.2, "deadband", 7.2),
        ("deadband_6.8", 6.8, "deadband", 6.8),
        ("deadband_7.6", 7.6, "deadband", 7.6),
        ("fixed_feed_fault", 7.2, "fixed_feed", 7.2),
        ("base_extension_off", 7.2, "none", 7.2),
    ]
    configs = [copy.deepcopy(base) for _ in specs]
    res_ph = simulate_batch(
        configs,
        duration_hours=duration_hours,
        dt_h=dt_h,
        initial_ph=np.asarray([s[1] for s in specs]),
        ph_setpoint=np.asarray([s[3] for s in specs]),
        ph_control_mode=[s[2] for s in specs],
        enable_ph=True,
        return_history=False,
    )
    res_base = simulate_batch(
        [copy.deepcopy(base)],
        duration_hours=duration_hours,
        dt_h=dt_h,
        enable_ph=False,
        return_history=False,
    )[0]
    out = {}
    for (name, init_ph, mode, sp), rec in zip(specs, res_ph):
        out[name] = {
            "initial_ph": init_ph,
            "control_mode": mode,
            "setpoint": sp,
            **rec,
        }
    out["base_extension_off"] = {**out["base_extension_off"], "reference_base": res_base}
    return {
        "duration_hours": duration_hours,
        "dt_h": dt_h,
        "ph_model": {
            "states": 8,
            "acid_gain_per_g_l": 7.0,
            "base_gain_ph_per_h": 0.03,
            "ph_sigma": 0.65,
            "deadband": 0.02,
            "controller_update": "vectorized substep update (0.05 h max substep); pump_on hysteresis deadband setpoint +/-0.02",
            "pump_flow_l_h_assumption": 0.004,
        },
        "scenarios": out,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(simulated_control_scenarios(), indent=2))
