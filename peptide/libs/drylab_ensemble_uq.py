"""
drylab_ensemble_uq.py — 펩타이드 기능예측 BMA 앙상블 + UQ 코어 (Phase 1 이식)

계약 단일 진실 소스: control/proposals/PROPOSAL-PEPTIDE-DIGITAL-TWIN-20261009.md §5
F6 정합 개정 (2026-10-09 Phase 1 골든 3차 개정): SAS 원본 구현(scratch/sas_original/ensemble/)에 정합,
  버그(캘리브레이션 전 raw pLDDT 78.0이 mean_self_conf에 포함되어 reliability=1.00으로 위장)만 수정.

채용 모듈:
  - Calibrator(CONFIDENCE_SPEC + 로짓 온도 스케일링 + floor_cap + None→0.5) [원본 calibration.py]
  - inject_structure_prior: None-fill 교체 (struct_conf None이면 그대로 반환, 블렌딩 폐기) [원본 fusion.py]
  - EnsembleUQ: calibrator 기반 softmax 가중치, epistemic+aleatoric 분해, reliability [0,1] clamp,
    d=√epistemic/disagreement_scale, n_factor=min(1,n_real/3), mean_self_conf=calibrated 평균 [원본 uq_core.py]
  - ModelOutput/FusedResult dataclass [원본 schemas.py]

F6 새 골든 (SAS 데모 입력 그대로): weights={0.2752,0.2398,0.2245,0.2605},
  μ=0.5227, σ²_E=0.005952, σ²_A=0.001437, CI90=[0.38127,0.66407], reliability=0.8776 (버그 수정값),
  conformal [0.463,0.583]/분위수 0.060 (ConformalRegressor 홀드아웃 캘리브레이션).

계약 준수:
- 표준라이브러리 + numpy만 (가속 라이브러리 금지 — libs 표준라이브러리 전용 관례)
- worker_origin simulated 채널: calibrator 후 softmax(c/tau), n_factor는 real만 카운트
- 결측 채널: ModelOutput 미생성 (null 금지) → FusedResult.warnings에 기록
- inject_structure_prior: 소스별 검증 범위 분리 필수 (pLDDT 0~100, logprob계 0~1)
- reliability=1.00은 원본 버그(캘리브레이션 전 raw pLDDT 포함)로 판명 — F6에서 0.8776으로 수정.

공개 API (Stage 4c 감사 대상 심볼 — 이름 정확히 준수):
  to_model_outputs(worker_results) -> list[ModelOutput]
  inject_structure_prior(outputs, raw_value, source, target_tasks) -> list[ModelOutput]
  fuse_all(outputs, **kwargs) -> dict[str, FusedResult]
  conformal_interval(scores, coverage=0.90) -> tuple[float, float]
  calibrate_temperature(confidences, correctness) -> float
"""

from __future__ import annotations

import math
import json
import sys
from dataclasses import dataclass, field
from typing import Any, Literal, Optional

import numpy as np


# ===========================================================================
# Calibrator (원본 calibration.py 정합 — F6 채용)
# ===========================================================================

CONFIDENCE_SPEC = {
    "plddt":      {"direction": +1, "scale": 100.0, "floor": 0.0, "ceil": 1.0},
    "pae":        {"direction": -1, "scale": 31.75, "floor": 0.0, "ceil": 1.0},
    "evidential": {"direction": +1, "scale": 1.0,  "floor": 0.0, "ceil": 1.0},
    "runtime":    {"direction": +1, "scale": 1.0,  "floor": 0.0, "ceil": 1.0},
    "none":       {"direction": +1, "scale": 1.0,  "floor": 0.0, "ceil": 1.0},
}


