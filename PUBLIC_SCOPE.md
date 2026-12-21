# 공개 범위와 비공개 경계 (PUBLIC_SCOPE)

## 1. 핵심 원칙

- **GPU 연산 핵심 구현은 지재권 사유로 비공개한다.**
- 이 저장소에는 공개해도 되는 부분만 둔다: 인터페이스 설명, 입출력 규격, 결과 요약, CPU 경로 또는 대체 실행 방법.
- 개인정보·내부정보(실명, 개인 이메일, 전화번호, 계정 ID, 로컬 절대경로, 내부 IP, 호스트명, 토큰·키, 내부 문서 원문)는 넣지 않는다.
- Git 이력은 기존 비공개 저장소의 이력을 복사하지 않는다. 정리된 파일만으로 새 이력을 만든다.
- 전체 구현은 별도의 비공개 저장소에서 관리한다.

## 2. 공개 포함 범위

- `digital_twin/`: CPU 바이오리액터·배양육 라이브러리, 300L CPU 트윈과 파라미터 DB, 입력 스펙, CPU 기준 결과와 GPU 결과 요약 JSON, 사업계획 보완 CPU 모델·결과 요약
- `biomass_sim/results/`: 배양육 몬테카를로 GPU 실행 결과 요약 JSON
- `virtual_cell/`: CPU 도메인 모듈, Rust 후보 선별 게이트 전체 소스·입력·결과·검증, GPU 비교 결과 요약, GRN 입력 필터·결과 요약, 통합 스택 결과 요약
- `peptide/`: CPU 라이브러리(`libs/`), UQ 입출력·결과 요약, 결합 결과 요약, 동적 앙상블 설정 예시
- `assistant/modules/`: AI-M 원장, 에이전트 CLI, 추론 모듈
- `rnaseq/pipeline/`, `rnaseq/scripts/`, `rnaseq/docs/STANDARD_ANALYSIS.md`, `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md`: 표준 분석·3분류·Plan B·CPU 스크립트·정렬기 인터페이스/결과 요약
- `db/`: 스키마, 파이프라인 참조 코드, 통계 요약
- `docs/`, `tests/`, `examples/`, `ASSUMPTIONS.md`, `VERIFICATION.md`, `README.md`, `PUBLIC_SCOPE.md`

## 3. 공개 제외 GPU 핵심 구현 목록

아래 파일은 작업 트리와 Git 이력에 포함하지 않았다. 전부 지재권 보호 대상인 실제 가속 구현, GPU 실행·빌드·워커·템플릿, 또는 이를 포함한 실험 디렉터리다.

### 3.1 HIP/ROCm 커널과 GPU 엔진·러너·템플릿

- `digital_twin/literature_300l/scripts/gpu_300l_engine.py`
- `digital_twin/literature_300l/scripts/gpu_template.py`
- `digital_twin/literature_300l/scripts/gpu_twin_engine.py`
- `digital_twin/literature_300l/scripts/hip_300l_kernels.hip`
- `digital_twin/literature_300l/scripts/hip_ode_kernels.hip`
- `digital_twin/literature_300l/scripts/run_300l_scenarios.py`
- `digital_twin/literature_300l/scripts/extend_assumption_sensitivity.py`
- `digital_twin/literature_300l/scripts/validate_300l.py`
- `digital_twin/gpu_20261217/scripts/gpu_template.py`
- `digital_twin/gpu_20261217/scripts/gpu_twin_engine.py`
- `digital_twin/gpu_20261217/scripts/hip_ode_kernels.hip`
- `digital_twin/gpu_20261217/scripts/run_cell_biomanufacturing_gpu.py`
- `digital_twin/gpu_20261217/scripts/run_digital_twin_gpu.py`
- `digital_twin/gpu_20261217/scripts/run_multiverse_gpu.py`
- `digital_twin/gpu_20261217/scripts/run_scaleup_gpu.py`
- `digital_twin/gpu_20261217/scripts/verify_and_summarize.py`
- `digital_twin/gpu_20261217/scripts/cpu_reference.py` (제외한 `gpu_template` import)
- `digital_twin/gpu_20261217/scripts/run_non_gpu_targets.py` (제외한 `gpu_template` import)
- `digital_twin/business_plan_gaps_20261217/scripts/build_surrogate_dataset.py`
- `digital_twin/business_plan_gaps_20261217/scripts/cps_cross_validation.py`
- `digital_twin/business_plan_gaps_20261217/scripts/gpu_template.py`
- `digital_twin/business_plan_gaps_20261217/scripts/gpu_twin_engine.py`
- `digital_twin/business_plan_gaps_20261217/scripts/hip_ode_kernels.hip`
- `digital_twin/business_plan_gaps_20261217/scripts/media_cost_scenarios.py`
- `digital_twin/business_plan_gaps_20261217/scripts/ph_extension_runner.py`
- `biomass_sim/scripts/biomass_sim_gpu.py`
- `virtual_cell/gpu_20261217/scripts/compare_results.py`
- `virtual_cell/gpu_20261217/scripts/flow_gradient_probe.py`
- `virtual_cell/gpu_20261217/scripts/virtual_cell_gpu.py`
- `virtual_cell/grn_sweep_gpu/scripts/build_inputs.py`
- `virtual_cell/grn_sweep_gpu/scripts/compare_results.py`
- `virtual_cell/grn_sweep_gpu/scripts/grn_sweep_gpu.py`
- `virtual_cell/stack/scripts/run_stack_smoke.py`
- `virtual_cell/stack/scripts/check_stack.py`

