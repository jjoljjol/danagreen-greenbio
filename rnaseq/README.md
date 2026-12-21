# rnaseq — 표준 분석·3분류 junction 게이트·Plan B (공개 범위)

## 공개 범위

- `pipeline/`: 표준 RNA-seq 분석 파이프라인(설정 검증, trim, align 오케스트레이션/reuse, BAM 지표, 3분류 junction 게이트, 우선순위, 리포트, 재현 검증), configs, sample_sheets, README
- `scripts/`: CPU 보조 스크립트(`audit_staronly.py`, `classify_junctions_db.py`, `compare.py`, `thermal_guard_run.py`)
- `docs/STANDARD_ANALYSIS.md`: 표준 분석 절차와 결과 해석
- `docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md`: GPU 하이브리드 정렬기 인터페이스·입출력 규격·정확도 결과 요약

## 공개 제외 GPU 핵심 구현

**GPU 핵심 구현은 지재권 사유로 비공개다.**

- `src/` 전체: C++/HIP 하이브리드 정렬기(`main.cpp`, `gpu_seed.hpp`, `gasal_batch.hpp`, `splice.hpp`, `streaming.hpp` 등)와 GASAL2 헤더
- `src/Makefile`: GPU 바이너리 빌드 스크립트
- 정렬기 바이너리, 원본 FASTQ·BAM·참조 인덱스
- 원본 GPU 평가·마이그레이션 문서(`GPU_HYBRID_EVALUATION.md`, `GPU_MIGRATION_CANDIDATES.md`)와 원본 README

## 실행 가능한 부분

```bash
# CPU 테스트: Plan B 설정·문서 확인 포함
python3 -m pytest tests -q

# 표준 분석(기존 junction 산출물 재사용 모드; 데이터 경로·입력 산출물 필요)
python3 rnaseq/pipeline/run_pipeline.py \
  --config rnaseq/pipeline/configs/planb_tier2_denovo_shallow.example.json \
  --mode reuse_existing --outdir /tmp/planb_tier2
```

`full` 정렬 모드는 비공개 정렬기 바이너리가 필요하다. configs의 `data/...` 경로와 sample sheet 경로는 사용 환경에 맞게 바꾼다.

## Plan B 3모드

| tier | 모드 | 용도 |
|---:|---|---|
| 1 | `annotation_only` | 주석 기반 junction만 사용 |
| 2 | `denovo_shallow` | 얕은 de novo 탐색 병행 |
| 3 | `internal_panel` | 내부 panel 기준 적용 |

세 설정 예시는 `verification.skip=true`로 되어 있어 검증 없이 게이트·리포트 단계를 검토할 수 있다. 3분류 기준(`category_standard`)은 `pipeline/README.md`와 `docs/STANDARD_ANALYSIS.md`에 있다.
