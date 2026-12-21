# 데이터·비밀값 관리

## 1. 저장소에 넣지 않은 것

- 대용량 데이터: FASTQ, 참조 게놈 FASTA, GTF, `.npz`, `.h5ad`, `.npy`, parquet
- DB 본체: `*.sqlite`, `*.db`, 벡터 인덱스, WAL/저널 파일
- 모델 가중치: `*.pt`, `*.pth`, `*.safetensors`, `*.onnx`, `*.bin`
- GPU 바이너리·빌드 산출물: `*.so`, `bin/`, `target/`
- 원본 문헌 PDF·사내 문서 원문, 실행 로그·재개 상태
- 개인정보·비밀값: 실명, 개인 이메일, 전화번호, 계정 ID, 로컬 절대경로, 내부 IP, 호스트명, API 키, 토큰, 비밀번호

## 2. 정리 규칙

- 로컬 절대경로는 제거하고 저장소 상대경로(`data/...`, `workspace/...`)나 환경변수로 바꿨다.
- 이메일 주소는 코드·문서·예시 데이터에서 제거했다.
- 내부 작업 폴더명·프로젝트 코드·호스트명은 일반 이름으로 치환했다.
- `.gitignore`는 비밀값·데이터·가중치·바이너리·캐시·빌드 산출물을 제외한다.
- `.gitleaks.toml`은 gitleaks 기본 규칙을 사용하고, 가정 등록부의 모델 파라미터 키(점도·밀도) 오탐만 허용한다.
- 공개 전 gitleaks 전체 이력 검사와 자체 패턴 검사를 수행한다.

## 3. 데이터 재생성 방법

| 데이터 | 확보·재생성 방법 | 라이선스·약관 |
|---|---|---|
| 문헌·지식 DB | OpenAlex/Zotero/RIS/Crossref/EuropePMC/PubMed 공개 메타데이터를 `db/pipeline/`으로 적재, `db/schema/` 적용 | OpenAlex CC0, 각 서비스 약관 |
| RNA-seq 참조·FASTQ | NCBI/Ensembl에서 참조 FASTA·GTF, 공개 FASTQ 확보. `rnaseq/pipeline/sample_sheets/`와 configs의 `data/...` 경로 수정 | NCBI/Ensembl 데이터 정책 |
| GSE301119 | 원본 데이터 이용자는 NCBI GEO에서 내려받아 별도 처리(저장소 미포함) | CC BY-NC-ND 4.0, 상업 이용 금지·인용 필수 |
| OmniPath 스냅샷 | OmniPath 공개 데이터에서 `omnipath_snapshot.json` 생성해 `data/`에 둠 | OmniPath 라이선스 확인 필요 |
| AIVC/VCC2026 세포 데이터 | 공개 원천에서 각 라이선스에 따라 내려받아 `data/`에 둠 | 원 데이터 약관 |
| 모델 가중치 | 각 모델 제공처에서 약관 확인 후 별도 확보(저장소·공개 대상 아님) | 모델별 라이선스 |
| 펩타이드 도킹 입력 | PDB 3KFD 등 공개 구조에서 준비 | PDB 공개 데이터 |
| 후보 게이트 | 입력 3종이 저장소에 포함되어 추가 데이터 불필요 | 입력 메타데이터에 라이선스 기록 |

## 4. 비밀값 사고 대응

- 비밀값이 발견되면 커밋하지 말고 즉시 제거·회전한다.
- 이력에 들어간 비밀값은 키 회전 없이 삭제만으로 해결되지 않는다.
- 공개 전 검사는 `.gitleaks.toml`과 자체 패턴 검사를 함께 사용한다.
