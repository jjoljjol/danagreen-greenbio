#!/usr/bin/env python3
"""AI DryLab Zotero Synchronization CLI (sync_zotero_papers.py).

Synchronizes verified scholarly literature into the researcher's Zotero personal library:
  - Automated pre-ingest fact-checking gate (Crossref/PubMed/arXiv).
  - Open Access PDF retrieval and SHA-256 anchoring.
  - Multi-collection domain routing (Cultivated Meat, Immortalization, AI Research).
  - Audit note and child attachment creation.
  - Evidence ledger logging (evidence/EXP-ZOTERO-BATCH-SYNC-01.json).

Usage:
  # Sync all curated real papers:
  python3 90-dev-tools/sync_zotero_papers.py --all-real

  # Sync single verified paper by query or DOI:
  python3 90-dev-tools/sync_zotero_papers.py --query "Beefy-R Stout 2023"

  # Dry-run / mock mode:
  python3 90-dev-tools/sync_zotero_papers.py --all-real --mock
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
LIBS_DIR = PROJECT_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_paper_factcheck import PaperFactChecker
from drylab_zotero_sync import ZoteroSyncClient

# Master registry of verified scholarly literature in AI DryResearchLab
CURATED_REAL_PAPERS: List[Dict[str, Any]] = [
    {
        "id": "stout-2023-beefy-r",
        "query": "10.1016/j.biomaterials.2023.122092",
        "title": "A Beefy-R culture medium: Replacing albumin with rapeseed protein isolates",
        "first_author": "Stout, Andrew J.",
        "year": 2023,
        "journal": "Biomaterials",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "stout-2023-ibsc",
        "query": "10.1021/acssynbio.3c00216",
        "title": "Immortalized Bovine Satellite Cells for Cultured Meat Applications",
        "first_author": "Stout, Andrew J.",
        "year": 2023,
        "journal": "ACS Synthetic Biology",
        "domain": "immortalization",
        "collection_key": "HQSNFJMI",  # 01_Immortalization_Systems
    },
    {
        "id": "stout-2024-autocrine",
        "query": "10.1016/j.crsus.2023.100009",
        "title": "Engineered autocrine signaling eliminates muscle cell FGF2 requirements for cultured meat production",
        "first_author": "Stout, Andrew J.",
        "year": 2024,
        "journal": "Cell Reports Sustainability",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "stout-2022-beefy-9",
        "query": "10.1038/s42003-022-03423-8",
        "title": "Simple and effective serum-free medium for sustained expansion of bovine satellite cells for cell cultured meat",
        "first_author": "Stout, Andrew J.",
        "year": 2022,
        "journal": "Communications Biology",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "ben-arye-2020-scaffold",
        "query": "10.1038/s43016-020-0046-5",
        "title": "Textured soy protein scaffolds enable the generation of three-dimensional bovine skeletal muscle tissue for cell-based meat",
        "first_author": "Ben-Arye, Tom",
        "year": 2020,
        "journal": "Nature Food",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "kang-2021-bioprinting",
        "query": "10.1038/s41467-021-25236-9",
        "title": "Engineered whole cut meat-like tissue by the assembly of cell fibers using tendon-gel integrated bioprinting",
        "first_author": "Kang, Dong-Hee",
        "year": 2021,
        "journal": "Nature Communications",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "park-2024-rice-hybrid",
        "query": "10.1016/j.matt.2024.01.015",
        "title": "Rice grains integrated with animal cells: A shortcut to a sustainable food system",
        "first_author": "Park, Sohyeon",
        "year": 2024,
        "journal": "Matter",
        "domain": "cultured_meat",
        "collection_key": "5HNMB4G4",  # 02_Cultured_Meat_Engineering
    },
    {
        "id": "miao-2025-paper2agent",
        "query": "arXiv:2509.06917",
        "title": "Paper2Agent",
        "first_author": "Miao, Jiacheng",
        "year": 2025,
        "journal": "arXiv",
        "domain": "ai_research",
        "collection_key": "PCH4PZ4W",  # 04_AI_Driven_Research
    },
]


def sync_single(
    query: str,
    collection_key: Optional[str] = None,
    mock: bool = False,
    fetch_pdf: bool = True,
) -> Optional[Dict[str, Any]]:
    checker = PaperFactChecker(strict_mode=True)
    print(f"[*] Fact-checking and resolving: {query}...")
    fc_res = checker.verify_paper(query, fetch_pdf=fetch_pdf, mock=mock)
    if not fc_res.is_real:
        print(f"[!] Cannot sync: Paper is not verified real ({fc_res.status})")
        print(f"    Reason: {fc_res.reason}")
        return None

    print(f"[+] Verified: '{fc_res.canonical_title}' (DOI: {fc_res.doi})")
    client = ZoteroSyncClient()
    res = client.sync_verified_paper(
        fc_res.to_dict(),
        collection_key=collection_key,
        mock=mock,
    )
    print(f"[+] Zotero Sync Status: {res.get('status')}")
    print(f"    Item Key:    {res.get('zotero_key')}")
    print(f"    Collection:  {res.get('collection')}")
    print(f"    Zotero URL:  {res.get('zotero_url')}")
    print(f"    Tags:        {', '.join(res.get('tags', []))}")
    return res


def sync_batch(
    papers: List[Dict[str, Any]],
    mock: bool = False,
    fetch_pdf: bool = True,
    record_evidence: bool = True,
) -> Dict[str, Any]:
    print(f"\n=======================================================")
    print(f"🚀 AI DryLab Sovereign Zotero Batch Synchronization")
    print(f"   Target Real Papers: {len(papers)} items")
    print(f"   Mode: {'MOCK/OFFLINE' if mock else 'LIVE ZOTERO API'}")
    print(f"=======================================================\n")

    client = ZoteroSyncClient()
    checker = PaperFactChecker(strict_mode=True)

    results: List[Dict[str, Any]] = []
    success_count = 0
    fail_count = 0

    for idx, paper in enumerate(papers, start=1):
        pid = paper.get("id", f"paper-{idx}")
        p_query = paper.get("query") or paper.get("doi") or paper.get("title")
        col_key = paper.get("collection_key")
        print(f"[{idx}/{len(papers)}] Processing '{paper.get('title')}'...")
        print(f"      Query: {p_query}")

        try:
            fc_res = checker.verify_paper(p_query, fetch_pdf=fetch_pdf, mock=mock)
            if not fc_res.is_real:
                print(f"      ❌ REJECTED: Not verified real ({fc_res.status})")
                results.append({
                    "id": pid,
                    "query": p_query,
                    "status": "REJECTED_HALLUCINATION",
                    "reason": fc_res.reason,
                })
                fail_count += 1
                continue

            sync_res = client.sync_verified_paper(
                fc_res.to_dict(),
                collection_key=col_key,
                mock=mock,
            )
            print(f"      ✅ SYNCED: {sync_res.get('status')} | Key: {sync_res.get('zotero_key')} | Col: {sync_res.get('collection')}")
            results.append({
                "id": pid,
                "query": p_query,
                "title": fc_res.canonical_title,
                "doi": fc_res.doi,
                "pmid": fc_res.pmid,
                "status": sync_res.get("status"),
                "zotero_key": sync_res.get("zotero_key"),
                "zotero_url": sync_res.get("zotero_url"),
                "collection": sync_res.get("collection"),
                "pdf_attached": sync_res.get("pdf_attached"),
                "audit_note_attached": sync_res.get("audit_note_attached"),
            })
            success_count += 1
        except Exception as exc:
            print(f"      ⚠️ ERROR: {exc}")
            results.append({
                "id": pid,
                "query": p_query,
                "status": "ERROR",
                "error": str(exc),
            })
            fail_count += 1

    summary = {
        "id": "EXP-ZOTERO-BATCH-SYNC-01",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "pipeline": "Paper2Review-ZoteroSync",
        "user_id": client.user_id,
        "mode": "mock" if mock else "live",
        "total_targets": len(papers),
        "success_count": success_count,
        "failed_count": fail_count,
        "results": results,
    }

    if record_evidence:
        evidence_file = PROJECT_ROOT / "evidence" / "EXP-ZOTERO-BATCH-SYNC-01.json"
        evidence_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\n[+] Evidence recorded: {evidence_file}")
        # Auto re-anchor manifest
        try:
            tools_dir = PROJECT_ROOT / "90-dev-tools"
            if str(tools_dir) not in sys.path:
                sys.path.insert(0, str(tools_dir))
            from verify_evidence_integrity import verify_all_evidence
            verify_all_evidence(auto_update_manifest=True)
            print("[+] evidence/MANIFEST.json synchronized successfully.")
        except Exception as e:
            print(f"[!] Note: Manifest update skipped ({e})")

    print(f"\n=======================================================")
    print(f"🎉 Batch Synchronization Completed: {success_count}/{len(papers)} Succeeded")
    print(f"=======================================================\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="AI DryLab Zotero Paper Synchronizer")
    parser.add_argument("--query", help="Paper title, citation, or DOI to sync", default=None)
    parser.add_argument("--collection", help="Zotero collection key", default=None)
    parser.add_argument("--all-real", "--all-curated", action="store_true", help="Sync all curated real papers")
    parser.add_argument("--no-pdf", action="store_true", help="Skip fetching PDF attachments")
    parser.add_argument("--mock", action="store_true", help="Run in mock/offline mode")
    args = parser.parse_args()

    fetch_pdf = not args.no_pdf

    if args.query:
        res = sync_single(args.query, collection_key=args.collection, mock=args.mock, fetch_pdf=fetch_pdf)
        return 0 if res else 1

    if args.all_real:
        res_summary = sync_batch(CURATED_REAL_PAPERS, mock=args.mock, fetch_pdf=fetch_pdf)
        return 0 if res_summary.get("failed_count", 0) == 0 else 1

    # Default if no arguments provided: sync curated real papers
    print("[*] No specific query specified. Defaulting to curated real papers batch sync (--all-real).")
    res_summary = sync_batch(CURATED_REAL_PAPERS, mock=args.mock, fetch_pdf=fetch_pdf)
    return 0 if res_summary.get("failed_count", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
