# 표준 분석법 기준 문서: GPU 하이브리드 RNA-seq

- 기준일: 2026-12-17 (KST)
- 현재 검증: catfish `Pangasianodon hypophthalmus` 6샘플 재사용 기준
  - 메인 표준 분석(4DB + unfiltered panel): **15/15 PASS**
  - annotation-only fallback 회귀: **10/10 PASS**
  - Plan B 등급 1(annotation_only, skip=true): **SKIPPED 0/1**
  - Plan B 등급 2(de novo shallow): **자체 검증 6 PASS / 0 FAIL + 외부 대조 1 SKIPPED** (`self_validation_status=PASS`)
  - Plan B 등급 3(internal reference panel): **자체 검증 6 PASS / 0 FAIL + 외부 대조 1 SKIPPED** (`self_validation_status=PASS`)
- 실행·단계별 입출력·config 필드 상세: [`pipeline/README.md`](../pipeline/README.md)
- 원칙: **기존 대조 기준이 없을 때 PASS를 만들지 않습니다.** 외부 기준이 없으면 `verification.skip=true`로 외부 비교를 `SKIPPED` 처리하고, 가능한 자체 검증만 PASS/FAIL로 기록합니다. DB를 꾸미지 않으며, 불확실한 결과를 신규 junction 공개 주장에 쓰지 않습니다.

## 1. 표준 흐름 요약

| 단계 | 내용 | 핵심 산출물 |
|---|---|---|
| 01 validate | 종·assembly, GTF/DB 경로·버전·해시, strand 유무, config·sample sheet·Plan B 모드 검증 | `validation/` manifest·resolved config |
| 02 trim | fastp 트리밍 확인 또는 full이면 트리밍 | `trim_qc/` |
| 03 align | GPU 하이브리드 aligner(현행 옵션 고정) 또는 reuse_existing; Plan B는 seeding 기반 경로 | `align/` |
| 04 BAM metrics | samtools 검증·정렬 metrics·열 이력 | `metrics/` |
| 05 junction gate | 표준 3분류 gate / Plan B 등급 2·3 전용 gate | `gate/` |
| 06 priority | canonical GT-AG, support 1~2 vs ≥3, 샘플 재현 수 1~6, 공통 후보, 고정 컬럼 TSV(표준 모드) | `priority/` |
| verify | 기존 기준 대조 또는 Plan B 자체 검증; 외부 기준 없으면 `SKIPPED` | `verification/reproduction_check.json/.md` |
| 07 report | 샘플별 결과·후보/패널·provenance·한계 | `REPORT.md` |

- 정렬 옵션을 바꾸면 결과가 달라집니다. 현행 확정 기본값은 `passes=2`, `seed_mode=gpu`, `go_capture=true`, `go_capture_min_qgap=30`, `go_capture_max_span=200000`, `max_cands=6`, `max_chain_cands=10`, `splice_window=5`, `max_split_plans=4`, `stream=true`, `chunk_reads=50000`, `max_read_len=101`, 열 가드 88/95°C·sleep 10s, `taskset -c 0` 1코어·샘플 순차 실행입니다.
- 환경 의존성: Docker 이미지 `rnaseq-tools:local` (`rnaseq-tools:local`), fastp 0.23.4, samtools 1.20, GPU/HIP aligner `out/hybrid_align`. 공개 데이터 약관은 NCBI data use policy 및 Ensembl Rapid Release data use/citation policy를 따릅니다.

## 2. 운영 Plan B: 기존 대조 기준이 없을 때

기존 `out/junctiondb/results`·`SUMMARY_TABLE.md` 같은 외부 대조 기준이 없는 종/실행에 적용합니다. 세 등급 모두 `pipeline/` 코드에 구현되어 있습니다.

