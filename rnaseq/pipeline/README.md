# 표준 GPU 하이브리드 RNA-seq 분석 파이프라인

이 문서는 GPU 하이브리드 RNA-seq 정렬부터 junction DB 3분류 게이트, 우선 후보 strata, 최종 리포트까지
한 설정 파일과 한 명령으로 재현하는 표준 분석법을 정의합니다. 현재 `Pangasianodon hypophthalmus`
(striped catfish, fPanHyp1.pri / GCF_027358585.1) 6샘플로 검증했으며, 종이 바뀌어도 설정 파일의
종·assembly·annotation GTF·DB 목록·임계값·정렬 옵션을 교체해 쓸 수 있게 설계했습니다.

> **중요**: 이번 셋업 검증은 기존 6샘플 산출물을 **재사용(reuse_existing)** 해 게이트·리포트 단계만
> 검증한 것입니다. 새 샘플 정렬은 수행하지 않았습니다. 기존 `scripts/`, `out/full_samples/`, `out/audit/`,
> `out/sweep/`, 기존 `out/junctiondb/` 결과는 수정하지 않았고, 검증 출력은 `out/standard_check/`에만
> 생성했습니다.

## 1. 한 줄 사용법

```bash
# 현재 6샘플 기존 산출물로 표준 게이트·리포트 재현·대조 (새 정렬 없음)
python3 pipeline/run_pipeline.py \
  --config pipeline/configs/catfish_fPanHyp1.pri.json \
  --mode reuse_existing \
  --outdir out/standard_check

# annotation-only fallback 시험 (config의 DB 목록만 annotation으로 바꾼 예시)
python3 pipeline/run_pipeline.py \
  --config pipeline/configs/annotation_only.example.json \
  --mode reuse_existing \
  --outdir out/standard_check/annotation_only

# Plan B 등급 2 de novo shallow (annotation/DB 없음, 기존 seeding junction TSV 재사용)
python3 pipeline/run_pipeline.py \
  --config pipeline/configs/planb_tier2_denovo_shallow.example.json \
  --mode reuse_existing \
  --outdir out/standard_check/planb_tier2_denovo_shallow

# Plan B 등급 3 같은 종 다중 샘플 내부 반복 패널
python3 pipeline/run_pipeline.py \
  --config pipeline/configs/planb_tier3_internal_panel.example.json \
  --mode reuse_existing \
  --outdir out/standard_check/planb_tier3_internal_panel

# 새 샘플 전체 실행 (config execution.mode=full; fastp 확인/정렬/sort/BAM 검증/게이트/리포트)
python3 pipeline/run_pipeline.py \
  --config pipeline/configs/catfish_fPanHyp1.pri.json \
  --outdir out/<new_run_dir>
```

- 전체 실행은 `outdir/logs/commands.log`, `outdir/run_manifest.json`에 단계별 명령·종료코드·wall time을 남깁니다.
- 실패하거나 리포트만 다시 만들 때는 `--start-stage 05_junction_gate.py`처럼 단계부터 재개할 수 있습니다.
- 각 단계는 단독 실행도 가능합니다(2절).
- `--mode full`은 `out/full_samples`를 건드리지 않고 `outdir/work/<sample>/`에 SAM/BAM/FASTQ를 씁니다.
  현재 6샘플 검증에서는 반드시 `--mode reuse_existing`을 사용했습니다.

## 2. 단계와 입출력

