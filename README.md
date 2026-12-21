# 다나그린 그린바이오 공개 성과물 저장소

- **사업**: 다나그린 그린바이오 지원사업 성과물 정리
- **포함 범위**: 성과물 16건 중 **13번 보고서를 제외한 15건**(소프트웨어 14건 + 문헌·지식 DB 1건) 중 **공개 가능한 부분**
- **성과물 성격**: 모두 **in-silico(문헌·공개 데이터 기반)** 결과다. 웻랩 실측은 포함하지 않으며, 실측이 없는 항목은 `in_silico_literature_based` / `NOT_WET_LAB_MEASURED`로 표기한다.
- **라이선스**: 별도 라이선스 표기가 없으므로 **모든 권리 유보**. `LICENSE` 파일은 두지 않는다. 외부 오픈소스 구성요소는 각 라이선스를 따른다.
- **공개 범위**: **GPU 연산 핵심 구현은 지재권 사유로 비공개**다. 이 저장소에는 인터페이스 설명, 입출력 규격, 결과 요약, CPU 경로와 대체 실행 방법만 둔다. 자세한 목록은 [`PUBLIC_SCOPE.md`](PUBLIC_SCOPE.md)에 있다.
- **전체 구현**: GPU 핵심 구현과 내부 운영 자산은 **전체 구현 비공개 저장소**에서 관리한다.

## 1. 이 저장소는 무엇인가

문헌·지식 DB에서 시작해 가상세포, 후보 선별, 디지털 트윈·시뮬레이션, 검증으로 이어지는 DryLab 운영 파이프라인의 공개 가능한 산출물을 모은 곳이다. 각 결과는 **① 실측 사실(Empirical Facts)**, **② 모델 추정(Model Estimates)**, **③ 불확실성/신뢰구간(Uncertainties & Confidence Intervals)**을 분리한다.

공개 저장소가 제공하는 운영 노하우:

- **문헌 파라미터와 가정 분리**: 파라미터 92개와 가정 39개를 등록부로 나누고, 문헌 근거 비율(`literature_sourced_share`) 0.435를 기록한다.
- **fail-closed 검증**: 기준 미달, 근거 누락, 입력 불일치, 라이선스 미상 모델은 기본 차단한다.
- **후보 선별과 라이선스 정책**: 모델·perturbation 후보를 공개 가능/비공개 연구 전용/제외로 분리하고 사유를 남긴다. 라이선스 미상은 공개 대상에서 제외한다.
- **증거 추적성**: 입력·출력 SHA-256, 판정식, 검증 JSON, 실행 요약 문서를 함께 남긴다.
- **RNA-seq 3분류·Plan B**: 새 junction을 3분류하고, 기존 대조 기준이 없는 종을 위한 운영 모드 3종(annotation-only, de novo shallow, internal panel)을 제공한다.

문서는 `docs/`와 `PUBLIC_SCOPE.md`를 본다.

## 2. 15개 성과물 대응표

