# 운영 파이프라인

공개 저장소에는 CPU에서 실행하거나 문서·결과로 검토할 수 있는 부분을 둔다. GPU 핵심 구현은 지재권 사유로 비공개다.

## 1. 단계

1. **문헌·지식 수집·정규화**
   - 공개 문헌 메타데이터(OpenAlex, Crossref, PubMed, EuropePMC, Zotero/RIS)를 정규화해 문헌 레지스트리·지식그래프·벡터 인덱스로 적재한다.
   - 공개 코드: `db/schema/`, `db/pipeline/`. 대용량 DB 본체와 논문 PDF는 저장소에 넣지 않는다.
2. **가정·파라미터 등록**
   - 문헌 값(`literature_measured`/`literature_derived`)과 모델 가정(`model_assumption`), 설계 목표(`design_target`)를 분리한다.
   - 결과: `digital_twin/literature_300l/results/parameter_db.json`(92개), `assumptions_registry.json`(39개).
3. **가상세포·후보 선별**
   - CPU 도메인 모듈(`virtual_cell/domains/`)로 GRN 추론, 용량-시간 동역학, 표현형 판독을 수행한다.
   - 후보 게이트(`virtual_cell/candidate_gate/`)는 Rust로 후보·모델을 공개/비공개/제외로 분리하고 사유를 기록한다. 라이선스 미상은 공개 제외(fail-closed)다.
4. **디지털 트윈·시뮬레이션**
   - CPU 바이오리액터·배양육 라이브러리(`digital_twin/libs/`), 300L CPU 트윈(`digital_twin/literature_300l/scripts/twin_300l.py`)으로 시나리오·민감도·Monte Carlo를 계산한다.
   - GPU 배치 실행(HIP/ROCm)은 비공개 구현이며, 공개 저장소에는 입력 스펙·결과 요약만 둔다.
5. **검증·증거 기록**
   - 기준 C1–C6(`VERIFICATION.md`), 판정식, 입력·출력 SHA-256, 검증 JSON을 남긴다.
   - 실측이 없는 항목은 `in_silico_literature_based` / `NOT_WET_LAB_MEASURED`로 표시한다.

## 2. 운영 원칙

- **fail-closed**: 기준 미달, 근거 누락, 입력 불일치, 라이선스 미상은 기본 차단한다.
- **무음 CPU 폴백 금지**: GPU 필수 단계가 GPU 없이 CPU로 조용히 넘어가지 않는다. 공개 범위에서는 GPU 재실행을 지원하지 않고 결과만 제공한다.
- **증거 추적성**: 모델·후보 결정마다 사유와 해시를 남긴다.
- **데이터·비밀값 분리**: 대용량 데이터, DB 본체, 모델 가중치, 토큰·개인정보는 저장소에 넣지 않는다(`docs/DATA-AND-SECRETS.md`).
- **열·자원 가드**: GPU 작업은 1코어 상한, 청크 경계 일시정지, 상태 저장·재개 원칙을 따른다(`docs/THERMAL-GUARD.md`). 구현 코드는 비공개다.

## 3. 공개 저장소에서 바로 실행되는 검증

- `python3 -m pytest tests -q`: Python 컴파일, JSON 파싱, 개인정보·내부경로·토큰 패턴 검사, GPU 파일 부재 확인, 후보 게이트 자산, AI-M 원장 체인, 에이전트 CLI, 나노펩타이드 계산, UQ 분위수 밴드, RNA-seq Plan B 설정 검사, Rust 게이트 테스트·빌드.
- `virtual_cell/candidate_gate/`: Rust 게이트 실제 입력 실행과 27개 자동 검증.
- 나머지 RNA-seq 게이트·리포트 실행은 준비된 junction 산출물과 데이터 경로가 필요하다.