| 단계 | 스크립트 | 입력 | 주요 출력 | 단독 실행 예 |
|---|---|---|---|---|
| 0 (선택) | `pipeline/stages/00_prepare_annotation_db.py` | GTF, 선택 assembly report | 정규화 strand-aware intron TSV + meta | `python3 pipeline/stages/00_prepare_annotation_db.py --gtf genes.gtf --out-tsv out/db/annotation/refseq_introns.tsv --out-meta out/db/annotation/refseq_introns.meta.json --assembly-report out/junctiondb/db/assembly_report.txt --name refseq` |
| 1 | `01_validate_config.py` | config, sample sheet, DB/GTF | `validation/config_resolved.json`, `db_manifest.tsv`, `gtf_manifest.tsv` | `python3 pipeline/stages/01_validate_config.py --config ... --mode reuse_existing --outdir ...` |
| 2 | `02_trim_input.py` | config, sample sheet, trimmed FASTQ/fastp report (또는 full이면 raw FASTQ) | `trim_qc/trim_qc.tsv`, `trim_qc.json` | `python3 pipeline/stages/02_trim_input.py --config ... --mode reuse_existing --outdir ...` |
| 3 | `03_align.py` | config, trimmed FASTQ(reuse면 기존 junction TSV) | `align/align_status.json`, `align_commands.txt`; full이면 `work/<sample>/` SAM/TSV/stats | `python3 pipeline/stages/03_align.py --config ... --mode reuse_existing --outdir ...` |
| 4 | `04_bam_metrics.py` | config, 기존 `bam_verification.json`/BAM(reuse) 또는 full이면 SAM+Docker samtools | `metrics/sample_metrics.tsv`, `thermal_provenance.tsv`, `bam_verification/*.json` | `python3 pipeline/stages/04_bam_metrics.py --config ... --mode reuse_existing --outdir ...` |
| 5 | `05_junction_gate.py` | config, junction TSV, DB TSV | `gate/junction_classified/*.tsv.gz`, `per_sample_summary.tsv`, `db_alias_summary.tsv`, `baseline_db_overlap_summary.tsv`, panel 표, transition, `gate_summary.json` | `python3 pipeline/stages/05_junction_gate.py --config ... --mode reuse_existing --outdir ...` |
| 6 | `06_priority.py` | `gate/` 산출물, config | `priority/priority_candidates.tsv`, `priority_common_all_samples.tsv`, `priority_strata.tsv`, `priority_absorption_summary.tsv`, `priority_absorption_by_sample.tsv`, `cross_sample_summary.tsv`, `priority_summary.json` | `python3 pipeline/stages/06_priority.py --config ... --mode reuse_existing --outdir ...` |
| 검증 | `pipeline/verify_reproduction.py` | 산출물 + 기존 `out/junctiondb/results`, `out/junctiondb/sensitivity/results`, `SUMMARY_TABLE.md` | `verification/reproduction_check.json/.md` | `python3 pipeline/verify_reproduction.py --config ... --mode reuse_existing --outdir ...` |
| 7 | `07_report.py` | 위 산출물 + 검증 결과 | `REPORT.md`, `provenance/provenance.json`, `provenance/script_hashes.tsv` | `python3 pipeline/stages/07_report.py --config ... --mode reuse_existing --outdir ...` |

### 단계별 산출물 경계
- `01`은 해시·경로·모드·fallback 결정을 검증합니다(실패 시 non-zero).
- `02`는 trimmed FASTQ의 gzip magic과 fastp 보고서 read 수/버전을 확인합니다. 기존 6샘플은 3GB FASTQ를
  다시 읽지 않고 magic+보고서로 확인합니다.
- `03` reuse 모드는 기존 junction TSV만 읽고 정렬기를 실행하지 않습니다. full 모드는 `out/hybrid_align`을
  `taskset -c 0`으로 1샘플씩 순차 실행하고 `logs/monitor_host.py`로 열을 기록합니다.
- `04` reuse 모드는 기존 BAM 검증 JSON을 read-only로 읽고 BAM 크기·record/idxstats/flagstat 일관성을
  재확인합니다. full 모드는 Docker `samtools`로 sort/index/quickcheck/flagstat/idxstats를 수행합니다.
- `05`는 junction별 분류 flag를 gzip TSV로 저장하고, baseline 4DB와 standard(추가 unfiltered 포함)를
  동시에 계산합니다. panel 5개 chromosome exact 표도 함께 저장합니다.
- `06`은 고정 컬럼 후보 TSV와 strata를 만들고, unfiltered 흡수/`filtered 미확인` 태그를 요약합니다.
- `07`은 `REPORT.md`와 provenance를 씁니다.

## 3. Config: 종을 바꾸려면 여기만 고칩니다

예시: `pipeline/configs/catfish_fPanHyp1.pri.json` (JSON; 외부 Python 패키지 불필요).