@dataclass
class Calibrator:
    """모델별 신뢰도 캘리브레이션. F6 정합 채용."""
    temperatures: dict[str, float] = field(default_factory=dict)
    floor_cap: tuple[float, float] = (0.02, 0.98)

    def normalize_confidence(self, raw: float, source: str) -> float:
        spec = CONFIDENCE_SPEC.get(source, CONFIDENCE_SPEC["none"])
        c = raw / spec["scale"]
        c = min(max(c, spec["floor"]), spec["ceil"])
        if spec["direction"] == -1:
            c = 1.0 - c
        return c

    def apply_temperature(self, conf: float, model_name: str) -> float:
        T = self.temperatures.get(model_name, 1.0)
        if T <= 0:
            raise ValueError(f"Temperature must be > 0, got {T} for {model_name}")
        eps = 1e-6
        conf = min(max(conf, eps), 1 - eps)
        logit = math.log(conf / (1 - conf))
        scaled = logit / T
        out = 1.0 / (1.0 + math.exp(-scaled))
        lo, hi = self.floor_cap
        return min(max(out, lo), hi)

    def calibrate(self, raw_conf: Optional[float], source: str, model_name: str) -> float:
        if raw_conf is None or source == "none":
            return 0.5
        c = self.normalize_confidence(raw_conf, source)
        return self.apply_temperature(c, model_name)

    @staticmethod
    def fit_temperature(
        confidences: list[float],
        correctness: list[bool],
        grid: list[float] | None = None,
    ) -> float:
        if len(confidences) != len(correctness) or not confidences:
            raise ValueError("confidences/correctness must be non-empty and same length")
        grid = grid or [0.25 * i for i in range(1, 41)]
        best_T, best_nll = 1.0, float("inf")
        eps = 1e-6
        for T in grid:
            nll = 0.0
            for c, y in zip(confidences, correctness):
                c = min(max(c, eps), 1 - eps)
                logit = math.log(c / (1 - c)) / T
                p = 1.0 / (1.0 + math.exp(-logit))
                p = min(max(p, eps), 1 - eps)
                nll -= (math.log(p) if y else math.log(1 - p))
            nll /= len(confidences)
            if nll < best_nll:
                best_nll, best_T = nll, T
        return best_T


# ===========================================================================
# Schema (원본 schemas.py 정합 — F6 채용)
# ===========================================================================

EstimateType = Literal["scalar", "probability", "distribution", "embedding", "categorical"]


@dataclass
class ModelOutput:
    """단일 모델의 단일 task 출력. F6 정합 + F7 worker_origin 채용.

    contract §3 출력 계약: 워커 응답은 worker/origin/candidate_id/tasks 포함.
    to_model_outputs가 이를 ModelOutput 리스트로 표준화.
    """
    model_name: str
    task: str
    estimate_type: EstimateType
    value: Optional[float] = None
    mean: Optional[float] = None
    std: Optional[float] = None
    probs: Optional[dict[str, float]] = None
    self_confidence: Optional[float] = None
    confidence_source: str = "none"
    embedding: Optional[list[float]] = None
    meta: dict[str, Any] = field(default_factory=dict)
    # F7: contract §3 worker_origin (real|simulated) — simulated는 융합 가중 0.5배
    worker_origin: Optional[str] = None
    worker: Optional[str] = None
    candidate_id: Optional[str] = None
    # F24: 학습 도메인 외 플래그 — 워커 meta.out_of_domain에서 전파.
    # 모든 소스가 OOD인 태스크는 MPO 목표에서 제외된다 (OOD 저격 방지).
    out_of_domain: bool = False

    def __post_init__(self):
        if self.self_confidence is not None:
            prob_like = self.confidence_source in ("evidential", "runtime", "none")
            if prob_like and not (0.0 <= self.self_confidence <= 1.0):
                raise ValueError(
                    f"self_confidence for source '{self.confidence_source}' "
                    f"must be in [0,1], got {self.self_confidence}"
                )
            if self.self_confidence < 0:
                raise ValueError(
                    f"self_confidence must be >= 0, got {self.self_confidence}"
                )