| 번호 | 성과물 | 공개 저장소 위치 | 공개 제외·비고 |
|---:|---|---|---|
| 1 | 바이오리액터 디지털 트윈 모델 | `digital_twin/libs/drylab_bioreactor_*.py`, `digital_twin/gpu_20261217/` | CPU 모델·입력·CPU 기준 결과·GPU 결과 요약 포함. GPU 엔진·HIP 커널·GPU 러너·바이너리 빌드 제외 |
| 2 | 배양육 공정 시뮬레이터 | `digital_twin/libs/drylab_cultivated_meat_*.py`, `biomass_sim/results/` | CPU 라이브러리와 GPU 몬테카를로 결과 JSON 포함. GPU 시뮬레이터 스크립트 제외. 원본 CPU 시뮬레이터 파일은 원본에 없어 미확인 |
| 3 | 가상세포 플랫폼 | `virtual_cell/domains/`, `virtual_cell/gpu_20261217/results/` | CPU 도메인 모듈과 GPU 비교 결과 요약 포함. GPU 구현 스크립트·h5ad·모델 가중치 제외 |
| 4 | 유전자 조절망 용량 스윕 도구 | `virtual_cell/grn_sweep_gpu/inputs/`, `virtual_cell/grn_sweep_gpu/results/` | 입력 필터 규격·비교 결과 포함. GPU 스윕 스크립트와 대용량 `.npz` 입력 제외 |
| 5 | 후보 선별 절차 | `virtual_cell/candidate_gate/` | Rust 게이트 전체 소스·실제 입력·실행 결과·자동 검증 27/27 PASS 포함. GPU 미사용 |
| 6 | 펩타이드 설계·평가 프로그램 | `peptide/libs/`, `peptide/dynamic_ensemble/configs/` | CPU 라이브러리와 설정 예시 포함. GPU 워커·동적 앙상블 구현·외부 GPU 도구 호출 러너 제외 |
| 7 | 불확실성 정량화·펩타이드 디지털 트윈·도킹 구성 | `peptide/libs/`, `peptide/uq_mc_gpu/inputs/`, `peptide/uq_mc_gpu/results/`, `peptide/binding_gpu/README.md` | UQ 입출력 규격·결과 요약과 CPU 라이브러리 포함. GPU UQ/결합 엔진·워커·러너 제외. binding 결과 JSON은 원본 경로에 없어 미확인 |
| 8 | 문헌·지식 DB | `db/` | 파이프라인·스키마·통계 요약 포함. SQLite DB 본체, 벡터 인덱스, 문헌 PDF 원문 제외 |
| 9 | AI 연구 도우미 | `assistant/modules/` | AI-M 원장·에이전트 CLI·추론 모듈 포함. 내부 운영 대시보드(`assistant/dashboard/`)는 내부 정보라 제외 |
| 10 | RNA-seq 하이브리드 정렬기 | `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md` | 인터페이스·입출력 규격·정확도 결과 요약만 공개. C++/HIP 정렬기 소스와 GASAL2 헤더(`rnaseq/src/`)는 제외 |
| 11 | RNA-seq 3분류 junction 게이트 | `rnaseq/pipeline/` | 표준 분석 파이프라인·3분류 게이트·리포트 코드(CPU)와 설정 포함 |
| 12 | RNA-seq Plan B 3모드 | `rnaseq/pipeline/configs/planb_tier*.example.json`, `rnaseq/pipeline/` | annotation-only, de novo shallow, internal panel 설정 예시와 문서 포함. 전체 정렬 실행에는 비공개 GPU 정렬기 바이너리 필요 |
| 14 | in-silico 통합 운영 스택 | `virtual_cell/stack/STACK_SUMMARY.md`, `virtual_cell/README.md` | 4단계 통합 결과 요약 포함. GPU 통합 러너 스크립트 제외 |
| 15 | 문헌 기반 300L 공정 디지털 트윈 | `digital_twin/literature_300l/` | CPU 트윈(`scripts/twin_300l.py`), 파라미터 DB, 입력·결과 JSON 포함. GPU HIP 커널·GPU 엔진·GPU 러너 제외 |
| 16 | GPU 적용 모듈 6종·사업계획 보완 | `digital_twin/business_plan_gaps_20261217/inputs/`, `results/`, `scripts/ph_extended_twin.py`, `scripts/surrogate_v1.py` | 입력·결과 요약·CPU 모델 포함. `gpu_modules/immediate_6/` 전체(GPU 모듈 6종)와 GPU 빌드 스크립트 제외 |

13번 보고서는 요청 범위에서 제외했다.

## 3. 실행 가능한 부분 (CPU)

기본 요구사항: Python 3.11+ (검증 환경 3.14.10), `numpy`, `pytest`. Rust 게이트는 `cargo`가 필요하다(외부 crate 0개).

```bash
# 0) 최소 CPU 스모크 테스트 (외부 데이터·GPU 불필요)
python3 -m pytest tests -q

# 1) 후보 분리 게이트 (Rust, CPU 1코어)
cd virtual_cell/candidate_gate/rust_gate
cargo test --offline
cargo build --release --offline
cd ..
taskset -c 0 rust_gate/target/release/candidate-gate \
  --candidates inputs/candidates.json \
  --rules inputs/rules.json \
  --models inputs/models.json \
  --out-dir /tmp/candidate_gate_out
python3 scripts/test_gate.py   # 27개 자동 검증, 27/27 PASS

# 2) CPU 트윈 라이브러리 import 확인
PYTHONPATH=digital_twin/libs:digital_twin/literature_300l/scripts \
  python3 -c "import twin_300l, parameter_db; print('ok')"
```

CPU로 바로 실행되지 않는 부분:

- **RNA-seq 표준 분석**: `rnaseq/pipeline/run_pipeline.py --config pipeline/configs/planb_tier2_denovo_shallow.example.json --mode reuse_existing --outdir /tmp/planb_tier2`는 준비된 junction 산출물과 데이터 경로가 필요하다. `full` 모드는 비공개 GPU 정렬기 바이너리가 필요하다. 설정의 `data/...` 경로는 사용 환경에 맞게 바꾼다.
- **GPU 산출물 재현**: GPU 핵심 구현이 비공개이므로 이 저장소에서 GPU 재실행은 할 수 없다. 보존된 결과 JSON과 요약 문서로 결과만 확인할 수 있다.
- **FastQ/참조 게놈/OmniPath/세포 데이터/모델 가중치**: 저장소에 넣지 않았으므로 `docs/DATA-AND-SECRETS.md`의 재생성 방법을 따른다.