| 섹션 | 주요 필드 | 설명 |
|---|---|---|
| `species`, `assembly` | scientific_name, taxid, refseq_accession, name, fasta_path | 종·assembly 좌표계 |
| `annotation_sources` | name, version, release_date, gtf_path, gtf_sha256/md5, source_url, license | GTF 버전·해시·약관. `01`이 실제 해시와 대조 |
| `databases` | name, **kind**(`annotation`/`filtered`/`unfiltered`), **has_strand**, scope, path, **sha256**, version, license, source, panel_chroms(선택) | junction DB 목록. 각 DB 해시 불일치 시 fail-closed |
| `panel_chroms` | 5개 chromosome | unfiltered가 실제 수집된 panel. unfiltered DB 파일이 panel 밖 chromosome을 포함하면 fail |
| `thresholds` | high_support=3, low_support_max=2, canonical_motif=GT-AG | 우선 후보·strata 기준 |
| `alignment` | aligner_binary, index/cache/ref/gtf, passes, seed_mode, go_capture, go_capture_min_qgap, go_capture_max_span, max_cands, max_chain_cands, splice_window, max_split_plans, stream, chunk_reads, max_read_len, thermal_*, taskset_cpus | 정렬 옵션 고정 |
| `fastp`, `bam_processing` | docker_image(digest 포함), fastp 0.23.4 옵션, samtools 1.20 sort 옵션, thermal guard | 환경 의존성 |
| `execution` | mode(`full`/`reuse_existing`), sequential, max_workers=1, taskset_cpus=0, monitor_host_py, thermal_guard_py | 1코어·샘플 순차 원칙 |
| `sample_sheet` | 경로 | 샘플 시트 |
| `plan_b` | tier(`1`/`2`/`3`), internal_reference_panel(enabled, min_samples_observed, per_sample_min_support, canonical_motif, leave_one_sample_out) | Plan B 모드 선택·내부 패널 임계값. tier 2는 annotation/DB 없음, tier 3은 내부 기준 패널 모드 |
| `verification` | skip(기본 false), 기존 결과 경로 | `skip=true`면 외부 기준 대조를 `SKIPPED`로 기록. 등급 2·3은 자체 검증 check를 계속 수행해 `self_validation_status`에 PASS/FAIL을 남김 |
| `output_dir` | 기본 출력 | 결과 디렉터리 |

### 종 변경 절차
1. `species`, `assembly`, `alignment.ref_fasta/gtf/index/cache`를 새 종/assembly로 바꿉니다.
2. 새 GTF로 `00_prepare_annotation_db.py`를 실행해 정규화 intron TSV를 만들고(또는 제공 TSV 사용),
   `annotation_sources`와 `databases`의 annotation 항목에 경로·버전·sha256을 기록합니다.
3. 새 종의 filtered/unfiltered junction DB(동일 assembly 좌표)가 있으면 `kind`와 `has_strand`를 맞춰
   추가합니다. DB가 annotation뿐이면 `databases`에서 measurement DB를 빼면 **annotation-only fallback**이
   자동으로 동작합니다. annotation도 없고 DB도 없으면 `databases`와 `annotation_sources`를 비워
   **de novo shallow(등급 2)**로 자동 동작합니다. 같은 종 샘플이 2개 이상이고 내부 반복 패널을 쓰려면
   `plan_b.tier=3`과 `internal_reference_panel.enabled=true`를 설정합니다.
4. 새 샘플 시트를 만들고 `sample_sheet` 경로를 바꿉니다. 컬럼은
   `sample, raw_r1, raw_r2, trimmed_r1, trimmed_r2, fastp_report, junction_tsv, bam, existing_dir`
   (condition/timepoint/replicate는 선택 메타데이터)입니다.
5. `sampling panel`을 명시하고 unfiltered DB가 그 panel만 포함하는지 확인합니다. unfiltered가 없으면
   `panel_chroms`는 비어도 됩니다.
6. 검증 기준(`verification`)이 새 종과 맞지 않으면 새 기준 경로로 바꾸거나 `"skip": true`를 설정합니다. `skip=true`이면 `verify_reproduction.py`는 기존 catfish 기준과 비교하지 않고 `SKIPPED`로 정직하게 기록합니다(가짜 PASS 아님). 다른 종에서 catfish 기준을 그대로 두면 수치 불일치로 fail-closed됩니다.
7. **DB를 꾸미지 마세요.** 새 종에 measurement DB가 없으면 annotation-only 또는 annotation도 없으면 de novo shallow로 정직하게 보고합니다. 내부 반복 패널(등급 3)은 독립 검증이 아니며 단독 샘플에서는 지원하지 않습니다.