@dataclass
class FusedResult:
    """BMA 융합 결과. F6 정합 + F7 contract §2 필드.

    contract §2 필수 필드: task_id, estimate, ci90, epistemic_var, aleatoric_var,
      reliability_score, model_weights, missing_channels, skipped_reason,
      simulated_channels, provisional(bool), summary().
    F6 backward compat: 기존 필드명(task/n_models/point_estimate/...
      /per_model_weights/disagreement/warnings)도 property alias로 유지.
    """
    # contract §2 필드 (정본)
    task_id: str
    estimate: float
    ci90: tuple[float, float]
    epistemic_var: float
    aleatoric_var: float
    reliability_score: float
    model_weights: dict[str, float]
    missing_channels: list[str] = field(default_factory=list)
    skipped_reason: dict[str, str] = field(default_factory=dict)
    simulated_channels: list[str] = field(default_factory=list)
    provisional: bool = False
    # F24: 학습 도메인 외 채널 목록 — MPO 목표 제외 판단 근거
    ood_channels: list[str] = field(default_factory=list)
    # F6 backward compat 필드 (property alias로 노출)
    _task: str = field(default="", repr=False)
    _n_models: int = 0
    _point_estimate: float = 0.0
    _credible_interval: tuple[float, float] = (0.0, 0.0)
    _epistemic_uncertainty: float = 0.0
    _aleatoric_uncertainty: float = 0.0
    _per_model_weights: dict[str, float] = field(default_factory=dict, repr=False)
    _disagreement: float = 0.0
    _warnings: list[str] = field(default_factory=list, repr=False)

    def __post_init__(self):
        # contract §2 ↔ F6 alias 동기화 (F6 테스트 호환)
        self._task = self.task_id
        self._point_estimate = self.estimate
        self._credible_interval = self.ci90
        self._epistemic_uncertainty = self.epistemic_var
        self._aleatoric_uncertainty = self.aleatoric_var
        self._per_model_weights = self.model_weights

    # contract §2 → F6 alias properties (backward compat)
    @property
    def task(self) -> str:
        return self._task

    @task.setter
    def task(self, v: str) -> None:
        self._task = v

    @property
    def n_models(self) -> int:
        return self._n_models

    @n_models.setter
    def n_models(self, v: int) -> None:
        self._n_models = v

    @property
    def point_estimate(self) -> float:
        return self._point_estimate

    @point_estimate.setter
    def point_estimate(self, v: float) -> None:
        self._point_estimate = v

    @property
    def credible_interval(self) -> tuple[float, float]:
        return self._credible_interval

    @credible_interval.setter
    def credible_interval(self, v: tuple[float, float]) -> None:
        self._credible_interval = v

    @property
    def epistemic_uncertainty(self) -> float:
        return self._epistemic_uncertainty

    @epistemic_uncertainty.setter
    def epistemic_uncertainty(self, v: float) -> None:
        self._epistemic_uncertainty = v

    @property
    def aleatoric_uncertainty(self) -> float:
        return self._aleatoric_uncertainty

    @aleatoric_uncertainty.setter
    def aleatoric_uncertainty(self, v: float) -> None:
        self._aleatoric_uncertainty = v

    @property
    def per_model_weights(self) -> dict[str, float]:
        return self._per_model_weights

    @per_model_weights.setter
    def per_model_weights(self, v: dict[str, float]) -> None:
        self._per_model_weights = v

    @property
    def disagreement(self) -> float:
        return self._disagreement

    @disagreement.setter
    def disagreement(self, v: float) -> None:
        self._disagreement = v

    @property
    def warnings(self) -> list[str]:
        return self._warnings

    @warnings.setter
    def warnings(self, v: list[str]) -> None:
        self._warnings = v

    def summary(self) -> str:
        lo, hi = self.ci90
        return (
            f"[{self.task_id}] n={self.n_models} | "
            f"estimate={self.estimate:.3f} "
            f"(90% CI {lo:.3f}~{hi:.3f}) | "
            f"reliability={self.reliability_score:.2f} | "
            f"epistemic={self.epistemic_var:.3f} "
            f"aleatoric={self.aleatoric_var:.3f}"
        )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "estimate": self.estimate,
            "ci90": list(self.ci90),
            "epistemic_var": self.epistemic_var,
            "aleatoric_var": self.aleatoric_var,
            "reliability_score": self.reliability_score,
            "model_weights": self.model_weights,
            "missing_channels": self.missing_channels,
            "skipped_reason": self.skipped_reason,
            "simulated_channels": self.simulated_channels,
            "ood_channels": self.ood_channels,
            "provisional": self.provisional,
            # F6 backward compat
            "task": self.task,
            "n_models": self.n_models,
            "point_estimate": self.point_estimate,
            "credible_interval": list(self.credible_interval),
            "epistemic_uncertainty": self.epistemic_uncertainty,
            "aleatoric_uncertainty": self.aleatoric_uncertainty,
            "per_model_weights": self.per_model_weights,
            "disagreement": self.disagreement,
            "warnings": self.warnings,
        }


# ===========================================================================
# Fusion (원본 fusion.py 정합 — F6 채용, None-fill 교체)
# ===========================================================================

def structure_confidence_from_prediction(
    model_name: str,
    mean_plddt: Optional[float] = None,
    mean_pae: Optional[float] = None,
) -> tuple[Optional[float], str]:
    if mean_plddt is not None:
        return mean_plddt, "plddt"
    if mean_pae is not None:
        return mean_pae, "pae"
    return None, "none"


# 소스별 검증 범위 (SAS 결함 재현 방지: pLDDT 0~100을 [0,1]로 오인 차단)
_SOURCE_RANGES: dict[str, tuple[float, float]] = {
    "plddt": (0.0, 100.0),
    "pae": (0.0, 31.75),
    "evidential": (0.0, 1.0),
    "none": (0.0, 1.0),
}


