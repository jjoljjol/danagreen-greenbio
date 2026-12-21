#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drylab_neural_recall.py — Neural Link 벡터 청킹 및 가속기 리콜 엔진 (v3.1 W1-6).

주요 기능:
  1. 텍스트 청커 & SHA-256 청크 캐시
  2. 가속기 상태: 공개 저장소는 CPU 참조 경로만 포함
  3. MiniLM-L6-v2 임베딩 브리지 (Zero Host Contamination — workspace venv)
  4. 대외비 콘텐츠 임베딩 절대 차단 (Fail-Closed)
  5. 2-Hop 뉴럴 리콜 (1홉 명시적 링크 + 2홉 코사인 유사도 엣지)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# 모체 라이브러리 연동
LIBS_DIR = Path(__file__).resolve().parent
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_db_guard import connect_guarded  # noqa: E402
from drylab_neural_link import (
    CONFIDENTIAL,
    INTERNAL,
    MOTHERBOX_ROOT,
    REGISTRY_DB,
    is_node_verified,
    mask_content_if_confidential,
)

VECTORS_DB = MOTHERBOX_ROOT / "vectors" / "vectors.sqlite"
logger = logging.getLogger(__name__)
LEMONADE_BASE_URL = "http://127.0.0.1:13305"
LEMONADE_EMBEDDING_MODEL = "embed-gemma-300m-FLM"
CPU_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
FALLBACK_EMBEDDING_MODEL = "sha256-seeded-gaussian-v1"
WORKSPACE_PYTHON = Path(
    os.environ.get("WORKSPACE_PYTHON", "python3")
)

# 임계치 상수
DEFAULT_SIMILARITY_THRESHOLD = 0.82
# NPU (lemonade-server embed-gemma-300m-FLM) 임베딩 차원
NPU_EMBED_DIM = 768
# CPU (MiniLM-L6-v2) 임베딩 차원
CPU_EMBED_DIM = 384
# 기본 임베딩 차원 (NPU 우선)
EMBED_DIM = NPU_EMBED_DIM


# ============================================================================
# §1 가속기 라우터 (Accelerator Router — 실측 접지 원칙)
# ============================================================================

def get_accelerator_status() -> Dict[str, Any]:
    """CPU-only accelerator status for the public reference pipeline.

    GPU/NPU acceleration implementations are not included in the public repository.
    """
    return {
        "primary": "CPU",
        "igpu_rocm": {"available": False, "device": "not included"},
        "npu": {"available": False, "status": "not included"},
        "cpu": {"available": True},
    }

# ============================================================================
# §2 벡터 및 청크 DB 초기화
# ============================================================================

def init_vectors_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """임베딩 벡터 및 청크 캐시 DB 초기화 (단일 가드 및 DDL 파일 사용)."""
    path = db_path or VECTORS_DB
    return connect_guarded(
        path,
        "vectors",
        wal=True,
        foreign_keys=True,
        init_if_empty=True,
    )


# ============================================================================
# §3 MiniLM-L6-v2 임베딩 브리지 (Zero Host Contamination)
# ============================================================================