| 등급 | 적용 상황 | analysis_mode | 운영 동작 | verification 처리 | 리포트 필수 문구 | 신규 junction 공개 주장 |
|---|---|---|---|---|---|---|
| 1 | annotation GTF/DB 있음, filtered/unfiltered DB 없음 | `annotation_only` | 2단계 `annotated`/`unannotated`만. truly novel·우선 후보 비활성 | 외부 기준 없으면 `skip=true` → `SKIPPED 0/1` | `DB 없는 종: annotation 기준만 적용, truly novel 판정 불가` | 금지 |
| 2 | annotation도 없고 경험적 junction DB도 없음 | `denovo_shallow` | seeding 기반 junction 입력; canonical GT-AG & support≥high_support 후보만 올림 | 외부 대조 `SKIPPED`; 자체 검증 check PASS/FAIL | `참조 대비 검증 불가: de novo shallow mode(seeding 기반, canonical GT-AG + support≥3) 결과이며, 신규 junction 공개 주장에 사용하지 않습니다.` | 금지 |
| 3 | 같은 종 샘플 2개 이상, 외부 기준 없음 | `internal_panel` | config 임계값 이상 반복 junction으로 internal reference panel 구성; 각 junction을 `panel_known`/`sample_private`로 분류 | 외부 대조 `SKIPPED`; 자체 검증 check PASS/FAIL | `내부 기준 패널(본인 샘플 반복 관찰) 기준이며 독립 검증이 아닙니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다. 신규 junction 공개 주장에는 사용하지 않습니다.` | 금지 |

### 2.1 등급 1: `annotation_only` (유지)

- 적용: annotation GTF/DB는 있지만 경험적 junction DB(filtered/unfiltered)가 없는 종.
- 동작: `databases`에 measurement DB가 없으면 자동으로 `analysis_mode=annotation_only`가 됩니다. 2단계(`annotated`/`unannotated`)만 계산하고 `truly_novel`을 쓰지 않으며 우선 후보는 비활성화합니다(후보 TSV 헤더만).
- 리포트 필수 문구(정확히):
  > `DB 없는 종: annotation 기준만 적용, truly novel 판정 불가`
- verification: 기존 기준이 있으면 회귀 대조(`annotation_only.example.json`, 10/10 PASS). 새 종/새 실행에 기준이 없으면 `verification.skip=true`로 `SKIPPED` 처리합니다(`planb_tier1_annotation_only.example.json`).
- config 예시: `pipeline/configs/annotation_only.example.json`, `pipeline/configs/planb_tier1_annotation_only.example.json`.

### 2.2 등급 2: annotation도 없을 때 — de novo shallow (구현됨)

- 적용: annotation GTF/DB와 경험적 junction DB가 모두 없는 종. config에서 `databases=[]`와 `annotation_sources=[]`이면 자동으로 `analysis_mode=denovo_shallow`가 됩니다(`plan_b.tier=2`로도 명시 가능).
- stage 01: annotation DB 부족으로 FAIL하지 않고 de novo shallow 모드로 PASS합니다. annotation/measurement DB가 남아 있으면 모드 계약 위반으로 FAIL합니다.
- 정렬/입력:
  - `reuse_existing`: 기존 seeding 기반 aligner junction TSV를 입력으로 받아 분류·게이트·리포트를 수행합니다. 이 경로를 catfish 6샘플로 실측 검증했습니다.
  - `full`: seeding 경로를 구현했습니다. 현재 aligner는 GTF의 chromosome 수를 요구하므로, annotation/guide가 없을 때는 빈 GTF scaffold만 넘기고 `--junc-cache`/`--exon-cache`를 생략해 splice/chain guide를 실질적으로 비웁니다. 이 full 경로는 명령 생성·컴파일 확인만 했고 신규 정렬은 실행하지 않았습니다(아래 한계 참조).
- 게이트:
  - 각 junction을 `donor_acceptor==canonical_motif(GT-AG)` AND `support>=high_support(3)`이면 `shallow_candidate`, 아니면 `below_shallow_threshold`로 분류합니다.
  - 후보는 `gate/denovo_shallow_candidates.tsv`(합집합), 샘플별 요약은 `gate/denovo_shallow_summary.tsv`, junction별 flag는 `gate/junction_classified/*.tsv.gz`에 저장합니다.
  - 모든 결과에 `reference_status=참조 대비 검증 불가`, `public_novel_claim_allowed=no`를 기록합니다. `truly_novel` 라벨·우선 후보는 만들지 않습니다.
- verification: config `verification.skip=true`이면 외부 기준 대조는 `SKIPPED`로 기록하고, 자체 검증 check(모드 계약, canonical GT-AG & support≥3 분류 규칙, 후보표, 리포트 문구, align provenance)를 PASS/FAIL로 기록합니다. 자체 검증 FAIL 시 exit 1입니다.
- 리포트 필수 문구:
  > `참조 대비 검증 불가: de novo shallow mode(seeding 기반, canonical GT-AG + support≥3) 결과이며, 신규 junction 공개 주장에 사용하지 않습니다.`
  >
  > `검증 상태: SKIPPED ... self_validation_status=PASS ... external_comparison=SKIPPED`