### 3.2 GPU 가속 모듈 6종

`gpu_modules/immediate_6/` 전체를 제외했다. 스크립트 목록:

- `gpu_modules/immediate_6/scripts/b15_workers_gpu.py`
- `gpu_modules/immediate_6/scripts/b1_drylab_docking_gpu.py`
- `gpu_modules/immediate_6/scripts/b1_one_call.py`
- `gpu_modules/immediate_6/scripts/b3_tgfb_nano_gpu.py`
- `gpu_modules/immediate_6/scripts/b5_c8_gpu.py`
- `gpu_modules/immediate_6/scripts/b6_worker_vina_gpu.py`
- `gpu_modules/immediate_6/scripts/check_results.py`
- `gpu_modules/immediate_6/scripts/e2_berkanapack_vina_adapter.py`
- `gpu_modules/immediate_6/scripts/gpu_template.py`
- `gpu_modules/immediate_6/scripts/summarize.py`
- `gpu_modules/immediate_6/scripts/vina_cli_shim.py`
- `gpu_modules/immediate_6/scripts/vina_cpu_cli.py`
- `gpu_modules/immediate_6/scripts/vina_gpu_adapter.py`
- `gpu_modules/immediate_6/scripts/worker_vina_gpu.py`
- `gpu_modules/immediate_6/results/*`, `gpu_modules/immediate_6/SUMMARY.md` (내부 경로·호스트 로그 포함)

### 3.3 펩타이드 GPU 엔진·워커·러너

- `peptide/uq_mc_gpu/scripts/build_inputs.py`
- `peptide/uq_mc_gpu/scripts/compare_results.py`
- `peptide/uq_mc_gpu/scripts/ode_parity.py`
- `peptide/uq_mc_gpu/scripts/uq_mc_gpu.py`
- `peptide/binding_gpu/scripts/binding_engine.py`
- `peptide/binding_gpu/scripts/g1_pairwise_energy_gpu.py`
- `peptide/binding_gpu/scripts/g1_worker.py`
- `peptide/binding_gpu/scripts/g2_affinity_gpu.py`
- `peptide/binding_gpu/scripts/g2_worker.py`
- `peptide/binding_gpu/scripts/g3_hardware_worker.py`
- `peptide/binding_gpu/scripts/gpu_template.py`
- `peptide/binding_gpu/engine_integration/engine_integration.py`
- `peptide/binding_gpu/engine_integration/run.sh`
- `peptide/binding_gpu/engine_integration/SUMMARY.md`
- `peptide/binding_gpu/tests/test_binding_gpu_feasibility.py`
- `peptide/dynamic_ensemble/dynamic_ensemble_peptide.py`
- `peptide/dynamic_ensemble/dynamic_ensemble_audit_loop.py`
- `peptide/dynamic_ensemble/workers/worker_dynamic_ensemble_peptide.py`
- `peptide/dynamic_ensemble/DYNAMIC-ENSEMBLE-PEPTIDE-20261218.md`
- `peptide/dynamic_ensemble/DYNAMIC-ENSEMBLE-PEPTIDE-USAGE-20261218.md`
- `peptide/runners/run_e2e_mc_uq_pipeline.py`
- `peptide/runners/run_nanopeptide_design_convergence.py`
- `peptide/runners/run_peptide_digital_twin.py`
- `peptide/runners/screen_nanopeptides.py`
- `peptide/binding_gpu/SUMMARY.md` (GPU 엔진 구현 상세)
- `peptide/binding_gpu/engine_integration/SUMMARY.md`
- `peptide/binding_gpu/inputs/data_sha256.txt` (내부 경로 포함)
- `peptide/uq_mc_gpu/README.md` (GPU 구현 상세)