## 4. 분류·매칭 규칙

- **입력 junction TSV**: `chrom, intron_start, intron_end, strand, support, donor_acceptor` (1-based inclusive intron).
- **Annotation DB(strand 있음)**: `(chrom,start,end,strand)` **strand-aware** primary 매칭. 모든 DB에 대해
  `(chrom,start,end)` agnostic 민감도도 계산합니다.
- **Strand 없는 DB(NCBI SRA track 등)**: primary 매칭은 **strand-agnostic**. `has_strand`는 config와 실제
  파일을 둘 다 확인해 불일치 시 fail합니다.
- **Baseline 4DB 3분류**(`category_baseline`):
  - `annotated`: annotation DB 중 하나 이상 매칭
  - `known_but_unannotated`: annotation 없고 filtered DB 중 하나 이상 매칭
  - `truly_novel`: annotation과 filtered DB 모두 없음
- **Standard 3분류**(`category_standard`): annotation + filtered + unfiltered DB를 모두 사용.
  unfiltered만으로 새로 known이 된 경우 `unfiltered_absorbed=1`, `filtered_unconfirmed=1`
  (`filtered 미확인`)로 태그하고 `evidence_class=known_unfiltered_only_filtered_unconfirmed`로
  기록합니다. 이는 filtered-supported known보다 낮은 신뢰도 등급입니다.
- **Annotation-only fallback**: filtered/unfiltered DB가 하나도 없으면 `analysis_mode=annotation_only`로
  자동 전환합니다. 이때는 2단계(`annotated` vs `unannotated`)만 계산하고 우선 후보는 비활성화하며,
  리포트에 정확히 다음 문장을 표시합니다: **`DB 없는 종: annotation 기준만 적용, truly novel 판정 불가`**.
  `category_final`에는 `truly_novel`을 쓰지 않습니다.
- **우선 후보**: baseline truly novel & `donor_acceptor==GT-AG` & `support>=3`(샘플 내).
  `support 1~2` vs `≥3`, canonical GT-AG, 샘플 관찰 재현 수 1~6, 6샘플 공통 후보를 strata로 제시합니다.
- **고정 후보 TSV 컬럼**(모든 모드에서 동일):
  ```
  chrom, intron_start, intron_end, strand, donor_acceptor, canonical_class,
  support_stratum, n_samples, n_samples_observed, max_support, total_support,
  sample_supports, recurrence_class, common_all_samples_baseline,
  common_all_samples_augmented, is_priority_baseline, is_priority_augmented,
  unfiltered_absorbed, filtered_unconfirmed
  ```
  여기서 `n_samples`는 기존 정의와 동일하게 support≥high_support인 샘플 수이고,
  `n_samples_observed`는 canonical truly-novel junction이 관찰된 샘플 수입니다.
  `common_all_samples_*`는 support≥high_support를 모든 샘플에서 만족하는지 여부입니다.
  우선 후보 목록은 `is_priority_baseline=yes` (또는 augmented는 `is_priority_augmented=yes`)로 필터합니다.
- **Panel 밖 표기**: unfiltered DB는 panel 5개 chromosome만 포함합니다. Panel 밖 chromosome은 unfiltered
  미검증이며, standard 수치는 보수적 partial 결과입니다. 이 사실은 `gate_summary.json`,
  `priority_summary.json`, `REPORT.md`에 남습니다.

## 5. 현행 확정 정렬 기본값과 주의

기존 6샘플 `out/full_samples/*/run_align_chain.sh` 및 `README.md` 11.2절과 동일하게 고정한 값입니다.

```
taskset -c 0 ./out/hybrid_align \
  --ref <GCF_027358585.1_fPanHyp1.pri_genomic.fna> \
  --gtf <GCF_027358585.1_fPanHyp1.pri_genomic.gtf> \
  --r1 <trimmed_1.fastq.gz> --r2 <trimmed_2.fastq.gz> \
  --index index/hybrid_k15_w10.idx --junc-cache index/junctions.bin --exon-cache index/exons.bin \
  --passes 2 --seed-mode gpu --go-capture \
  --go-capture-min-qgap 30 --go-capture-max-span 200000 \
  --max-cands 6 --max-chain-cands 10 --splice-window 5 --max-split-plans 4 \
  --stream --chunk-reads 50000 --max-read-len 101 \
  --thermal-limit-c 88 --thermal-abort-c 95 --thermal-sleep-s 10
```