- config 예시/명령:
  ```bash
  python3 pipeline/run_pipeline.py \
    --config pipeline/configs/planb_tier2_denovo_shallow.example.json \
    --mode reuse_existing --outdir out/standard_check/planb_tier2_denovo_shallow
  ```
- catfish 6샘플 실측: 총 1,186,941 junction; `shallow_candidate` **944,062 row** / 합집합 **200,196** junction; canonical support<3 **232,750**; noncanonical **10,129**; 자체 검증 **6 PASS / 0 FAIL + 외부 대조 1 SKIPPED**.
- 한계: 참조 annotation/DB가 없으므로 truly novel 여부와 신규 junction 공개 주장은 판정 불가입니다. 결과는 탐색용 후보 목록이며 공개 전 RT-PCR/서열 등 독립 실험 검증이 필요합니다.

### 2.3 등급 3: 같은 종 다중 샘플 내부 기준 패널 (구현됨)

- 적용: 같은 종 샘플이 **2개 이상** 있고 외부 기준이 없을 때. config `plan_b.tier=3` 또는 `internal_reference_panel.enabled=true`이면 `analysis_mode=internal_panel`입니다. **단독 샘플은 stage 01과 stage 05에서 명시적 FAIL**입니다(`internal_panel requires at least 2 same-species samples; single sample unsupported`).
- 패널 구성(기본값 제안):
  - `min_samples_observed=2` (config 임계값)
  - `per_sample_min_support=3`
  - `canonical_motif=GT-AG` (`require_canonical=true`)
  - canonical GT-AG & support≥per_sample_min_support인 junction이 `min_samples_observed`개 이상 샘플에서 관찰되면 internal reference panel에 포함됩니다.
- 분류: 각 샘플 junction을 `panel_known` / `sample_private`로 분류합니다. `panel_known_loo`는 다른 샘플들만으로 `min_samples_observed` 문턱을 만족하는지 별도 표시합니다. 모든 row에 `independent_validation=no`, `public_novel_claim_allowed=no`를 기록합니다.
- 산출물: `gate/internal_panel_members.tsv`, `gate/internal_panel_summary.tsv`, `gate/internal_panel_summary.json`, `gate/junction_classified/*.tsv.gz`, `gate/gate_summary.json`.
- verification: `verification.skip=true`이면 외부 대조는 `SKIPPED`; 자체 검증 check(샘플 수≥2, 단독 샘플 불가 계약, 패널 멤버·임계값 일관성, panel_known/sample_private 분류, 리포트 문구)를 PASS/FAIL로 기록합니다. 내부 패널 일치는 **독립 검증이 아니며** reproduction PASS로 위장하지 않습니다.
- 리포트 필수 문구:
  > `내부 기준 패널(본인 샘플 반복 관찰) 기준이며 독립 검증이 아닙니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다. 신규 junction 공개 주장에는 사용하지 않습니다.`
- config 예시/명령:
  ```bash
  python3 pipeline/run_pipeline.py \
    --config pipeline/configs/planb_tier3_internal_panel.example.json \
    --mode reuse_existing --outdir out/standard_check/planb_tier3_internal_panel
  ```
- catfish 6샘플 실측: 내부 패널 **167,912** junction; 총 1,186,941 junction 중 `panel_known` **957,269 row**, `sample_private` **229,672 row**; 자체 검증 **6 PASS / 0 FAIL + 외부 대조 1 SKIPPED**.
- 한계: **내부 기준 패널은 독립 검증이 아닙니다.** 본인 샘플 반복 관찰에 기반한 내부 비교이며 외부 DB/실험 검증을 대체하지 않습니다. 단독 샘플에서는 지원 불가이며, 신규 junction 공개 주장에 사용하지 않습니다.

### 2.4 verification 처리 공통 규칙

| 상황 | 처리 | 결과 표시 |
|---|---|---|
| 기존 대조 기준이 있음(예: catfish 표준/annotation-only) | 정상 `verify_reproduction.py` 대조 | PASS/FAIL과 check 표 (main 15/15, fallback 10/10) |
| 등급 1, 외부 기준 없음 | `verification.skip=true` | `SKIPPED 0/1` |
| 등급 2·3, 외부 기준 없음 | `verification.skip=true`; 외부 대조는 SKIPPED, 자체 검증은 계속 수행 | `status=SKIPPED`, `self_validation_status=PASS/FAIL`, `external_comparison=SKIPPED`, `passed/total/skipped` |
| 등급 2·3 자체 검증 FAIL | exit 1 | `status=FAIL`, `self_validation_status=FAIL` |

