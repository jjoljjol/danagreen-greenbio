# 사업계획 보완 기능 — 공개 요약

## 공개 파일

- `inputs/`: 배양육 파일럿·배지 최적화·FBS fed-batch·바이오리액터 스펙
- `results/`: CPS 교차검증, 배지 비용 시나리오, pH 확장 시나리오, surrogate 지표 결과 JSON
- `scripts/ph_extended_twin.py`: pH 확장 CPU 모델
- `scripts/surrogate_v1.py`: CPU 대리 모델 참조 코드

## 공개 제외 GPU 구현

`gpu_template.py`, `gpu_twin_engine.py`, `hip_ode_kernels.hip`, `build_surrogate_dataset.py`, `cps_cross_validation.py`, `media_cost_scenarios.py`, `ph_extension_runner.py`. 원본 `SUMMARY.md`는 내부 경로·GPU 실행 로그를 포함해 제외했다. GPU 핵심 구현은 지재권 사유로 비공개다.

## 원본 기록 요약

- 원본 자동 검증 6/6 PASS (GPU 실행 포함 기록)
- GPU 단계 abort 0건. media_cost peak Tctl 70.25°C, CPS peak 86.875°C
- 결과 수치는 `results/` JSON과 `docs/GPU-GFX1150.md`를 본다.