def chunk_text(text: str, max_chars: int = 500, overlap: int = 50) -> List[str]:
    """문단 기반 청킹."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: List[str] = []
    cur = ""
    for p in paragraphs:
        if len(cur) + len(p) + 2 <= max_chars:
            cur = f"{cur}\n\n{p}" if cur else p
        else:
            if cur:
                chunks.append(cur)
            cur = p
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_chars]]


EMBEDDING_ORIGIN_REAL = "minilm_l6_v2_real"  # CPU MiniLM (legacy name retained for stored rows)
EMBEDDING_ORIGIN_NPU = "npu_embed_gemma_300m_real"
EMBEDDING_ORIGIN_FALLBACK = "sha256_seed_fallback_simulated"


@dataclass(frozen=True)
class EmbeddingProvenance:
    """How a vector was actually produced.

    Every field is observed at request time. ``device`` stays ``None`` when the runtime
    did not report one, rather than being inferred from the origin label.
    """

    provider: str
    model: str
    device: Optional[str]
    origin: str


def embed_texts_with_provenance(texts: List[str], grade: str = "INTERNAL") -> Tuple[np.ndarray, EmbeddingProvenance]:
    """텍스트 목록 임베딩 + 실제 provider/model/device/origin 반환 (CONFIDENTIAL 시 Fail-Closed 예외 발생).

    NPU 경로는 Lemonade의 문서화된 OpenAI-compatible `POST /v1/embeddings`를 쓰고,
    device 값은 요청 시점 `/api/v1/health`가 보고한 값을 그대로 기록한다. CPU MiniLM과
    해시 폴백은 각자 다른 provider/model/device를 반환하므로 색인 원장에서 구분된다.
    """
    if grade == CONFIDENTIAL:
        raise ValueError("CONFIDENTIAL content embedding is strictly forbidden (벡터 역산 누출 방지 게이트 적중)")

    if not texts:
        return (
            np.empty((0, EMBED_DIM), dtype=np.float32),
            EmbeddingProvenance(
                provider="sentence-transformers",
                model=CPU_EMBEDDING_MODEL,
                device="cpu",
                origin=EMBEDDING_ORIGIN_REAL,
            ),
        )

    # 0. Lemonade 런타임 상태에서 NPU 임베딩 모델의 로드 여부와 device를 실측하고,
    #    실제 임베딩은 문서화된 OpenAI 호환 endpoint로 요청한다.
    try:
        import urllib.request
        health_url = f"{LEMONADE_BASE_URL}/api/v1/health"
        with urllib.request.urlopen(health_url, timeout=3) as response:
            health_data = json.loads(response.read())
        model = next((item for item in health_data.get("all_models_loaded", [])
                      if item.get("model_name") == LEMONADE_EMBEDDING_MODEL
                      and item.get("type") == "embedding"
                      and item.get("loaded") is True), None)
        if model is None:
            raise RuntimeError(f"Lemonade embedding model unavailable: {LEMONADE_EMBEDDING_MODEL}")
        npu_device = model.get("device") or None

        payload = json.dumps({
            "model": LEMONADE_EMBEDDING_MODEL,
            "input": texts,
            "encoding_format": "float",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{LEMONADE_BASE_URL}/v1/embeddings", data=payload,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as response:
            result = json.loads(response.read())

        reported_model = result.get("model") or LEMONADE_EMBEDDING_MODEL
        if not isinstance(reported_model, str) or not reported_model:
            raise ValueError("Lemonade embedding response has no model identifier")

        items = result.get("data")
        if not isinstance(items, list) or len(items) != len(texts):
            raise ValueError(f"Lemonade returned {len(items) if isinstance(items, list) else 'invalid'} embeddings for {len(texts)} inputs")
        embeddings = [item.get("embedding") for item in items if isinstance(item, dict)]
        if len(embeddings) != len(texts):
            raise ValueError("Lemonade embedding response contains malformed items")
        vecs = np.asarray(embeddings, dtype=np.float32)
        if vecs.shape != (len(texts), NPU_EMBED_DIM):
            raise ValueError(f"Lemonade embedding shape {vecs.shape} != ({len(texts)}, {NPU_EMBED_DIM})")
        if not np.isfinite(vecs).all():
            raise ValueError("Lemonade embeddings contain non-finite values")
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        if np.any(norms <= 0):
            raise ValueError("Lemonade embeddings contain zero vectors")
        return (
            (vecs / norms).astype(np.float32, copy=False),
            EmbeddingProvenance(
                provider="lemonade",
                model=reported_model,
                device=npu_device,
                origin=EMBEDDING_ORIGIN_NPU,
            ),
        )
    except Exception as exc:
        logger.warning("NPU embedding failed; trying CPU MiniLM fallback (%s: %s)", type(exc).__name__, exc)

    # 1. workspace venv sentence-transformers CPU fallback (384-dimensional MiniLM).
    cpu_failure = "CPU MiniLM runtime unavailable"
    if WORKSPACE_PYTHON.exists():
        try:
            script = f"""
