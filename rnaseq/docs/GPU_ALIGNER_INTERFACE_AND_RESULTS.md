# RNA-seq GPU 하이브리드 정렬기 — 인터페이스와 결과 요약

> **GPU 핵심 구현은 지재권 사유로 비공개다.** 이 문서에는 CLI·입출력 규격과 공개 가능한 결과 요약만 적는다. C++/HIP 정렬기 소스와 GASAL2 헤더(`rnaseq/src/`)는 저장소에 없다.

## 1. 인터페이스·입출력 규격

- 입력: paired-end FASTQ(또는 정리된 read), 참조 FASTA, GTF 주석, minimizer 인덱스
- 설정: `rnaseq/pipeline/configs/`의 `alignment` 항목
  - `aligner_binary`: 정렬기 실행 파일 경로(공개 저장소에는 없음)
  - `ref_fasta`, `minimizer_index`, `chunk_reads`, `max_read_len`
  - `thermal_limit_c`, `thermal_abort_c`, `thermal_sleep_s`, `taskset_cpus`
- 출력: SAM/BAM, junction TSV, 정렬 통계 JSON, 열·자원 기록(monitor)
- 운영 모드: `full`은 비공개 정렬기 바이너리 필요, `reuse_existing`은 기존 junction 산출물로 게이트·리포트만 실행
- CPU 경로: `rnaseq/pipeline/stages/03_align.py`의 `reuse_existing` 분기와 이후 게이트·우선순위·리포트 단계는 CPU에서 동작한다.

## 2. 결과 요약(원본 기록)

원본 GPU 하이브리드 정렬기로 실제 샘플 3개(2D-post_a/b/c)를 정렬·비교한 기록이다. 공개 저장소에서 재실행하지 않는다.

| 지표 | 2D-post_a | 2D-post_b | 2D-post_c |
|---|---:|---:|---:|
| mapped pairs | 95.50% | 95.45% | 95.52% |
| aligned junction recall / precision / F1 | 67.68 / 91.88 / 77.95% | 68.08 / 92.18 / 78.32% | 67.26 / 91.89 / 77.67% |
| annotated junction recall | 98.76% | 98.81% | 98.75% |
| novel junction direct recall | 25.21% | 25.75% | 25.75% |
| STAR support≥10 recall | 96.44% | 96.59% | 96.47% |
| STAR multi-junction 회복률 | 89.29% | 89.33% | 89.44% |
| peak Tctl | 88.0°C | 88.8°C | 92.1°C |

## 3. 한계

- 저지원 novel junction과 GTF에 없는 novel multi-junction 조합의 recall이 낮다.
- 전체 SAM junction recall은 STAR 분모 기준 67.26–68.08%로, annotated·multi-junction 성능과 별개로 novel/Gap이 크다.
- 정렬기 소스는 공개하지 않으므로 이 저장소에서 `full` 모드를 재현할 수 없다.
- 원본 상세 평가 문서(`GPU_HYBRID_EVALUATION.md`, `GPU_MIGRATION_CANDIDATES.md`)는 내부 경로·구현 상세를 포함해 제외했다.