### 3.4 RNA-seq GPU 하이브리드 정렬기

`rnaseq/src/` 전체를 제외했다.

- `rnaseq/src/Makefile`
- `rnaseq/src/main.cpp`
- `rnaseq/src/gasal_batch.hpp`
- `rnaseq/src/gpu_seed.hpp`
- `rnaseq/src/minimizer.hpp`
- `rnaseq/src/seq_io.hpp`
- `rnaseq/src/splice.hpp`
- `rnaseq/src/streaming.hpp`
- `rnaseq/src/gasal2/include/args_parser.h`
- `rnaseq/src/gasal2/include/ctors.h`
- `rnaseq/src/gasal2/include/gasal.h`
- `rnaseq/src/gasal2/include/gasal_align.h`
- `rnaseq/src/gasal2/include/gasal_header.h`
- `rnaseq/src/gasal2/include/gasal_kernels.h`
- `rnaseq/src/gasal2/include/host_batch.h`
- `rnaseq/src/gasal2/include/interfaces.h`
- `rnaseq/src/gasal2/include/res.h`

추가 제외: `rnaseq/docs/GPU_HYBRID_EVALUATION.md`, `rnaseq/docs/GPU_MIGRATION_CANDIDATES.md`, `rnaseq/README.md` (구현·내부 경로 상세). 대신 `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md`로 인터페이스와 결과 요약만 공개한다.

### 3.5 GPU 실험 스크립트·결과 중 내부 정보 포함 파일

- `digital_twin/gpu_20261217/scripts/verify_and_summarize.py`
- `digital_twin/gpu_20261217/scripts/cpu_reference.py` (제외한 `gpu_template` import)
- `digital_twin/gpu_20261217/scripts/run_non_gpu_targets.py` (제외한 `gpu_template` import)
- `digital_twin/gpu_20261217/GPU_BLOCKERS_RESOLVED.md` (내부 작업 경로·호스트 정보)
- `digital_twin/gpu_20261217/SUMMARY.md` (빌드 명령·내부 경로)
- `digital_twin/literature_300l/SUMMARY.md` (HIP 빌드 명령·내부 경로)
- `digital_twin/business_plan_gaps_20261217/SUMMARY.md` (내부 경로·GPU 실행 로그)
- `virtual_cell/gpu_20261217/README.md`, `virtual_cell/grn_sweep_gpu/README.md`, `virtual_cell/stack/README.md` (내부 구현·경로 상세)

### 3.6 공개 제외한 내부 운영·부가 자산

- `assistant/dashboard/` 전체: 내부 증거 폴더·작업공간 구조와 운영 화면 코드. 공개 대상에서는 제외.
- `rapipe/` 전체와 `90-dev-tools/`: GPU 장치 라우팅(torch GPU 경로)과 내부 열·프록시 운영 통합을 포함한 부가 도구. 15개 성과물 외 부가 자산이므로 공개 제외.
- `virtual_cell/candidate_gate/scripts/export_inputs.py`의 원 데이터 생성 참조는 남기되, 입력 파일 자체는 공개 가능한 정리본으로 대체.
- `rnaseq/pipeline/sample_sheets/catfish_6_samples.tsv`의 로컬 절대경로는 `data/...` 상대경로로 치환.
- `peptide/dynamic_ensemble/configs/*.json`의 내부 작업 경로는 상대 경로로 치환.

## 4. 공개 전 확인

- `LICENSE` 파일 없음(별도 라이선스 표기 없음 → 모든 권리 유보)
- gitleaks 전체 이력 0건
- 개인정보·내부경로·IP·토큰 패턴 검색 0건
- GPU 핵심 구현 파일이 작업 트리와 이력에 없음
- 클린 클론 CPU 테스트 통과
