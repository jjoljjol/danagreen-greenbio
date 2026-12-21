"""shared-services/libs/virtual_cell/domains/decision_engine.py — Section 9 Decision Tree & Multi-Domain Pipeline Router.

Implements the official Section 9 Decision Tree from Virtual-Cell-In-Silico-Domains.md:
- Automated task and dataset condition analysis.
- Optimal AI model recommendation across the 7 In Silico domains.
- End-to-end multi-domain execution pipeline chaining.
"""

from typing import Dict, List, Optional, Tuple, Any
import re
import numpy as np

from .perturbation_screening import PerturbationScreeningDomain
from .cell_identity import CellIdentityDomain
from .multi_omics import MultiOmicsDomain
from .spatial_tissue import SpatialTissueDomain
from .grn_inference import GRNInferenceDomain
from .synthetic_cells import SyntheticCellsDomain
from .agentic_reasoning import AgenticReasoningDomain


class VirtualCellDecisionEngine:
    """Decision Tree router and multi-domain execution orchestrator."""

    def __init__(self, seed: int = 42):
        self.d1 = PerturbationScreeningDomain(seed=seed)
        self.d2 = CellIdentityDomain(seed=seed)
        self.d3 = MultiOmicsDomain(seed=seed)
        self.d4 = SpatialTissueDomain(seed=seed)
        self.d5 = GRNInferenceDomain(seed=seed)
        self.d6 = SyntheticCellsDomain(seed=seed)
        self.d7 = AgenticReasoningDomain(seed=seed)

    def route_decision_tree(
        self,
        num_cells: Optional[int] = None,
        has_labels: bool = False,
        has_spatial_coords: bool = False,
        has_batch_effects: bool = False,
        task_intent: str = "perturbation",
    ) -> Dict[str, Any]:
        """Evaluates Section 9 Decision Tree conditions and recommends the optimal model architecture."""
        intent_lower = task_intent.lower()

        # Rule 6: Conversational / Natural language query
        if any(w in intent_lower for w in ["chat", "natural language", "자연어", "질의", "q&a", "reasoning", "rbio"]):
            recommended_domain = 7
            domain_name = "Domain 7: Agentic Reasoning & Conversational LLM"
            recommended_models = ["rBio", "CellWhisperer", "OCellus"]
            rationale = "Natural language interaction and CoT hypothesis verification requested."

        # Rule 5: Drug IC50 or screening
        elif any(w in intent_lower for w in ["drug", "ic50", "약물", "screening", "compound", "cytotoxicity"]):
            recommended_domain = 1
            domain_name = "Domain 1: In Silico Perturbation & Drug Screening"
            recommended_models = ["DeepCDR + scFoundation Embedding", "scLDM"]
            rationale = "Drug cytotoxicity or IC50 regression requires GCN molecular graph and foundation embeddings."

        # Rule 3: Spatial transcriptomics
        elif has_spatial_coords or any(w in intent_lower for w in ["spatial", "공간", "niche", "visium", "xenium", "tissue"]):
            recommended_domain = 4
            domain_name = "Domain 4: Spatial Omics & Tissue Microenvironment"
            recommended_models = ["Nicheformer", "CELL-Diff", "WaveOrder"]
            rationale = "Spatial coordinates present; spatial context and niche inference required."

        # Rule 4: Severe batch effect
        elif has_batch_effects or any(w in intent_lower for w in ["batch", "배치", "multi-modal", "atac", "cite"]):
            recommended_domain = 3
            domain_name = "Domain 3: Multi-Omics Integration & Batch Correction"
            recommended_models = ["scVI", "UCE", "CytoVI", "GeneMamba"]
            rationale = "Technical noise / cross-platform batch effects must be corrected via invariant latent VAE."

        # Rule 1: Small dataset with labels (<5,000 cells)
        elif num_cells is not None and num_cells < 5000 and has_labels:
            recommended_domain = 2
            domain_name = "Domain 2: Cell Identity & Phenotyping"
            recommended_models = ["scBERT", "scGPT fine-tuning"]
            rationale = "Small labeled dataset; fine-tuning pre-trained transformer encoder is optimal."

        # Rule 2: Perturbation prediction
        else:
            recommended_domain = 1
            domain_name = "Domain 1: In Silico Perturbation & Drug Screening"
            if "distribution" in intent_lower or "flow" in intent_lower:
                recommended_models = ["scLDM", "CellFlow Neural ODE"]
            elif "combination" in intent_lower or "combinatorial" in intent_lower:
                recommended_models = ["GEARS Combinatorial GNN"]
            else:
                recommended_models = ["GEARS (Single Screen)", "scLDM", "Arc STATE"]
            rationale = "Transcriptomic perturbation shift prediction requiring GNN prior or latent diffusion."

        return {
            "query_intent": task_intent,
            "recommended_domain": recommended_domain,
            "domain_title": domain_name,
            "recommended_models": recommended_models,
            "decision_rationale": rationale,
            "decision_tree_standard": "Virtual-Cell-In-Silico-Domains Section 9",
        }

    def execute_end_to_end_screening_pipeline(
        self,
        target_gene: str = "TP53",
        drug_candidate: str = "Doxorubicin",
        spatial_distance_um: float = 25.0,
    ) -> Dict[str, Any]:
        """Executes the Section 9 complete 7-step virtual drug screening pipeline chain."""
        # Step 1: Domain 2 Atlas similarity search
        dummy_query = np.ones(32)
        step1_res = self.d2.search_cell_atlas(dummy_query, top_k=2)

        # Step 2: Domain 3 Batch correction
        dummy_counts = np.array([[10.0, 5.0], [8.0, 4.0]])
        step2_res = self.d3.correct_batch_effects(dummy_counts, ["Batch_A", "Batch_B"])

        # Step 3: Domain 1 CRISPR KO & Drug IC50
        step3_ko = self.d1.simulate_crispr_perturbation(target_gene, "KO")
        step3_drug = self.d1.predict_drug_ic50(drug_candidate)

        # Step 4: Domain 4 Spatial Niche & CCC
        step4_niche = self.d4.classify_tissue_niche((100.0, 150.0), ["Malignant Epithelial", "Fibroblast", "CD8+ T cell"])
        step4_ccc = self.d4.score_cell_cell_communication(
            sender_expression={"CXCL12": 4.5, "VEGFA": 3.2},
            receiver_expression={"CXCR4": 5.1, "KDR": 2.8},
            distance_microns=spatial_distance_um,
        )

        # Step 5: Domain 5 Dynamic GRN & CNV
        step5_grn = self.d5.infer_dynamic_grn({"TP53": 12.0, "CDKN1A": 2.0, "BAX": 1.5})
        step5_cnv = self.d5.classify_cnv_dosage_sensitivity(target_gene)

        # Step 6: Domain 6 Dropout Imputation
        step6_res = self.d6.impute_dropout_zeros(np.array([[0.0, 5.0], [2.0, 0.0]]), ["TP53", "BAX"])

        # Step 7: Domain 7 rBio Conversational Verification
        step7_res = self.d7.verify_hypothesis_chain(
            f"Knockout of {target_gene} combined with {drug_candidate} induces selective apoptosis in tumor cells."
        )

        return {
            "pipeline_title": "End-to-End In Silico Virtual Drug Screening Pipeline",
            "target_gene": target_gene,
            "drug_candidate": drug_candidate,
            "step1_atlas_search": step1_res["best_match"],
            "step2_batch_integration": step2_res["status"],
            "step3_perturbation_degs": step3_ko["top_down"],
            "step3_drug_ic50_um": step3_drug["predicted_ic50_um"],
            "step4_spatial_niche": step4_niche["classified_niche"],
            "step4_ccc_interactions": step4_ccc["num_active_interactions"],
            "step5_grn_edges": step5_grn["num_inferred_regulatory_edges"],
            "step5_dosage_sensitivity": step5_cnv["dosage_status"],
            "step6_imputation_pct": step6_res["dropout_imputation_pct"],
            "step7_rbio_verification": step7_res["verification_verdict"],
            "pipeline_status": "COMPLETED_SUCCESSFULLY",
        }