def _check_source_range(source: str, value: float) -> None:
    lo, hi = _SOURCE_RANGES.get(source, (0.0, 1.0))
    if not (lo <= value <= hi):
        raise ValueError(
            f"inject_structure_prior: {source} value {value} outside "
            f"verified range [{lo}, {hi}]"
        )


def inject_structure_prior(
    outputs: list[ModelOutput],
    struct_conf: Optional[float],
    struct_source: str,
    target_tasks: set[str] | None = None,
) -> list[ModelOutput]:
    """구조-의존 task에 구조 신뢰도를 prior로 주입 (None-fill 교체 — 블렌딩 폐기).

    struct_conf가 None이면 outputs 그대로 반환 (원본 fusion.py 정합).
    target_tasks 내 self_confidence가 None인 출력에만 struct_conf를 주입.
    """
    if struct_conf is None:
        return outputs
    _check_source_range(struct_source, struct_conf)
    if target_tasks is None:
        target_tasks = set()
    out = []
    for o in outputs:
        if o.task in target_tasks and o.self_confidence is None:
            o = ModelOutput(
                model_name=o.model_name,
                task=o.task,
                estimate_type=o.estimate_type,
                value=o.value,
                mean=o.mean,
                std=o.std,
                probs=o.probs,
                self_confidence=struct_conf,
                confidence_source=struct_source,
                embedding=o.embedding,
                meta=dict(o.meta, confidence_injected_from="structure_prediction"),
            )
        out.append(o)
    return out


def to_model_outputs(worker_results: dict) -> list[ModelOutput]:
    """워커 결과 dict를 ModelOutput 리스트로 변환 (원본 fusion.py 정합 + F7 harness 형식).

    입력 contract §3 (harness 반환 형식):
      {key: {worker, candidate_id, worker_origin(real|simulated),
             tasks: {task_id: {value/mean/std/probs/self_confidence/...
                               estimate_type}}, meta}}
    또는 원본 단일 task 형식:
      {key: {model, task, estimate_type, value, ...}}

    tasks dict가 있으면 task별로 분할(ModelOutput 각 1개), 없으면 단일 task.
    worker_origin은 ModelOutput에 보존 → fuse_task에서 simulated 0.5배 처리.
    """
    out: list[ModelOutput] = []
    for key, r in worker_results.items():
        if not isinstance(r, dict):
            continue
        worker_name = r.get("model", r.get("worker", key))
        origin = r.get("worker_origin", "real")
        if origin not in ("real", "simulated"):
            origin = "real"
        candidate_id = r.get("candidate_id", "")
        meta = r.get("meta", {})

        # F7: harness 계약 §3 형식 — tasks dict (다중 태스크)
        tasks = r.get("tasks")
        if isinstance(tasks, dict) and tasks:
            worker_ood = bool(meta.get("out_of_domain", False))
            for task_id, t in tasks.items():
                if not isinstance(t, dict):
                    continue
                etype = t.get("estimate_type")
                if etype is None:
                    if "embedding" in t:
                        etype = "embedding"
                    elif "probs" in t:
                        etype = "categorical"
                    elif "mean" in t and "std" in t:
                        etype = "distribution"
                    elif "prob" in t:
                        etype = "probability"
                    else:
                        etype = "scalar"
                value = t.get("value", t.get("prob"))
                # 방어: scalar로 분류됐지만 value가 시퀀스(list)면 embedding으로 재분류
                # (F13: 워커가 value에 임베딩 벡터를 실어 융합 곱셈에서 크래시하는 사례)
                if etype == "scalar" and isinstance(value, (list, tuple)):
                    etype = "embedding"
                    t = {**t, "embedding": t.get("embedding", list(value))}
                    value = None
                self_conf = t.get("self_confidence", t.get("self_conf"))
                out.append(
                    ModelOutput(
                        model_name=worker_name,
                        task=task_id,
                        estimate_type=etype,
                        value=value,
                        mean=t.get("mean"),
                        std=t.get("std"),
                        probs=t.get("probs"),
                        self_confidence=self_conf,
                        confidence_source=t.get("confidence_source")
                        or ("self_reported" if self_conf is not None else "none"),
                        embedding=t.get("embedding"),
                        meta=dict(meta, task_specific=t),
                        worker_origin=origin,
                        worker=worker_name,
                        candidate_id=candidate_id,
                        out_of_domain=worker_ood,
                    )
                )
            continue

        # 원본 단일 task 형식 (fusion.py 정합)
        if "task" not in r:
            continue
        etype = r.get("estimate_type")
        if etype is None:
            if "embedding" in r:
                etype = "embedding"
            elif "probs" in r:
                etype = "categorical"
            elif "mean" in r and "std" in r:
                etype = "distribution"
            elif "prob" in r:
                etype = "probability"
            else:
                etype = "scalar"
        out.append(
            ModelOutput(
                model_name=worker_name,
                task=r["task"],
                estimate_type=etype,
                value=r.get("value", r.get("prob")),
                mean=r.get("mean"),
                std=r.get("std"),
                probs=r.get("probs"),
                self_confidence=r.get("self_confidence"),
                confidence_source=r.get("confidence_source", "none"),
                embedding=r.get("embedding"),
                meta=meta,
                worker_origin=origin,
                worker=worker_name,
                candidate_id=candidate_id,
            )
        )
    return out