- `SKIPPED`는 외부 기준이 없어 대조하지 못함을 정직하게 남기는 표시입니다. 자체 검증은 별도 필드와 check로 남습니다.
- 등급 2·3 `verify_reproduction.py` check: 공통 `external_baseline.comparison`(SKIPPED) + 모드별 자체 검증 6개(PASS/FAIL).
- 현재 catfish 표준 검증(`out/standard_check/`, `out/standard_check/annotation_only/`)은 각각 15/15, 10/10 PASS를 유지합니다.

### 2.5 config 예시 목록

| 파일 | 등급 | 현재 코드로 실행 | 용도 |
|---|---|---|---|
| `pipeline/configs/catfish_fPanHyp1.pri.json` | 표준 | 가능(기존 기준 대조) | catfish 6샘플 표준 분석 |
| `pipeline/configs/annotation_only.example.json` | 1 | 가능(기존 기준 대조, 10/10 PASS) | annotation-only fallback 회귀 시험 |
| `pipeline/configs/planb_tier1_annotation_only.example.json` | 1 | 가능(`SKIPPED`) | 외부 기준 없는 Plan B 등급 1 운영 예시 |
| `pipeline/configs/planb_tier2_denovo_shallow.example.json` | 2 | 가능(reuse_existing 실측 검증) | annotation/DB 없음, seeding + canonical GT-AG & support≥3 |
| `pipeline/configs/planb_tier3_internal_panel.example.json` | 3 | 가능(다중 샘플 실측 검증) | 내부 반복 패널, panel_known/sample_private 분류 |

### 2.6 리포트 문구 요약

```text
# 등급 1 (annotation-only)
DB 없는 종: annotation 기준만 적용, truly novel 판정 불가

# 등급 2 (annotation도 없음, de novo shallow)
참조 대비 검증 불가: de novo shallow mode(seeding 기반, canonical GT-AG + support≥3) 결과이며, 신규 junction 공개 주장에 사용하지 않습니다.

# 등급 3 (다중 샘플 내부 기준 패널)
내부 기준 패널(본인 샘플 반복 관찰) 기준이며 독립 검증이 아닙니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다. 신규 junction 공개 주장에는 사용하지 않습니다.

# 외부 기준이 없을 때 verification
검증 상태: SKIPPED ... self_validation_status=PASS ... external_comparison=SKIPPED
```

## 3. 공통 한계와 운영 체크리스트

- DB를 꾸미지 않습니다. annotation/measurement DB가 없으면 없는 그대로 등급 1·2로 내려갑니다.
- 등급 2의 seeding 기반 결과는 참조 대비 검증 불가이며, 등급 3의 내부 기준 패널은 독립 검증이 아닙니다. 두 경우 모두 신규 junction 공개 주장에 쓰지 않습니다.
- 등급 3은 같은 종 샘플 2개 이상이 필요하며, 단독 샘플은 stage 01/05에서 FAIL합니다.
- 등급 2·3의 `reuse_existing` 경로는 catfish 6샘플 기존 junction TSV로 실측 검증했습니다. `full` 정렬 경로는 빈 GTF scaffold + junction/exon cache 생략 명령을 생성하고 컴파일 확인만 했으며, 신규 정렬은 실행하지 않았습니다. 실제 full 검증 전에는 aligner가 빈 guide GTF로 정상 동작하는지 소규모 확인이 필요합니다.
- RT-PCR/직접 서열 등 독립 실험 검증은 이 표준 파이프라인의 별도 단계입니다.
- unfiltered DB는 catfish panel 5개 chromosome만 수집되어 whole-genome exact가 아닙니다. panel 밖은 unfiltered 미검증입니다.
- 현재 검증된 종은 `Pangasianodon hypophthalmus` 하나입니다. 다른 종은 config 교체 후 자체 검증이 필요합니다.
- 보호 경로(`out/full_samples`, `out/audit`, `out/sweep`, `out/junctiondb`, `scripts` 등)는 수정하지 않고, 검증 출력은 `out/standard_check/`, 문서는 `pipeline/`과 `docs/STANDARD_ANALYSIS.md`에만 기록합니다.
