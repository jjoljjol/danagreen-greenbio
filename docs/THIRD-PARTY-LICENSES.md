# 제3자 라이선스와 자체 코드 구분

## 1. 자체 코드

- 별도 라이선스 표기가 없으므로 이 저장소의 자체 작성 코드·문서·결과는 **모든 권리 유보** 상태다. `LICENSE` 파일을 두지 않는다.
- `virtual_cell/candidate_gate/rust_gate`는 외부 Rust crate를 쓰지 않는다(표준 라이브러리만 사용).
- 후보 게이트의 공개/비공개 분류는 모델·데이터 라이선스 정책을 반영한다. 라이선스 미상은 공개 제외(fail-closed)다.

## 2. 외부 도구·라이브러리 (저장소에 바이너리·가중치 미포함)

| 도구/라이브러리 | 라이선스 | 사용 위치 | 저장소 포함 여부 |
|---|---|---|---|
| AutoDock Vina / Vina-GPU 2.1 | Apache-2.0 | 펩타이드 도킹, GPU 모듈 | 바이너리 미포함 |
| GROMACS (HIP 빌드) | LGPL-2.1+ | 동적 앙상블 MD | 바이너리 미포함 |
| OpenMM | MIT(코어) + LGPL(GPU plugins) | MM-GBSA/FEP 경로 | 미포함 |
| OpenFE | MIT | FEP 경로 | 미포함 |
| AmberTools | 무료, 대부분 GPL, `sander` LGPL, 일부 혼합 | OpenFE 구성요소 | 미포함 |
| ThermoMPNN | MIT | 안정성 ΔΔG 교차검증 | 코드/가중치 미포함 |
| LigandMPNN / ProteinMPNN | MIT | 서열 설계 대안 | 가중치 미포함 |
| LightDock | GPLv3 | 연구 도킹 대안 | 미포함 |
| ESMFold v1 / ESM3-open | MIT(공식 문서 기준) | 구조 예측·생성(가중치 별도) | 가중치 미포함 |
| Cellpose-SAM | BSD-3-Clause | 세포 이미징 대안 | 미포함 |
| Qwen2.5 / PEFT | Apache-2.0 | 생물의학 QA 실험 | 가중치 미포함 |
| PyTorch / NumPy / pandas / SciPy / PyYAML / pytest | BSD-3 / BSD-3 / BSD-3 / BSD-3 / MIT / MIT | 런타임·테스트 의존성 | 미포함(환경 설치) |
| GASAL2 | **미확인**(원본 헤더에 라이선스 문구 없음) | RNA-seq 정렬기 참조 | 소스·라이브러리 모두 미포함. 배포 전 원 라이선스 확인 필요 |
| StarDist / TensorFlow | StarDist BSD-3(확인 필요), TensorFlow Apache-2.0 | 이미징 대안 실험 | 미포함 |
| StarDist ROCm 대안: Cellpose-SAM (`cpsam_v2`) | BSD-3-Clause | 이미징 대안 | 미포함 |

## 3. 연구 참고 전용 또는 기본 경로 제외

| 도구 | 라이선스/상태 | 정책 |
|---|---|---|
| FoldX | 학술 무료(등록), 상업은 유료 | 연구 참고 전용, 기본/상업 경로 제거. ThermoMPNN 대체 |
| Rosetta | 비상업 학술 무료, 상업은 별도 라이선스 | 연구 참고 전용. ThermoMPNN 대체 |
| HADDOCK | 웹서버 학술 무료(등록), 상업 별도 | 연구 참고 전용. LightDock(GPLv3) 대안, 원격은 opt-in |
| ClusPro | 비상업 전용 | 비상업 연구 전용, 제품화·상업 배포 제외 |
| CABS-dock standalone | MIT(무료 학술/비영리 문구 포함) | 연구 참고, 상업 별도 검토 |
| RaSP | Apache-2.0 | 연구 참고, 미설치 |
| HPEPDOCK | 약관 미확인 | 제외 |
| DiffDock / Boltz-2 / NeuroSnap / ESMFold cloud / 원격 FEP | 각 서비스 약관·유료 | 기본 차단, 명시적 opt-in만 허용 |

## 4. 공개 데이터·모델 라이선스

| 데이터/모델 | 라이선스/약관 | 비고 |
|---|---|---|
| OpenAlex | CC0 | 문헌 메타데이터 |
| Zotero / RIS | 사용자 라이브러리 조건 | 로컬 서지 |
| Crossref / EuropePMC / PubMed | 공개 메타데이터 약관 | 문헌 검증 |
| NCBI RefSeq/GDV | NCBI public data policy | RNA-seq 참조·DB |
| Ensembl Rapid Release GTF | Ensembl data use/citation policy | RNA-seq 주석 |
| ChEMBL | CC BY-SA 3.0/4.0 (Attribution) | 약물 특성 파생 |
| PubChem | Public Domain | 약물 특성 파생 |
| PDB 3KFD | PDB public data | 펩타이드 도킹 검증 |
| AlphaFold params | CC BY 4.0 | 구조 예측 실험, 데이터 미포함 |
| GSE301119 | CC BY-NC-ND 4.0 | 상업 이용 금지, 인용 필수, 데이터 미포함 |
| 후보 게이트 모델 9개 | `cellgemma-e4b` Apache-2.0 외 ChemDFM AGPL-3.0, TxGemma HAI 약관, Geneformer unknown, 내부 파생 등 | `virtual_cell/candidate_gate/inputs/models.json`에 기록. 가중치 미포함. 공개 제외·개인 연구 허용 정책 |

## 5. 확인 필요

- 자체 코드 라이선스(권리자 확정 전). 별도 표기 전까지 모든 권리 유보.
- GASAL2 업스트림 라이선스(저장소에 미포함).
- 각 모델 가중치의 최신 약관(로컬 메타데이터만으로 판단하지 않는다).
- 외부 DB 재배포 조건.