# ===========================================================================
# ConformalRegressor (원본 conformal.py 정합 — 계약 conformal_interval 지원)
# ===========================================================================

class ConformalRegressor:
    """비적합도 분위수 기반 conformal 구간. 원본 conformal.py 정합."""

    def __init__(self, alpha: float = 0.10):
        self.alpha = alpha
        self._quantile: Optional[float] = None
        self._calib_scores: list[float] = []

    def calibrate(self, preds: list[float], truths: list[float]) -> None:
        if len(preds) != len(truths) or not preds:
            raise ValueError("preds/truths must be non-empty and same length")
        nc = [abs(p - t) for p, t in zip(preds, truths)]
        self._calib_scores = nc
        n = len(nc)
        qrank = int(math.ceil((n + 1) * (1.0 - self.alpha)))
        qrank = max(1, min(qrank, n))
        self._quantile = float(sorted(nc)[qrank - 1])

    def quantile(self) -> float:
        if self._quantile is None:
            return 0.0
        return self._quantile

    def interval(self, point_estimate: float) -> tuple[float, float]:
        q = self.quantile()
        return (point_estimate - q, point_estimate + q)


def conformal_interval(
    scores: list[float] | np.ndarray,
    coverage: float = 0.90,
) -> tuple[float, float]:
    """비적합도(|x - mu|)의 분위수로 conformal 구간 산출 (계약 공식).

    q = 비적합도의 ⌈(n+1)(1−α)⌉/n 분위수
    구간 = [mu − q, mu + q]
    """
    scores = np.asarray(scores, dtype=np.float64)
    if scores.size == 0:
        return (0.0, 0.0)
    mu = float(np.mean(scores))
    nonconformity = np.abs(scores - mu)
    n = scores.size
    alpha = 1.0 - coverage
    qrank = int(math.ceil((n + 1) * (1.0 - alpha)))
    qrank = max(1, min(qrank, n))
    sorted_nc = np.sort(nonconformity)
    q = float(sorted_nc[qrank - 1])
    return (mu - q, mu + q)


# ===========================================================================
# EnsembleUQ 코어 (원본 uq_core.py 정합 — F6 버그 수정: mean_self_conf calibrated)
# ===========================================================================

def _effective_estimate(o: ModelOutput) -> tuple[Optional[float], Optional[float]]:
    if o.estimate_type in ("scalar", "probability"):
        if o.value is None:
            return None, None
        # F35: 샘플링 분산 명시 채널(Boltz 단일샘플 σ=0.08) — aleatoric 가중 합산용.
        # 전용 키 sampling_sigma만 사용(범용 sigma=1-conf와 의미 분리).
        samp_sd = (o.meta or {}).get("task_specific", {}).get("sampling_sigma")
        if isinstance(samp_sd, (int, float)) and samp_sd > 0:
            return o.value, float(samp_sd)
        return o.value, None
    if o.estimate_type == "distribution":
        return o.mean, o.std
    return None, None


