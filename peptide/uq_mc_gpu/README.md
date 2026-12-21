# E2E Monte Carlo UQ — 공개 입력·결과 요약

GPU MC UQ 구현은 지재권 사유로 비공개다. 이 폴더에는 입력 규격과 결과 요약만 둔다.

- `inputs/uq_inputs.json`: 입력 소스·입력 규격(경로 정리본)
- `inputs/input_manifest.json`: 입력 설명
- `results/comparison.json`, `results/comparison.md`: CPU vs GPU 또는 N 규모별 비교 결과
- `results/ode_parity.json`: ODE 패리티 결과
- `results/thermal_guard_actual.json`: 발열 가드 실제 기록

## 공개 제외

`scripts/uq_mc_gpu.py`(GPU 배치 MC UQ), `scripts/build_inputs.py`, `scripts/compare_results.py`, `scripts/ode_parity.py`, 원본 README(구현·내부 경로).

## CPU 대안

`peptide/libs/drylab_e2e_mc_uq.py`의 `quantile_bands`와 `peptide/libs/drylab_ensemble_uq.py`의 앙상블 UQ를 CPU에서 사용할 수 있다. 결과 수치는 `docs/GPU-GFX1150.md`와 `results/`를 본다.
