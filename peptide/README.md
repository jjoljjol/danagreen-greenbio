# peptide — 펩타이드 설계·평가·UQ·결합 (공개 범위)

## 포함 범위

- `libs/`: CPU 라이브러리 — 펩타이드 물리·도킹 호출(CPU AutoDock Vina CLI), 나노펩타이드 설계, 앙상블 UQ, E2E MC UQ, 바이오 저장소, Mojo 브리지
- `uq_mc_gpu/inputs/`, `uq_mc_gpu/results/`: E2E MC UQ 입력·입출력 규격·비교 결과 요약
- `binding_gpu/README.md`: 분자 거리·결합에너지·친화도 GPU 검증 결과 요약
- `dynamic_ensemble/configs/`: 안정성 앙상블 설정 예시(입출력 규격)

## 공개 제외 GPU 핵심 구현

GPU 핵심 구현은 지재권 사유로 비공개다.

- `uq_mc_gpu/scripts/`: UQ GPU 엔진·입력 생성·비교·패리티 스크립트
- `binding_gpu/scripts/`, `binding_gpu/engine_integration/`, `binding_gpu/tests/`: GPU 거리·결합에너지·친화도 엔진, 워커, 통합 스크립트
- `dynamic_ensemble/`: `dynamic_ensemble_peptide.py`, `dynamic_ensemble_audit_loop.py`, `workers/worker_dynamic_ensemble_peptide.py`, 구현 상세 문서
- `runners/`: GPU 워커·외부 모델·도구를 호출하는 펩타이드 디지털 트윈·MC UQ·나노펩타이드 러너 4종
- `binding_gpu/inputs/data_sha256.txt`: 내부 경로 포함

## 실행 가능한 부분

```bash
python3 -m pytest tests -q
```

테스트는 나노펩타이드 결정론적 계산 helper와 E2E MC UQ 분위수 밴드 계산을 CPU로 검증한다. `libs/`는 표준 라이브러리와 numpy를 사용한다. 도킹 helper는 외부 CPU `vina`가 있을 때만 호출한다.
