# 성과물 15건 상세

13번 보고서는 제외했다. 모든 항목은 in-silico 결과이며 웻랩 실측을 포함하지 않는다. GPU 핵심 구현은 지재권 사유로 비공개이고, 공개 저장소에는 아래 범위만 둔다. 전체 제외 목록은 `PUBLIC_SCOPE.md`를 본다.

| 번호 | 성과물 | 공개 위치 | 공개 가능한 실행·검토 | 공개 제외 |
|---:|---|---|---|---|
| 1 | 바이오리액터 디지털 트윈 모델 | `digital_twin/libs/drylab_bioreactor_*.py`, `digital_twin/gpu_20261217/` | CPU 모델 라이브러리, 입력 스펙, CPU 기준 결과, GPU 비교 결과 JSON | HIP 커널, GPU 엔진·러너, 빌드 스크립트 |
| 2 | 배양육 공정 시뮬레이터 | `digital_twin/libs/drylab_cultivated_meat_*.py`, `biomass_sim/results/biomass_sim_gpu_result.json` | CPU 시뮬레이터·검증 라이브러리, 결과 요약 | GPU 몬테카를로 스크립트. 원본 CPU 시뮬레이터 파일 미확인 |
| 3 | 가상세포 플랫폼 | `virtual_cell/domains/`, `virtual_cell/gpu_20261217/results/` | CPU 도메인 모듈, 비교 결과 요약 | GPU 구현 스크립트, h5ad, 가중치 |
| 4 | 유전자 조절망 용량 스윕 도구 | `virtual_cell/grn_sweep_gpu/inputs/`, `results/` | 입력 필터 규격, 비교 결과 요약 | GPU 스윕·비교 스크립트, `.npz` |
| 5 | 후보 선별 절차 | `virtual_cell/candidate_gate/` | Rust CPU 게이트 전체 소스, 입력, 결과, 검증 27/27 PASS | 없음(GPU 미사용) |
| 6 | 펩타이드 설계·평가 프로그램 | `peptide/libs/`, `peptide/dynamic_ensemble/configs/` | CPU 라이브러리, 설정 예시 | GPU 워커·동적 앙상블 구현, 외부 GPU 도구 호출 러너 |
| 7 | 불확실성 정량화·펩타이드 디지털 트윈·도킹 구성 | `peptide/libs/`, `peptide/uq_mc_gpu/inputs/`, `results/`, `peptide/binding_gpu/README.md` | CPU 라이브러리, UQ 입출력 규격·비교 결과, 결합 결과 요약 | GPU UQ·결합 엔진·워커, binding 결과 JSON(원본에 없어 미확인) |
| 8 | 문헌·지식 DB | `db/` | 스키마, 파이프라인 참조 코드, 통계 요약 | SQLite DB 본체, 벡터 인덱스, 문헌 PDF |
| 9 | AI 연구 도우미 | `assistant/modules/` | AI-M 원장, 에이전트 CLI, 추론 모듈 | 내부 운영 대시보드(`assistant/dashboard/`) |
| 10 | RNA-seq 하이브리드 정렬기 | `rnaseq/docs/GPU_ALIGNER_INTERFACE_AND_RESULTS.md` | 정렬기 인터페이스·입출력 규격·정확도 결과 요약 | C++/HIP 소스, GASAL2 헤더(`rnaseq/src/`) |
| 11 | RNA-seq 3분류 junction 게이트 | `rnaseq/pipeline/` | 표준 분석 파이프라인·3분류 게이트·리포트 코드(CPU), 설정 | 정렬기 바이너리 |
| 12 | RNA-seq Plan B 3모드 | `rnaseq/pipeline/configs/planb_tier*.example.json` | annotation-only, de novo shallow, internal panel 설정·문서 | 정렬기 바이너리, 원본 FASTQ·참조 데이터 |
| 14 | in-silico 통합 운영 스택 | `virtual_cell/stack/STACK_SUMMARY.md`, `virtual_cell/README.md` | 4단계 통합 결과 요약 | GPU 통합 러너 스크립트 |
| 15 | 문헌 기반 300L 공정 디지털 트윈 | `digital_twin/literature_300l/` | CPU 트윈, 파라미터 DB, 입력·결과 JSON | HIP 커널, GPU 엔진·러너, 검증 러너 |
| 16 | GPU 적용 모듈 6종·사업계획 보완 | `digital_twin/business_plan_gaps_20261217/` | 입력, 결과 요약, CPU 모델 | `gpu_modules/immediate_6/` 전체, GPU 빌드 스크립트 |

## 빠진 항목과 이유

- **13번 보고서**: 요청대로 제외.
- **binding_gpu 결과 JSON(g1~g3)**: 원본 경로에 없어 미확인. 요약 문서의 수치만 확인했다.
- **원본 CPU 배양육 시뮬레이터(`biomass_simulator.py`)**: 원본 작업 공간에 없어 미확인.
- **GPU 산출물 재현 파일**: HIP `.so`, 체크포인트, `.npz`, FASTQ, 참조 인덱스, 재개 상태 파일은 대용량·지재권 사유로 제외.
- **GASAL2 정적 라이브러리·소스**: 라이선스 미확인 및 GPU 정렬기 핵심 구현이므로 제외.
- **내부 운영 대시보드·RApipe·운영 데몬**: 내부 정보·GPU 라우팅 포함으로 제외.
