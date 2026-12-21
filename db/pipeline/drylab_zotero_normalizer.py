"""AI DryLab Zotero Data Transformer & Schema Normalizer (drylab_zotero_normalizer.py).

Bidirectional data transformer between Zotero CSL-JSON API schemas and DryLab Canonical Records:
  1. DryLab -> Zotero CSL Item Transformer:
     - Converts PaperFactCheckResult / canonical record dict into Zotero API JSON payload.
     - Formats itemType (journalArticle, preprint), creators (author, editor), publicationTitle, DOI, extra.
     - Automatically attaches standard tags: ["AI-DryLab-Verified", "Paper2Review"] + domain tags.
  2. Zotero -> DryLab Normalized Record Transformer:
     - Extracts canonical title, authors, year, journal, DOI, PMID, PMCID, and tags from Zotero responses.
  3. Collection Router:
     - Maps domain topics to the user's live Zotero collections:
       - '02_Cultured_Meat_Engineering' (5HNMB4G4): Cultivated meat, bioreactors, SFM, media
       - '01_Immortalization_Systems' (HQSNFJMI): Immortalization, telomerase, CDK4, SV40T
       - '03_Multi_Omics_Data' (IE2Z97CU): Single-cell, spatial transcriptomics, RNA-seq
       - '04_AI_Driven_Research' (PCH4PZ4W): AI agents, Paper2Agent, LLM, digital twins
       - '5HC9UW49': Omics Datasets
       - 'QCR6GAA9': My Publications

Ponytail Directive:
  - Pure standard library (json, re, typing).
  - Deterministic transformation and unit testable pure functions.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple, Union

__all__ = [
    "KNOWN_COLLECTIONS",
    "drylab_to_zotero_item",
    "map_domain_to_collection",
    "parse_creators_for_zotero",
    "zotero_to_drylab_record",
]

# User's live Zotero library collections (verified via Zotero API)
KNOWN_COLLECTIONS: Dict[str, str] = {
    "01_Immortalization_Systems": "HQSNFJMI",
    "02_Cultured_Meat_Engineering": "5HNMB4G4",
    "03_Multi_Omics_Data": "IE2Z97CU",
    "04_AI_Driven_Research": "PCH4PZ4W",
    "Omics_Datasets": "5HC9UW49",
    "My_Publications": "QCR6GAA9",
}


def parse_creators_for_zotero(authors_list_or_str: Union[str, List[Any]]) -> List[Dict[str, str]]:
    """Parses authors into Zotero creators structure [{"creatorType": "author", "firstName": ..., "lastName": ...}]."""
    if not authors_list_or_str:
        return []

    raw_authors: List[str] = []
    dict_creators: List[Dict[str, str]] = []
    if isinstance(authors_list_or_str, list):
        for a in authors_list_or_str:
            if isinstance(a, dict):
                first = a.get("given") or a.get("firstName") or ""
                last = a.get("family") or a.get("lastName") or a.get("name") or ""
                # Zotero requires a non-empty lastName; fall back to the
                # displayName so a name-only creator is never silently dropped.
                if not last:
                    last = (first or "Unknown").strip()
                    first = ""
                dict_creators.append({
                    "creatorType": "author",
                    "firstName": first,
                    "lastName": last,
                })
            elif isinstance(a, str):
                raw_authors.append(a)
    else:
        # Split by comma or semicolon or 'and'
        text = str(authors_list_or_str)
        text = re.sub(r"\bet\s+al\.?", "", text, flags=re.IGNORECASE).strip()
        raw_authors = [p.strip() for p in re.split(r"[;,]|\band\b", text) if p.strip()]

    creators: List[Dict[str, str]] = []
    for author_str in raw_authors:
        author_str = author_str.strip()
        if not author_str:
            continue
        # Check "Last, First" format
        if "," in author_str:
            parts = author_str.split(",", 1)
            last = parts[0].strip()
            first = parts[1].strip()
        else:
            # "First Last" format
            parts = author_str.split()
            if len(parts) == 1:
                last = parts[0]
                first = ""
            else:
                last = parts[-1]
                first = " ".join(parts[:-1])
        creators.append({
            "creatorType": "author",
            "firstName": first,
            "lastName": last,
        })
    # Preserve original ordering: dict-based creators precede string-parsed ones.
    return dict_creators + creators


def map_domain_to_collection(topic_or_keywords: str) -> Optional[str]:
    """Maps domain keywords to the corresponding Zotero collection key."""
    if not topic_or_keywords:
        return KNOWN_COLLECTIONS.get("02_Cultured_Meat_Engineering")

    t = topic_or_keywords.lower()

    # 1. Immortalization
    if any(k in t for k in ["immortal", "telomerase", "tert", "cdk4", "sv40", "cell line"]):
        return KNOWN_COLLECTIONS["01_Immortalization_Systems"]

    # 2. Cultured Meat & Bioprocess
    if any(k in t for k in ["cultivated", "cultured", "meat", "media", "sfm", "bioreactor", "scaffold", "beefy", "bovine"]):
        return KNOWN_COLLECTIONS["02_Cultured_Meat_Engineering"]

    # 3. Multi-Omics
    if any(k in t for k in ["single-cell", "spatial", "transcriptom", "omics", "rna-seq", "scanpy", "tissue"]):
        return KNOWN_COLLECTIONS["03_Multi_Omics_Data"]

    # 4. AI & Agents
    if any(k in t for k in ["agent", "paper2agent", "llm", "pipeline", "digital twin", "sovereign"]):
        return KNOWN_COLLECTIONS["04_AI_Driven_Research"]

    return KNOWN_COLLECTIONS.get("02_Cultured_Meat_Engineering")


def drylab_to_zotero_item(
    drylab_record: Dict[str, Any],
    *,
    collection_key: Optional[str] = None,
    extra_tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Transforms a DryLab verified paper record / fact-check result into a Zotero CSL-JSON item payload."""
    title = (
        drylab_record.get("canonical_title")
        or drylab_record.get("title")
        or drylab_record.get("query")
        or "Untitled Research Item"
    )

    authors = drylab_record.get("authors") or []
    creators = parse_creators_for_zotero(authors)

    journal = drylab_record.get("journal") or ""
    year = drylab_record.get("year")
    date_str = str(year) if year else ""
    doi = drylab_record.get("doi") or ""
    arxiv_id = drylab_record.get("arxiv_id") or ""
    pmid = drylab_record.get("pmid") or ""

    # Determine itemType
    item_type = "preprint" if (arxiv_id and not journal or journal.lower() == "arxiv") else "journalArticle"

    # URL determination
    url = ""
    if doi:
        url = f"https://doi.org/{doi}"
    elif arxiv_id:
        url = f"https://arxiv.org/abs/{arxiv_id}"
    elif drylab_record.get("pdf_url"):
        url = drylab_record["pdf_url"]

    # Build extra field with provenance metadata
    extra_lines = ["Verified: AI DryResearchLab"]
    if pmid:
        extra_lines.append(f"PMID: {pmid}")
    if arxiv_id:
        extra_lines.append(f"arXiv: {arxiv_id}")
    if drylab_record.get("status"):
        extra_lines.append(f"DryLab-Status: {drylab_record['status']}")
    if drylab_record.get("confidence"):
        extra_lines.append(f"Confidence: {drylab_record['confidence']}")
    if drylab_record.get("pdf_sha256"):
        extra_lines.append(f"PDF-SHA256: {drylab_record['pdf_sha256']}")
    if drylab_record.get("pdf_path"):
        extra_lines.append(f"Local-PDF: {drylab_record['pdf_path']}")

    # Build tags
    tag_list = ["AI-DryLab-Verified", "Paper2Review"]
    if extra_tags:
        tag_list.extend(extra_tags)
    if drylab_record.get("status") == "VERIFIED_REAL":
        tag_list.append("Status-VerifiedReal")
    elif drylab_record.get("status") == "HALLUCINATION_DETECTED":
        tag_list.append("Status-HallucinationDetected")

    # Collections
    target_col = collection_key or map_domain_to_collection(f"{title} {journal}")
    collections = [target_col] if target_col else []

    item_payload = {
        "itemType": item_type,
        "title": title,
        "creators": creators,
        "date": date_str,
        "DOI": doi,
        "url": url,
        "extra": "\n".join(extra_lines),
        "tags": [{"tag": t} for t in sorted(set(tag_list))],
        "collections": collections,
    }
    if item_type == "preprint":
        item_payload["repository"] = journal or "arXiv"
        if arxiv_id:
            item_payload["archiveID"] = f"arXiv:{arxiv_id}"
    else:
        item_payload["publicationTitle"] = journal

    return item_payload


