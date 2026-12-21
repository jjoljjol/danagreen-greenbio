#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drylab_multiroot_scanner.py — 노트북 전역 멀티루트 리포지토리 스캐너 (v3.1 W1-7).

노트북 내 모든 지식/코드 자산을 마더박스 단일 네임스페이스로 통합 스캔합니다:
  - drylab: <REPO_ROOT>
  - companyos: <DRYLAB_WORKSPACE_ROOT>/company-workspace
  - berkana: <DRYLAB_WORKSPACE_ROOT>/workspace
  - aihub: <HOME>/AI_hub
  - drylab_media: <DRYLAB_WORKSPACE_ROOT>/AI_DryLab_Media (홍보/교육용 미디어 — 별도 저장소)

외장 마운트(`<external-mount>/*`)는 색인/감시 대상이 아니다. 제외 판정은
`drylab_neural_link.is_index_excluded_path` 단일 함수만 사용한다.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from drylab_neural_link import is_index_excluded_path

TARGET_EXTENSIONS = {
    ".md", ".json", ".py", ".yaml", ".yml", ".txt", ".csv", ".typ",
    ".tsv",
}
# 대용량 바이오 파일(.gtf/.gff/.fna/.faa/.fasta/.bam/.bai)은 inotify 이벤트
# 폭주 원인이므로 감시 대상에서 제외한다. keeper 벌크 스캔으로 충분하다.
# (2026-12-08 inotify 큐 오버플로우 대응)

# 노트북 전역 루트 정의 — 외장 마운트(external-mount)는 다른 프로젝트의 사본·가상환경이
# 대량으로 섞여 들어오므로 감시/색인 대상에서 제외한다.
_REPO = Path(os.environ.get("DRYLAB_ROOT", str(Path(__file__).resolve().parents[2])))
_DRYLAB_WORKSPACE_ROOT = Path(os.environ.get("DRYLAB_WORKSPACE_ROOT", str(_REPO.parent)))
WORKSPACE_ROOTS: Dict[str, Path] = {
    "drylab": _REPO,
    "companyos": Path(os.environ.get("COMPANYOS_ROOT", str(_DRYLAB_WORKSPACE_ROOT / "company-workspace"))),
    "berkana": Path(os.environ.get("LEGACY_WORKSPACE_ROOT", str(_DRYLAB_WORKSPACE_ROOT / "workspace"))),
    "aihub": Path(os.environ.get("AIHUB_ROOT", str(_DRYLAB_WORKSPACE_ROOT / "AI_hub"))),
    "drylab_media": Path(os.environ.get("DRYLAB_MEDIA_ROOT", str(_DRYLAB_WORKSPACE_ROOT / "AI_DryLab_Media"))),
}


def get_active_workspace_roots() -> Dict[str, Path]:
    """실제로 마운트/존재하는 워크스페이스 루트만 반환."""
    return {k: v for k, v in WORKSPACE_ROOTS.items() if v.exists() and v.is_dir()}


def resolve_node_id(file_path: Path) -> Tuple[str, str]:
    """경로를 표준화된 (네임스페이스, node_id)로 변환."""
    p_res = file_path.resolve()
    for ns, root in WORKSPACE_ROOTS.items():
        if not root.exists():
            continue
        try:
            rel = p_res.relative_to(root.resolve())
            if ns == "drylab" and "knowledge/wiki" in str(rel):
                return ns, f"wiki:{file_path.stem}"
            return ns, f"{ns}:{str(rel)}"
        except ValueError:
            continue
    # 폴백
    return "local", f"file:{str(p_res)}"


def walk_workspace_files(roots: Optional[Dict[str, Path]] = None) -> Iterator[Tuple[str, Path]]:
    """모든 활성 루트의 대상 파일을 순회."""
    active_roots = roots or get_active_workspace_roots()
    for ns, root in active_roots.items():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not is_index_excluded_path(Path(dirpath) / d)]
            for f in filenames:
                p = Path(dirpath) / f
                if p.suffix.lower() in TARGET_EXTENSIONS:
                    yield ns, p
