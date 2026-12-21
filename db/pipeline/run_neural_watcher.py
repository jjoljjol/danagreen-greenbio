#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_neural_watcher.py — 노트북 전역 실시간 Live Neural Link 감시자 (v3.1 W1-7).

주요 기능:
  1. 노트북 전역 멀티루트 inotify 실시간 모니터링 — 루트별 독립 Observer(큐 분리) +
     스케줄 단계 제외-디렉터리 가지치기 (.git/node_modules/.venv*/graft 미러는 watch 미등록)
  2. 파일 생성/수정 이벤트 디바운스(2초) 후 마더박스 레지스트리 및 벡터 증분 반영
  3. 파일 삭제/이동 시 tombstone 상태 전이, 엣지 감쇠, GAPS.md 연구 갭 자동 승격
  4. 가속기 연동 코드는 공개 저장소에 포함하지 않는다(CPU 참조 경로만 제공)
  5. systemd user 서비스 호환 데몬 모드
"""
from __future__ import annotations

import argparse
import datetime
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional, Set

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = REPO_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_neural_link import (
    CONFIDENTIAL,
    MOTHERBOX_ROOT,
    init_registry_db,
    is_index_excluded_path,
    scan_and_index_file,
)
from drylab_neural_recall import (
    get_accelerator_status,
    index_multiple_documents,
    init_vectors_db,
)
from drylab_neural_pruner import (
    mark_node_tombstone,
    scan_and_promote_gaps,
)
from drylab_multiroot_scanner import (
    TARGET_EXTENSIONS,
    get_active_workspace_roots,
    resolve_node_id,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("neural_watcher")

#: 감시자/프루너가 스스로 기록하는 파일 — 이벤트 배제 대상 (피드백 루프 방지).
_GAPS_FILE = REPO_ROOT / "knowledge" / "wiki" / "GAPS.md"
_WATCHER_SELF_OUTPUTS = {
    _GAPS_FILE.resolve(),
    (MOTHERBOX_ROOT / "MANIFEST.json").resolve(),
}


class NeuralWatcherHandler(FileSystemEventHandler):
    def __init__(
        self,
        debounce_sec: float = 2.0,
        on_dir_created: Optional[Callable[[Path], None]] = None,
    ):
        super().__init__()
        self.debounce_sec = debounce_sec
        self.on_dir_created = on_dir_created
        self.pending_upserts: Set[Path] = set()
        self.pending_deletes: Set[Path] = set()
        self.last_event_time = time.time()

    def should_ignore(self, path_str: str) -> bool:
        p = Path(path_str)
        if is_index_excluded_path(p):
            return True
        if p.suffix.lower() not in TARGET_EXTENSIONS:
            return True
        # 감시자 자기산출물 배제 — GAPS.md 를 process_batch 이 다시 쓸 때마다
        # on_modified 가 발화하여 process_batch → GAPS 재기록 → … 무한 피드백
        # 루프(2초당 1 SYNC)를 만든다 (2026-10-13 WO-10 실측: 23:09:59~23:10:40
        # 연속 20+ 회). 자기산출물은 색인 대상이 아니므로 조기 차단한다.
        resolved = p.resolve()
        if resolved in _WATCHER_SELF_OUTPUTS:
            return True
        return False

    def _emit_new_dir(self, path_str: str) -> None:
        """새 디렉터리 감시 편입 요청 — 제외 판정은 경로만 보고 확장자는 보지 않는다.

        디렉터리에 TARGET_EXTENSIONS를 적용하면(보통 suffix가 ''라 불일치)
        정상 디렉터리까지 무시되어 신규 하위 트리가 영원히 감시 밖이 된다.
        자기산출물 검사는 파일 분기(should_ignore)가 담당하므로 여기서 생략한다.
        """
        p = Path(path_str)
        if is_index_excluded_path(p):
            return
        if self.on_dir_created is not None:
            try:
                self.on_dir_created(p)
            except Exception:
                logger.warning(f"[WATCH] 신규 디렉터리 편입 실패: {p}", exc_info=True)
        self.last_event_time = time.time()

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            # non-recursive watch이므로 신규 디렉터리는 즉시 편입해야 하위 파일이 보인다.
            self._emit_new_dir(event.src_path)
            return
        if self.should_ignore(event.src_path):
            return
        p = Path(event.src_path)
        self.pending_upserts.add(p)
        self.pending_deletes.discard(p)
        self.last_event_time = time.time()
        logger.debug(f"[CREATE] {p}")

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory or self.should_ignore(event.src_path):
            return
        p = Path(event.src_path)
        self.pending_upserts.add(p)
        self.last_event_time = time.time()
        logger.debug(f"[MODIFY] {p}")

    def on_deleted(self, event: FileSystemEvent) -> None:
        # 디렉터리 삭제 시 watch는 watchdog이 자동 해제(IN_IGNORE)하므로 파일만 처리한다.
        if event.is_directory or self.should_ignore(event.src_path):
            return
        p = Path(event.src_path)
        self.pending_deletes.add(p)
        self.pending_upserts.discard(p)
        self.last_event_time = time.time()
        logger.debug(f"[DELETE] {p}")

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            # 이동된 디렉터리 안 파일들은 개별 이벤트 없이 새 위치에 존재한다.
            # dest 트리를 통째로 감시 편입한다 (편입 함수가 가지치기+백필 수행).
            self._emit_new_dir(event.dest_path)
            return
        # src는 delete, dest는 upsert
        if not self.should_ignore(event.src_path):
            self.pending_deletes.add(Path(event.src_path))
        if not self.should_ignore(event.dest_path):
            self.pending_upserts.add(Path(event.dest_path))
        self.last_event_time = time.time()


#: 감시 제외(workspace 대용량 아카이브) — watch만 제외하고 색인은 유지한다.
#: keeper 벌크 스캔은 이 목록을 보지 않으므로 지식 커버리지는 그대로다.
#: inotify watch 약 15,700개 절감 (2026-12-07 실측: 40_Resources 9,122 + projects-50 6,619).
_WATCH_SKIPPED_DIR_NAMES = frozenset({"40_Resources", "projects-50"})


def is_watch_skipped_path(path: Path | str) -> bool:
    """감시 제외 경로인가 — workspace 대용량 아카이브 트리.

    색인 제외(is_index_excluded_path)와 분리했다: 이 트리들은 느리게 바뀌는
    보관성 콘텐츠라 실시간 감시 비용 대비 이득이 없고 keeper 벌크 스캔으로
    충분하다. 타 루트의 동명 디렉터리와 충돌하지 않게 workspace 트리 한정.
    """
    parts = Path(path).parts
    return "workspace" in parts and any(
        part in _WATCH_SKIPPED_DIR_NAMES for part in parts
    )


def _keep_subdirs(dirpath: str, dirnames: list) -> None:
    """os.walk top-down 가지치기 — 제외 디렉터리 하위는 순회하지 않는다."""
    dirnames[:] = [
        d for d in dirnames
        if not is_index_excluded_path(Path(dirpath) / d)
        and not is_watch_skipped_path(Path(dirpath) / d)
    ]


def iter_watch_dirs(root: Path) -> Iterator[Path]:
    """감시 대상 디렉터리 순회 — 제외 판정을 스케줄 단계에서 수행한다.

    inotify watch는 디렉터리 단위로 걸리며, should_ignore() 같은 유저공간
    필터는 커널 큐에 이미 쌓인 이벤트를 줄이지 못한다. 따라서 제외 디렉터리
    (.git/node_modules/.venv*/graft 미러 등)는 watch 자체를 걸지 않는다.
    os.walk(top-down) 가지치기라 제외 트리 하위는 순회하지 않는다.
    """
    try:
        resolved = root.resolve()
    except OSError:
        return
    if (
        not resolved.is_dir()
        or is_index_excluded_path(resolved)
        or is_watch_skipped_path(resolved)
    ):
        return
    yield resolved
    for dirpath, dirnames, _filenames in os.walk(resolved):
        _keep_subdirs(dirpath, dirnames)
        for d in dirnames:
            yield Path(dirpath) / d


def schedule_pruned_watches(
    observer: Observer, handler: FileSystemEventHandler, root: Path
) -> int:
    """가지치기된 디렉터리에 non-recursive watch를 건다. 반환값은 watch 수."""
    count = 0
    for d in iter_watch_dirs(root):
        observer.schedule(handler, str(d), recursive=False)
        count += 1
    return count


def pickup_new_dir(
    observer: Observer, handler: NeuralWatcherHandler, new_dir: Path
) -> int:
    """신규 디렉터리 편입 + 경쟁 해소 백필. 반환값은 추가된 watch 수.

    watch가 걸리기 전에 이미 생긴 파일(디렉터리와 한 버스트로 생성된 파일,
    이동된 트리 안 기존 파일)은 생성 이벤트를 영원히 놓친다. 편입 시점에
    단일 순회로 watch 등록과 기존 파일 백필을 함께 수행해 경쟁을 닫는다.
    """
    try:
        resolved = new_dir.resolve()
    except OSError:
        return 0
    if (
        not resolved.is_dir()
        or is_index_excluded_path(resolved)
        or is_watch_skipped_path(resolved)
    ):
        return 0
    count = 0
    for dirpath, dirnames, filenames in os.walk(resolved):
        _keep_subdirs(dirpath, dirnames)
        cur = Path(dirpath)
        observer.schedule(handler, str(cur), recursive=False)
        count += 1
        for f in filenames:
            fp = cur / f
            if fp.suffix.lower() in TARGET_EXTENSIONS and not handler.should_ignore(str(fp)):
                handler.pending_upserts.add(fp)
    handler.last_event_time = time.time()
    return count


def build_root_observers(
    roots: Dict[str, Path],
    handler: FileSystemEventHandler,
) -> Dict[str, Observer]:
    """루트별 독립 Observer 생성.

    inotify max_queued_events 한도는 인스턴스당 적용되므로, 루트마다 Observer를
    분리하면 커널 큐 용량이 루트 수만큼 배가되어 단일 루트 폭주가 전체를 막지
    않는다. 각 Observer에는 가지치기된 watch만 스케줄한다.
    """
    observers: Dict[str, Observer] = {}
    for ns, root in roots.items():
        observer = Observer()
        n = schedule_pruned_watches(observer, handler, root)
        logger.info(f"  • [{ns.upper()}] {root} — watch {n}개 (가지치기 적용)")
        observers[ns] = observer
    return observers


def process_batch(upserts: Set[Path], deletes: Set[Path]) -> Dict[str, Any]:
    """디바운스된 배치 이벤트를 처리하여 마더박스 동기화."""
    conn = init_registry_db()
    vec_conn = init_vectors_db()

    upsert_count = 0
    tombstone_count = 0
    docs_to_index = []

    # 1. 삭제 및 이동된 파일 처리 (Tombstone 전이)
    for p in deletes:
        _, node_id = resolve_node_id(p)
        res = mark_node_tombstone(conn, node_id, reason="file_deleted_or_moved")
        if res.get("status") == "tombstone_marked":
            tombstone_count += 1

    # 2. 생성 및 수정된 파일 처리 (Upsert 색인)
    for p in upserts:
        if not p.exists() or not p.is_file():
            continue
        _, node_id = resolve_node_id(p)
        res = scan_and_index_file(conn, p, REPO_ROOT)
        upsert_count += 1
        if res.get("grade") != CONFIDENTIAL and p.suffix.lower() in {".md", ".txt"}:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
                docs_to_index.append((node_id, text, res.get("grade", "PUBLIC")))
            except Exception:
                pass

    # 3. 벡터 배치 임베딩
    chunks_embedded = 0
    if docs_to_index:
        chunks_embedded = index_multiple_documents(vec_conn, docs_to_index, batch_size=64)

    # 4. 결손 링크 GAPS.md 갱신
    gaps = []
    if tombstone_count > 0 or upsert_count > 0:
        gaps = scan_and_promote_gaps(conn)

    # 5. 마더박스 MANIFEST 갱신 — keeper 스키마(1.0.0 키)와 병합한다.
    #    전면 덮어쓰면 total_nodes/cluster_count 등 keeper 원장 키가 소실되어
    #    대시보드/상태 조회가 0으로 퇴화한다 (2026-10-13 WO-09 실측 회귀).
    manifest_path = MOTHERBOX_ROOT / "MANIFEST.json"
    try:
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest_data, dict):
            manifest_data = {}
    except (OSError, ValueError):
        manifest_data = {}
    accel_st = get_accelerator_status()
    manifest_data.update({
        "schema": "neural-link-motherbox",
        "version": "1.1.0",
        "last_watcher_sync": datetime.datetime.now().isoformat(),
        "accelerator": accel_st,
        "last_batch": {
            "upsert_count": upsert_count,
            "tombstone_count": tombstone_count,
            "chunks_embedded": chunks_embedded,
            "active_gaps": len(gaps),
        },
    })
    manifest_path.write_text(json.dumps(manifest_data, indent=2, ensure_ascii=False), encoding="utf-8")

    logger.info(
        f"[SYNC COMPLETED] Upsert: {upsert_count}, Tombstone: {tombstone_count}, "
        f"Chunks: {chunks_embedded}, Gaps: {len(gaps)}"
    )

    return {
        "upsert_count": upsert_count,
        "tombstone_count": tombstone_count,
        "chunks_embedded": chunks_embedded,
        "active_gaps": len(gaps),
        "accelerator": accel_st,
    }


def run_daemon(debounce_sec: float = 5.0) -> None:
    """실시간 감시자 데몬 실행."""
    active_roots = get_active_workspace_roots()
    logger.info(f"🚀 Live Neural Link Watcher 가동 — 감시 대상: {list(active_roots.keys())}")

    accel = get_accelerator_status()
    logger.info(f"⚡ 가속기 프로필: Primary={accel['primary']}, NPU={accel['npu']['status']}, iGPU={accel['igpu_rocm']['available']}")

    # 2단계 결선: Observer는 handler를, handler의 신규-디렉터리 콜백은 Observer를
    # 필요로 하므로(순환 참조) 콜백은 감시망 구축 후 연결한다.
    handler = NeuralWatcherHandler(debounce_sec=debounce_sec)
    root_observers = build_root_observers(active_roots, handler)
    resolved_roots = {ns: p.resolve() for ns, p in active_roots.items()}

    def _watch_new_dir(p: Path) -> None:
        try:
            rp = p.resolve()
        except OSError:
            return
        for ns, rroot in resolved_roots.items():
            if rp == rroot or rroot in rp.parents:
                n = pickup_new_dir(root_observers[ns], handler, rp)
                logger.info(f"[WATCH] 신규 디렉터리 편입 [{ns.upper()}] {rp} (+{n})")
                break

    handler.on_dir_created = _watch_new_dir

    for ob in root_observers.values():
        ob.start()
    running = True

    def sig_handler(_sig, _frame):
        nonlocal running
        logger.info("종료 신호 수신. 감시자를 정지합니다...")
        running = False
        for ob in root_observers.values():
            ob.stop()

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    try:
        while running:
            time.sleep(1.0)
            now = time.time()
            # 디바운스 윈도우 경과 확인
            if (handler.pending_upserts or handler.pending_deletes) and (now - handler.last_event_time >= debounce_sec):
                upserts = set(handler.pending_upserts)
                deletes = set(handler.pending_deletes)
                handler.pending_upserts.clear()
                handler.pending_deletes.clear()
                try:
                    process_batch(upserts, deletes)
                except Exception:
                    # 배치 실패가 감시 루프를 죽이지 않게 격리한다 (다음 윈도우에 재시도).
                    logger.exception("[SYNC] 배치 처리 실패 — 다음 디바운스 윈도우에 재시도")
    except Exception as e:
        logger.error(f"감시 루프 오류: {e}")
    finally:
        for ob in root_observers.values():
            ob.stop()
        for ob in root_observers.values():
            ob.join()
        logger.info("Live Neural Link Watcher 안전하게 종료됨.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daemon", action="store_true", help="백그라운드 실시간 감시 데몬 실행")
    parser.add_argument("--once", action="store_true", help="단일 1회성 스캔 및 동기화 수행")
    parser.add_argument("--status", action="store_true", help="현재 워처 및 하드웨어 가속기 상태 출력")
    parser.add_argument("--debounce", type=float, default=5.0, help="디바운스 윈도우 (초)")
    args = parser.parse_args()

    if args.status:
        accel = get_accelerator_status()
        roots = {k: str(v) for k, v in get_active_workspace_roots().items()}
        print(json.dumps({
            "active_workspace_roots": roots,
            "accelerator": accel,
        }, indent=2, ensure_ascii=False))
        return 0

    if args.once:
        logger.info("단일 동기화 사이클 실행 중...")
        res = process_batch(set(), set())
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    run_daemon(debounce_sec=args.debounce)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
