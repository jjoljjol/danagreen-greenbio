# virtual_cell — 가상세포·후보 게이트·GRN·통합 스택 (공개 범위)

## 포함 범위

- `domains/`: CPU 도메인 모듈 선별본(GRN 추론, 용량-시간 동역학, 표현형 판독, STAR/RNA-seq 계획, 의사결정, ODE 카드 선택, AI-M 원장, 에이전트 CLI 등)
- `candidate_gate/`: 모델·perturbation 후보 분리 Rust 게이트 전체 소스, 공개 가능한 실제 입력, 실행 결과, 자동 검증 27/27 PASS
- `gpu_20261217/results/`: 가상세포 GPU 검증 비교 결과 요약(`comparison.json`, `comparison.md`)
- `grn_sweep_gpu/inputs/`, `grn_sweep_gpu/results/`: GRN 스윕 입력 필터 규격과 비교 결과 요약
- `stack/STACK_SUMMARY.md`: 4단계 in-silico 통합 스택 결과 요약

## 공개 제외

- GPU 가속 구현 스크립트: `virtual_cell_gpu.py`, `flow_gradient_probe.py`, `grn_sweep_gpu.py`, `run_stack_smoke.py` 등
- GPU 전용 비교·입력 생성 스크립트와 `.npz`/대용량 입력, 모델 가중치·h5ad
- 원본 GPU 구현 README와 내부 경로

GPU 핵심 구현은 지재권 사유로 비공개다.

## 실행 가능한 부분

```bash
python3 -m pytest tests -q
cd virtual_cell/candidate_gate/rust_gate && cargo test --offline
```

후보 게이트 상세는 `virtual_cell/candidate_gate/README.md`, 결과 요약은 각 하위 폴더 README와 `docs/GPU-GFX1150.md`를 본다.
