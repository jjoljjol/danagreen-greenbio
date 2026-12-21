#!/usr/bin/env python3
"""Feature 2: AI prediction surrogate V1.0.

Predicts 120h-harvest yields (final/peak VCD), metabolites (lactate, ammonia)
and media cost from process + media composition features. Trains on pH-extended
CPU twin rows, GPU HIP base twin rows and cited serum-free media evidence rows.
Saves a pickled model and metrics JSON. Also exposes load_model/predict_rows
for the autonomous agent loop.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np

BASE = Path(__file__).resolve().parents[1]
RESULTS = BASE / "results"
DATA_PATH = RESULTS / "datasets" / "surrogate_dataset.json"
MODEL_DIR = RESULTS / "surrogate"
MODEL_PATH = MODEL_DIR / "surrogate_v1.pkl"
METRICS_PATH = MODEL_DIR / "surrogate_v1_metrics.json"

FEATURES = [
    "ph_setpoint",
    "ph_control_on",
    "temperature_c",
    "initial_do_pct",
    "initial_glucose_g_l",
    "perfusion_rate_vvd",
    "power_density_w_m3",
    "scaffold_loading_g_l",
    "media_growth_factor_pct",
    "media_amino_acid_pct",
    "media_vitamin_pct",
    "media_hydrolysate_pct",
    "media_doubling_time_h",
    "duration_h",
]
TARGETS = [
    "final_vcd_cells_ml",
    "peak_vcd_cells_ml",
    "final_lactate_g_l",
    "final_ammonia_g_l",
    "media_cost_usd_l",
    "media_cost_per_1e9_cells_usd",
]
LOG_TARGETS = {"final_vcd_cells_ml", "peak_vcd_cells_ml", "media_cost_per_1e9_cells_usd"}
EVIDENCE_HOLDOUT = "beefy_r_stout"


def _fit_models(X: np.ndarray, y: Dict[str, np.ndarray]) -> Dict[str, Any]:
    from sklearn.ensemble import HistGradientBoostingRegressor

    models: Dict[str, Any] = {}
    for t in TARGETS:
        target = np.log10(np.maximum(y[t], 1e-12)) if t in LOG_TARGETS else y[t]
        m = HistGradientBoostingRegressor(
            max_iter=300,
            learning_rate=0.06,
            max_depth=8,
            min_samples_leaf=10,
            l2_regularization=0.1,
            early_stopping=False,
            random_state=42,
        )
        m.fit(X, target)
        models[t] = m
    return models


def _predict_models(models: Dict[str, Any], X: np.ndarray) -> Dict[str, np.ndarray]:
    out: Dict[str, np.ndarray] = {}
    for t in TARGETS:
        p = models[t].predict(X)
        out[t] = 10.0 ** p if t in LOG_TARGETS else p
    return out


def _metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    from sklearn.metrics import mean_absolute_error, r2_score

    mask = np.isfinite(y_true) & np.isfinite(y_pred)
    yt, yp = y_true[mask], y_pred[mask]
    r2 = float(r2_score(yt, yp)) if len(yt) > 1 else float("nan")
    mae = float(mean_absolute_error(yt, yp)) if len(yt) else float("nan")
    pos = yt > 1e-9
    mape = float(np.mean(np.abs((yp[pos] - yt[pos]) / yt[pos])) * 100.0) if pos.any() else float("nan")
    return {"r2": round(r2, 6), "mae": round(mae, 6), "mape_pct": round(mape, 4), "n": int(len(yt))}


def train_and_save() -> Dict[str, Any]:
    from sklearn.model_selection import train_test_split

    RESULTS.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    ds = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    rows: List[Dict[str, Any]] = ds["rows"]
    sim_rows = [r for r in rows if r["source"] in ("ph_extended_twin", "gpu_base_twin")]
    ev_rows = [r for r in rows if r["source"] == "evidence_formulation"]
    ev_train = [r for r in ev_rows if r.get("evidence_formulation") != EVIDENCE_HOLDOUT]
    ev_test = [r for r in ev_rows if r.get("evidence_formulation") == EVIDENCE_HOLDOUT]
    train_sim, test_sim = train_test_split(sim_rows, test_size=0.2, random_state=42, shuffle=True)
    train_rows = list(train_sim) + ev_train
    test_rows = list(test_sim) + ev_test

    def mat(rs: Sequence[Dict[str, Any]]) -> np.ndarray:
        return np.asarray([[float(r[f]) for f in FEATURES] for r in rs], dtype=np.float64)

    X_train = mat(train_rows)
    X_test = mat(test_rows)
    y_train = {t: np.asarray([float(r[t]) for r in train_rows], dtype=np.float64) for t in TARGETS}
    y_test = {t: np.asarray([float(r[t]) for r in test_rows], dtype=np.float64) for t in TARGETS}
    models = _fit_models(X_train, y_train)
    pred_test = _predict_models(models, X_test)

    def eval_subset(rows_sub: List[Dict[str, Any]], label: str) -> Dict[str, Any]:
        if not rows_sub:
            return {"n": 0}
        Xs = mat(rows_sub)
        ps = _predict_models(models, Xs)
        out: Dict[str, Any] = {"n": len(rows_sub), "targets": {}}
        for t in TARGETS:
            yt = np.asarray([float(r[t]) for r in rows_sub], dtype=np.float64)
            out["targets"][t] = _metrics(yt, ps[t])
        if any(r["source"] == "evidence_formulation" for r in rows_sub):
            out["rows"] = [
                {
                    "formulation": r.get("evidence_formulation"),
                    "targets": {
                        t: {"actual": float(r[t]), "predicted": float(ps[t][i])}
                        for t in TARGETS
                    },
                }
                for i, r in enumerate(rows_sub) if r["source"] == "evidence_formulation"
            ]
        return out

    metrics = {
        "script": "surrogate_v1.py",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_path": str(DATA_PATH.relative_to(BASE)),
        "dataset_sha256": hashlib.sha256(DATA_PATH.read_bytes()).hexdigest(),
        "features": FEATURES,
        "targets": TARGETS,
        "log_transformed_targets": sorted(LOG_TARGETS),
        "model": {
            "type": "sklearn.ensemble.HistGradientBoostingRegressor",
            "params": {
                "max_iter": 300,
                "learning_rate": 0.06,
                "max_depth": 8,
                "min_samples_leaf": 10,
                "l2_regularization": 0.1,
                "early_stopping": False,
                "random_state": 42,
            },
            "one_model_per_target": True,
        },
        "split": {
            "train_total": len(train_rows),
            "test_total": len(test_rows),
            "train_simulation": len(train_sim),
            "test_simulation": len(test_sim),
            "train_evidence": [r.get("evidence_formulation") for r in ev_train],
            "test_evidence": [r.get("evidence_formulation") for r in ev_test],
            "random_state": 42,
            "test_size": 0.2,
        },
        "metrics": {
            "simulation_test": eval_subset(test_sim, "simulation_test"),
            "evidence_holdout": eval_subset(ev_test, "evidence_holdout"),
            "combined_test": eval_subset(test_rows, "combined_test"),
        },
        "training_sec": 0.0,
        "model_path": str(MODEL_PATH.relative_to(BASE)),
    }
    metrics["training_sec"] = round(time.perf_counter() - t0, 4)
    payload = {
        "version": "V1.0",
        "features": FEATURES,
        "targets": TARGETS,
        "log_targets": sorted(LOG_TARGETS),
        "models": models,
        "targets_in_use": [t for t in TARGETS],
    }
    with MODEL_PATH.open("wb") as f:
        pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
    metrics["model_sha256"] = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    METRICS_PATH.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return metrics


def load_model(path: Path | None = None) -> Dict[str, Any]:
    p = path or MODEL_PATH
    with p.open("rb") as f:
        return pickle.load(f)


def predict_rows(rows: Sequence[Dict[str, Any]], model_bundle: Dict[str, Any] | None = None) -> List[Dict[str, float]]:
    bundle = model_bundle or load_model()
    feats = bundle["features"]
    X = np.asarray([[float(r[f]) for f in feats] for r in rows], dtype=np.float64)
    preds = _predict_models(bundle["models"], X)
    out: List[Dict[str, float]] = []
    for i in range(len(rows)):
        rec = {t: float(preds[t][i]) for t in TARGETS}
        # 50L pilot-linked derived fields (75 L cumulative medium by twin convention)
        rec["media_cost_per_batch_50l_usd"] = rec["media_cost_usd_l"] * 75.0
        out.append(rec)
    return out


def main() -> int:
    m = train_and_save()
    print(json.dumps({
        "train_total": m["split"]["train_total"],
        "test_total": m["split"]["test_total"],
        "simulation_test": m["metrics"]["simulation_test"]["targets"],
        "evidence_holdout": m["metrics"]["evidence_holdout"]["targets"],
        "training_sec": m["training_sec"],
        "model_sha256": m["model_sha256"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
