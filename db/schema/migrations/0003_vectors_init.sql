-- target_version: 1
-- Migrates $NEURAL_LINK_ROOT/vectors/vectors.sqlite from user_version 0 to 1.
-- 2026-11-16 실측: 라이브 스키마(chunks/embeddings)가 vectors-v1.sql 과 일치(diff = 0).
-- 구조 변경 없이 버전만 기록한다.
PRAGMA user_version = 1;
