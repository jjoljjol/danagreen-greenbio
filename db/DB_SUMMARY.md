# 문헌·지식 DB 구축 요약 통계

이 문서는 실적보고서 "DB 구축" 성과물의 수치와 이 저장소에 포함된 파이프라인·스키마의 대응을 정리한다.
대용량 DB 본체(`*.sqlite`, `*.db`, 벡터 인덱스)는 저장소에 포함하지 않는다.

## 1. 보고서 기준 수치

| DB 축 | 항목 | 보고서 수치 |
|---|---|---:|
| 문헌 레지스트리 (ReferenceRegistry) | 문헌 레코드 | **4,044건** |
| DryAlex 지식 저장소 | 논문(works) | **2,328건** |
| DryAlex 지식 저장소 | 인용(citations) | **2,558건** |
| 지식그래프 (Neural Link Motherbox) | 노드 | **30,227개** |
| 지식그래프 (Neural Link Motherbox) | 엣지 | **7,164개** |
| 벡터 인덱스 (Neural Recall) | 임베딩 청크 | **108,509청크** |

## 2. 수집·정규화·적재 파이프라인 대응

| 단계 | 코드 | 입력 → 출력 |
|---|---|---|
| 수집 (문헌) | `pipeline/reflib.py`, `pipeline/sync_zotero_papers.py`, `pipeline/drylab_reflib_sync.py` | Zotero API / RIS / 디스크 코퍼스 / OpenAlex 인용 그래프 → ReferenceRegistry(`registry.sqlite`) |
| 정규화 | `pipeline/drylab_zotero_normalizer.py`, `pipeline/drylab_reference_registry.py` | DOI 소문자 정규화, 제목 정규화 해시 키, 중복 병합 |
| 수집 (지식 코퍼스) | `pipeline/drylab_ingest.py`, `pipeline/drylab_multiroot_scanner.py`, `pipeline/run_neural_external_ingest.py` | 워크스페이스 파일 스캔, 명시적 참조(DOI/PMID/EVID/WO/위키링크) 추출 |
| 지식그래프 적재 | `pipeline/drylab_neural_link.py`, `pipeline/run_neural_keeper.py`, `pipeline/run_neural_watcher.py` | 파일/엔티티/위키/클러스터 노드·엣지 → `registry/registry.sqlite`, 군집 마크다운 |
| 벡터 인덱스 | `pipeline/drylab_neural_recall.py`, `pipeline/run_neural_keeper.py` | 문서 청크 분할 + 임베딩 → `vectors/vectors.sqlite` |
| 문헌-지식 연결 | `pipeline/wire_neural_reference_edges.py` | ReferenceRegistry 사용 기록 → 지식그래프 `USED_IN` 엣지 |
| 품질·통계 | `pipeline/neural_metrics.py`, `pipeline/verify_db_stats.py`, `pipeline/drylab_neural_pruner.py`, `pipeline/drylab_db_guard.py` | 그래프 지표, 공개 DB 통계 스냅샷, 고아 노드 정리, 접근 가드 |
| 논문 수집 서버 | `dryalex/server.py`, `dryalex/store/db.py`, `dryalex/indexer/` | OpenAlex 수집·적재 저장소(works/citations) |

## 3. 스키마

- `schema/db/reference-v1.sql` — 문헌 레지스트리(`ref_records`, `usages`)
- `schema/db/dryalex-v1.sql` — DryAlex 저장소(`works`, `citations`)
- `schema/db/neural-v1.sql` — 지식그래프(`nodes`, `edges`, `clusters`)
- `schema/db/vectors-v1.sql`, `vectors-v2.sql` — 벡터 인덱스(`chunks`, `embeddings`, 임베딩 생성 출처)
- `schema/migrations/0001`–`0005` — 순차 마이그레이션

## 4. 라이브 스냅샷 참고 (저장소 비포함, 참고용)

이 저장소를 정리한 시점(2026-12-21)에 원본 마더박스 DB를 읽기 전용으로 조회한 값이다.
보고서 수치는 보고서 작성 시점의 스냅샷이며, DB는 이후 증분 갱신으로 증가할 수 있다.

- `registry/registry.sqlite`: nodes 32,546 / edges 7,925 / clusters 1,294
- `vectors/vectors.sqlite`: chunks 112,906 / embeddings 112,906
- `MANIFEST.json` 마지막 갱신 2026-12-12, 원본 저장소에서 계속 갱신됨

## 5. 데이터 출처와 비공개 처리

- 공개 문헌 메타데이터: Zotero, RIS, OpenAlex, Crossref/EuropePMC 기반 공개 서지 정보.
- 지식그래프·벡터: 내부 워크스페이스 문서와 공개 문헌 초록/메타데이터에서 생성.
- 다음은 저장소에 넣지 않았다: 원본 문헌 PDF 전문, 대용량 SQLite/벡터 DB, 사내 문서 원문, 외부 유료 DB 덤프.
- 재구성 방법: 각 DB 파일은 파이프라인을 원본 워크스페이스에서 실행해 재생성한다. 스키마는 `schema/`에 있다.
