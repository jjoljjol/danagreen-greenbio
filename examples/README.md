# 예시 입력

이 저장소에는 용량이 작고 공개 가능한 예시·규격 파일만 둔다. 대용량 데이터세트는 각 문서의 재생성 방법을 따른다.

| 예시 | 위치 | 용도 |
|---|---|---|
| 후보 선별 게이트 입력 | `virtual_cell/candidate_gate/inputs/` | 후보 394개, 모델 9개, 라이선스 규칙. Rust 게이트를 CPU에서 바로 실행 |
| 후보 선별 게이트 시험 fixture | `virtual_cell/candidate_gate/tests/fixtures/` | 잘못된 입력·라이선스 규칙 단위 시험 |
| 디지털 트윈 입력 스펙 | `digital_twin/literature_300l/inputs/`, `digital_twin/gpu_20261217/inputs/`, `digital_twin/business_plan_gaps_20261217/inputs/` | 배치·공정 시나리오 입력 JSON 예시 |
| GRN 스윕 필터 | `virtual_cell/grn_sweep_gpu/inputs/sweep_filter.json` | GRN edge 필터 규격 예시 |
| UQ 입력 | `peptide/uq_mc_gpu/inputs/uq_inputs.json` | E2E MC UQ 입출력 규격 |
| 동적 앙상블 설정 | `peptide/dynamic_ensemble/configs/` | 안정성 앙상블 설정 예시(실행에는 비공개 구현 필요) |
| RNA-seq Plan B 설정 | `rnaseq/pipeline/configs/planb_tier1_annotation_only.example.json` 등 | 3개 운영 모드 예시. 데이터 경로는 `data/...`로 바꿔 사용 |
| RNA-seq 샘플 시트 | `rnaseq/pipeline/sample_sheets/catfish_6_samples.tsv` | 샘플·FASTQ 경로 형식 예시(경로는 `data/...` 상대경로) |

예시 입력은 실제 실험 결과가 아니며, 웻랩 실측을 대체하지 않는다.