def zotero_to_drylab_record(zotero_item: Dict[str, Any]) -> Dict[str, Any]:
    """Normalizes a raw Zotero API item response into a canonical DryLab record."""
    data = zotero_item.get("data", zotero_item)
    key = zotero_item.get("key") or data.get("key", "")
    version = zotero_item.get("version") or data.get("version", 0)

    title = data.get("title", "")
    creators = data.get("creators", [])
    authors = [
        f"{c.get('lastName', '')}, {c.get('firstName', '')}".strip(", ")
        for c in creators
        if c.get("creatorType") in ("author", "editor", None)
    ]

    date_str = data.get("date", "")
    year_match = re.search(r"\b(19\d\d|20\d\d)\b", date_str)
    year = int(year_match.group(1)) if year_match else None

    doi = data.get("DOI", "")
    extra = data.get("extra", "")
    pmid_match = re.search(r"PMID:\s*(\d+)", extra)
    pmid = pmid_match.group(1) if pmid_match else None
    arxiv_match = re.search(r"arXiv:\s*([^\s]+)", extra)
    arxiv_id = arxiv_match.group(1) if arxiv_match else None

    tags = [t.get("tag") if isinstance(t, dict) else str(t) for t in data.get("tags", [])]

    return {
        "zotero_key": key,
        "zotero_version": version,
        "canonical_title": title,
        "authors": authors,
        "year": year,
        "journal": data.get("publicationTitle", ""),
        "doi": doi,
        "pmid": pmid,
        "arxiv_id": arxiv_id,
        "url": data.get("url", ""),
        "collections": data.get("collections", []),
        "tags": tags,
        "is_drylab_verified": "AI-DryLab-Verified" in tags,
    }