class EnsembleUQ:
    """BMA 앙상블 UQ 엔진. 원본 uq_core.py 정합 + F6 버그 수정."""

    def __init__(
        self,
        calibrator: Optional[Calibrator] = None,
        temperature_tau: float = 1.0,
        min_models: int = 2,
        disagreement_scale: float = 1.0,
        simulated_weight_factor: float = 0.5,
    ):
        self.cal = calibrator or Calibrator()
        self.tau = temperature_tau
        self.min_models = min_models
        self.disagreement_scale = disagreement_scale
        # F7: contract §2 — simulated 채널 calibrated conf 0.5배
        self._simulated_weight_factor = simulated_weight_factor

    def _weights(
        self,
        outputs: list[ModelOutput],
        simulated_factor: float = 0.5,
    ) -> dict[str, float]:
        """캘리브레이션 후 softmax 가중치. F7: simulated는 0.5배."""
        raw = []
        for o in outputs:
            c = self.cal.calibrate(o.self_confidence, o.confidence_source, o.model_name)
            # F7: worker_origin=="simulated" → calibrated conf 0.5배 후 softmax
            if getattr(o, "worker_origin", "real") == "simulated":
                c *= simulated_factor
            raw.append(c)
        m = max(raw)
        exps = [math.exp((r - m) / self.tau) for r in raw]
        s = sum(exps)
        return {o.model_name: e / s for o, e in zip(outputs, exps)}

    def _mean_self_conf(self, numeric: list) -> float:
        # F6 버그 수정: 캘리브레이션된 신뢰도 기준으로 평균 (원본 버그: raw 신뢰도로 평균)
        cs = [self.cal.calibrate(o.self_confidence, o.confidence_source, o.model_name)
              for o, _, _ in numeric if o.self_confidence is not None]
        return sum(cs) / len(cs) if cs else 0.5

    def _reliability(
        self,
        n: int,
        disagreement: float,
        mean_self_conf: float,
        n_real: int | None = None,
    ) -> float:
        """종합 신뢰도 (심볼 원장 F-08: rel=clip(coef_n·n_factor+coef_d·exp(-d)+coef_s·s_cal_bar)).
        F7: n_factor는 real만 카운트(n_real 지정 시) — F-07. d=F-06, s_cal_bar=F-01 산출물."""
        if n_real is not None and n_real >= 0:
            n_factor = min(1.0, n_real / 3.0)
        else:
            n_factor = min(1.0, n / 3.0)
        d = disagreement / max(self.disagreement_scale, 1e-9)
        d_factor = math.exp(-d)
        score = 0.4 * n_factor + 0.35 * d_factor + 0.25 * mean_self_conf
        return max(0.0, min(1.0, score))

    def fuse_task(self, outputs: list[ModelOutput]) -> FusedResult:
        warnings: list[str] = []
        numeric: list[tuple[ModelOutput, float, Optional[float]]] = []
        missing: list[str] = []
        skipped: dict[str, str] = {}
        simulated_channels: list[str] = []
        ood_channels: list[str] = []

        for o in outputs:
            v, sd = _effective_estimate(o)
            if v is not None:
                numeric.append((o, v, sd))
                if o.worker_origin == "simulated":
                    simulated_channels.append(o.model_name)
                if o.out_of_domain:
                    ood_channels.append(o.model_name)
            else:
                # 결측 채널: ModelOutput은 생성되었으나 수치 추정 없음 → contract §3
                missing.append(o.model_name)
                skipped[o.model_name] = "no_numeric_estimate"

        if len(numeric) < self.min_models:
            warnings.append(
                f"수치 예측 모델이 {len(numeric)}개뿐 — 교차모델 불일치 추정 신뢰도 낮음"
            )

        # F7: simulated 채널은 calibrated self_conf에 0.5배 후 softmax
        weights = self._weights(
            [o for o, _, _ in numeric],
            simulated_factor=self._simulated_weight_factor,
        ) if numeric else {}

        mu = 0.0
        for o, v, _ in numeric:
            mu += weights.get(o.model_name, 0.0) * v

        epi = 0.0
        alea = 0.0
        for o, v, sd in numeric:
            w = weights.get(o.model_name, 0.0)
            epi += w * (v - mu) ** 2
            if sd is not None:
                alea += w * (sd ** 2)

        total_std = math.sqrt(epi + alea)
        z90 = 1.645
        ci = (mu - z90 * total_std, mu + z90 * total_std)

        disagreement = math.sqrt(epi)
        # F7: n_factor는 real만 카운트
        real_count = sum(
            1 for o, _, _ in numeric
            if getattr(o, "worker_origin", "real") != "simulated"
        )
        reliability = self._reliability(
            n=len(numeric),
            disagreement=disagreement,
            mean_self_conf=self._mean_self_conf(numeric),
            n_real=real_count,
        )

        if disagreement > 0.25 * (abs(mu) + 1e-9) and len(numeric) >= 2:
            warnings.append(
                f"모델 간 불일치가 상대적으로 큼 (disagreement={disagreement:.3f}, "
                f"mean={mu:.3f}) — 개별 모델 재검토 권장"
            )
        if not any(o.self_confidence is not None for o, _, _ in numeric):
            warnings.append(
                "어떤 모델도 신뢰도를 보고하지 않음 — 가중치가 균등(무정보)함"
            )

        task_id = numeric[0][0].task if numeric else (outputs[0].task if outputs else "unknown")
        return FusedResult(
            task_id=task_id,
            # contract §2 필드
            estimate=mu,
            ci90=ci,
            epistemic_var=epi,
            aleatoric_var=alea,
            reliability_score=reliability,
            model_weights=weights,
            missing_channels=missing,
            skipped_reason=skipped,
            simulated_channels=simulated_channels,
            ood_channels=ood_channels,
            provisional=False,
            # F6 backward compat
            _task=task_id,
            _n_models=len(numeric),
            _point_estimate=mu,
            _credible_interval=ci,
            _epistemic_uncertainty=epi,
            _aleatoric_uncertainty=alea,
            _per_model_weights=weights,
            _disagreement=disagreement,
            _warnings=warnings,
        )


