# 가상세포 GPU 검증 — 공개 결과 요약

GPU 핵심 구현은 지재권 사유로 비공개다. 이 폴더에는 비교 결과 요약만 둔다.

- `results/comparison.md`, `results/comparison.json`: CPU vs GPU 동치·속도·자원·온도 비교 기록

## 원본 기록 요약

- 실제 세포 모델 forward: 허용오차 1e-4 이내 PASS, 소형 배치에서 GPU 0.79× (이득 없음)
- Catfish CellFlow surrogate: 추론 허용오차 1e-4 이내 PASS, 1-step gradient 최대 차이 4.77e-7, 소형 모델로 GPU 0.45×
- 전사체 cascade + Negative Binomial: 결정론적 출력 최대 차이 2.38e-7, 확률 샘플 분포 지표 허용오차 이내, **17.0× 가속**
- 상태 저장·재개 동일성 PASS, 80°C 가드 일시정지 발생, 95°C 중단 없음

## 공개 제외

`scripts/virtual_cell_gpu.py`, `scripts/flow_gradient_probe.py`, `scripts/compare_results.py`, 원본 README(구현·내부 경로 상세), `logs/thermal_test.json`. 입력 h5ad·npz·체크포인트는 저장소에 넣지 않았다.