- `--go-capture-min-qgap`(30)와 `--go-capture-max-span`(200000)은 aligner 내부 기본값과 같고, 표준 config는
  재현성을 위해 **명시적으로** 인자에 넣습니다.
- **정렬 옵션을 바꾸면 결과가 달라집니다.** 특히 go-capture on/off, qgap/span, passes, max-read-len,
  splice-window는 junction 집합·support·후보 수에 영향을 줍니다. 옵션을 바꿀 때는 config 버전을 올리고
  `verify_reproduction.py`로 기존 기준과의 차이를 기록하세요.
- 열 가드: aligner 내부 limit 88°C / abort 95°C / sleep 10s. fastp는 0.23.4, `--detect_adapter_for_pe --thread 8`
  (기존 복구 실행 가드 75/70/95°C), Docker `rnaseq-tools:local` 사용. BAM sort/index는 같은 Docker의
  samtools 1.20, `-@4 -m 2G`(guard 82/76/95°C), 컨테이너 `--cpuset-cpus 0`으로 고정했습니다.
- 샘플은 **순차 실행(1 worker)** 이 원칙이며 config `execution.sequential=true, max_workers=1`에 반영했습니다.
- 기존 6샘플에서는 CIGAR query length 보정이 3건(WC_B2_a 2, WC_B2_b 1; leading soft-clip +1, M/N/D 불변) 있었고,
  표준 리포트는 이를 `cigar_repairs`로 provenance에 기록합니다. 새 정렬 full mode에서는 BAM 검증 전에
  CIGAR query length 검사를 별도로 수행해야 합니다.

## 6. 환경·의존성·라이선스·약관

- **Python**: 3.11+ (검증 환경 3.14.10). JSON config 경로는 표준 라이브러리만 필요합니다. YAML은 선택적으로
  PyYAML이 있을 때만 읽을 수 있습니다.
- **GPU 하이브리드 aligner**: `out/hybrid_align` (sha256은 `validation/config_resolved.json`과 provenance에
  기록; 검증 시 `089504bb...`). HIP/GASAL2 GPU 환경과 `index/` 캐시가 필요합니다.
- **Docker**: full mode의 fastp/BAM 단계에만 필요합니다. 이미지 `rnaseq-tools:local`의 로컬 digest는
  `sha256:101966764ba2445ac1e5a8c80035535377bcb8ba113b073a2fb8662260c03459`이며 config에는 digest 참조로
  고정했습니다. 설치된 Docker가 없으면 `reuse_existing` 검증은 기존 JSON만으로 동작합니다.
- **공개 데이터 약관**:
  - NCBI RefSeq/GDV 데이터: NCBI public data, NCBI data use policy 적용. 별도 라이선스 파일 없음.
  - Ensembl Rapid Release 2023_04 GTF: Ensembl 공개 FTP 데이터, Ensembl data use/citation policy 적용.
    다운로드 MD5를 FTP `md5sum.txt`와 대조한 기존 기록을 유지합니다.
  - Human/mouse DB(GTEx, Snaptron, recount3, VastDB, SpliceVault, GENCODE 등)는 종/좌표 불일치로
    다운로드하지 않았습니다.
- **좌표 변환 불가 자원**: FishGET(GENO_Phyp_1.0 / GCF_009078355.1)와 다른 catfish assembly/T2T는
  GCF_027358585.1로의 공개 liftOver chain이 없어 제외했습니다. Raw SRA만 있는 추가 catfish RNA-seq은
  새 정렬 금지 제약 때문에 사용하지 않았습니다.
- **네트워크/다운로드**: 이번 표준 파이프라인 셋업에서는 새 다운로드를 하지 않았습니다. 기존
  `out/junctiondb/db/`와 기존 full_samples 산출물을 read-only로 사용했습니다.

## 7. 검증 결과와 한계

검증 스크립트는 아래를 자동 대조하고 `verification/reproduction_check.json/.md`를 씁니다.