def fuse_all(
    outputs: list[ModelOutput],
    temperature_tau: float = 1.0,
    min_models: int = 2,
    disagreement_scale: float = 1.0,
    simulated_weight_factor: float = 0.5,
    calibrator: Optional[Calibrator] = None,
) -> dict[str, FusedResult]:
    """task별로 그룹화해 각각 FusedResult 반환 (원본 uq_core.py fuse_all 정합 + F7).

    contract §2: simulated_weight_factor=0.5 → simulated 채널 calibrated conf 0.5배.
    contract §3: 결측 채널 missing_channels/skipped_reason 기록.
    """
    engine = EnsembleUQ(
        calibrator=calibrator,
        temperature_tau=temperature_tau,
        min_models=min_models,
        disagreement_scale=disagreement_scale,
        simulated_weight_factor=simulated_weight_factor,
    )
    by_task: dict[str, list[ModelOutput]] = {}
    for o in outputs:
        by_task.setdefault(o.task, []).append(o)
    return {task: engine.fuse_task(outs) for task, outs in by_task.items()}


# ===========================================================================
# calibrate_temperature (계약 API — Calibrator.fit_temperature 정합)
# ===========================================================================

def calibrate_temperature(
    confidences: list[float] | np.ndarray,
    correctness: list[bool] | list[float] | np.ndarray,
) -> float:
    """홀드아웃 검증셋에서 온도 T를 NLL 최소화로 적합 (Calibrator.fit_temperature 정합)."""
    confidences = list(map(float, confidences))
    correctness = [bool(c) for c in correctness]
    return Calibrator.fit_temperature(confidences, correctness)


# ===========================================================================
# 셀프체크 (python -m drylab_ensemble_uq 실행 경로) — F6 골든 기준
# ===========================================================================

