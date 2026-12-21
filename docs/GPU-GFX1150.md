# GPU(gfx1150) 사용 원칙·공개 범위·결과 요약

> **GPU 연산 핵심 구현은 지재권 사유로 비공개다.** 이 문서에는 원칙, 인터페이스, 결과 요약만 적는다. HIP/ROCm 커널, GPU 엔진·러너·템플릿·워커, GPU 바이너리 빌드 스크립트는 이 저장소에 없다.

## 1. 대상 하드웨어와 환경 기록

- GPU: AMD Radeon 8060S Graphics (`gfx1150`), 20 CU, PyTorch device memory 81,920 MB(원본 기록)
- 소프트웨어: PyTorch `2.15.0+rocm10.2.0`, HIP 7.17
- CPU: 1코어 상한(`taskset -c 0`), 청크 스트리밍, 청크 경계 열 가드, 원자적 상태 저장·재개

## 2. 공통 운영 원칙

- **1코어 고정**: CPU 0번 코어에 고정해 발열 급등을 줄인다.
- **청크 스트리밍**: 큰 배치를 청크로 나눠 실행하고 청크 경계에서 온도를 확인한다.
- **열 가드**: 80°C pause, 75°C resume, 95°C abort(연속 2회, fail-closed). CPU Tctl과 GPU edge 온도를 함께 기록한다.
- **상태 저장·재개**: 청크별 상태를 원자적으로 저장하고 입력 해시가 같으면 완료 청크를 건너뛴다.
- **결정성**: 시드·배치·출력 해시를 기록해 같은 입력의 결과가 같은지 확인한다.
- **동치 검증**: CPU 기준 결과와 GPU 결과의 최대 차이를 허용오차와 함께 기록한다.
- **무음 CPU 폴백 없음**: GPU 필수 단계는 가속기를 사용할 수 없으면 중단한다. 공개 저장소에서는 GPU 재실행을 지원하지 않는다.

## 3. 공개 저장소에 남긴 인터페이스·규격·결과

| 성과물 | 입력 규격·예시 | 결과 요약 | CPU 경로 |
|---|---|---|---|
| 디지털 트윈 GPU 전환 | `digital_twin/gpu_20261217/inputs/` | `digital_twin/gpu_20261217/results/` (CPU 기준·GPU 결과·verification JSON) | `digital_twin/libs/` CPU 모델, CPU 기준 결과 JSON |
| 300L 문헌 트윈 | `digital_twin/literature_300l/inputs/` | `digital_twin/literature_300l/results/` | `digital_twin/literature_300l/scripts/twin_300l.py`, `parameter_db.py` |
| 사업계획 보완 | `digital_twin/business_plan_gaps_20261217/inputs/` | `.../results/` | `.../scripts/ph_extended_twin.py`, `surrogate_v1.py` |
| 배양육 바이오매스 | 결과 JSON의 `unit_protocol` | `biomass_sim/results/biomass_sim_gpu_result.json` | 원본 CPU 시뮬레이터 파일 미확인 |
| 가상세포 | `virtual_cell/domains/` (CPU) | `virtual_cell/gpu_20261217/results/comparison.{json,md}` | `virtual_cell/domains/` CPU 모듈 |
| GRN 스윕 | `virtual_cell/grn_sweep_gpu/inputs/` | `virtual_cell/grn_sweep_gpu/results/comparison.{json,md}` | `virtual_cell/domains/grn_inference.py` |
| 후보 게이트 | `virtual_cell/candidate_gate/inputs/` | `.../results/` | Rust CPU 게이트 전체 소스 |
| 펩타이드 UQ·결합 | `peptide/uq_mc_gpu/inputs/`, `peptide/binding_gpu/README.md` | `peptide/uq_mc_gpu/results/` | `peptide/libs/` |
| RNA-seq 정렬기 | `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md` | 같은 문서 | 표준 분석 파이프라인(`rnaseq/pipeline/`, `reuse_existing` 모드) |

## 4. 결과 요약(원본 기록)

- **300L GPU vs CPU**: 시나리오 6개 상대오차 1.89e-15, MC 64점 P5/P50/P95 상대오차 9.26e-14, 50L vs 300L 상대오차 3.59e-5로 모두 허용오차 이내 PASS. 원본 자동 테스트 19/19 PASS.
- **가상세포**: 실제 세포 모델 forward 허용오차 1e-4 이내, 소형 배치에서는 GPU 이득이 없었고(0.79×, 0.45×), 전사체 cascade+NB에서 17.0× 가속.
- **GRN 스윕**: 원본 비교 결과 JSON/MD 참조. CPU 대비 동치·속도·자원·온도 기록.
- **후보 게이트**: 모델 9개 중 공개 가능 1개, 비공개 연구 전용 8개. 후보 394개 중 선택 80개(공개 30개, 비공개 50개), 제외 314개. 자동 검증 27/27 PASS. 이 게이트는 GPU를 쓰지 않는다.
- **펩타이드 UQ·결합**: UQ 입력·비교 결과 요약은 `peptide/uq_mc_gpu/results/`에 있다. 결합 GPU(G1/G2)는 원본 요약 기준 CPU 대비 G1 최대 차이 3.25e-7 kcal/mol, G2 gate mismatch 0을 기록했고, binding 결과 JSON(`results/g1~g3`)은 원본 경로에 없어 포함하지 않았다(미확인).
- **배양육**: GPU 몬테카를로 결과 요약은 `biomass_sim/results/biomass_sim_gpu_result.json`에 있다. 원본 CPU 시뮬레이터 파일은 확인되지 않았다.
- **RNA-seq**: 원본 GPU 하이브리드 정렬기 결과는 `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md`에 요약한다(3개 실제 샘플, mapped pairs 95.45–95.52%, annotated junction recall 98.75–98.81%, STAR support≥10 recall 96.44–96.59%).

## 5. 제외한 GPU 구현

파일 목록은 `PUBLIC_SCOPE.md` §3에 있다. 요약하면 HIP 커널(`*.hip`), GPU 엔진·러너·템플릿, GPU 모듈 6종(`gpu_modules/immediate_6/`), RNA-seq 정렬기 소스(`rnaseq/src/`), 펩타이드 GPU 엔진·워커, GPU 실험 스크립트 전체다.