- 기존 4DB `out/junctiondb/results/per_sample_summary.tsv`의 샘플별 3분류·support strata·우선 후보·합계
- 기존 `db_alias_summary.tsv`, `db_overlap_summary.tsv`의 4DB 별칭/교집합 수치
- 기존 우선 후보 TSV 34,954행의 키·support·샘플 재현 수, 6샘플 공통 1,903개, cross-sample 분포
- 기존 unfiltered panel 민감도 `panel5_summary.tsv`, `panel5_db_alias_summary.tsv`,
  `panel5_db_overlap_summary.tsv`, `panel5_transition_matrix.tsv`,
  `priority_absorption_summary.tsv`, `priority_absorption_by_sample.tsv`,
  `fullgenome_panel_unfiltered_partial_summary.tsv`
- 기존 `out/full_samples/SUMMARY_TABLE.md`의 샘플별 정렬 시간·mapped·recall/precision/F1·peak Tctl·CIGAR repairs
  - annotation-only fallback: config DB 목록이 annotation뿐인지, 정확한 fallback 문구, 6샘플 annotated 수가
  기존 4DB annotated와 일치하는지, truly_novel 미사용, 후보 TSV 헤더만인지
  - `verification.skip=true` 설정 시 외부 기준 대조 없이 `SKIPPED`로 기록되는지(등급 1 예시 config로 시험)
  - 등급 2(de novo shallow): classification rule(canonical GT-AG & support≥3), 후보 TSV, exact notice,
    `public_novel_claim_allowed=no`, 자체 검증 check PASS + 외부 대조 SKIPPED
  - 등급 3(internal_panel): panel membership·thresholds, panel_known/sample_private 분류, 단독 샘플 불가,
    exact notice, 자체 검증 check PASS + 외부 대조 SKIPPED

현재 검증에서 확인된 한계와 남은 점:
- **Unfiltered whole genome 미수집**: T2670728/T2670729는 panel 5개 chromosome만 수집했습니다
  (genome length 22.64%, 전체 junction row 23.44%). Panel 밖 24,847개 우선 후보(합집합)와 1,384개
  6샘플 공통 후보는 unfiltered 미검증입니다. Whole-genome unfiltered 수집은 별도 옵션/작업입니다.
- **Panel 대표성**: panel은 상위 5개 chromosome이라 random 표본이 아니므로 genome 외삽은 참고용 모델
  추정입니다. 실측은 panel 안 수치만입니다.
- **Unfiltered 신뢰도**: unfiltered-only 흡수는 `filtered 미확인` 태그로 분리했으며, filtered-supported
  known보다 낮은 신뢰도입니다. unfiltered-only 흡수 후보를 filtered-supported와 동일하게 취급하지 마세요.
- **추가 catfish 독립 DB 없음**: 조사 결과 좌표계가 같고 독립적인 추가 junction DB는 없었습니다.
- **RT-PCR/독립 검증은 별도 단계**: 이 파이프라인은 in-silico 게이트·후보 리포트까지이며, wet-lab 검증은
  포함하지 않습니다.
- **종 검증 범위**: 현재는 catfish 6샘플만 검증했습니다. 다른 종은 config 교체 후 자체 검증이 필요합니다.
- **STAR 비교**: 표준 게이트의 필수 단계가 아니며, 기존 6샘플은 기존 compare JSON을 재사용해
  SUMMARY_TABLE과 대조했습니다. 새 full 실행에서는 별도 STAR 비교가 없으면 compare 컬럼이 비어 있습니다.

## 8. 운영 Plan B: 기존 대조 기준이 없을 때 (등급 1·2·3 구현됨)

기존 결과 대조 기준(`out/junctiondb/results`, `SUMMARY_TABLE.md` 등)이 없는 종/실행을 위한 운영 모드입니다.
등급 1·2·3 모두 `pipeline/` 코드에 구현되어 있으며, 메인(full_3class)과 annotation-only 경로는 유지됩니다.
전체 기준 문서는 [`docs/STANDARD_ANALYSIS.md`](../docs/STANDARD_ANALYSIS.md)에 정리했습니다.