def _self_check() -> bool:
    """모듈 일관성 검사. F6 정합 개정 골든 기준 (SAS 원본 데모 입력).

    F6 새 골든 (SAS 데모 입력 그대로):
      weights={0.2752,0.2398,0.2245,0.2605},
      μ=0.5227, σ²_E=0.005952, σ²_A=0.001437,
      CI90=[0.38127,0.66407], reliability=0.8776 (버그 수정값),
      conformal [0.463,0.583]/분위수 0.060.

    원본 버그: mean_self_conf가 캘리브레이션 전 raw pLDDT 78.0을 평균에 포함 →
      39.375 → [0,1] 클램프로 1.00 위장. F6에서 calibrated 평균으로 수정 → 0.8776.
    """
    cal = Calibrator(temperatures={"TxGemma": 1.8, "ChemDFM": 1.5, "Boltz-2": 1.2})

    struct_raw, struct_src = structure_confidence_from_prediction("Boltz-2", mean_plddt=78.0)

    outputs = [
        ModelOutput(
            model_name="ESM-2", task="membrane_permeability",
            estimate_type="scalar", value=0.62,
            self_confidence=None,
        ),
        ModelOutput(
            model_name="TxGemma", task="membrane_permeability",
            estimate_type="scalar", value=0.41,
            self_confidence=0.80, confidence_source="evidential",
        ),
        ModelOutput(
            model_name="ChemDFM", task="membrane_permeability",
            estimate_type="distribution", mean=0.55, std=0.08,
            self_confidence=0.70, confidence_source="evidential",
        ),
        ModelOutput(
            model_name="Boltz-2", task="membrane_permeability",
            estimate_type="scalar", value=0.50,
            self_confidence=78.0, confidence_source="plddt",
        ),
    ]
    outputs = inject_structure_prior(outputs, struct_raw, struct_src,
                                      target_tasks={"membrane_permeability", "binding_affinity"})

    engine = EnsembleUQ(calibrator=cal, temperature_tau=0.7, disagreement_scale=0.5)
    result = engine.fuse_task(outputs)

    # Conformal (원본 demo와 동일: 홀드아웃 5개 캘리브레이션)
    cp = ConformalRegressor(alpha=0.10)
    cp.calibrate([0.60, 0.35, 0.72, 0.48, 0.55], [0.58, 0.40, 0.66, 0.52, 0.50])
    conformal = cp.interval(result.point_estimate)

    # F6 골든 기대값
    EXPECTED_WEIGHTS = {"ESM-2": 0.2752, "TxGemma": 0.2398, "ChemDFM": 0.2245, "Boltz-2": 0.2605}
    EXPECTED_MU = 0.5227
    EXPECTED_EPI = 0.005952
    EXPECTED_ALE = 0.001437
    EXPECTED_CI_LO = 0.38127
    EXPECTED_CI_HI = 0.66407
    EXPECTED_RELIABILITY = 0.8776  # F6 버그 수정값 (원본 1.00 버그 대체)
    EXPECTED_CONFORMAL_LO = 0.463
    EXPECTED_CONFORMAL_HI = 0.583
    EXPECTED_QUANTILE = 0.060

    ok = True

    # 가중치 대조 (반올림 허용)
    for k, ev in EXPECTED_WEIGHTS.items():
        av = result.per_model_weights.get(k, 0.0)
        if abs(av - ev) > 1e-3:
            print(f" SELF-CHECK FAIL: weight[{k}] {av} != {ev}")
            ok = False

    if abs(result.point_estimate - EXPECTED_MU) > 1e-3:
        print(f" SELF-CHECK FAIL: estimate {result.point_estimate} != {EXPECTED_MU}")
        ok = False
    if abs(result.epistemic_uncertainty - EXPECTED_EPI) > 1e-5:
        print(f" SELF-CHECK FAIL: epistemic {result.epistemic_uncertainty} != {EXPECTED_EPI}")
        ok = False
    if abs(result.aleatoric_uncertainty - EXPECTED_ALE) > 1e-5:
        print(f" SELF-CHECK FAIL: aleatoric {result.aleatoric_uncertainty} != {EXPECTED_ALE}")
        ok = False
    ci_lo, ci_hi = result.credible_interval
    if abs(ci_lo - EXPECTED_CI_LO) > 1e-3 or abs(ci_hi - EXPECTED_CI_HI) > 1e-3:
        print(f" SELF-CHECK FAIL: CI ({ci_lo},{ci_hi}) != ({EXPECTED_CI_LO},{EXPECTED_CI_HI})")
        ok = False
    if abs(result.reliability_score - EXPECTED_RELIABILITY) > 1e-3:
        print(f" SELF-CHECK FAIL: reliability {result.reliability_score} != {EXPECTED_RELIABILITY} (F6 버그 수정값)")
        ok = False

    c_lo, c_hi = conformal
    if abs(c_lo - EXPECTED_CONFORMAL_LO) > 1e-2 or abs(c_hi - EXPECTED_CONFORMAL_HI) > 1e-2:
        print(f" SELF-CHECK FAIL: conformal ({c_lo},{c_hi}) != ({EXPECTED_CONFORMAL_LO},{EXPECTED_CONFORMAL_HI})")
        ok = False
    if abs(cp.quantile() - EXPECTED_QUANTILE) > 1e-2:
        print(f" SELF-CHECK FAIL: quantile {cp.quantile()} != {EXPECTED_QUANTILE}")
        ok = False

    if ok:
        print(" drylab_ensemble_uq self-check PASS (F6 정합 개정 골든 기준)")
        print(f"   weights={ {k: round(v,4) for k,v in result.per_model_weights.items()} }")
        print(f"   estimate={result.point_estimate:.4f}")
        print(f"   epistemic={result.epistemic_uncertainty:.6f}, aleatoric={result.aleatoric_uncertainty:.6f}")
        print(f"   CI90=[{ci_lo:.5f}, {ci_hi:.5f}]")
        print(f"   reliability={result.reliability_score:.4f} (F6 버그 수정값 — 원본 1.00 버그 대체)")
        print(f"   conformal={conformal} (분위수={cp.quantile():.3f})")
    return ok


def _main():
    ok = _self_check()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    _main()
