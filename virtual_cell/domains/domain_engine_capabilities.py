"""domain_engine_capabilities.py — 가상세포 7대 도메인 엔진의 카드 등록.

계획서 `PLAN-AUTONOMOUS-CARD-CATALOGUE-BUILD-20261123` WP-1은
"가상세포 7대 도메인을 개별 실행 카드(Capability)로 분리 등록"을 요구한다.
그러나 이들 엔진은 `@capability`가 없어 카탈로그에서 보이지 않았다.

이 모듈은 각 도메인의 **대표 진입점 하나**를 얇은 실행기로 감싼다.
엔진 내부 구현은 건드리지 않으며, 인자·반환은 그대로 위임한다.

정직성:
* 대부분의 도메인 엔진은 확률론적/휴리스틱 ``simulated`` 출력이다
  (``numpy`` RNG seed 기반). ``origin="simulated"``로 표기한다.
* GRN 추론은 OmniPath 캐시가 있으면 실제 TF-target 엣지를 쓰고, 없으면
  시뮬레이션 폴백이다. 카드 한계에 그 사실을 적고 낙관적으로 ``real``을
  주장하지 않는다.
* 결정 라우터(`route_decision_tree`)는 데이터를 생성하지 않는 순수 분기
  로직이므로 ``origin="real"``이다.
* 반환이 dict가 아니면 ``{"result": ...}``로 감싸 JSON 계약을 지킨다.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .capability_registry import capability


def _as_dict(value: Any, origin: str) -> Dict[str, Any]:
    if isinstance(value, dict):
        value.setdefault("origin", origin)
        return value
    return {"result": value, "origin": origin}


@capability(
    card_id="DOMAIN-GRN-INFERENCE",
    outputs=("edges", "top_tfs", "n_edges", "mode"),
    inputs=("expression_profile", "top_tfs"),
    origin="simulated",
    tags=("GRN", "gene-regulatory-network", "TF", "OmniPath", "domain-engine"),
    description="Cell-type specific dynamic GRN inference over profiled genes",
    limits=(
        "uses a cached OmniPath snapshot when available; otherwise simulated fallback",
        "edges are restricted to profiled genes; no causal claim without perturbation data",
    ),
    question_patterns=("GRN 추론", "전사인자 조절 네트워크", "TF-target edges"),
    parameters={"source_module": "grn_inference"},
)
def infer_dynamic_grn(
    expression_profile: Any,
    top_tfs: Optional[List[str]] = None,
    mode: str = "dynamic",
) -> Dict[str, Any]:
    from .grn_inference import GRNInferenceDomain

    return _as_dict(
        GRNInferenceDomain().infer_dynamic_grn(expression_profile, top_tfs, mode),
        "simulated",
    )


@capability(
    card_id="DOMAIN-MULTI-OMICS",
    outputs=("corrected_matrix", "batch_metrics"),
    inputs=("expression_matrix", "batch_labels"),
    origin="simulated",
    tags=("multi-omics", "batch-correction", "integration", "domain-engine"),
    description="Technical noise / batch effect correction with kBET-LISI style metrics",
    limits=(
        "correction is a simulated procedure; metrics are not a substitute for held-out validation",
        "input matrices must be numeric and aligned to batch_labels",
    ),
    question_patterns=("배치효과 보정", "multi-omics 통합", "kBET LISI"),
    parameters={"source_module": "multi_omics"},
)
def correct_batch_effects(
    expression_matrix: Any,
    batch_labels: Any,
) -> Dict[str, Any]:
    from .multi_omics import MultiOmicsDomain

    return _as_dict(
        MultiOmicsDomain().correct_batch_effects(expression_matrix, batch_labels),
        "simulated",
    )


@capability(
    card_id="DOMAIN-PERTURBATION-SCREENING",
    outputs=("predicted_expression", "effect_size", "classification"),
    inputs=("target_gene", "perturbation_type"),
    origin="simulated",
    tags=("perturbation", "CRISPR", "knockout", "screening", "domain-engine"),
    description="In-silico CRISPR knockout/overexpression perturbation response prediction",
    limits=(
        "predictions are simulated; calibration against measured screens is required",
        "cell_context/baseline_expression default inside the engine when omitted",
    ),
    question_patterns=("CRISPR 녹아웃 예측", "perturbation screening", "in-silico 교란"),
    parameters={"source_module": "perturbation_screening"},
)
def simulate_crispr_perturbation(
    target_gene: str,
    perturbation_type: str = "knockout",
    cell_context: str = "generic",
    baseline_expression: Optional[float] = None,
) -> Dict[str, Any]:
    from .perturbation_screening import PerturbationScreeningDomain

    engine = PerturbationScreeningDomain()
    if baseline_expression is None:
        result = engine.simulate_crispr_perturbation(
            target_gene, perturbation_type, cell_context
        )
    else:
        result = engine.simulate_crispr_perturbation(
            target_gene, perturbation_type, cell_context, baseline_expression
        )
    return _as_dict(result, "simulated")


@capability(
    card_id="DOMAIN-SPATIAL-TISSUE",
    outputs=("imputed_genes", "panel_size", "coverage"),
    inputs=("measured_targeted_genes", "full_panel_size"),
    origin="simulated",
    tags=("spatial", "transcriptomics", "imputation", "tissue", "domain-engine"),
    description="Spatial transcriptomic imputation from a targeted panel to a full panel",
    limits=(
        "imputed values are model estimates, not measurements",
        "requires the measured targeted gene vector; no imputation from coordinates alone",
    ),
    question_patterns=("공간 전사체 대체", "spatial imputation", "패널 확장"),
    parameters={"source_module": "spatial_tissue"},
)
def impute_spatial_transcriptome(
    measured_targeted_genes: Any,
    full_panel_size: int = 2000,
) -> Dict[str, Any]:
    from .spatial_tissue import SpatialTissueDomain

    return _as_dict(
        SpatialTissueDomain().impute_spatial_transcriptome(
            measured_targeted_genes, full_panel_size
        ),
        "simulated",
    )


@capability(
    card_id="DOMAIN-SYNTHETIC-CELLS",
    outputs=("imputed_counts", "dropout_mask", "n_imputed"),
    inputs=("raw_counts", "gene_names"),
    origin="simulated",
    tags=("synthetic-cells", "dropout", "imputation", "generative", "domain-engine"),
    description="Technical dropout / zero-inflation imputation for sparse single-cell counts",
    limits=(
        "imputed counts are generated values and must not be reported as measurements",
        "downstream differential tests must account for imputation uncertainty",
    ),
    question_patterns=("dropout 대체", "zero-inflation 보정", "sparse counts imputation"),
    parameters={"source_module": "synthetic_cells"},
)
def impute_dropout_zeros(
    raw_counts: Any,
    gene_names: Optional[List[str]] = None,
    dropout_threshold: float = 0.0,
) -> Dict[str, Any]:
    from .synthetic_cells import SyntheticCellsDomain

    engine = SyntheticCellsDomain()
    if gene_names is None:
        result = engine.impute_dropout_zeros(raw_counts)
    else:
        result = engine.impute_dropout_zeros(raw_counts, gene_names, dropout_threshold)
    return _as_dict(result, "simulated")


@capability(
    card_id="DOMAIN-CELL-IDENTITY",
    outputs=("cell_type", "confidence", "markers"),
    inputs=("expression_profile",),
    origin="simulated",
    tags=("cell-identity", "annotation", "phenotyping", "domain-engine"),
    description="Automated cell type annotation / label transfer for one expression profile",
    limits=(
        "annotation is simulated against a predefined atlas class list",
        "low-confidence calls must stay inconclusive rather than be forced to a type",
    ),
    question_patterns=("세포 유형 주석", "cell type annotation", "label transfer"),
    parameters={"source_module": "cell_identity"},
)
def annotate_cell_type(expression_profile: Any) -> Dict[str, Any]:
    from .cell_identity import CellIdentityDomain

    return _as_dict(CellIdentityDomain().annotate_cell_type(expression_profile), "simulated")


@capability(
    card_id="DOMAIN-DECISION-ROUTER",
    outputs=("routing", "recommended_domains", "rationale"),
    inputs=("num_cells", "has_labels", "has_spatial_coords", "has_batch_effects", "task_intent"),
    origin="real",
    tags=("decision-tree", "routing", "section-9", "orchestration", "domain-engine"),
    description="Deterministic Section 9 decision tree: route a dataset to the right domains",
    limits=(
        "routing is deterministic logic over the supplied flags; it produces no data",
        "wrong flags route wrongly — flags must come from the dataset intake probe",
    ),
    question_patterns=("분석 경로 결정", "decision tree routing", "7대 도메인 선택"),
    parameters={"source_module": "decision_engine"},
)
def route_decision_tree(
    num_cells: int = 0,
    has_labels: bool = False,
    has_spatial_coords: bool = False,
    has_batch_effects: bool = False,
    task_intent: str = "unknown",
) -> Dict[str, Any]:
    from .decision_engine import VirtualCellDecisionEngine

    return _as_dict(
        VirtualCellDecisionEngine().route_decision_tree(
            num_cells, has_labels, has_spatial_coords, has_batch_effects, task_intent
        ),
        "real",
    )


@capability(
    card_id="DOMAIN-AGENTIC-REASONING",
    outputs=("answer", "cited_cards", "confidence"),
    inputs=("query_text",),
    origin="simulated",
    tags=("agentic", "reasoning", "Q&A", "template", "domain-engine"),
    description="Natural-language perturbation Q&A over the in-silico domain engines",
    limits=(
        "template-based simulated answer, not an LLM call and not a literature claim",
        "cited cards must be verified before any answer is treated as evidence",
    ),
    question_patterns=("교란 질의응답", "in-silico Q&A", "perturbation query"),
    parameters={"source_module": "agentic_reasoning"},
)
def answer_perturbation_query(query_text: str) -> Dict[str, Any]:
    from .agentic_reasoning import AgenticReasoningDomain

    return _as_dict(
        AgenticReasoningDomain().answer_perturbation_query(query_text), "simulated"
    )


__all__ = [
    "infer_dynamic_grn",
    "correct_batch_effects",
    "simulate_crispr_perturbation",
    "impute_spatial_transcriptome",
    "impute_dropout_zeros",
    "annotate_cell_type",
    "route_decision_tree",
    "answer_perturbation_query",
]
