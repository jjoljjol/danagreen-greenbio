# 디지털 트윈 GPU 전환 — 공개 요약

이 디렉터리는 GPU 전환 실험의 입력·결과 요약과 CPU 기준 경로만 공개한다. GPU HIP 커널·GPU 엔진·GPU 실행 러너·빌드·검증 스크립트는 지재권 사유로 비공개다.

## 공개 파일

- `inputs/`: 디지털 트윈·세포 바이오제조·FBS fed-batch·배양육 파일럿/스케일업/배지 최적화 입력 스펙
- `results/cpu_reference/`: CPU 기준 결과 JSON
- `results/gpu_*.json`, `results/non_gpu_targets.json`, `results/verification.json`: GPU/CPU 비교·검증 결과 요약
- `results/non_gpu/wetlab_order/`: 웻랩 주문 예시 결과

## 공개 제외 GPU 구현

`gpu_template.py`, `gpu_twin_engine.py`, `hip_ode_kernels.hip`, `run_cell_biomanufacturing_gpu.py`, `run_digital_twin_gpu.py`, `run_multiverse_gpu.py`, `run_scaleup_gpu.py`, `verify_and_summarize.py`, `cpu_reference.py`, `run_non_gpu_targets.py`(제외한 `gpu_template`을 import하므로 공개 제외). 원본 `SUMMARY.md`, `GPU_BLOCKERS_RESOLVED.md`는 내부 경로·빌드 명령·호스트 정보를 포함해 제외했다.

## 확인 방법

결과 JSON으로 CPU/GPU 동치와 검증 항목을 확인한다. GPU 재실행은 지원하지 않는다. 공통 원칙은 `docs/GPU-GFX1150.md`를 본다.