import sys, json, numpy as np
from sentence_transformers import SentenceTransformer
payload = json.loads(sys.stdin.read())
texts = payload['texts']
model = SentenceTransformer({CPU_EMBEDDING_MODEL!r}, device='cpu')
embs = model.encode(texts, batch_size=64, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False)
sys.stdout.buffer.write(embs.astype(np.float32).tobytes())
"""
            proc = subprocess.run(
                [str(WORKSPACE_PYTHON), "-c", script],
                input=json.dumps({"texts": texts}).encode("utf-8"),
                capture_output=True,
                text=False,
                timeout=120,
            )
            expected_bytes = len(texts) * CPU_EMBED_DIM * 4
            if proc.returncode != 0:
                cpu_failure = f"CPU MiniLM exited {proc.returncode}: {proc.stderr[-500:].decode('utf-8', errors='replace')}"
            elif len(proc.stdout) != expected_bytes:
                cpu_failure = f"CPU MiniLM returned {len(proc.stdout)} bytes; expected {expected_bytes}"
            else:
                vecs = np.frombuffer(proc.stdout, dtype=np.float32).reshape(len(texts), CPU_EMBED_DIM)
                if not np.isfinite(vecs).all():
                    cpu_failure = "CPU MiniLM returned non-finite values"
                else:
                    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
                    if np.any(norms <= 0):
                        cpu_failure = "CPU MiniLM returned zero vectors"
                    else:
                        return (
                            (vecs / norms).astype(np.float32, copy=False),
                            EmbeddingProvenance(
                                provider="sentence-transformers",
                                model=CPU_EMBEDDING_MODEL,
                                device="cpu",
                                origin=EMBEDDING_ORIGIN_REAL,
                            ),
                        )
        except Exception as exc:
            cpu_failure = f"{type(exc).__name__}: {exc}"
    logger.warning("CPU MiniLM embedding unavailable; using simulated hash fallback (%s)", cpu_failure)

    # 2. 결정론적 폴백 임베더 (테스트 및 오프라인 환경용) — 의미 임베딩이 아니라
    #    텍스트 해시 시드 난수 벡터다. 호출자는 반드시 반환된 origin을 확인해야 한다.
    embs = np.zeros((len(texts), EMBED_DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        # 텍스트 해시로부터 결정론적 시드 생성
        h = int(hashlib.sha256(t.encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.default_rng(h)
        v = rng.standard_normal(EMBED_DIM).astype(np.float32)
        norm = np.linalg.norm(v)
        embs[i] = v / (norm if norm > 0 else 1.0)
    return (
        embs,
        EmbeddingProvenance(
            provider="sha256_prng",
            model=FALLBACK_EMBEDDING_MODEL,
            device="cpu",
            origin=EMBEDDING_ORIGIN_FALLBACK,
        ),
    )


def embed_texts_with_origin(texts: List[str], grade: str = "INTERNAL") -> Tuple[np.ndarray, str]:
    """하위 호환 래퍼 — origin 문자열만 필요한 호출자용.
    provider/model/device까지 필요하면 embed_texts_with_provenance()를 사용하라."""
    vecs, provenance = embed_texts_with_provenance(texts, grade=grade)
    return vecs, provenance.origin


def embed_texts(texts: List[str], grade: str = "INTERNAL") -> np.ndarray:
    """하위 호환 래퍼 — 벡터만 필요한 기존 호출자용. origin이 필요하면
    embed_texts_with_origin()을 사용하라."""
    vecs, _origin = embed_texts_with_origin(texts, grade=grade)
    return vecs


# ============================================================================
# §4 CPU 코사인 유사도 연산
# ============================================================================

def compute_cosine_similarity_matrix(query_vec: np.ndarray, doc_vecs: np.ndarray) -> np.ndarray:
    """CPU NumPy cosine similarity (GPU path is not included in the public repository)."""
    if doc_vecs.shape[0] == 0:
        return np.empty((0,), dtype=np.float32)
    return np.dot(doc_vecs, query_vec)

# ============================================================================
# §5 2-Hop 뉴럴 리콜 질의 엔진
# ============================================================================

def index_multiple_documents(vec_conn: sqlite3.Connection,
                             docs: List[Tuple[str, str, str]],
                             batch_size: int = 128) -> int:
    """복수 문서 일괄 청킹 및 임베딩 저장 (기존 SHA 일치 시 중복 계산 스킵)."""
    cursor = vec_conn.cursor()
    cursor.execute("SELECT chunk_id, sha256 FROM chunks")
    existing_chunks = {row[0]: row[1] for row in cursor.fetchall()}

    to_embed: List[Tuple[str, str]] = []
    chunk_meta: List[Tuple[str, str, int, str, str, str]] = []

    for node_id, text, grade in docs:
        if grade == CONFIDENTIAL:
            continue
        chunks = chunk_text(text)
        for idx, c_text in enumerate(chunks):
            c_sha = hashlib.sha256(c_text.encode("utf-8")).hexdigest()
            chunk_id = f"{node_id}#c{idx}"
            chunk_meta.append((chunk_id, node_id, idx, c_text, c_sha, grade))
            if existing_chunks.get(chunk_id) != c_sha:
                to_embed.append((chunk_id, c_text))

    if not chunk_meta:
        return 0

    embedded_vectors: Dict[str, Tuple[np.ndarray, EmbeddingProvenance]] = {}
    if to_embed:
        for i in range(0, len(to_embed), batch_size):
            batch = to_embed[i:i + batch_size]
            texts = [item[1] for item in batch]
            vecs, provenance = embed_texts_with_provenance(texts, grade=INTERNAL)
            for item, v in zip(batch, vecs):
                embedded_vectors[item[0]] = (v, provenance)

    with vec_conn:
        for chunk_id, node_id, idx, c_text, c_sha, grade in chunk_meta:
            vec_conn.execute("""
                INSERT INTO chunks (chunk_id, node_id, chunk_index, content, sha256, grade)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chunk_id) DO UPDATE SET content=excluded.content, sha256=excluded.sha256, grade=excluded.grade;
            """, (chunk_id, node_id, idx, c_text, c_sha, grade))

            if chunk_id in embedded_vectors:
                v, provenance = embedded_vectors[chunk_id]
                vec_conn.execute("""
                    INSERT INTO embeddings
                        (chunk_id, vector_blob, dim, model, provider, device, origin, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
                    ON CONFLICT(chunk_id) DO UPDATE SET
                        vector_blob=excluded.vector_blob,
                        dim=excluded.dim,
                        model=excluded.model,
                        provider=excluded.provider,
                        device=excluded.device,
                        origin=excluded.origin,
                        created_at=datetime('now');
                """, (
                    chunk_id,
                    v.tobytes(),
                    int(v.size),
                    provenance.model,
                    provenance.provider,
                    provenance.device,
                    provenance.origin,
                ))

    return len(embedded_vectors)


def index_document_vectors(vec_conn: sqlite3.Connection, node_id: str,
                           text: str, grade: str) -> int:
    """문서 텍스트 청킹 및 임베딩 저장 (CONFIDENTIAL은 0건 즉시 반환)."""
    return index_multiple_documents(vec_conn, [(node_id, text, grade)])


def recall(query: str, k: int = 5,
           threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
           reg_conn: Optional[sqlite3.Connection] = None,
           vec_conn: Optional[sqlite3.Connection] = None,
           verified_only: bool = True) -> Dict[str, Any]:
    """2-Hop 뉴럴 리콜: 1홉 명시적 링크 + 2홉 코사인 유사도 이웃 검색.

    기본값이 `verified_only=True` 인 이유: `verified:false` 로 색인된 미검증 ELN 요약을
    기본으로 돌려주면, 한 번의 거짓 완료 서술이 다음 세션의 "근거"로 재사용된다
    (2026-11-13 실측: 해당 노드 170건). 미검증 노드가 필요한 탐색은 명시적으로
    `verified_only=False` 를 넘겨야 한다.
    """
    v_conn = vec_conn or init_vectors_db()
    r_conn = reg_conn or connect_guarded(
        REGISTRY_DB,
        "neural",
        wal=True,
        foreign_keys=True,
        init_if_empty=True,
    )

    q_embs, query_embedding_origin = embed_texts_with_origin([query], grade=INTERNAL)
    q_emb = q_embs[0]

    # 임베딩 로드
    cursor = v_conn.cursor()
    cursor.execute("""
        SELECT e.chunk_id, e.vector_blob, c.node_id, c.content, c.grade
        FROM embeddings e
        JOIN chunks c ON e.chunk_id = c.chunk_id
        WHERE e.dim = ?
    """, (int(q_emb.size),))
    rows = cursor.fetchall()

    if not rows:
        return {"query": query, "hits": [], "total_candidates": 0, "query_embedding_origin": query_embedding_origin}

    chunk_ids, blobs, node_ids, contents, grades = zip(*rows)
    doc_vecs = np.array([np.frombuffer(b, dtype=np.float32) for b in blobs])

    # 가속기 코사인 유사도 연산
    scores = compute_cosine_similarity_matrix(q_emb, doc_vecs)

    # 상위 k개 필터링
    indices = np.argsort(-scores)
    hits = []
    seen_nodes = set()

    for idx in indices:
        score = float(scores[idx])
        if score < threshold and len(hits) >= k:
            break
        n_id = node_ids[idx]
        if n_id in seen_nodes:
            continue
        seen_nodes.add(n_id)

        # 노드 메타 및 1홉 이웃 조회
        r_cur = r_conn.cursor()
        r_cur.execute(
            "SELECT name, node_type, path, grade, status, metadata_json FROM nodes WHERE node_id = ?",
            (n_id,),
        )
        node_row = r_cur.fetchone()
        name = node_row[0] if node_row else n_id
        node_type = node_row[1] if node_row else "UNKNOWN"
        path = node_row[2] if node_row else ""
        node_grade = node_row[3] if node_row else grades[idx]
        status = node_row[4] if node_row else "indexed"
        # 미검증 ELN 요약은 검증된 사실처럼 재인용되지 않도록 호출자에게 표시한다.
        verified = is_node_verified(node_row[5] if node_row else None)

        # 1홉 명시적 링크 조회
        r_cur.execute("""
            SELECT target_id, relation FROM edges WHERE source_id = ?
            UNION
            SELECT source_id, relation FROM edges WHERE target_id = ?
        """, (n_id, n_id))
        explicit_neighbors = [{"target": row[0], "relation": row[1]} for row in r_cur.fetchall()[:5]]

        if verified_only and not verified:
            continue

        # 대외비 마스킹
        c_text = mask_content_if_confidential(path or name, contents[idx])

        hits.append({
            "node_id": n_id,
            "name": name,
            "node_type": node_type,
            "path": path,
            "grade": node_grade,
            "status": status,
            "verified": verified,
            "similarity_score": round(score, 4),
            "source": "similarity",  # 계층 1 불변 태그
            "snippet": c_text[:200],
            "explicit_neighbors": explicit_neighbors,
        })
        if len(hits) >= k:
            break

    return {
        "query": query,
        "hits": hits,
        "total_candidates": len(rows),
        "accelerator_used": get_accelerator_status()["primary"],
        "query_embedding_origin": query_embedding_origin,
    }


__all__ = [
    "DEFAULT_SIMILARITY_THRESHOLD", "EMBED_DIM",
    "EMBEDDING_ORIGIN_REAL", "EMBEDDING_ORIGIN_NPU", "EMBEDDING_ORIGIN_FALLBACK",
    "EmbeddingProvenance", "CPU_EMBEDDING_MODEL", "FALLBACK_EMBEDDING_MODEL",
    "get_accelerator_status", "init_vectors_db", "chunk_text",
    "embed_texts", "embed_texts_with_origin", "embed_texts_with_provenance",
    "compute_cosine_similarity_matrix",
    "index_document_vectors", "index_multiple_documents", "recall",
]
