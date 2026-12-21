#!/usr/bin/env python3
"""90-dev-tools/reflib.py — 축적형 서지 원장 CLI.

분석에 쓰인 근거 문헌을 조회·내보내기·Zotero 승격한다. 원장은
`knowledge/reference-library/registry.sqlite` 하나이고 나머지는 파생물이다.

  reflib stats                       원장 현황
  reflib find "single-cell"          제목/DOI 검색 (재사용 지점)
  reflib import-zotero               기존 Zotero 라이브러리를 원장으로 흡수 (읽기 전용)
  reflib import-corpus               디스크의 문헌 코퍼스(DOI+초록)를 원장으로 흡수
  reflib harvest-manuscripts         랩이 인용한 참조를 원장에 등록 (후보 상태)
  reflib enrich [--limit N]          후보를 초록으로 승격 (Crossref/EuropePMC, 클라우드 기본 off)
  reflib validate-evidence           클라우드 승격분의 제목 일치를 재검증 (오귀속 강등)
  reflib dedupe                      같은 논문의 DOI키/제목키 중복을 하나로 병합
  reflib expand [--seeds N]          OpenAlex 인용 그래프 1-hop 확장 (ResearchRabbit 대체)
  reflib import-ris <path>           기존 RIS(예: RR 왕복분)를 원장으로 흡수
  reflib export-ris                  reflib-master.ris 재생성 (멱등)
  reflib rebuild-mirrors             뉴럴링크용 JSON 미러 재생성
  reflib push-zotero                 Zotero 승격 예정 목록 (기본 dry-run)
  reflib push-zotero --apply         실제 업로드 (DOI 중복은 건너뜀)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBS_DIR = REPO_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_reference_registry import (  # noqa: E402
    ReferenceRegistry,
    normalize_title,
)


def _print_stats(reg: ReferenceRegistry, as_json: bool) -> None:
    stats = reg.stats()
    if as_json:
        print(json.dumps(stats, indent=2, ensure_ascii=False))
        return
    print("=" * 64)
    print("AI DryLab Reference Library")
    print("=" * 64)
    print(f"레코드        : {stats['total']}  (DOI 보유 {stats['with_doi']})")
    print(f"누적 사용     : {stats['total_uses']}회 / 사용기록 {stats['usage_rows']}행")
    print(f"Zotero 승격   : {stats['pushed_to_zotero']}")
    print(f"상태          : {stats['by_status'] or '—'}")
    print(f"근거 출처     : {stats['by_evidence_source'] or '—'}")
    print(f"마지막 사용   : {stats['last_used_utc'] or '—'}")
    print("=" * 64)


def _status_tag(status: Optional[str]) -> str:
    """Trust level must survive the trip into Zotero.

    The nightly loop pushes both evidence-backed records and bare OpenAlex candidates.
    Without a tag the library shows no difference between a claim we verified against
    the cited work's text and a title we merely discovered.
    """
    return "AI-DryLab-Verified" if status == "verified" else "AI-DryLab-Unverified"


def _print_records(records, as_json: bool) -> None:
    if as_json:
        print(json.dumps(records, indent=2, ensure_ascii=False))
        return
    if not records:
        print("일치하는 레퍼런스가 없습니다.")
        return
    for r in records:
        marker = "Z" if r.get("zotero_key") else "-"
        print(f"[{marker}] {r['ref_key'][:48]:48s} uses={r['uses']:>2}  {r.get('title','')[:52]}")


def _push_zotero(reg: ReferenceRegistry, args) -> int:
    from drylab_zotero_sync import ZoteroSyncClient

    client = ZoteroSyncClient()
    if not client.is_configured() and not args.mock:
        print("Zotero 자격증명이 없습니다 (control/.zotero_credentials.json).", file=sys.stderr)
        return 2

    collection_key = args.collection
    if not collection_key and not args.mock:
        collection_key = client.get_or_create_collection("AI-DryLab-ReferenceLibrary")

    candidates = [
        r for r in reg.iter_records()
        if r.get("status") in ("verified", "unverified") and not r.get("zotero_key")
    ][: args.limit]
    if not candidates:
        print("승격할 신규 레퍼런스가 없습니다.")
        return 0

    print(f"{'[APPLY]' if args.apply else '[DRY-RUN]'} 승격 후보 {len(candidates)}건")
    pushed = skipped = failed = 0
    for record in candidates:
        doi = record.get("doi")
        title = record.get("title") or "(untitled)"
        if not args.apply:
            # Dry-run answers "what would change", which needs no existence lookups.
            # Doing them anyway cost ~60s per run (2 API calls per candidate).
            print(f"  would-add  {title[:60]}  {doi or '(no doi)'}")
            continue

        existing = None
        if doi:
            existing = client.find_item_by_doi(doi, mock=args.mock)
        if existing is None and title and not args.mock:
            # A paper already in Zotero without a DOI would otherwise be added again.
            from drylab_zotero_sync import ZOTERO_API_BASE
            import urllib.parse as _urlparse

            try:
                hits = client._get_json(
                    f"{ZOTERO_API_BASE}/users/{client.user_id}/items"
                    f"?q={_urlparse.quote(title[:120])}&limit=25"
                )
                wanted = normalize_title(title)
                for hit in hits or []:
                    data = hit.get("data", {}) if isinstance(hit, dict) else {}
                    if normalize_title(data.get("title") or "") == wanted and wanted:
                        existing = hit
                        break
            except Exception:
                existing = None
        if existing is not None:
            if True:
                key = existing.get("key") or (existing.get("data") or {}).get("key")
                print(f"  skip  already-in-zotero  {doi}")
                if args.apply and key:
                    reg.mark_zotero(record["ref_key"], key)
                skipped += 1
                continue
        try:
            authors = json.loads(record.get("authors_json") or "[]")
        except json.JSONDecodeError:
            authors = []
        result = client.sync_verified_paper(
            {
                "title": record.get("title"),
                "canonical_title": record.get("title"),
                "doi": doi,
                "authors": authors,
                "year": record.get("year"),
                "journal": record.get("journal"),
            },
            collection_key=collection_key,
            extra_tags=["AI-DryLab-ReferenceLibrary", _status_tag(record.get("status"))],
            attach_pdf=False,
            attach_audit_note=False,
            mock=args.mock,
        )
        if result.get("zotero_key"):
            reg.mark_zotero(record["ref_key"], result["zotero_key"])
            print(f"  added  {title[:60]}  -> {result['zotero_key']}")
            pushed += 1
        else:
            print(f"  FAIL   {title[:60]}  {result.get('status')}")
            failed += 1

    print(f"완료: added={pushed} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI DryLab 축적형 서지 원장")
    parser.add_argument("--root", default=None, help="원장 루트 (기본 knowledge/reference-library)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_stats = sub.add_parser("stats", help="원장 현황")
    p_stats.add_argument("--json", action="store_true")

    p_find = sub.add_parser("find", help="제목/DOI 검색")
    p_find.add_argument("query")
    p_find.add_argument("--limit", type=int, default=20)
    p_find.add_argument("--json", action="store_true")

    sub.add_parser("import-zotero", help="기존 Zotero 라이브러리 흡수 (읽기 전용)")

    p_corpus = sub.add_parser("import-corpus", help="디스크 문헌 코퍼스(DOI+초록) 흡수")
    p_corpus.add_argument("--glob", action="append", default=None,
                          help="스캔 패턴 (기본 evidence/*.json)")

    p_man = sub.add_parser("harvest-manuscripts", help="랩 문서의 참조를 후보로 등록")
    p_man.add_argument("--glob", action="append", default=None,
                       help="스캔 패턴 (기본 papers/reviewed/*.md)")

    p_enrich = sub.add_parser("enrich", help="후보 레퍼런스를 초록으로 승격")
    p_enrich.add_argument("--limit", type=int, default=50)
    p_enrich.add_argument("--cloud", action="store_true", help="DOI 없는 항목까지 gsk로 탐색")
    p_enrich.add_argument("--no-network", action="store_true")

    sub.add_parser("validate-evidence", help="클라우드 승격분 제목 일치 재검증")
    sub.add_parser("dedupe", help="제목 기준 중복 병합")

    p_expand = sub.add_parser("expand", help="OpenAlex 인용 그래프 1-hop 확장")
    p_expand.add_argument("--seeds", type=int, default=10, help="시드로 쓸 원장 레코드 수")
    p_expand.add_argument("--per-seed", type=int, default=10, help="시드당 후보 수(참조+피인용)")
    p_expand.add_argument("--mailto", default=None, help="OpenAlex polite pool 연락처")

    p_import = sub.add_parser("import-ris", help="기존 RIS를 원장으로 흡수 (멱등)")
    p_import.add_argument("path")

    p_ris = sub.add_parser("export-ris", help="reflib-master.ris 재생성")
    p_ris.add_argument("--out", default=None)

    sub.add_parser("rebuild-mirrors", help="뉴럴링크 색인용 JSON 미러 재생성")

    p_push = sub.add_parser("push-zotero", help="Zotero 승격 (기본 dry-run)")
    p_push.add_argument("--apply", action="store_true", help="실제 업로드")
    p_push.add_argument("--collection", default=None, help="Zotero collection key")
    p_push.add_argument("--limit", type=int, default=50)
    p_push.add_argument("--mock", action="store_true", help="네트워크 없이 경로 검증")

    args = parser.parse_args(argv)
    reg = ReferenceRegistry(Path(args.root) if args.root else None)

    if args.command == "stats":
        _print_stats(reg, args.json)
        return 0
    if args.command == "find":
        _print_records(reg.find(args.query, limit=args.limit), args.json)
        return 0
    if args.command == "import-zotero":
        from drylab_zotero_sync import ZOTERO_API_BASE, ZoteroSyncClient

        client = ZoteroSyncClient()
        if not client.is_configured():
            print("Zotero 자격증명이 없습니다.", file=sys.stderr)
            return 2
        created = merged = seen = 0
        start = 0
        while True:
            url = f"{ZOTERO_API_BASE}/users/{client.user_id}/items/top?limit=100&start={start}"
            try:
                page = client._get_json(url)
            except Exception as exc:
                print(f"Zotero read failed at start={start}: {exc}", file=sys.stderr)
                break
            if not page:
                break
            for item in page:
                data = item.get("data", {}) if isinstance(item, dict) else {}
                if data.get("itemType") in ("attachment", "note", "annotation"):
                    continue
                title = (data.get("title") or "").strip()
                doi = data.get("DOI") or None
                if not title and not doi:
                    continue
                seen += 1
                creators = data.get("creators") or []
                authors = [str(c.get("lastName") or c.get("name") or "").strip()
                           for c in creators if isinstance(c, dict)]
                year = ""
                raw_date = str(data.get("date") or "")
                if raw_date[:4].isdigit():
                    year = raw_date[:4]
                result = reg.upsert({
                    "doi": doi,
                    "title": title or None,
                    "authors": [a for a in authors if a],
                    "year": year or None,
                    "journal": (data.get("publicationTitle") or "").strip() or None,
                    "zotero_key": item.get("key"),
                    "status": "pushed",
                })
                if result is None:
                    continue
                created += 1 if result.created else 0
                merged += 0 if result.created else 1
            start += len(page)
            if len(page) < 100:
                break
        print(f"zotero import: seen={seen} new={created} merged={merged}")
        return 0

    if args.command == "import-corpus":
        import json as _json

        patterns = args.glob or ["evidence/*.json"]
        created = merged = 0
        for pattern in patterns:
            for path in sorted(REPO_ROOT.glob(pattern)):
                try:
                    data = _json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                records = data.values() if isinstance(data, dict) else data
                if not isinstance(records, (list, dict)):
                    continue
                for rec in records:
                    if not isinstance(rec, dict) or not rec.get("doi") or not rec.get("abstract"):
                        continue
                    result = reg.upsert({
                        "doi": rec.get("doi"),
                        "title": rec.get("title"),
                        "authors": rec.get("authors") or [],
                        "year": str(rec.get("pub_date") or rec.get("year") or "")[:4] or None,
                        "journal": rec.get("journal"),
                        "status": "verified",
                        "evidence_source": "corpus",
                        "evidence_sha256": __import__("hashlib").sha256(
                            str(rec["abstract"]).encode("utf-8")).hexdigest(),
                    })
                    if result is None:
                        continue
                    created += 1 if result.created else 0
                    merged += 0 if result.created else 1
        print(f"corpus import: new={created} merged={merged}")
        return 0

    if args.command == "harvest-manuscripts":
        from drylab_citation_verification import parse_reference_entries

        patterns = args.glob or ["papers/reviewed/*.md", "papers/drafts/*.md"]
        created = merged = refs_seen = 0
        for pattern in patterns:
            for path in sorted(REPO_ROOT.glob(pattern)):
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                body_split = text.split("## References")
                if len(body_split) < 2:
                    body_split = text.split("## 참고문헌")
                if len(body_split) < 2:
                    continue
                for entry in parse_reference_entries(body_split[-1]):
                    refs_seen += 1
                    result = reg.upsert({
                        "doi": entry.doi,
                        "title": entry.title or (entry.raw[:200] or None),
                        "authors": [entry.lead_author] if entry.lead_author else [],
                        "status": "unverified",
                    })
                    if result is None:
                        continue
                    created += 1 if result.created else 0
                    merged += 0 if result.created else 1
                    reg.record_usage(result.ref_key, str(path.relative_to(REPO_ROOT)), "CITED")
        print(f"manuscript harvest: refs={refs_seen} new={created} merged={merged}")
        return 0

    if args.command == "enrich":
        import hashlib

        from drylab_reference_acquisition import ReferenceAcquirer

        acquirer = ReferenceAcquirer(allow_network=not args.no_network, allow_cloud=args.cloud)
        targets = [
            r for r in reg.iter_records(status="unverified")
            if r.get("doi") or (args.cloud and r.get("title"))
        ][: args.limit]
        if not targets:
            print("승격할 후보가 없습니다.")
            return 0
        promoted = 0
        for record in targets:
            ref = type("Ref", (), {
                "doi": record.get("doi"), "title": record.get("title"),
                "raw": record.get("title") or "", "lead_author": "",
            })()
            bundle = acquirer.bundle(ref)
            if not bundle.text:
                print(f"  miss   {(record.get('doi') or record.get('title') or '')[:60]}")
                continue
            reg.upsert({
                "doi": record.get("doi"),
                "title": record.get("title"),
                "status": "verified",
                "evidence_source": bundle.source,
                "evidence_sha256": hashlib.sha256(bundle.text.encode("utf-8")).hexdigest(),
                "abstract": bundle.text,
            })
            promoted += 1
            print(f"  ok     {(record.get('doi') or '')[:50]:50s} <- {bundle.source}")
        print(f"enrich: promoted={promoted}/{len(targets)}")
        return 0

    if args.command == "expand":
        import hashlib
        import json as _json
        import os
        import urllib.parse
        import urllib.request

        from drylab_reference_registry import openalex_candidate

        mailto = args.mailto or os.environ.get("DRYLAB_OPENALEX_MAILTO") or ""
        headers = {"User-Agent": f"AI-DryLab-RefLib/1.0 (mailto:{mailto})"}

        def _get(url):
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=40) as resp:
                return _json.loads(resp.read().decode("utf-8"))

        def _works_by_id(ids):
            out = []
            for start in range(0, len(ids), 50):
                chunk = ids[start:start + 50]
                filt = "|".join(c.replace("https://openalex.org/", "") for c in chunk)
                params = urllib.parse.urlencode({
                    "filter": f"openalex_id:{filt}",
                    "per-page": 50,
                    "select": "id,doi,title,display_name,authorships,publication_year,"
                              "primary_location,cited_by_count,abstract_inverted_index",
                    "mailto": mailto,
                })
                try:
                    payload = _get(f"https://api.openalex.org/works?{params}")
                except Exception as exc:
                    print(f"  openalex fetch failed: {exc}", file=sys.stderr)
                    continue
                out.extend(payload.get("results") or [])
            return out

        seeds = [r for r in reg.iter_records()
                 if r.get("doi") and r.get("status") in ("verified", "pushed")][: args.seeds]
        if not seeds:
            print("확장할 시드(DOI 보유)가 없습니다.")
            return 0
        print(f"seeds={len(seeds)} per_seed={args.per_seed}")

        neighbour_ids = []
        for seed in seeds:
            try:
                work = _get("https://api.openalex.org/works/doi:" + urllib.parse.quote(seed["doi"]))
            except Exception as exc:
                print(f"  seed miss {seed['doi']}: {exc}")
                continue
            refs = [w for w in (work.get("referenced_works") or []) if w]
            neighbour_ids.extend(refs[: args.per_seed])
            if work.get("cited_by_api_url"):
                try:
                    cited = _get(work["cited_by_api_url"] + f"&per-page={args.per_seed}&mailto={mailto}")
                    neighbour_ids.extend(w.get("id") for w in (cited.get("results") or []) if w.get("id"))
                except Exception:
                    pass

        unique = list(dict.fromkeys([n for n in neighbour_ids if n]))
        print(f"neighbours discovered: {len(unique)}")
        if not unique:
            return 0

        created = merged = verified = 0
        for work in _works_by_id(unique):
            entry = openalex_candidate(work)
            if entry is None:
                continue
            entry.pop("openalex_id", None)
            entry.pop("cited_by_count", None)
            result = reg.upsert(entry)
            if result is None:
                continue
            created += 1 if result.created else 0
            merged += 0 if result.created else 1
            if entry.get("evidence_sha256"):
                verified += 1
        print(f"expand: new={created} merged={merged} with_abstract={verified}")
        return 0

    if args.command == "dedupe":
        merged = reg.merge_duplicates()
        for row in merged:
            print(f"  kept {row['kept'][:52]}  <= {len(row['absorbed'])} duplicate(s)")
        print(f"dedupe: {len(merged)} group(s) merged")
        return 0

    if args.command == "validate-evidence":
        from drylab_citation_verification import _extract_content_tokens
        from drylab_reference_acquisition import ReferenceAcquirer

        acquirer = ReferenceAcquirer(allow_network=False, allow_cloud=False)
        checked = demoted = 0
        # Materialise first: iter_records() keeps a read cursor open, and writing while
        # that cursor is suspended holds the SHARED lock -> "database is locked".
        for record in list(reg.iter_records()):
            if "gsk_cloud" not in (record.get("evidence_source") or ""):
                continue
            checked += 1
            ref = type("Ref", (), {
                "doi": record.get("doi"), "title": record.get("title"),
                "raw": record.get("title") or "", "lead_author": "",
            })()
            bundle = acquirer.bundle(ref)
            if not bundle.text:
                continue
            title_tokens = _extract_content_tokens(record.get("title") or "")
            if not title_tokens:
                continue
            evidence_tokens = _extract_content_tokens(bundle.text)
            share = len(title_tokens & evidence_tokens) / len(title_tokens)
            if share < 0.5:
                reg.set_status(record["ref_key"], "unverified")
                demoted += 1
                print(f"  demote {record['ref_key'][:48]:48s} title_match={share:.2f}")
            else:
                print(f"  keep   {record['ref_key'][:48]:48s} title_match={share:.2f}")
        print(f"validate-evidence: checked={checked} demoted={demoted}")
        return 0

    if args.command == "import-ris":
        from drylab_rr_zotero_bridge import parse_ris

        source = Path(args.path)
        entries = parse_ris(source.read_text(encoding="utf-8", errors="replace"))
        created = merged = 0
        for entry in entries:
            result = reg.upsert({
                "doi": entry.get("doi"),
                "title": entry.get("title"),
                "authors": entry.get("authors") or [],
                "year": entry.get("year"),
                "journal": entry.get("journal"),
                "status": "verified",
            })
            if result is None:
                continue
            created += 1 if result.created else 0
            merged += 0 if result.created else 1
        print(f"imported from {source.name}: new={created} merged={merged} total_entries={len(entries)}")
        return 0

    if args.command == "export-ris":
        path = reg.export_ris(Path(args.out) if args.out else None)
        print(f"RIS written: {path}")
        return 0
    if args.command == "rebuild-mirrors":
        print(f"mirrors rebuilt: {reg.rebuild_mirrors()}")
        return 0
    if args.command == "push-zotero":
        return _push_zotero(reg, args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