| 등급 | 상황 / analysis_mode | 구현 동작 | verification 처리 | 리포트 필수 문구 | 신규 junction 공개 주장 |
|---|---|---|---|---|---|
| 1 | annotation GTF/DB 있음, measurement DB 없음 / `annotation_only` | 2단계 `annotated`/`unannotated`; truly novel·우선 후보 비활성 | 외부 기준 없으면 `skip=true` → `SKIPPED` | `DB 없는 종: annotation 기준만 적용, truly novel 판정 불가` | 금지 |
| 2 | annotation도 없고 경험적 DB도 없음 / `denovo_shallow` | seeding 기반 junction 입력; canonical GT-AG & support≥3 후보만 올림; 탐색 후보 표·TSV 생성 | `skip=true` → 외부 대조 `SKIPPED`, 자체 검증 check PASS/FAIL 기록 | `참조 대비 검증 불가: de novo shallow mode(seeding 기반, canonical GT-AG + support≥3) 결과이며, 신규 junction 공개 주장에 사용하지 않습니다.` | 금지 |
| 3 | 같은 종 샘플 2개 이상, 외부 기준 없음 / `internal_panel` | config 임계값 이상 반복 junction으로 internal reference panel 구성; 각 junction을 `panel_known`/`sample_private`로 분류; 단독 샘플은 FAIL | `skip=true` → 외부 대조 `SKIPPED`, 자체 검증 check PASS/FAIL 기록 | `내부 기준 패널(본인 샘플 반복 관찰) 기준이며 독립 검증이 아닙니다. 단독 샘플에서는 내부 기준 패널을 구성할 수 없습니다. 신규 junction 공개 주장에는 사용하지 않습니다.` | 금지 |

### 8.1 등급 1: annotation_only
- `databases`에 measurement DB(filtered/unfiltered)가 없고 annotation DB가 있으면 자동으로 `analysis_mode=annotation_only`입니다.
- 회귀 시험은 `pipeline/configs/annotation_only.example.json`(`skip=false`), 외부 기준 없는 운영 예시는
  `pipeline/configs/planb_tier1_annotation_only.example.json`(`skip=true`)입니다.
  ```bash
  python3 pipeline/run_pipeline.py \
    --config pipeline/configs/planb_tier1_annotation_only.example.json \
    --mode reuse_existing --outdir out/standard_check/planb_tier1_annotation_only
  ```
- 리포트에는 정확히 `DB 없는 종: annotation 기준만 적용, truly novel 판정 불가`가 남고,
  `verification.skip=true`이면 `SKIPPED`로 기록됩니다.

### 8.2 등급 2: annotation도 없을 때 (de novo shallow)
- `databases=[]`와 `annotation_sources=[]`이면 stage 01이 annotation DB 부족으로 FAIL하지 않고
  자동으로 `analysis_mode=denovo_shallow`로 진행합니다. `plan_b.tier=2`로도 명시할 수 있습니다.
- `reuse_existing` 모드는 기존 seeding 기반 junction TSV를 입력으로 받아 분류·게이트·리포트를 수행합니다.
  `full` 모드는 정렬 인덱스만 사용하는 seeding 경로를 구현했습니다. aligner가 GTF의 chromosome 수를
  요구하므로 annotation/junction guide가 없는 경우 빈 GTF scaffold만 넘기고 `--junc-cache`/`--exon-cache`를
  생략해 splice/chain guide를 실질적으로 비웁니다(아래 full 경로 한계 참조).
- 게이트는 canonical GT-AG & support≥high_support(현행 3)만 `shallow_candidate`로 올리고 나머지는
  `below_shallow_threshold`로 둡니다. 결과는 `reference_status=참조 대비 검증 불가`이며
  `public_novel_claim_allowed=no`입니다. `truly_novel` 라벨·우선 후보는 만들지 않습니다.
- 산출물: `gate/denovo_shallow_summary.tsv`, `gate/denovo_shallow_candidates.tsv`,
  `gate/junction_classified/*.tsv.gz`, `gate/gate_summary.json`.
- `verification.skip=true`이면 외부 대조 check는 `SKIPPED`, 자체 검증 check(분류 규칙·후보표·리포트 문구·
  align provenance)는 PASS/FAIL로 기록됩니다. 검증 결과 `status`는 `SKIPPED`이지만
  `self_validation_status=PASS`와 `passed` 수치가 남습니다. 단독 샘플도 지원하나 공개 주장은 금지입니다.
  ```bash
  python3 pipeline/run_pipeline.py \
    --config pipeline/configs/planb_tier2_denovo_shallow.example.json \
    --mode reuse_existing --outdir out/standard_check/planb_tier2_denovo_shallow
  ```
