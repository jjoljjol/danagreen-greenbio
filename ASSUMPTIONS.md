# 가정 처리 방식 (ASSUMPTIONS)

이 저장소의 디지털 트윈은 실측 웻랩 값이 없는 빈칸을 숨기지 않고 **가정 등록부**로 분리한다. 문헌에서 가져온 값과 가정으로 채운 값을 같은 등급으로 섞지 않으며, 각 값은 출처·신뢰도·허용범위·민감도를 함께 가진다.

## 원본 등록부

- `digital_twin/literature_300l/results/assumptions_registry.json`
  - 항목 수: **39개**
  - 각 항목 필드: `id`, `parameter`, `value`, `unit`, `plausible_range`, `confidence`, `rationale`, `sensitivity`
  - 민감도: 1차 OAT 10개 + 2차 OAT 21개 + 프록시/0-span 2개 = **33개 수치 민감도**. 나머지 6개는 비활성·시나리오 전용·메타데이터로 명시하며 가짜 숫자를 만들지 않는다.
- `digital_twin/literature_300l/results/parameter_db.json`
  - 파라미터 **92개** (7개 범주: 성장·대사, pH 제어, 산소/CO2, 물질전달·혼합·전단, 열전달, 배지 공급·비용, 스케일업 설계)
  - 증거 등급: `literature_measured` 8, `literature_derived` 18, `model_assumption` 39, `design_target` 26, `literature_model` 1
  - 문헌 근거 비율(`literature_sourced_share`) = **0.435** (목표 ≥ 0.35)

## 처리 원칙

1. **문헌 값**: 공개 논문 DOI/URL과 조건(반응기 규모, 세포주, 배지)을 함께 기록한다.
2. **모델 가정**: 문헌 범위 안에서 정한 값과 합리적 범위(`plausible_range`)를 함께 등록한다. 근거가 약한 값은 `confidence=low`로 표시한다.
3. **설계 목표**: 저장소 스펙·문헌 설계 목표(예: kLa ≥ 7 h⁻¹, tip speed < 2 m/s, pH 7.15–7.25)는 `design_target`으로 분리한다.
4. **웻랩 미측정**: 300 L 배양육 실측이 없으므로 `wet_lab_measured=false`, `evidence_status_label=in_silico_literature_based`로 표기한다. 웻랩 부재는 실패나 등급 하락 사유로 쓰지 않는다.
5. **민감도**: OAT 및 Monte Carlo로 상위 민감 가정을 공개한다. 현재 최상위 민감도는 성장률 doubling 범위(수율 span 108.0%), 자연 사멸률 kd(54.1%), 포도당 반포화 Ks(42.0%) 순이다.
6. **로컬 절대경로 금지**: 재현 명령은 저장소 상대경로와 환경변수를 쓴다.

## 해석 주의

- 기준선 최종 세포밀도 26.63M cells/mL는 Monte Carlo P95(25.76M)에 가까운 **낙관 상단**이다. MC P5–P95는 2.50M–25.76M로 넓다.
- 문헌값 대부분은 0.5–80 L, 다른 세포주·배지 조건에서 전이한 값이다. 300 L 배양육 실측이 아니다.
- 배지 단가($12.5/L 기준, Beefy-Eco $2.8/L)와 pH 산/염기 gain은 가정값이며 웻랩 캘리브레이션이 없다.

## 공개 범위 참고

`digital_twin/literature_300l/scripts/twin_300l.py`의 CPU 모델과 결과 JSON은 공개한다. 검증·민감도·Monte Carlo를 GPU 배치로 실행한 GPU 러너와 HIP 커널은 지재권 사유로 비공개다. 결과 수치는 `digital_twin/literature_300l/results/`와 `docs/GPU-GFX1150.md`에 보존한다.