## 4. 공개에서 제외한 GPU 핵심 구현 범위

GPU 핵심 구현은 **지재권 사유로 비공개**다. 이 저장소의 작업 트리와 Git 이력에는 아래가 없다. 전체 파일 목록은 [`PUBLIC_SCOPE.md`](PUBLIC_SCOPE.md)에 있다.

- HIP/ROCm 커널: `*.hip`, `digital_twin/literature_300l/scripts/hip_*`, `digital_twin/gpu_20261217/scripts/hip_ode_kernels.hip`, `digital_twin/business_plan_gaps_20261217/scripts/hip_ode_kernels.hip`
- GPU 엔진·러너·템플릿: `gpu_template.py`, `gpu_twin_engine.py`, `gpu_300l_engine.py`, `run_*_gpu.py`, `verify_and_summarize.py`, `run_stack_smoke.py`
- GPU 가속 모듈 6종: `gpu_modules/immediate_6/` 전체
- 가상세포·GRN·UQ·결합·동적 앙상블 GPU 구현: `virtual_cell_gpu.py`, `flow_gradient_probe.py`, `grn_sweep_gpu.py`, `uq_mc_gpu.py`, `binding_engine.py`, `g1_*`, `g2_*`, `g3_*`, `dynamic_ensemble_peptide.py`, `dynamic_ensemble_audit_loop.py`, `worker_dynamic_ensemble_peptide.py`
- 배양육 GPU 시뮬레이터: `biomass_sim/scripts/biomass_sim_gpu.py`
- RNA-seq C++/HIP 하이브리드 정렬기와 GASAL2 헤더: `rnaseq/src/` 전체
- GPU 워커·외부 GPU 도구 호출 러너: `peptide/runners/` 전체, `peptide/binding_gpu/scripts/`, `peptide/binding_gpu/engine_integration/`
- GPU 결과 재현용 실험 스크립트: `virtual_cell/gpu_20261217/scripts/`, `virtual_cell/grn_sweep_gpu/scripts/`, `peptide/uq_mc_gpu/scripts/`

대신 남긴 것: 입력 스펙, 비교 결과 요약 JSON/MD, CPU 모델·라이브러리, CPU 기준 결과, 후보 게이트 전체 소스.

## 5. 데이터·DB 재생성 방법

저장소에는 대용량 데이터, DB 본체(`*.sqlite`, `*.db`), 벡터 인덱스, 모델 가중치, 원본 문헌 PDF, GPU 바이너리(`*.so`), FASTQ, 참조 게놈/GTF, `.npz`/`.h5ad`를 넣지 않았다.

- **문헌·지식 DB**: `db/schema/`의 스키마를 빈 SQLite에 적용하고 `db/pipeline/` 파이프라인을 실행해 재생성한다. 원본 Zotero/OpenAlex/RIS/공개 문헌 메타데이터와 내부 워크스페이스 문서가 입력이다. 수치 요약은 `db/DB_SUMMARY.md`에 있다.
- **RNA-seq**: NCBI/Ensembl에서 참조 FASTA·GTF와 공개 FASTQ를 내려받고 `rnaseq/pipeline/sample_sheets/catfish_6_samples.tsv`의 `data/...` 경로를 실제 경로로 바꾼 뒤 파이프라인을 실행한다. `full` 모드 정렬에는 비공개 정렬기 바이너리가 필요하고, 공개 범위에서는 `reuse_existing` 또는 `verification.skip=true` 설정으로 게이트·리포트 단계를 검토할 수 있다.
- **가상세포/GRN**: OmniPath 스냅샷(`omnipath_snapshot.json`)과 공개 세포 데이터(AIVC/VCC2026 등)를 각 라이선스에 따라 내려받아 `data/` 아래에 둔다. 대용량 입력과 모델 가중치는 저장소 밖에서 관리한다.
- **디지털 트윈/배양육**: 입력 스펙은 `digital_twin/**/inputs/`에 있다. CPU 모델은 `digital_twin/libs/`와 `digital_twin/literature_300l/scripts/twin_300l.py`로 실행한다. GPU 실행은 비공개 구현이 필요하다.
- **펩타이드/UQ**: 입력 규격은 `peptide/uq_mc_gpu/inputs/`과 `peptide/dynamic_ensemble/configs/`에 있다. CPU 라이브러리는 `peptide/libs/`에 있다.
- **후보 게이트**: 입력 3종(`candidates.json`, `rules.json`, `models.json`)이 저장소에 있으므로 추가 데이터 없이 CPU에서 바로 실행된다.