- catfish 6샘플 기존 junction 실측 결과: 총 1,186,941 junction 중 후보 **944,062 row**(합집합 **200,196**),
  canonical support<3 **232,750**, noncanonical **10,129**; 자체 검증 **6 PASS / 0 FAIL + 외부 대조 1 SKIPPED**.

### 8.3 등급 3: 같은 종 다중 샘플 내부 기준 패널
- `plan_b.tier=3` 또는 `plan_b.internal_reference_panel.enabled=true`이면 `analysis_mode=internal_panel`입니다.
  같은 종 샘플이 **2개 이상** 필요하며, 단독 샘플은 stage 01과 stage 05에서 명시적 FAIL입니다.
- config 임계값(기본값 `min_samples_observed=2`, `per_sample_min_support=3`, canonical `GT-AG`)으로
  각 샘플에서 canonical & support≥per_sample_min_support인 junction을 모아, `min_samples_observed`개 이상
  샘플에서 반복 관찰된 junction을 **internal reference panel**로 구성합니다.
- 각 샘플 junction은 `panel_known`(패널 포함) / `sample_private`(패널 미포함)로 분류됩니다.
  `panel_known_loo`는 다른 샘플들만으로 `min_samples_observed` 문턱을 만족하는지 별도 표시합니다.
  내부 패널은 **독립 검증이 아니며**, 리포트에 그 한계를 명시하고 신규 junction 공개 주장에 쓰지 않습니다.
- 산출물: `gate/internal_panel_members.tsv`, `gate/internal_panel_summary.tsv`,
  `gate/internal_panel_summary.json`, `gate/junction_classified/*.tsv.gz`, `gate/gate_summary.json`.
- `verification.skip=true`이면 외부 대조 check는 `SKIPPED`, 자체 검증 check(샘플 수·패널 임계값·패널 일관성·
  panel_known/sample_private 분류·리포트 문구)는 PASS/FAIL로 기록됩니다. `status=SKIPPED`,
  `self_validation_status=PASS`입니다.
  ```bash
  python3 pipeline/run_pipeline.py \
    --config pipeline/configs/planb_tier3_internal_panel.example.json \
    --mode reuse_existing --outdir out/standard_check/planb_tier3_internal_panel
  ```
- catfish 6샘플 기존 junction 실측 결과: 내부 패널 **167,912** junction; 총 1,186,941 junction 중
  `panel_known` **957,269 row**, `sample_private` **229,672 row**; 자체 검증 **6 PASS / 0 FAIL + 외부 대조 1 SKIPPED**.

### 8.4 verification 처리와 config 예시
- 등급 2·3의 config는 `"verification": {"skip": true}`입니다. `verify_reproduction.py`는 외부 기준 대조를
  `SKIPPED`로 기록하고, 모드별 자체 검증 check PASS/FAIL을 함께 남깁니다. 자체 검증 FAIL이 있으면 exit 1입니다.
- 등급 1의 `skip=true`는 기존처럼 `SKIPPED 0/1` check 하나만 기록합니다(PASS로 위장하지 않음).
- 메인 catfish 기존 기준 대조(**15/15 PASS**)와 annotation-only fallback 회귀(**10/10 PASS**)는 유지됩니다.
- 예시 config 목록:
  - `pipeline/configs/annotation_only.example.json`: 등급 1 회귀 검증(기존 기준 대조, 10/10 PASS)
  - `pipeline/configs/planb_tier1_annotation_only.example.json`: 등급 1, 외부 기준 없음(`skip=true` → `SKIPPED`)
  - `pipeline/configs/planb_tier2_denovo_shallow.example.json`: 등급 2 실행 가능 예시
  - `pipeline/configs/planb_tier3_internal_panel.example.json`: 등급 3 실행 가능 예시
- **full 정렬 경로 한계**: 등급 2·3의 `reuse_existing` 경로는 catfish 6샘플로 실측 검증했습니다.
  `full` 경로는 빈 GTF scaffold + junction/exon cache 생략 명령을 생성하고 `py_compile`까지 확인했지만,
  신규 정렬 실행은 지시에 따라 수행하지 않았습니다. 실제 full 검증 전에는 aligner가 빈 guide GTF로
  정상 동작하는지 소규모 확인이 필요합니다.
- 공통 한계: unfiltered whole-genome 미수집, RT-PCR/독립 검증은 별도 단계, 종 검증은 현재 catfish 하나입니다.
