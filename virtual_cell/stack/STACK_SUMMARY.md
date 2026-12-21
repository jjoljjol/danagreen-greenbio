# in silico 통합 운영 스택 요약 (1페이지)

## 한 줄 정의

가상세포 GPU 연산 → 라이선스·정책 후보 게이트 → GRN 스윕 GPU → UQ Monte Carlo GPU를 하나의 순서와 공통 운영 템플릿(CPU0 고정, 청크, 열 가드, 상태 저장·재개, 결정성)으로 묶은 연구·사업화용 in silico 운영 스택입니다.

## 구성 요소

| 구성 요소 | 역할 | 검증된 수치 | 핵심 한계 |
|---|---|---|---|
| virtual_cell GPU | 모델 forward, Catfish CellFlow, 전사체 cascade/NB | 전사체 17.0× (2.210 s → 0.130 s), 결정론적 max abs 2.38e-7, 분포 허용 오차 PASS | 모델 forward 0.79×, Flow 추론 0.45×, Flow 학습 1.07×로 소형 구간 GPU 열세 |
| candidate gate (Rust) | 라이선스·정책 기반 후보 분리 | 394 → 80 (공개 약물 30 + 비공개 유전자 50), 모델 9개(공개 1/비공개 8), 27/27 PASS, 7.8–9.1 ms, RSS ~10.7 MB | 제한/미상 라이선스는 공개 제외·법무 검토 필요, 10 ms 미만이라 별도 열 가드 루프 없음 |
| GRN sweep GPU | OmniPath 타깃/엣지 스윕 | full_edge 1,519.99× (6.938745 s → 0.004565 s), gate_target 399.54× (1.268938 s → 0.003176 s), 정수 밀리웨이트 mismatch 0 | 속도비는 원본 CPU Python 대비 벡터화 효과 포함, gate_target은 절대 3.2 ms |
| UQ MC GPU | E2E MC UQ (4후보 × N=10,000, RK4 480스텝) | 계산 14.49× (68.448 s → 4.724 s), wall 28.50× (194.530 s → 6.825 s), ODE max 2.84e-14, 재개 digest 동일 | N=100은 0.313×로 느림, CPU/GPU RNG 독립으로 분포 수준 비교 |

## 통합 smoke 검증 (2026-12-17 실측)

- 순서: virtual_cell GPU → candidate gate → GRN sweep GPU → UQ MC GPU, **4/4 PASS**, handoff checks **모두 PASS**.
- 총 wall 약 **18.04 s**: virtual_cell 7.596 s, candidate gate 0.0147 s, GRN 1.646 s, UQ 8.783 s.
- 메모리/온도: RSS 최대 2,665 MB(virtual_cell), GPU peak 최대 230.375 MB(virtual_cell); Tctl 최대 81.5°C, GPU edge 최대 55°C.
- 열 가드 실제 동작: virtual_cell pause=2/resume=2, UQ pause=2/resume=2, GRN pause=0/resume=0, abort 없음; candidate gate는 해당 없음(시작/끝 Tctl만 기록).
- 정합성: candidate gate 출력 payload SHA-256 `7fee6508…29591`가 정본과 동일, GRN 입력의 source gate payload/result 해시가 smoke 게이트와 일치, UQ 입력 해시 일치.
- 상세 리포트: `results/smoke_report.json`, `results/smoke_report.md`.

## 실행 명령

```bash
cd workspace/experiments/virtual_cell_stack_20261217
python3 scripts/run_stack_smoke.py
python3 scripts/check_stack.py
```

개별 모듈 전체 재현 명령과 입력·출력 경로는 `README.md`와 각 모듈의 `README.md`에 있습니다.

## 한계와 운영 주의

- **공개 제한**: 모델 9개 중 8개, 선택 후보 80개 중 50개(유전자)는 비공개 연구 전용입니다. 공개 가능 후보는 약물 30개뿐이며 제한/미상 라이선스 자산은 공개 산출물에 포함하지 않았습니다.
- **소형 구간 GPU 열세**: 모델 forward, Flow 추론/학습, UQ N=100은 GPU 이득이 작거나 음수입니다. GPU 이득은 대형 전사체 cascade/NB, GRN full_edge, UQ N=10,000에 집중됩니다.
- **RNG 독립**: 확률 샘플은 CPU/GPU 배열 단위 동치가 아니라 분포 수준 허용 오차로 비교했습니다. 결정론적 ODE/GRN은 별도 허용 오차로 검증했습니다.
- **열 가드 경계 반응**: 열 가드는 청크/epoch 경계에서 반응하며 긴 단일 커널을 즉시 선점하지 않습니다. UQ CPU 2,500샘플 청크에서 실제 95°C 중단이 있었고 500샘플 청크로 완료했습니다.
- **통합 결합도**: 4단계는 순서대로 실행되지만 게이트는 고정 메타데이터, GRN은 정본 게이트 기반 사전 입력, UQ는 독립 E2E 워크로드입니다. Smoke는 해시 일치로 정합성을 확인합니다.
- **범위**: 이번 작업은 통합·문서화·소규모 smoke까지이며 대규모 재학습이나 새 알고리즘 개발은 하지 않았습니다.

## 활용 포인트

- 사업계획서: “GPU 가속 가상세포·GRN·UQ 파이프라인을 단일 운영 스택으로 통합, 4단계 smoke 4/4 PASS, 대형 워크로드 14.49–1,519.99× 가속, 라이선스 게이트로 공개/비공개 분리”.
- 성과물 목록: 통합 리포트(`results/smoke_report.*`), 실행 안내서(`README.md`), 점검 스크립트(`scripts/check_stack.py`), 각 모듈의 비교·검증 산출물.