## 6. 외부 오픈소스 라이선스 표기

자체 작성 코드는 별도 라이선스 표기가 없으므로 모든 권리가 유보된다. 외부 도구·라이브러리는 저장소에 바이너리·가중치를 넣지 않았고, 아래 라이선스를 따른다. 자세한 내용은 [`docs/THIRD-PARTY-LICENSES.md`](docs/THIRD-PARTY-LICENSES.md)를 본다.

| 도구/라이브러리 | 라이선스 | 사용 위치 | 저장소 포함 |
|---|---|---|---|
| AutoDock Vina / Vina-GPU 2.1 | Apache-2.0 | 펩타이드 도킹 관련 문서·인터페이스 | 바이너리 미포함 |
| GROMACS (HIP 빌드) | LGPL-2.1+ | 동적 앙상블 MD 인터페이스 | 미포함 |
| OpenMM / OpenFE | MIT(코어), GPU plugin LGPL / MIT | FEP 경로 설명 | 미포함 |
| AmberTools | 혼합(GPL/LGPL 등) | OpenFE 구성요소 | 미포함 |
| ThermoMPNN / LigandMPNN / ProteinMPNN / ESMFold / ESM3-open | MIT(공식 문서 기준) | 펩타이드 안정성·구조 설계 | 코드·가중치 미포함 |
| LightDock | GPLv3 | 연구 도킹 대안 | 미포함 |
| Cellpose-SAM | BSD-3-Clause | 세포 이미징 대안 | 미포함 |
| Qwen2.5 / PEFT | Apache-2.0 | 생물의학 QA 실험 | 가중치 미포함 |
| NumPy / pandas / SciPy | BSD-3-Clause | 런타임·테스트 의존성 | 미포함(환경 설치) |
| pytest | MIT | 테스트 도구 | 미포함(환경 설치) |
| GASAL2 | **미확인**(원본 헤더에 라이선스 문구 없음) | RNA-seq 정렬기 참조 | 소스·라이브러리 모두 미포함 |
| OpenAlex / ChEMBL / PubChem / PDB / NCBI / Ensembl / GSE301119 | 각 공개 데이터 약관 | 문헌·분자·참조 데이터 | 데이터 미포함 |

## 7. 저장소 구조

```text
danagreen-greenbio/
├── README.md                     # 이 문서
├── PUBLIC_SCOPE.md               # 공개/비공개 경계와 제외 목록
├── ASSUMPTIONS.md                # 가정 39개 처리 방식
├── VERIFICATION.md               # in-silico 기준 C1–C6, 판정식
├── conftest.py / tests/          # CPU 스모크 테스트
├── .gitignore / .gitleaks.toml
├── docs/
│   ├── OPERATING-PIPELINE.md
│   ├── ASSUMPTIONS-SOURCES-RESIDUALS-VERIFICATION.md
│   ├── GPU-GFX1150.md            # GPU 원칙·공개 범위·결과 요약
│   ├── THERMAL-GUARD.md
│   ├── DATA-AND-SECRETS.md
│   ├── THIRD-PARTY-LICENSES.md
│   └── DELIVERABLES.md
├── digital_twin/                 # 1·15·16 CPU 트윈·입력·결과 요약
├── biomass_sim/                  # 2 결과 요약
├── virtual_cell/                 # 3·4·5·14 도메인·후보 게이트·결과 요약
├── peptide/                      # 6·7 CPU 라이브러리·UQ/결합 요약·설정 예시
├── assistant/                    # 9 AI-M 원장·에이전트 CLI·추론 모듈
├── rnaseq/                       # 10·11·12 표준 분석 파이프라인·Plan B·정렬기 인터페이스
├── db/                           # 8 문헌·지식 DB 스키마·파이프라인·요약
└── examples/                     # 작은 예시 안내
```

## 8. 라이선스 고지

**별도 라이선스 표기가 없으므로 모든 권리 유보.** 이 저장소의 어떤 부분도 권리자의 서면 허가 없이 복제, 배포, 수정, 재사용할 수 없다. 다만 외부 오픈소스 구성요소와 공개 데이터는 각 원 제공자의 라이선스·약관을 따른다.
