-- target_version: 1
-- Migrates $NEURAL_LINK_ROOT/registry/registry.sqlite from user_version 0 to 1.
-- 2026-11-16 실측: 라이브 스키마(nodes/edges/clusters)가 neural-v1.sql 과 컬럼 단위로
-- 완전히 일치했다(diff = 0). 따라서 구조 변경 없이 버전만 기록한다.
-- 구조가 다른 환경에서는 40-data/schemas/db/neural-v1.sql 로 재생성 후 이 파일을 적용할 것.
PRAGMA user_version = 1;
