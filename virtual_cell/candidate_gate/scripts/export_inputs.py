#!/usr/bin/env python3
"""Export real virtual-cell / model-store candidates and license metadata for the Rust gate.

Read-only on existing repository files. Writes only under the gate experiment directory.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
INPUTS = BASE / "inputs"
INPUTS.mkdir(parents=True, exist_ok=True)

MODEL_STORE = ROOT / "shared-services" / "science-workers" / "model-store"
TAHOE = ROOT / "shared-services" / "libs" / "virtual_cell" / "data" / "tahoe_94_drug_features.json"
VCC_MANIFEST = ROOT / "experiments" / "vcc2026" / "data_final" / "manifest.json"
VCC_PERT = ROOT / "experiments" / "vcc2026" / "data_final" / "pert_counts.csv"
CONTEXT_STATS = ROOT / "experiments" / "virtual_cell_gpu_20261217" / "inputs" / "context_A_diffusion_inputs.npz"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    manifest = json.loads((MODEL_STORE / "MANIFEST.json").read_text())
    models_meta = manifest["models"]

    def n_files(key: str):
        entry = models_meta.get(key)
        if not entry:
            return None
        files = entry.get("files")
        if isinstance(files, dict):
            return len(files)
        if isinstance(files, list):
            return len(files)
        return None

    models = [
        {
            "id": "cellgemma-e4b",
            "name": "CellGemma E4B",
            "repo_id": "google/cellgemma-e4b",
            "license": "Apache-2.0",
            "license_evidence": "shared-services/science-workers/model-store/cellgemma/README.md:3 (license: apache-2.0) and :28 (License: Apache 2.0)",
            "upstream_models": [],
            "local_files": n_files("google/cellgemma-e4b"),
            "notes": "Perturbation residual prediction model; local model card carries explicit Apache-2.0 declaration.",
        },
        {
            "id": "chemdfm-v1.5-8b",
            "name": "ChemDFM v1.5 8B",
            "repo_id": "OpenDFM/ChemDFM-v1.5-8B",
            "license": "AGPL-3.0",
            "license_evidence": "shared-services/science-workers/model-store/chemdfm-v1.5-8b/README.md:2 (license: agpl-3.0)",
            "upstream_models": [],
            "local_files": n_files("OpenDFM/ChemDFM-v1.5-8B"),
            "notes": "AGPL-3.0 is treated as restricted for public release under this gate's policy.",
        },
        {
            "id": "txgemma-2b-predict",
            "name": "TxGemma 2B Predict",
            "repo_id": "google/txgemma-2b-predict",
            "license": "Health AI Developer Foundations",
            "license_evidence": "shared-services/science-workers/model-store/txgemma-2b-predict/README.md:2-4 (license: other; license_name: health-ai-developer-foundations; gated terms) and :257-260",
            "upstream_models": [],
            "local_files": n_files("txgemma-2b-predict"),
            "notes": "Gated Health AI Developer Foundations terms; public release excluded, personal research allowed per rule.",
        },
        {
            "id": "geneformer-v1-10m",
            "name": "Geneformer V1 10M",
            "repo_id": "ctheodoris/Geneformer",
            "license": "unknown",
            "license_evidence": "shared-services/science-workers/model-store/MANIFEST.json has no license field; geneformer/README_WORKTREE.md has no license statement",
            "upstream_models": [],
            "local_files": n_files("Geneformer-V1-10M"),
            "notes": "Local license metadata absent; gate fails closed for public release and flags legal review.",
        },
        {
            "id": "geneformer-v2-104m",
            "name": "Geneformer V2 104M",
            "repo_id": "ctheodoris/Geneformer",
            "license": "unknown",
            "license_evidence": "shared-services/science-workers/model-store/MANIFEST.json has no license field; geneformer/README_WORKTREE.md has no license statement",
            "upstream_models": [],
            "local_files": n_files("Geneformer-V2-104M"),
            "notes": "Local license metadata absent; gate fails closed for public release and flags legal review.",
        },
        {
            "id": "catfish-cellflow-surrogate-v1",
            "name": "Catfish CellFlow surrogate v1",
            "repo_id": "local://model-store/virtual_cell/catfish_cellflow_surrogate_v1.pt",
            "license": "internal-derived-unknown-upstream",
            "license_evidence": "shared-services/science-workers/model-store/virtual_cell/catfish_cellflow_surrogate_v1.meta.json records Geneformer-V1-10M prior; no separate license file",
            "upstream_models": ["geneformer-v1-10m"],
            "local_files": 2,
            "notes": "Internal trained surrogate; upstream Geneformer license is unresolved locally, so public release is fail-closed.",
        },
        {
            "id": "virtual-cell-transcriptome-diffusion",
            "name": "virtual_cell transcriptome diffusion kernel",
            "repo_id": "local://shared-services/libs/virtual_cell/domains/transcriptome_diffusion.py",
            "license": "internal-no-license-file",
            "license_evidence": "No LICENSE file found near shared-services/libs/virtual_cell; internal research code",
            "upstream_models": [],
            "local_files": 1,
            "notes": "Internal virtual-cell perturbation cascade/NB kernel; license file absent so public release is fail-closed.",
        },
        {
            "id": "ohara-rudy-cipa-v1-2017",
            "name": "O'Hara-Rudy-CiPA v1.2017",
            "repo_id": "https://models.cellml.org/workspace/4e4",
            "license": "unspecified in the workspace (no license statement) -> do not redistribute; gitignored",
            "license_evidence": "shared-services/science-workers/model-store/MANIFEST.json license field for models.cellml.org/4e4 ohara_rudy_cipa_v1_2017",
            "upstream_models": [],
            "local_files": n_files("models.cellml.org/4e4 ohara_rudy_cipa_v1_2017"),
            "notes": "Workspace has no license statement; no redistribution.",
        },
        {
            "id": "cardiac-electrophysiology",
            "name": "esqLABS Cardiac Electrophysiology reference",
            "repo_id": "https://github.com/esqLABS/Cardiac_Electrophysiology",
            "license": "GPL-3.0 -> verification/reference only, never redistributed (gitignored)",
            "license_evidence": "shared-services/science-workers/model-store/MANIFEST.json license field for github.com/esqLABS/Cardiac_Electrophysiology",
            "upstream_models": [],
            "local_files": n_files("github.com/esqLABS/Cardiac_Electrophysiology"),
            "notes": "GPL-3.0 reference only; never redistributed.",
        },
    ]

    # 94 real Tahoe-100M drug perturbations with real PubChem/RDKit 2D features.
    tahoe = json.loads(TAHOE.read_text())
    tm = tahoe["metadata"]
    drug_licenses = [x for x in (tm.get("pubchem_license"), tm.get("chembl_license")) if x]
    candidates = []
    cid_use = {}
    for _name, _rec in tahoe["drugs"].items():
        _cid = _rec.get("cid")
        cid_use[_cid] = cid_use.get(_cid, 0) + 1
    duplicate_cids = sorted([c for c, n in cid_use.items() if n > 1], key=lambda x: (x is None, x))
    for drug_name, rec in sorted(tahoe["drugs"].items()):
        feats = rec.get("rdkit_features") or {}
        props = {
            "mw": feats.get("mw", rec.get("pubchem_properties", {}).get("mw")),
            "logp": feats.get("logp", rec.get("pubchem_properties", {}).get("xlogp")),
            "tpsa": feats.get("tpsa", rec.get("pubchem_properties", {}).get("tpsa")),
            "hbd": feats.get("hbd", rec.get("pubchem_properties", {}).get("hbd")),
            "hba": feats.get("hba", rec.get("pubchem_properties", {}).get("hba")),
            "rotatable_bonds": feats.get("rotatable_bonds", rec.get("pubchem_properties", {}).get("rotatable_bonds")),
            "aromatic_rings": feats.get("aromatic_rings"),
            "heavy_atoms": feats.get("heavy_atoms"),
        }
        attrs = {"status": rec.get("status"), "cid": rec.get("cid")}
        for k, v in props.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                attrs[k] = float(v)
        cid = rec.get("cid")
        # Some distinct drug names share one PubChem CID (e.g. stereoisomer/salt entries);
        # use a stable name-qualified ID so validation never collapses two real records.
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in drug_name).strip("-")
        slug = "-".join(part for part in slug.split("-") if part)
        candidates.append({
            "id": f"tahoe:drug:{cid}:{slug}" if cid_use.get(cid, 1) > 1 else f"tahoe:drug:{cid}",
            "kind": "drug",
            "name": drug_name,
            "attributes": attrs,
            "model_refs": [],
            "data_licenses": drug_licenses,
            "source": "shared-services/libs/virtual_cell/data/tahoe_94_drug_features.json",
        })

    # 300 real VCC2026 target-gene perturbations with real context_A control statistics.
    genes = [str(g) for g in np.load(CONTEXT_STATS, allow_pickle=True)["genes"]]
    mean = np.load(CONTEXT_STATS, allow_pickle=True)["mean"]
    var = np.load(CONTEXT_STATS, allow_pickle=True)["var"]
    gene_idx = {g: i for i, g in enumerate(genes)}
    with open(VCC_PERT, newline="") as f:
        targets = [row["target_gene"].strip() for row in csv.DictReader(f) if row.get("target_gene", "").strip()]
    seen_targets = set()
    for target in targets:
        if target in seen_targets:
            continue
        seen_targets.add(target)
        idx = gene_idx.get(target)
        attrs = {}
        if idx is not None:
            attrs["control_mean"] = float(mean[idx])
            attrs["control_var"] = float(var[idx])
            attrs["control_sd"] = float(np.sqrt(max(float(var[idx]), 0.0)))
        candidates.append({
            "id": f"vcc2026:gene:{target}",
            "kind": "gene",
            "name": target,
            "attributes": attrs,
            "model_refs": ["virtual-cell-transcriptome-diffusion"],
            "data_licenses": ["internal-research-only"],
            "source": "experiments/vcc2026/data_final/pert_counts.csv + context_A control statistics",
        })

    candidates_doc = {
        "schema": "drylab.candidate_gate.candidates.v1",
        "candidates": candidates,
    }
    models_doc = {"schema": "drylab.candidate_gate.models.v1", "models": models}
    (INPUTS / "candidates.json").write_text(json.dumps(candidates_doc, ensure_ascii=False, indent=2) + "\n")
    (INPUTS / "models.json").write_text(json.dumps(models_doc, ensure_ascii=False, indent=2) + "\n")

    # Deterministic provenance manifest (no timestamps).
    source_files = [
        TAHOE,
        CONTEXT_STATS,
        VCC_PERT,
        VCC_MANIFEST,
        MODEL_STORE / "MANIFEST.json",
        MODEL_STORE / "cellgemma" / "README.md",
        MODEL_STORE / "chemdfm-v1.5-8b" / "README.md",
        MODEL_STORE / "txgemma-2b-predict" / "README.md",
        MODEL_STORE / "geneformer" / "README_WORKTREE.md",
        MODEL_STORE / "virtual_cell" / "catfish_cellflow_surrogate_v1.meta.json",
    ]
    provenance = {
        "source_files": [
            {
                "path": str(p.relative_to(ROOT)),
                "sha256": sha256_file(p),
                "bytes": p.stat().st_size,
            }
            for p in source_files
            if p.is_file()
        ],
        "exported_files": {
            "inputs/candidates.json": sha256_file(INPUTS / "candidates.json"),
            "inputs/models.json": sha256_file(INPUTS / "models.json"),
        },
        "candidate_counts": {
            "total": len(candidates),
            "drug": sum(1 for c in candidates if c["kind"] == "drug"),
            "gene": sum(1 for c in candidates if c["kind"] == "gene"),
        },
        "duplicate_pubchem_cids_disambiguated_in_ids": duplicate_cids,
        "model_counts": {"total": len(models)},
        "license_sources": {
            "cellgemma-e4b": "local model-store README frontmatter (Apache-2.0)",
            "chemdfm-v1.5-8b": "local model-store README frontmatter (agpl-3.0)",
            "txgemma-2b-predict": "local model-store README frontmatter (health-ai-developer-foundations)",
            "geneformer-v1-10m/v2-104m": "no local license field -> unknown (fail-closed public)",
            "catfish-cellflow-surrogate-v1": "internal derived; upstream Geneformer unknown -> fail-closed public",
            "virtual-cell-transcriptome-diffusion": "no LICENSE file near virtual_cell -> unknown (fail-closed public)",
            "ohara-rudy-cipa-v1-2017": "MANIFEST license field: unspecified (do not redistribute)",
            "cardiac-electrophysiology": "MANIFEST license field: GPL-3.0 (verification only, never redistributed)",
        },
        "notes": [
            "Tahoe drug names/features come from PubChem (Public Domain) and ChEMBL (CC BY-SA 3.0/4.0 Attributed); attribution and share-alike obligations are recorded in gate output.",
            "VCC2026 gene candidates use only real context_A control mean/variance; no synthetic scores are added.",
            "Policy thresholds and top_k are transparent screening rules, not biological efficacy claims.",
        ],
    }
    (INPUTS / "source_provenance.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(provenance["candidate_counts"], indent=2), "models:", len(models))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
