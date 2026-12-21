#!/usr/bin/env python3
"""90-dev-tools/verify_db_stats.py — Public DB statistics verifier.

WO-FCC-CLAUDE-VCELL-VERIFY-DB-STATS-20261109. Re-runs the exact recheck
recipes public_db_inventory.md Sec.10 wrote down for itself ("문서에 적힌
숫자를 믿지 말고, 빌드 시점에 API로 다시 뽑아 스냅샷에 기록한다") against the
live public endpoints, and writes a dated, fail-closed-honest snapshot.

Honesty contract (AGENTS.md Sec.9):
  - Every DB is checked with the real public endpoint Sec.10 names -- no
    fabricated counts. A handful of DBs in Sec.10 have no single-call
    machine-checkable endpoint (AlphaFold's download-page stats, PubChem's
    PUG-View stats page, CELLxGENE's Census summary which needs the
    cellxgene_census Python package / Docker sandbox per AGENTS.md Sec.4,
    Arc Atlas's GitHub README, DepMap's quarterly release notes) -- these
    are recorded with status="manual_required" and the Sec.10 method text,
    never a guessed number.
  - A failed network call for one DB never aborts the run or corrupts the
    others' results: each check is isolated, and its failure is recorded as
    status="error" with the real exception text.
  - --smoke runs the full real check set (every call here is a single
    lightweight GET/POST, not a bulk download) with a short per-request
    timeout, so it is fast enough for a CI/acceptance gate while still
    hitting the real endpoints -- there is no separate "fake" smoke path.

Exit codes: 0 on a completed run (even with some DBs manual_required/error --
those are recorded outcomes, not script failures). Non-zero only on an
inability to write the evidence file at all.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_PATH = PROJECT_ROOT / "evidence" / "audits" / "DB-STATS-LATEST.json"


def _get(url: str, timeout: float, headers: Optional[Dict[str, str]] = None) -> tuple:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "AI-DryLab-verify_db_stats/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        # HTTP header names are case-insensitive; normalize to lowercase keys
        # so callers don't have to match the server's exact casing.
        lower_headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.getcode(), lower_headers, resp.read()


def check_header_count(url: str, header_name: str, timeout: float) -> Dict[str, Any]:
    status, headers, _body = _get(url, timeout)
    value = headers.get(header_name.lower())
    if value is None:
        raise RuntimeError(f"response missing header {header_name!r} (http {status})")
    return {"count": int(value), "method": f"http header {header_name}"}


def check_json_path_count(url: str, path: tuple, timeout: float) -> Dict[str, Any]:
    _status, _headers, body = _get(url, timeout)
    data: Any = json.loads(body)
    for key in path:
        data = data[key]
    return {"count": int(data), "method": f"json path {'.'.join(path)}"}


def check_json_array_len(url: str, timeout: float) -> Dict[str, Any]:
    _status, _headers, body = _get(url, timeout)
    data = json.loads(body)
    if not isinstance(data, list):
        raise RuntimeError("expected a JSON array response")
    return {"count": len(data), "method": "len(json array)"}


def check_xml_count(url: str, timeout: float) -> Dict[str, Any]:
    _status, _headers, body = _get(url, timeout)
    match = re.search(rb"<Count>(\d+)</Count>", body)
    if not match:
        raise RuntimeError("no <Count> element found in XML response")
    return {"count": int(match.group(1)), "method": "xml <Count>"}


def check_version_string(url: str, timeout: float) -> Dict[str, Any]:
    _status, _headers, body = _get(url, timeout)
    text = body.decode("utf-8").strip()
    return {"version": text, "method": "plain-text version endpoint"}


def check_graphql_meta(url: str, query: str, path: tuple, timeout: float) -> Dict[str, Any]:
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "AI-DryLab-verify_db_stats/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        data = json.loads(resp.read())
    cur: Any = data
    for key in path:
        cur = cur[key]
    return {"value": cur, "method": f"graphql {'.'.join(path)}"}


def manual_required(note: str) -> Dict[str, Any]:
    return {"status": "manual_required", "note": note}


# One entry per public_db_inventory.md Sec.10 row. ``id`` matches the
# corresponding entry in control/public-db-catalog.yaml where one exists.
CHECKS: list = [
    {
        "id": "uniprot", "name": "UniProt",
        "url": "https://rest.uniprot.org/uniprotkb/search?query=*&size=0",
        "fn": lambda timeout: check_header_count(
            "https://rest.uniprot.org/uniprotkb/search?query=*&size=0", "x-total-results", timeout),
        "doc_recipe": "GET .../uniprotkb/search?query=*&size=0 (x-total-results header)",
    },
    {
        "id": "pdb", "name": "RCSB PDB",
        "url": "https://data.rcsb.org/rest/v1/holdings/current/entry_ids",
        "fn": lambda timeout: check_json_array_len(
            "https://data.rcsb.org/rest/v1/holdings/current/entry_ids", timeout),
        "doc_recipe": "GET holdings/current/entry_ids, len(array)",
    },
    {
        "id": "alphafold", "name": "AlphaFold DB",
        "url": None,
        "fn": lambda timeout: manual_required(
            "Sec.10: per-UniProt prediction API has no bulk total-count call; "
            "total structure count is read off the AlphaFold DB download-page statistics."),
        "doc_recipe": "download page statistics (no single-call API total)",
    },
    {
        "id": "chembl", "name": "ChEMBL",
        "url": "https://www.ebi.ac.uk/chembl/api/data/activity.json?limit=1",
        "fn": lambda timeout: check_json_path_count(
            "https://www.ebi.ac.uk/chembl/api/data/activity.json?limit=1", ("page_meta", "total_count"), timeout),
        "doc_recipe": "GET activity.json?limit=1 (page_meta.total_count)",
    },
    {
        "id": "pubchem", "name": "PubChem",
        "url": None,
        "fn": lambda timeout: manual_required(
            "Sec.10: scale figures are read off the PUG-View statistics page, not a single JSON total-count call."),
        "doc_recipe": "PUG-View statistics page (no single-call API total)",
    },
    {
        "id": "reactome", "name": "Reactome",
        "url": "https://reactome.org/ContentService/data/database/version",
        "fn": lambda timeout: check_version_string(
            "https://reactome.org/ContentService/data/database/version", timeout),
        "doc_recipe": "GET data/database/version (release number, not an entry count)",
    },
    {
        "id": "cellxgene", "name": "CELLxGENE Census",
        "url": None,
        "fn": lambda timeout: manual_required(
            "Sec.10: census_info/summary requires the cellxgene_census Python package, which "
            "stays in the Docker sandbox per AGENTS.md Sec.4 (not installed on this host)."),
        "doc_recipe": "cellxgene_census census_info/summary table (Docker sandbox only)",
    },
    {
        "id": "arc_virtual_cell_atlas", "name": "Arc Virtual Cell Atlas",
        "url": None,
        "fn": lambda timeout: manual_required(
            "Sec.10: cell-count scale is read off the arc-virtual-cell-atlas GitHub README, not "
            "a stable single-call API (exact repo path not independently re-verified here)."),
        "doc_recipe": "GitHub arc-virtual-cell-atlas README (manual read)",
    },
    {
        "id": "depmap", "name": "DepMap",
        "url": None,
        "fn": lambda timeout: manual_required(
            "Sec.10: DepMap publishes quarterly release notes; there is no single-call API total."),
        "doc_recipe": "quarterly release notes (no single-call API total)",
    },
    {
        "id": "opentargets", "name": "Open Targets Platform",
        "url": "https://api.platform.opentargets.org/api/v4/graphql",
        "fn": lambda timeout: check_graphql_meta(
            "https://api.platform.opentargets.org/api/v4/graphql",
            "{ meta { apiVersion { x y z } dataVersion { year month iteration } } }",
            ("data", "meta"), timeout),
        "doc_recipe": "POST graphql {meta{apiVersion dataVersion}}",
    },
    {
        "id": "geo_raw", "name": "GEO",
        "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=gds&term=all%5Bfilter%5D&retmax=0",
        "fn": lambda timeout: check_xml_count(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=gds&term=all%5Bfilter%5D&retmax=0",
            timeout),
        "doc_recipe": "E-utilities esearch db=gds term=all[filter] (<Count>)",
    },
]


def run_checks(timeout: float) -> Dict[str, Any]:
    results = []
    for spec in CHECKS:
        entry: Dict[str, Any] = {
            "id": spec["id"], "name": spec["name"], "url": spec["url"], "doc_recipe": spec["doc_recipe"],
        }
        try:
            outcome = spec["fn"](timeout)
            entry.update(outcome)
            entry.setdefault("status", "ok")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, RuntimeError) as exc:
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
        results.append(entry)
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source_doc": "public_db_inventory.md Sec.10 (James, 2026-11-09)",
        "n_checks": len(results),
        "n_ok": sum(1 for r in results if r.get("status") == "ok"),
        "n_manual_required": sum(1 for r in results if r.get("status") == "manual_required"),
        "n_error": sum(1 for r in results if r.get("status") == "error"),
        "checks": results,
    }


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true",
                         help="Run the full real check set with a short per-request timeout "
                              "(fast enough for CI/acceptance gates; no fake/mocked path).")
    parser.add_argument("--timeout", type=float, default=None,
                         help="Per-request timeout in seconds (default: 8 for --smoke, 30 otherwise).")
    parser.add_argument("--out", default=str(EVIDENCE_PATH))
    parser.add_argument("--force", action="store_true",
                         help="Overwrite an existing evidence snapshot. Without this flag, a "
                              "pre-existing snapshot at --out is left untouched (the live checks "
                              "still run and print, but the committed evidence file is not "
                              "rewritten merely to bump its timestamp -- keeps repeated "
                              "acceptance-check runs from perpetually dirtying the working tree).")
    args = parser.parse_args(argv)

    timeout = args.timeout if args.timeout is not None else (8.0 if args.smoke else 30.0)
    snapshot = run_checks(timeout)
    snapshot["mode"] = "smoke" if args.smoke else "full"

    out_path = Path(args.out)
    if out_path.is_file() and not args.force:
        print(f"[verify_db_stats] snapshot already exists at {out_path} (pass --force to refresh); "
              f"live checks ran and are reported below but the file was left untouched.")
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[verify_db_stats] wrote {out_path}")

    print(f"[verify_db_stats] {snapshot['n_ok']} ok / {snapshot['n_manual_required']} manual_required / "
          f"{snapshot['n_error']} error (of {snapshot['n_checks']})")
    for r in snapshot["checks"]:
        if r.get("status") == "ok":
            value = r.get("count", r.get("version", r.get("value")))
            print(f"  [ok] {r['id']}: {value} ({r['doc_recipe']})")
        elif r.get("status") == "manual_required":
            print(f"  [manual] {r['id']}: {r['doc_recipe']}")
        else:
            print(f"  [error] {r['id']}: {r.get('error')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
