# db — 문헌·지식 DB 파이프라인·스키마 (공개 범위)

- `DB_SUMMARY.md`: 보고서 기준 수치와 파이프라인·스키마 대응
- `schema/`: ReferenceRegistry, DryAlex, Neural Link 지식그래프, 벡터 인덱스 스키마와 마이그레이션
- `pipeline/`: 문헌 수집·정규화·지식그래프·벡터 인덱스·품질 점검 Python 파이프라인 참조 코드
- `dryalex/`: DryAlex 저장소 서버·인덱서·클라이언트 참조 코드와 compose 예시

## 공개 제외

- SQLite DB 본체(`*.sqlite`, `*.db`), 벡터 인덱스, WAL/저널
- 원본 문헌 PDF·사내 문서 원문
- 내부 절대경로·호스트·이메일: 코드·문서에서 상대경로와 일반 이름으로 정리

파이프라인 코드는 원본 워크스페이스 구조를 일반화한 참조 코드다. 실제 재구성 시에는 `schema/`를 빈 SQLite에 적용하고 공개 데이터(OpenAlex, Zotero/RIS, Crossref/EuropePMC 등)를 입력으로 경로 환경변수를 설정한다. 수치 요약은 `DB_SUMMARY.md`에 있다.
