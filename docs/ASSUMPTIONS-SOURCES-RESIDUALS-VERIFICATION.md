# 가정·출처·잔차·검증 정리

## 1. 가정과 출처

- 파라미터 92개는 `digital_twin/literature_300l/results/parameter_db.json`에 단위·출처·신뢰도·범위와 함께 등록한다.
  - 등급: `literature_measured` 8, `literature_derived` 18, `model_assumption` 39, `design_target` 26, `literature_model` 1
  - 문헌 근거 비율: 0.435 (목표 ≥ 0.35)
- 가정 39개는 `digital_twin/literature_300l/results/assumptions_registry.json`에 분리한다.
  - 각 항목: `id`, `parameter`, `value`, `unit`, `plausible_range`, `confidence`, `rationale`, `sensitivity`
  - 수치 민감도 33개, 비활성·시나리오 전용·메타데이터 6개를 명시한다.
- 원칙: 실측이 없는 값을 실측처럼 쓰지 않는다. 300 L 배양육 실측 부재는 `NOT_WET_LAB_MEASURED`로 표시한다.

## 2. 잔차와 불확실성

- OAT 민감도와 Monte Carlo로 수율·비용의 불확실성을 분리한다.
- 결과 요약: `scenarios_300l.json`, `sensitivity_300l.json`, `insilico_validation.json`, `cpu_reference/`.
- 300 L 기준선 최종 세포밀도 26.63M cells/mL는 MC P95(25.76M)에 가까운 낙관 상단이며, MC P5–P95는 2.50M–25.76M로 넓다.

## 3. 검증 기준 C1–C6

| 코드 | 기준 | 내용 |
|---|---|---|
| C1 | 파라미터 출처 | 문헌 근거 비율 ≥ 0.35, 모든 파라미터에 단위·출처·신뢰도·범위, 가정 39개 등록 |
| C2 | 문헌 설계 목표 | 기하·운전 문헌 목표 통과, 충돌 플래그 문서화 |
| C3 | 모델 일관성 | CPU vs GPU 기준 트윈 < 1e-3, 50 L vs 300 L 확장 트윈 < 1e-3 |
| C4 | 물질·에너지 보존 | 수지 closure 상대오차 < 1e-6, 화학양론 비율 일치 |
| C5 | 수치 수렴·결정성 | dt/substep 수렴 한도 이내, 반복 실행 동일 |
| C6 | 불확실성 전파 | OAT·Monte Carlo P5/P50/P95 보고, 가정 기여 순위 제시 |

판정은 fail-closed다. 하나라도 미달이면 통과로 보지 않는다. 세부는 `VERIFICATION.md`와 `insilico_validation.json`을 본다.

## 4. 공개 범위

- CPU 모델·결과 JSON은 공개한다.
- GPU HIP 커널·GPU 엔진·GPU 러너·검증 러너 소스는 지재권 사유로 비공개다.
- `digital_twin/literature_300l/results/test_report.json`은 원본 기록(19/19 PASS)이며, GPU `.so`와 state 파일이 없으므로 클린 클론에서 GPU 테스트를 재실행할 수 없다.
