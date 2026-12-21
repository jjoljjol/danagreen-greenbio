"""DryLab Synapse Knowledge-Graph Engine (Task 13 Stage 3).

논문 → 주장 → 공방전 → 인실리코 → 웻랩 발주 → CoC 원장까지, 공방전이 반복될수록
뇌 신경망처럼 상호 연결되는 **옵시디언식 동적 지식 그래프**를 헤드리스로 구축한다.

핵심 축 — 실증 닻(Empirical Grounding):
    ``GROUNDED_BY`` 엣지가 없는 주장은 실증되지 않은 주장이다. 그래프는 그 사실을
    감추지 않고 ``to_force_directed_json()["metrics"]["ungrounded_claim_ids"]`` 로
    그대로 노출한다. Paper2Review 공방전이 환각으로 닫히는 것을 막는 장치다.

설계 원칙 (Stage 2 OpenScienceAdapter 계보):
    1. **fail-closed** — 존재하지 않는 노드를 가리키는 엣지, 종류 불일치 병합,
       미검증 음성 증거(0건 + provenance 없음)는 예외다. 조용한 성공이 없다.
    2. **멱등 병합** — 같은 id를 두 번 먹이면 노드가 늘어나지 않는다. 속성은
       병합되고 revision 이 올라간다 (knowledge-ops "중복 생성 금지, 갱신 우선").
    3. **정직한 표기** — 오프라인 fixture 로 만든 데이터셋은 mock=true 로 남고,
       격리 미보장 실행은 격리를 주장하지 않는다.

Ponytail Directive:
    표준 라이브러리만 사용 (networkx 등 신규 의존성 금지).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple, TypeGuard, Union

__all__ = [
    "NodeKind",
    "RelationKind",
    "SynapseNode",
    "SynapseEdge",
    "SynapseGraph",
    "GraphIntegrityError",
    "UnverifiedNegativeEvidence",
    "NODE_REQUIRED_PROPERTIES",
    "_REQUIRED_ANY_OF",
    "resolve_node_kind",
    "_KIND_ALIASES",
    "add_bundle_to_graph",
    "draft_methods_markdown",
    "METHOD_DRAFTING_RULE",
    "RELATION_SCHEMA",
    "LINEAGE_DIRECTION",
    "ANY_KIND",
]

DRYLAB_ROOT = Path(os.environ.get("DRYLAB_ROOT", ""))
if not str(DRYLAB_ROOT) or str(DRYLAB_ROOT) == "." or not DRYLAB_ROOT.exists():
    DRYLAB_ROOT = Path(__file__).resolve().parents[2]

SYNAPSE_GRAPH_VERSION = "1.0.0"
DEFAULT_MAX_PATHS = 256
DEFAULT_MAX_DEPTH = 32
CONFIDENCE_MIN = 0.0
CONFIDENCE_MAX = 1.0


class GraphIntegrityError(ValueError):
    """그래프 계보 정합성이 깨졌을 때 (fail-closed)."""


class UnverifiedNegativeEvidence(GraphIntegrityError):
    """검증되지 않은 음성 실증 증거를 주장 반박에 쓰려 한 경우.

    0건 결과는 "증거 없음" 과 "질의 실패/미실행" 을 구분해야만 반박 근거가 된다.
    Stage 2 어댑터는 성공한 모든 응답(0건 포함)에 ``provenance_hash`` 를 남기므로,
    provenance 이 없는 0건 데이터셋은 반박 근거로 인정하지 않는다.
    """


class NodeKind(str, Enum):
    #: axis C 정규 명칭 (학문 무의식)
    PAPER = "paper"
    CLAIM = "claim"
    DATASET = "dataset"
    DELIBERATION = "deliberation"
    EXPERIMENT = "experiment"
    SIMULATION = "simulation"
    OBSERVATION = "observation"
    METHOD = "method"
    SWEEP = "sweep"
    REFERENCE = "reference"
    EVIDENCE = "evidence"

    #: 하위 호환 별칭 — Task 13 Stage 3 의 바이오 고정 명칭.
    #: 파이썬 enum 은 같은 값을 가지면 alias 가 되므로 ``NodeKind.WETLAB is
    #: NodeKind.EXPERIMENT`` 이고, 값은 정규명(``experiment``)으로 읽힌다.
    WETLAB = "experiment"
    INSILICO = "simulation"


#: 구(舊) 문자열 명칭 → 정규 명칭. ``NodeKind("wetlab")`` 가 ValueError 로 죽지 않게 한다.
_KIND_ALIASES: Dict[str, str] = {"wetlab": "experiment", "insilico": "simulation"}


def resolve_node_kind(value: Any) -> NodeKind:
    """노드 종류 문자열/값을 정규 `NodeKind` 로 승격한다 (alias 자동 매핑)."""
    if isinstance(value, NodeKind):
        return value
    key = str(value if value is not None else "").strip().lower()
    key = _KIND_ALIASES.get(key, key)
    try:
        return NodeKind(key)
    except ValueError:
        raise GraphIntegrityError(
            f"unknown node kind {value!r}; declared kinds: {[k.value for k in NodeKind]}"
        ) from None


class RelationKind(str, Enum):
    CITES = "CITES"
    EXTRACTED_FROM = "EXTRACTED_FROM"
    GROUNDED_BY = "GROUNDED_BY"
    CHALLENGED_IN = "CHALLENGED_IN"
    RESOLVED_BY = "RESOLVED_BY"
    SIMULATED_AS = "SIMULATED_AS"
    TRANSLATED_TO = "TRANSLATED_TO"
    ANCHORED_IN = "ANCHORED_IN"
    #: axis C — 5작업(실측/재현/스윕/방법/레퍼런스)을 1등급 관계로
    MEASURED_BY = "MEASURED_BY"
    SWEPT_OVER = "SWEPT_OVER"
    METHOD_APPLIED = "METHOD_APPLIED"
    CHECKED_AGAINST = "CHECKED_AGAINST"
    REPRODUCES = "REPRODUCES"


ANY_KIND: FrozenSet[NodeKind] = frozenset(NodeKind)

#: (허용 source, 허용 target) — 이 표 밖의 방향은 거절된다.
RELATION_SCHEMA: Dict[RelationKind, Tuple[FrozenSet[NodeKind], FrozenSet[NodeKind]]] = {
    RelationKind.CITES: (frozenset({NodeKind.PAPER}), frozenset({NodeKind.PAPER})),
    RelationKind.EXTRACTED_FROM: (frozenset({NodeKind.CLAIM}), frozenset({NodeKind.PAPER})),
    # observation 을 허용한다 — 측정값(불확실성 포함)은 '데이터셋'이 아니며,
    # 주장을 실증하는 근거로 동등하다. 이 확장 없이는 원장 claim 이 절대 닻을 얻지 못한다.
    RelationKind.GROUNDED_BY: (
        frozenset({NodeKind.CLAIM}),
        frozenset({NodeKind.DATASET, NodeKind.OBSERVATION}),
    ),
    RelationKind.CHALLENGED_IN: (frozenset({NodeKind.CLAIM}), frozenset({NodeKind.DELIBERATION})),
    RelationKind.RESOLVED_BY: (
        frozenset({NodeKind.DELIBERATION}),
        frozenset({NodeKind.DATASET, NodeKind.CLAIM}),
    ),
    RelationKind.SIMULATED_AS: (
        frozenset({NodeKind.CLAIM, NodeKind.DELIBERATION}),
        frozenset({NodeKind.SIMULATION}),
    ),
    RelationKind.TRANSLATED_TO: (frozenset({NodeKind.SIMULATION}), frozenset({NodeKind.EXPERIMENT})),
    RelationKind.ANCHORED_IN: (ANY_KIND, frozenset({NodeKind.EVIDENCE})),
    # --- axis C ---
    #: 실험/시뮬레이션이 측정값을 냈다.
    RelationKind.MEASURED_BY: (
        frozenset({NodeKind.EXPERIMENT, NodeKind.SIMULATION}),
        frozenset({NodeKind.OBSERVATION}),
    ),
    #: 스윕이 멤버 실행들을 훑었다.
    RelationKind.SWEPT_OVER: (
        frozenset({NodeKind.SWEEP, NodeKind.EXPERIMENT, NodeKind.SIMULATION}),
        frozenset({NodeKind.SIMULATION, NodeKind.OBSERVATION}),
    ),
    #: 실행/스윕이 재사용 가능한 절차에 기댄다.
    RelationKind.METHOD_APPLIED: (
        frozenset({NodeKind.SIMULATION, NodeKind.SWEEP, NodeKind.EXPERIMENT, NodeKind.DATASET}),
        frozenset({NodeKind.METHOD}),
    ),
    #: 주장의 근거가 레퍼런스 검증으로 확인되었다.
    RelationKind.CHECKED_AGAINST: (
        frozenset({NodeKind.CLAIM, NodeKind.PAPER}),
        frozenset({NodeKind.REFERENCE}),
    ),
    #: 실행이 주장을 재현했다.
    RelationKind.REPRODUCES: (
        frozenset({NodeKind.SIMULATION, NodeKind.EXPERIMENT}),
        frozenset({NodeKind.CLAIM}),
    ),
}

#: 관계별 계보 방향.
#:
#: 엣지 화살표와 계보(조상→자손) 방향이 **일관되지 않는다** — 이게 이 그래프에서
#: 가장 함정이다.
#:   - ``upstream``   : 화살표가 **원천 쪽**을 향한다 (claim ➔ paper, claim ➔ dataset).
#:                       조상을 찾으려면 해당 관계의 *진출* 엣지를 따라야 한다.
#:   - ``downstream`` : 화살표가 **파생물 쪽**을 향한다 (insilico ➔ wetlab).
#:                       조상을 찾으려면 해당 관계의 *진입* 엣지를 따라야 한다.
LINEAGE_DIRECTION: Dict[RelationKind, str] = {
    RelationKind.CITES: "upstream",
    RelationKind.EXTRACTED_FROM: "upstream",
    RelationKind.GROUNDED_BY: "upstream",
    RelationKind.RESOLVED_BY: "upstream",
    RelationKind.CHECKED_AGAINST: "upstream",
    RelationKind.REPRODUCES: "upstream",
    RelationKind.CHALLENGED_IN: "downstream",
    RelationKind.SIMULATED_AS: "downstream",
    RelationKind.TRANSLATED_TO: "downstream",
    RelationKind.ANCHORED_IN: "downstream",
    RelationKind.MEASURED_BY: "downstream",
    # 스윕의 멤버 실행은 조상이 아니다 — 계보 역추적에서 제외한다 (없음과 동일 취급).
    RelationKind.SWEPT_OVER: "none",
    # 절차(method)는 그 실행의 **출처**다 — 역추적이 실행에서 method 로 올라가게 한다.
    RelationKind.METHOD_APPLIED: "downstream",
}

#: 노드 종류별 필수 프로퍼티 — 선언되지 않은 종류로 새면 즉시 드러난다.
NODE_REQUIRED_PROPERTIES: Dict[NodeKind, Tuple[str, ...]] = {
    NodeKind.PAPER: ("title",),
    NodeKind.CLAIM: ("statement", "confidence"),
    NodeKind.DATASET: ("connector", "record_count"),
    NodeKind.DELIBERATION: ("topic", "verdict"),
    NodeKind.SIMULATION: (),
    NodeKind.EXPERIMENT: (),
    NodeKind.OBSERVATION: ("metric_name", "value"),
    NodeKind.METHOD: ("title", "auto_drafted"),
    NodeKind.SWEEP: ("parameter",),
    NodeKind.REFERENCE: ("citation", "verdict"),
    NodeKind.EVIDENCE: ("evidence_id", "sha256_hash"),
}

#: **적어도 하나**는 존재해야 하는 프로퍼티 그룹.
#:
#: 세련된 종류일수록 단일 필수 키로 식별할 수 없다. 시뮬레이션은 분자 설계
#: (`sequence`)일 수도 있고 코드 실행(`statement`/`code_sha256`)일 수도 있다.
#: 필수가 하나뿐인 스키마는 그중 한쪽을 '잘못된 노드'로 취급하게 되고,
#: 그 오판이 바로 바이오 고정이었다.
_REQUIRED_ANY_OF: Dict[NodeKind, Tuple[Tuple[str, ...], ...]] = {
    NodeKind.SIMULATION: (("sequence", "statement", "code_sha256"),),
    NodeKind.EXPERIMENT: (("order_id", "protocol", "apparatus", "procedure"),),
}

#: 0..1 범위를 강제해야 하는 프로퍼티.
_UNIT_INTERVAL_PROPERTIES = ("confidence", "consensus_score")


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def canonical_json(obj: Any) -> bytes:
    """Stage 2와 동일한 정규 직렬화 — 두 파이프라인의 해시가 서로 비교 가능해야 한다."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_obj(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj)).hexdigest()


def _coerce_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GraphIntegrityError(f"{label} must be a non-empty string, got {value!r}")
    return value.strip()


def _observation_is_zero(node: "SynapseNode") -> bool:
    """측정값이 '영(0)' 인지 판정한다 — 질의 0건과 같은 의미가 아니라 수치 0 이다.

    `False`/`None`/빈 문자열은 '측정되지 않음' 이므로 음성 증거로 세지 않는다.
    없는 값을 0 으로 읽으면 결측이 반박으로 오독된다.
    """
    value = node.properties.get("value")
    if value is None or isinstance(value, bool) or isinstance(value, str):
        return False
    if isinstance(value, (int, float)):
        return float(value) == 0.0
    return False


def _clamp_confidence(value: float) -> float:
    return max(CONFIDENCE_MIN, min(CONFIDENCE_MAX, float(value)))


def _is_valid_number(value: Any) -> TypeGuard[Union[int, float]]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


@dataclass
class SynapseNode:
    """시냅스 그래프 노드 (논문/주장/데이터셋/공방/인실리코/웻랩/원장)."""

    id: str
    kind: NodeKind
    label: str
    properties: Dict[str, Any] = field(default_factory=dict)
    merge_count: int = 0
    revision: int = 0
    created_utc: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "label": self.label,
            "properties": dict(self.properties),
            "merge_count": self.merge_count,
            "revision": self.revision,
            "created_utc": self.created_utc,
        }

    @classmethod
    def from_dict(cls, blob: Dict[str, Any]) -> "SynapseNode":
        return cls(
            id=blob["id"],
            kind=resolve_node_kind(blob["kind"]),
            label=blob["label"],
            properties=dict(blob.get("properties") or {}),
            merge_count=int(blob.get("merge_count", 0)),
            revision=int(blob.get("revision", 0)),
            created_utc=blob.get("created_utc") or _utc_now_iso(),
        )

    @property
    def confidence(self) -> Optional[float]:
        value = self.properties.get("confidence")
        if not _is_valid_number(value):
            return None
        return float(value)

    @property
    def is_negative_evidence(self) -> bool:
        return bool(self.properties.get("is_negative_evidence", False))

    @property
    def record_count(self) -> int:
        value = self.properties.get("record_count")
        if isinstance(value, bool) or not isinstance(value, int):
            return 0
        return max(0, value)


@dataclass
class SynapseEdge:
    """시냅스 엣지 (방향 관계)."""

    id: str
    source: str
    target: str
    relation: RelationKind
    weight: float = 1.0
    properties: Dict[str, Any] = field(default_factory=dict)
    merge_count: int = 0
    revision: int = 0
    created_utc: str = field(default_factory=_utc_now_iso)

    @property
    def key(self) -> Tuple[str, str, RelationKind]:
        return (self.source, self.target, self.relation)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "target": self.target,
            "relation": self.relation.value,
            "weight": self.weight,
            "properties": dict(self.properties),
            "merge_count": self.merge_count,
            "revision": self.revision,
            "created_utc": self.created_utc,
        }

    @classmethod
    def from_dict(cls, blob: Dict[str, Any]) -> "SynapseEdge":
        return cls(
            id=blob["id"],
            source=blob["source"],
            target=blob["target"],
            relation=RelationKind(blob["relation"]),
            weight=float(blob.get("weight", 1.0)),
            properties=dict(blob.get("properties") or {}),
            merge_count=int(blob.get("merge_count", 0)),
            revision=int(blob.get("revision", 0)),
            created_utc=blob.get("created_utc") or _utc_now_iso(),
        )


# ---------------------------------------------------------------------------
# Obsidian helpers
# ---------------------------------------------------------------------------

_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def note_name_for(node_id: str) -> str:
    """노드 id → 옵시디언 노트 파일명(밷 이름). 위키링크는 이 이름을 쓴다."""
    name = _UNSAFE_NAME_CHARS.sub("_", node_id).strip("_")
    return name or "node"


def _yaml_scalar(value: Any) -> str:
    """YAML 스칼라 — 값이 무엇이든 안전하게 인용한다 (프런트매터 파손 방지)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class SynapseGraph:
    """옵시디언식 시냅스 지식망 엔진.

    ponytail: 외부 그래프 라이브러리 대신 인접 dict 를 쓴다. 이 규모(수천 노드)
    에서 인접 dict 가 더 빠르고, 해시 가능하게 직렬화하기 쉬우며, 의존성 0 이다.
    """

    def __init__(self, graph_id: str = "drylab-synapse") -> None:
        self.graph_id = _coerce_id(graph_id, "graph_id")
        self.version = SYNAPSE_GRAPH_VERSION
        self._nodes: Dict[str, SynapseNode] = {}
        self._edges: Dict[str, SynapseEdge] = {}
        self._out: Dict[str, List[str]] = {}
        self._in: Dict[str, List[str]] = {}
        self._note_names: Dict[str, str] = {}
        # 도메인 확장 (축 B). 이 리스트가 Rule G2 의 유일한 결합점이다 —
        # 원소는 어떤 '확장' 객체든 되며, 코어는 그 메서드 이름만 알지 학문/종을 모른다.
        self._extensions: List[Any] = []

    # -- domain profiles (axis B) ----------------------------------------

    def load_domain_profile(self, extension: Any) -> "SynapseGraph":
        """선언형 도메인 확장을 적용한다.

        Rule G2: 이 메서드는 **어떤 도메인도 모른다**. 확장 객체는 duck-typed
        (`validate_node` / `validate_edge` / `validate_taxon` / `apply_defaults`)로
        소비되며, 여기 도메인 이름·학문·taxon 규칙이 한 줄이라도 들어가면 그 추상화는
        실패한 것이다. 새 학문 추가는 코어 0줄 변경으로 끝나야 한다.
        """
        for attr in ("validate_node", "validate_edge", "validate_taxon", "apply_defaults"):
            if not callable(getattr(extension, attr, None)):
                raise GraphIntegrityError(
                    f"domain extension must expose a callable {attr}(); got {type(extension).__name__}"
                )
        profile_id = str(getattr(extension, "profile_id", getattr(extension, "domain_id", "unknown")))
        if any(str(getattr(e, "profile_id", "")) == profile_id for e in self._extensions):
            raise GraphIntegrityError(f"domain profile {profile_id!r} is already loaded on this graph")
        self._extensions.append(extension)
        return self

    @property
    def domain_profiles(self) -> List[str]:
        return [str(getattr(e, "profile_id", "")) for e in self._extensions]

    def _extension_problems(self, check: str, *args: Any) -> List[str]:
        problems: List[str] = []
        for extension in self._extensions:
            problems.extend(list(getattr(extension, check)(*args)) or [])
        return problems

    # -- basic container protocol -----------------------------------------

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, node_id: object) -> bool:
        return isinstance(node_id, str) and node_id in self._nodes

    @property
    def node_count(self) -> int:
        return len(self._nodes)

    @property
    def edge_count(self) -> int:
        return len(self._edges)

    def nodes(self) -> List[SynapseNode]:
        return [self._nodes[k] for k in sorted(self._nodes)]

    def edges(self) -> List[SynapseEdge]:
        return [self._edges[k] for k in sorted(self._edges)]

    def get_node(self, node_id: str) -> SynapseNode:
        try:
            return self._nodes[node_id]
        except KeyError:
            raise GraphIntegrityError(f"unknown node: {node_id!r}") from None

    def get_edge(self, edge_id: str) -> SynapseEdge:
        try:
            return self._edges[edge_id]
        except KeyError:
            raise GraphIntegrityError(f"unknown edge: {edge_id!r}") from None

    def nodes_of_kind(self, kind: NodeKind) -> List[SynapseNode]:
        return [n for n in self.nodes() if n.kind is kind]

    def edges_of_relation(self, relation: RelationKind) -> List[SynapseEdge]:
        return [e for e in self.edges() if e.relation is relation]

    def out_edges(self, node_id: str) -> List[SynapseEdge]:
        self.get_node(node_id)
        return [self._edges[eid] for eid in self._out.get(node_id, [])]

    def in_edges(self, node_id: str) -> List[SynapseEdge]:
        self.get_node(node_id)
        return [self._edges[eid] for eid in self._in.get(node_id, [])]

    # -- node/edge construction (idempotent merge) ------------------------

    def add_node(
        self,
        id: str,
        kind: Union[NodeKind, str],
        label: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> SynapseNode:
        """노드 추가. 같은 id 재호출은 병합(멱등)이고 kind 불일치는 예외."""
        node_id = _coerce_id(id, "node id")
        node_kind = resolve_node_kind(kind)
        if not isinstance(label, str) or not label.strip():
            raise GraphIntegrityError(f"node {node_id!r} requires a non-empty label")
        props = dict(properties or {})
        # 확장이 있으면 기본값을 채운 뒤 검증한다 (프로필이 선언한 종 자동 적용).
        for extension in self._extensions:
            problems = list(extension.validate_node(node_kind.value)) or []
            if problems:
                raise GraphIntegrityError("; ".join(problems))
            props = extension.apply_defaults(node_kind.value, props)
            problems = list(extension.validate_taxon(node_kind.value, props)) or []
            if problems:
                raise GraphIntegrityError("; ".join(problems))
        self._validate_properties(node_id, node_kind, props)

        note_name = note_name_for(node_id)
        for owner_id, existing_name in self._note_names.items():
            if existing_name == note_name and owner_id != node_id:
                raise GraphIntegrityError(
                    f"node id {node_id!r} and {owner_id!r} both map to note name {note_name!r}; "
                    "vault filenames would collide and wikilinks would resolve to the wrong node"
                )

        existing = self._nodes.get(node_id)
        if existing is None:
            node = SynapseNode(id=node_id, kind=node_kind, label=label.strip(), properties=props)
            self._nodes[node_id] = node
            self._out[node_id] = []
            self._in[node_id] = []
            self._note_names[node_id] = note_name
            return node

        if existing.kind is not node_kind:
            raise GraphIntegrityError(
                f"node {node_id!r} already exists as kind {existing.kind.value!r}; "
                f"refusing to re-declare as {node_kind.value!r} (a paper cannot silently become a claim)"
            )
        # 멱등 병합: None 이 아닌 새 값만 덮어쓴다.
        changed = False
        if label.strip() != existing.label:
            existing.label = label.strip()
            changed = True
        for key, value in props.items():
            if value is None:
                continue
            if existing.properties.get(key) != value:
                existing.properties[key] = value
                changed = True
        existing.merge_count += 1
        if changed:
            existing.revision += 1
        return existing

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation: Union[RelationKind, str],
        weight: float = 1.0,
        properties: Optional[Dict[str, Any]] = None,
    ) -> SynapseEdge:
        """엣지 추가. 같은 (source,target,relation) 재호출은 병합(멱등)."""
        source = self.get_node(_coerce_id(source_id, "source_id"))
        target = self.get_node(_coerce_id(target_id, "target_id"))
        try:
            rel = relation if isinstance(relation, RelationKind) else RelationKind(str(relation))
        except ValueError:
            raise GraphIntegrityError(
                f"unknown relation {relation!r}; declared: {[r.value for r in RelationKind]}"
            ) from None

        ext_problems = self._extension_problems("validate_edge", rel.value)
        if ext_problems:
            raise GraphIntegrityError("; ".join(ext_problems))

        allowed_sources, allowed_targets = RELATION_SCHEMA[rel]
        if source.kind not in allowed_sources or target.kind not in allowed_targets:
            raise GraphIntegrityError(
                f"{rel.value} does not accept {source.kind.value} -> {target.kind.value}; "
                f"schema: {sorted(k.value for k in allowed_sources)} -> {sorted(k.value for k in allowed_targets)}"
            )
        if source.id == target.id:
            raise GraphIntegrityError(f"self-loop synapse rejected: {source.id!r} ({rel.value})")
        if not _is_valid_number(weight):
            raise GraphIntegrityError(f"edge weight must be a finite number, got {weight!r}")
        weight = float(weight)
        if weight <= 0.0:
            raise GraphIntegrityError(f"edge weight must be > 0, got {weight}")

        props = dict(properties or {})
        edge_key = f"{source.id}--{rel.value}-->{target.id}"
        existing = self._edges.get(edge_key)
        if existing is not None:
            changed = False
            if existing.weight != weight:
                existing.weight = weight  # last-write-wins (명시적 갱신)
                changed = True
            for key, value in props.items():
                if value is None:
                    continue
                if existing.properties.get(key) != value:
                    existing.properties[key] = value
                    changed = True
            existing.merge_count += 1
            if changed:
                existing.revision += 1
            return existing

        edge = SynapseEdge(
            id=edge_key, source=source.id, target=target.id, relation=rel,
            weight=weight, properties=props,
        )
        self._edges[edge_key] = edge
        self._out[source.id].append(edge_key)
        self._in[target.id].append(edge_key)
        return edge

    @staticmethod
    def _validate_properties(node_id: str, kind: NodeKind, props: Dict[str, Any]) -> None:
        missing = [key for key in NODE_REQUIRED_PROPERTIES[kind] if props.get(key) is None]
        for group in _REQUIRED_ANY_OF.get(kind, ()):
            if all(props.get(key) is None for key in group):
                missing.append("one of " + "|".join(group))
        if missing:
            raise GraphIntegrityError(
                f"{kind.value} node {node_id!r} is missing required properties: {missing}; "
                f"declared schema: {list(NODE_REQUIRED_PROPERTIES[kind])} "
                f"any-of: {[list(g) for g in _REQUIRED_ANY_OF.get(kind, ())]}"
            )
        for key in _UNIT_INTERVAL_PROPERTIES:
            if key in props and props[key] is not None:
                if not _is_valid_number(props[key]):
                    raise GraphIntegrityError(f"{kind.value} node {node_id!r}: {key} must be a finite number")
                if not (CONFIDENCE_MIN <= float(props[key]) <= CONFIDENCE_MAX):
                    raise GraphIntegrityError(
                        f"{kind.value} node {node_id!r}: {key}={props[key]} outside [0, 1]"
                    )
        if kind is NodeKind.DATASET:
            count = props.get("record_count")
            if isinstance(count, bool) or not isinstance(count, int):
                raise GraphIntegrityError(f"dataset {node_id!r}: record_count must be an integer, got {count!r}")
            if count < 0:
                raise GraphIntegrityError(f"dataset {node_id!r}: record_count must be >= 0")

    # -- empirical grounding (the whole point) ----------------------------

    def ground_claim_with_dataset(
        self,
        claim_id: str,
        dataset_node_id: str,
        confidence_boost: float = 0.0,
        properties: Optional[Dict[str, Any]] = None,
    ) -> SynapseEdge:
        """``GROUNDED_BY`` 실증 닻을 내린다.

        양의 증거(record_count >= 1)는 주장을 들어 올리고, 음의 증거(0건 / 명시적
        음성 실증)는 **내려**야 한다. confidence_boost 로 음의 증거를 올리려는
        호출은 신뢰도를 올리지 않는다 — 반박 근거에 보너스를 주는 순간 이 그래프는
        논박 도구로 무너진다.
        """
        claim = self.get_node(_coerce_id(claim_id, "claim_id"))
        dataset = self.get_node(_coerce_id(dataset_node_id, "dataset_node_id"))
        if claim.kind is not NodeKind.CLAIM:
            raise GraphIntegrityError(f"GROUNDED_BY source must be a claim, got {claim.kind.value!r}")
        # 근거는 '데이터셋'일 수도 '측정값'일 수도 있다 — 실측 한 건이 데이터셋은 아니므로.
        if dataset.kind not in (NodeKind.DATASET, NodeKind.OBSERVATION):
            raise GraphIntegrityError(
                f"GROUNDED_BY target must be a dataset or observation, got {dataset.kind.value!r}"
            )

        if dataset.kind is NodeKind.OBSERVATION:
            # 측정값은 질의 결과가 아니다. '0건' 은 무의미하고, 음성의 의미는 값 자체에 있다.
            # 출처 증적은 이를 포함한 원장 해시로 대신한다.
            negative = _observation_is_zero(dataset)
            provenance_ok = bool(
                dataset.properties.get("bundle_hash")
                or dataset.properties.get("provenance_hash")
                or dataset.properties.get("source")
            )
            provenance_error = (
                f"observation {dataset.id!r} carries no provenance (bundle_hash / provenance_hash / source); "
                "an unprovenanced measurement cannot ground a claim"
            )
        else:
            negative = dataset.is_negative_evidence or dataset.record_count == 0
            provenance_ok = bool(str(dataset.properties.get("provenance_hash") or "").strip())
            provenance_error = (
                f"dataset {dataset.id!r} reports {dataset.record_count} records but carries no provenance_hash; "
                "an unverified 0-record result cannot refute a claim "
                "(it is indistinguishable from a failed or never-run query)"
            )

        if not _is_valid_number(confidence_boost):
            raise GraphIntegrityError(f"confidence_boost must be a finite number, got {confidence_boost!r}")
        if negative and not provenance_ok:
            raise UnverifiedNegativeEvidence(provenance_error)
        if negative and not dataset.properties.get("is_negative_evidence"):
            # record_count==0 으로 음성이 드러났다면 노드에도 그대로 남긴다 —
            # 노드가 스스로 정직해야 vault/지표가 자동 상속한다.
            dataset.properties["is_negative_evidence"] = True
            dataset.revision += 1

        boost = float(confidence_boost)
        before = float(claim.properties["confidence"])
        if negative:
            delta = -boost if boost > 0.0 else -0.1
            stance = "refutes"
        else:
            delta = boost
            stance = "supports"
        after = _clamp_confidence(before + delta)

        claim.properties["confidence"] = after
        claim.properties["confidence_delta"] = round(after - before, 6)
        claim.properties["grounding_stance"] = stance
        claim.properties["grounded_dataset_ids"] = sorted(
            set(claim.properties.get("grounded_dataset_ids") or []) | {dataset.id}
        )
        if negative:
            claim.properties["is_refuted"] = True
            claim.properties["refuted_by_dataset_ids"] = sorted(
                set(claim.properties.get("refuted_by_dataset_ids") or []) | {dataset.id}
            )
        else:
            claim.properties["is_refuted"] = False
        claim.revision += 1

        edge_props: Dict[str, Any] = {
            "stance": stance,
            "confidence_before": round(before, 6),
            "confidence_after": round(after, 6),
            "record_count": dataset.record_count,
            "connector": dataset.properties.get("connector"),
            "dataset_provenance_hash": dataset.properties.get("provenance_hash"),
        }
        edge_props.update(properties or {})
        return self.add_edge(claim.id, dataset.id, RelationKind.GROUNDED_BY, weight=abs(delta) or 0.1, properties=edge_props)

    def add_dataset_from_openscience_result(
        self,
        node_id: str,
        result: Dict[str, Any],
        label: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> SynapseNode:
        """Stage 2 ``OpenScienceAdapter.query_connector`` 봉투리를 데이터셋 노드로 승격.

        provenance_hash 가 없으면 승격 자체를 거부한다 — Stage 2 는 성공한 모든 응답에
        (0건 포함) 해시를 남기므로, 해시 없는 응답은 Stage 2 산출물이 아니다.
        """
        if not isinstance(result, dict):
            raise GraphIntegrityError(f"openscience result must be a dict, got {type(result).__name__}")
        provenance_hash = str(result.get("provenance_hash") or "").strip()
        if len(provenance_hash) != 64:
            raise GraphIntegrityError(
                f"openscience result for {node_id!r} lacks a 64-hex provenance_hash; "
                "refusing to admit unprovenanced data into the synapse graph"
            )
        record_count = result.get("record_count")
        if isinstance(record_count, bool) or not isinstance(record_count, int):
            raise GraphIntegrityError(f"openscience result for {node_id!r} has non-integer record_count")
        connector = str(result.get("connector") or "").strip()
        if not connector:
            raise GraphIntegrityError(f"openscience result for {node_id!r} has no connector id")

        props: Dict[str, Any] = {
            "connector": connector,
            "record_count": record_count,
            "provenance_hash": provenance_hash,
            "response_sha256": (result.get("provenance") or {}).get("response_sha256"),
            "query_timestamp_utc": (result.get("provenance") or {}).get("query_timestamp_utc"),
            "is_negative_evidence": record_count == 0,
            "source": result.get("source"),
            "mock": bool(result.get("mock", True)),
        }
        props.update(extra or {})
        resolved_label = label or f"{connector}:{record_count} records"
        return self.add_node(node_id, NodeKind.DATASET, resolved_label, props)

    # -- lineage ----------------------------------------------------------

    def _lineage_upstream(self, node_id: str, wanted: Optional[Set[RelationKind]]) -> List[Tuple[SynapseEdge, str]]:
        """``node_id`` 의 계보 조상 후보를 (엣지, 조상 id) 목록으로 돌려준다.

        관계별 화살표 방향이 서로 다르므로(LINEAGE_DIRECTION) 진입/진출 엣지를
        나눠서 따라간다. 한쪽 방향만 보면 원천 논문이나 실증 데이터셋까지
        도달하지 못하고 "경로 없음" 으로 보고해버린다.
        """
        found: List[Tuple[SynapseEdge, str]] = []
        for edge in self.out_edges(node_id):
            if edge.relation not in LINEAGE_DIRECTION:
                continue
            if LINEAGE_DIRECTION[edge.relation] != "upstream":
                continue
            if wanted is not None and edge.relation not in wanted:
                continue
            found.append((edge, edge.target))
        for edge in self.in_edges(node_id):
            if edge.relation not in LINEAGE_DIRECTION:
                continue
            if LINEAGE_DIRECTION[edge.relation] != "downstream":
                continue
            if wanted is not None and edge.relation not in wanted:
                continue
            found.append((edge, edge.source))
        return sorted(found, key=lambda item: (item[0].relation.value, item[1]))

    def backtrace_lineage(
        self,
        node_id: str,
        relations: Optional[Sequence[Union[RelationKind, str]]] = None,
        max_depth: int = DEFAULT_MAX_DEPTH,
        max_paths: int = DEFAULT_MAX_PATHS,
    ) -> Dict[str, Any]:
        """특정 노드에서 원천(논문·데이터셋·원장)까지 역방향 전방위 계보를 추적한다.

        계보는 항상 **상류(조상)** 를 따라간다: wetlab <- insilico <- claim <- paper,
        그리고 claim → dataset(GROUNDED_BY) / deliberation(CHALLENGED_IN) 방향도 조상으로
        해석한다 (LINEAGE_DIRECTION 참조 — 관계마다 화살표 방향이 다르다).

        경로 수는 max_paths 로 제한되므로 축소되면 ``truncated=True`` 로 정직하게 보고한다.
        """
        start = self.get_node(_coerce_id(node_id, "node_id"))
        if max_depth < 1:
            raise GraphIntegrityError(f"max_depth must be >= 1, got {max_depth}")
        if max_paths < 1:
            raise GraphIntegrityError(f"max_paths must be >= 1, got {max_paths}")

        wanted: Optional[Set[RelationKind]] = None
        if relations is not None:
            wanted = set()
            for rel in relations:
                wanted.add(rel if isinstance(rel, RelationKind) else RelationKind(str(rel)))

        paths: List[Dict[str, Any]] = []
        node_ids: Set[str] = {start.id}
        edge_ids: Set[str] = set()
        cycle_detected = False
        truncated = False

        def record(root_id: str, nodes: List[str], edges: List[str]) -> None:
            nonlocal truncated
            if len(paths) >= max_paths:
                truncated = True
                return
            paths.append(
                {
                    "root_id": root_id,
                    "nodes": nodes,
                    "edges": edges,
                    "depth": len(edges),
                    "relations": [self._edges[e].relation.value for e in edges],
                }
            )

        def walk(current: str, node_path: List[str], edge_path: List[str], visited: Set[str]) -> None:
            nonlocal cycle_detected, truncated
            if len(paths) >= max_paths:
                truncated = True
                return
            if len(edge_path) >= max_depth:
                # 깊이 한도에서 끊긴 위치도 종착점으로 남긴다 — 안 남기면
                # "max_depth 때문에 잘렸다" 와 "상류가 없다" 가 구분되지 않는다.
                record(current, node_path, edge_path)
                truncated = True
                return
            upstream = self._lineage_upstream(current, wanted)
            if not upstream:
                record(current, node_path, edge_path)
                return
            advanced = False
            for edge, ancestor in upstream:
                if ancestor in visited:
                    # 계보 순환: 존재한다는 사실을 감추지 않는다.
                    cycle_detected = True
                    continue
                advanced = True
                node_ids.add(ancestor)
                edge_ids.add(edge.id)
                walk(ancestor, node_path + [ancestor], edge_path + [edge.id], visited | {ancestor})
            if not advanced:
                # 모든 상류가 이미 방문한 노드(순환)였더라도 현재 위치를 종착점으로
                # 기록한다 — 경로가 통째로 사라지면 "계보 없음" 으로 오독된다.
                record(current, node_path, edge_path)

        walk(start.id, [start.id], [], {start.id})

        roots: List[Dict[str, Any]] = []
        for root_id in sorted({p["root_id"] for p in paths}):
            node = self._nodes[root_id]
            roots.append(
                {
                    "id": node.id,
                    "kind": node.kind.value,
                    "label": node.label,
                    "path_count": sum(1 for p in paths if p["root_id"] == root_id),
                    "relation_paths": [p["relations"] for p in paths if p["root_id"] == root_id],
                }
            )

        claim_ids = sorted(n for n in node_ids if self._nodes[n].kind is NodeKind.CLAIM)
        ungrounded = sorted(
            cid for cid in claim_ids if not self._out.get(cid)
            or not any(self._edges[e].relation is RelationKind.GROUNDED_BY for e in self._out[cid])
        )
        refuted = sorted(cid for cid in claim_ids if self._nodes[cid].properties.get("is_refuted"))
        # CoC 원장 블록은 보통 파생물 쪽(ANCHORED_IN 은 downstream 관계)에 있으므로
        # 상류 계보에 없다고 "미앵커" 라고 판정하면 안 된다. 별도 플래그로 보고한다.
        downstream_ids = self._downstream_ids(start.id)
        upstream_evidence = sorted(n for n in node_ids if self._nodes[n].kind is NodeKind.EVIDENCE)
        coc_evidence = sorted(
            {*upstream_evidence, *(n for n in downstream_ids if self._nodes[n].kind is NodeKind.EVIDENCE)}
        )

        return {
            "graph_id": self.graph_id,
            "node_id": start.id,
            "node_kind": start.kind.value,
            "found": True,
            "max_depth": max((p["depth"] for p in paths), default=0),
            "path_count": len(paths),
            "paths": paths,
            "roots": roots,
            "node_ids": sorted(node_ids),
            "edge_ids": sorted(edge_ids),
            "upstream": sorted(node_ids - {start.id}),
            "downstream": downstream_ids,
            "claim_ids": claim_ids,
            "ungrounded_claim_ids": ungrounded,
            "refuted_claim_ids": refuted,
            "evidence_ids": upstream_evidence,
            "coc_evidence_ids": coc_evidence,
            "cycle_detected": cycle_detected,
            "truncated": truncated,
            # 실증 닻 판정: 상류 주장이 모두 GROUNDED_BY 로 묶여 있고 반박도 순환도 없다.
            "is_fully_anchored": bool(claim_ids and not ungrounded and not refuted and not cycle_detected),
            "has_coc_evidence": bool(coc_evidence),
        }

    def _downstream_ids(self, node_id: str) -> List[str]:
        seen: Set[str] = set()
        stack = [node_id]
        while stack:
            current = stack.pop()
            for edge in self._out.get(current, []):
                target = self._edges[edge].target
                if target not in seen:
                    seen.add(target)
                    stack.append(target)
        return sorted(seen)

    # -- interop: merge / serialize ---------------------------------------

    def merge_from(self, other: "SynapseGraph") -> Dict[str, int]:
        """다른 그래프를 멱등 병합 (knowledge-ops: 중복 생성 금지, 갱신 우선).

        병합 후에도 끝점이 없는 엣지는 **버리지 않고** ``edges_orphaned`` 로 세어
        돌려준다 — 조용히 버리면 파편 그래프가 조용히 불완전해진다.
        """
        if not isinstance(other, SynapseGraph):
            raise GraphIntegrityError(f"merge_from expects SynapseGraph, got {type(other).__name__}")
        stats = {
            "nodes_created": 0, "nodes_merged": 0,
            "edges_created": 0, "edges_merged": 0, "edges_orphaned": 0,
        }
        for node in other.nodes():
            before = node.id in self._nodes
            self.add_node(node.id, node.kind, node.label, node.properties)
            stats["nodes_merged" if before else "nodes_created"] += 1
        for edge in other.edges():
            if edge.source in self._nodes and edge.target in self._nodes:
                before = edge.id in self._edges
                self.add_edge(edge.source, edge.target, edge.relation, edge.weight, edge.properties)
                stats["edges_merged" if before else "edges_created"] += 1
            else:
                stats["edges_orphaned"] += 1
        return stats

    def to_dict(self) -> Dict[str, Any]:
        return {
            "graph_id": self.graph_id,
            "version": self.version,
            "generated_utc": _utc_now_iso(),
            "nodes": [n.to_dict() for n in self.nodes()],
            "edges": [e.to_dict() for e in self.edges()],
        }

    @classmethod
    def from_dict(cls, blob: Dict[str, Any]) -> "SynapseGraph":
        graph = cls(graph_id=blob.get("graph_id", "drylab-synapse"))
        graph.version = blob.get("version", SYNAPSE_GRAPH_VERSION)
        for node_blob in blob.get("nodes", []):
            node = SynapseNode.from_dict(node_blob)
            graph._nodes[node.id] = node
            graph._out[node.id] = []
            graph._in[node.id] = []
            graph._note_names[node.id] = note_name_for(node.id)
        for edge_blob in blob.get("edges", []):
            edge = SynapseEdge.from_dict(edge_blob)
            if edge.source not in graph._nodes or edge.target not in graph._nodes:
                raise GraphIntegrityError(
                    f"serialized graph {graph.graph_id!r} references missing endpoint: {edge.id!r}"
                )
            graph._edges[edge.id] = edge
            graph._out[edge.source].append(edge.id)
            graph._in[edge.target].append(edge.id)
        return graph

    def save_json(self, path: Union[str, Path]) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        return target

    @classmethod
    def load_json(cls, path: Union[str, Path]) -> "SynapseGraph":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    # -- visualization: D3 force-directed ---------------------------------

    def to_force_directed_json(self) -> Dict[str, Any]:
        """D3.js forceSimulation / 옵시디언 Graph View 호환 JSON."""
        degree: Dict[str, int] = {}
        for node_id in self._nodes:
            degree[node_id] = 0
        for edge in self._edges.values():
            degree[edge.source] += 1
            degree[edge.target] += 1

        nodes_out: List[Dict[str, Any]] = []
        for node in self.nodes():
            in_degree = len(self._in.get(node.id, []))
            out_degree = len(self._out.get(node.id, []))
            nodes_out.append(
                {
                    "id": node.id,
                    "kind": node.kind.value,
                    "label": node.label,
                    "properties": dict(node.properties),
                    "in_degree": in_degree,
                    "out_degree": out_degree,
                    "degree": degree[node.id],
                    "radius": round(4.0 + 2.0 * math.sqrt(degree[node.id]), 3),
                    "is_root": out_degree == 0,
                    "is_isolated": degree[node.id] == 0,
                    "is_refuted": bool(node.properties.get("is_refuted", False)),
                    "is_negative_evidence": node.is_negative_evidence,
                    "cluster": f"cluster-{node.kind.value}",
                }
            )

        links_out = [
            {
                "id": edge.id,
                "source": edge.source,
                "target": edge.target,
                "relation": edge.relation.value,
                "weight": edge.weight,
                "properties": dict(edge.properties),
            }
            for edge in self.edges()
        ]

        clusters: List[Dict[str, Any]] = []
        for kind in NodeKind:
            member_ids = sorted(n.id for n in self._nodes.values() if n.kind is kind)
            if member_ids:
                clusters.append(
                    {
                        "id": f"cluster-{kind.value}",
                        "kind": kind.value,
                        "label": kind.value,
                        "size": len(member_ids),
                        "node_ids": member_ids,
                    }
                )

        node_total = len(self._nodes)
        edge_total = len(self._edges)
        density = (edge_total / (node_total * (node_total - 1))) if node_total > 1 else 0.0
        claim_ids = sorted(n.id for n in self._nodes.values() if n.kind is NodeKind.CLAIM)
        grounded = sorted(cid for cid in claim_ids if self._is_grounded(cid))
        ungrounded = sorted(set(claim_ids) - set(grounded))

        return {
            "generator": "drylab_synapse_graph",
            "graph": {"directed": True, "multigraph": False, "id": self.graph_id, "version": self.version},
            "nodes": nodes_out,
            "links": links_out,
            "clusters": clusters,
            "metrics": {
                "node_count": node_total,
                "edge_count": edge_total,
                "kind_counts": {k.value: len(self.nodes_of_kind(k)) for k in NodeKind},
                "relation_counts": {r.value: len(self.edges_of_relation(r)) for r in RelationKind},
                "density": round(density, 6),
                "avg_in_degree": round(edge_total / node_total, 6) if node_total else 0.0,
                "avg_out_degree": round(edge_total / node_total, 6) if node_total else 0.0,
                "cluster_count": len(clusters),
                "isolated_node_ids": sorted(n.id for n in self._nodes.values() if degree[n.id] == 0),
                "claim_count": len(claim_ids),
                "grounded_claim_ids": grounded,
                "ungrounded_claim_ids": ungrounded,
                "grounded_claim_ratio": round(len(grounded) / len(claim_ids), 6) if claim_ids else None,
                "refuted_claim_ids": sorted(
                    cid for cid in claim_ids if self._nodes[cid].properties.get("is_refuted")
                ),
            },
        }

    def _is_grounded(self, claim_id: str) -> bool:
        for edge_id in self._out.get(claim_id, []):
            edge = self._edges[edge_id]
            if edge.relation is RelationKind.GROUNDED_BY:
                return True
        return False

    # -- visualization: Obsidian vault ------------------------------------

    def to_obsidian_markdown_vault(self, out_dir: Union[str, Path]) -> int:
        """옵시디언 호환 볼트를 내보내고 **노드 노트 수**를 반환한다.

        산출물:
          - ``<out_dir>/<kind>/<note_name>.md`` — 노드별 노트
          - ``<out_dir>/SYNAPSE-INDEX.md``     — 볼트 진입 인덱스 (노트 수에 미포함)
          - ``<out_dir>/SYNAPSE-GRAPH.json``  — force-directed JSON (Graph View/Data Plugin용)
        각 노트에는 양방향 위키링크, YAML 프런트매터, Mermaid 국소 그래프가 들어간다.
        """
        root = Path(out_dir)
        root.mkdir(parents=True, exist_ok=True)

        for node in self.nodes():
            note = self._note_names[node.id]
            path = root / node.kind.value / f"{note}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self._render_node_note(node), encoding="utf-8")

        (root / "SYNAPSE-GRAPH.json").write_text(
            json.dumps(self.to_force_directed_json(), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        (root / "SYNAPSE-INDEX.md").write_text(self._render_index_note(), encoding="utf-8")
        return len(self._nodes)

    def _link(self, node_id: str) -> str:
        return f"[[{self._note_names[node_id]}|{self._nodes[node_id].label}]]"

    def _render_node_note(self, node: SynapseNode) -> str:
        note = self._note_names[node.id]
        outgoing = sorted(self.out_edges(node.id), key=lambda e: (e.relation.value, e.target))
        incoming = sorted(self.in_edges(node.id), key=lambda e: (e.relation.value, e.source))
        tags = [f"synapse/{node.kind.value}"]
        for edge in outgoing + incoming:
            tags.append(f"synapse/rel/{edge.relation.value.lower()}")
        if node.properties.get("is_refuted"):
            tags.append("synapse/refuted")
        if node.is_negative_evidence:
            tags.append("synapse/negative-evidence")
        if not self._is_grounded(node.id) and node.kind is NodeKind.CLAIM:
            tags.append("synapse/ungrounded")

        lines: List[str] = ["---"]
        lines.append(f"title: {_yaml_scalar(node.label)}")
        lines.append(f"synapse_id: {_yaml_scalar(node.id)}")
        lines.append(f"kind: {_yaml_scalar(node.kind.value)}")
        lines.append("aliases:")
        lines.append(f"  - {_yaml_scalar(node.id)}")
        lines.append("tags:")
        for tag in sorted(set(tags)):
            lines.append(f"  - {tag}")
        lines.append(f"merge_count: {node.merge_count}")
        lines.append(f"revision: {node.revision}")
        lines.append(f"created_utc: {_yaml_scalar(node.created_utc)}")
        for key in sorted(node.properties):
            lines.append(f"{_safe_yaml_key(key)}: {_yaml_scalar(node.properties[key])}")
        lines.append("---")
        lines.append("")
        lines.append(f"# {node.label}")
        lines.append("")
        lines.append(f"> [!info] Synapse · `{node.kind.value}`")
        lines.append(f"> synapse id `{node.id}` · out {len(outgoing)} · in {len(incoming)}")
        lines.append("")

        if node.kind is NodeKind.CLAIM and not self._is_grounded(node.id):
            lines.append("> [!danger] Unanchored Claim")
            lines.append(
                "> 이 주장은 `GROUNDED_BY` 실증 닻이 없다. 실측 데이터로 묶이지 않은 주장을 "
                "공방전 입력으로 쓰면 환각이 된다."
            )
            lines.append("")
        if node.properties.get("is_refuted"):
            lines.append("> [!failure] Refuted by measurement")
            lines.append(
                f"> 음성 실증 증거에 의해 반박됨: "
                f"`{', '.join(str(x) for x in node.properties.get('refuted_by_dataset_ids', []))}` "
                f"· confidence {node.properties.get('confidence')}"
            )
            lines.append("")
        if node.is_negative_evidence:
            lines.append("> [!warning] Negative Evidence")
            lines.append(
                f"> record_count={node.record_count} · connector=`{node.properties.get('connector')}` "
                f"· provenance=`{str(node.properties.get('provenance_hash'))[:16]}`"
            )
            lines.append("")

        lines.append("## Properties")
        lines.append("")
        if node.properties:
            lines.append("| key | value |")
            lines.append("| --- | --- |")
            for key in sorted(node.properties):
                lines.append(f"| `{key}` | {_md_cell(node.properties[key])} |")
        else:
            lines.append("_none_")
        lines.append("")

        lines.append("## Synapses Out")
        lines.append("")
        if outgoing:
            for relation in sorted({e.relation.value for e in outgoing}):
                lines.append(f"### {relation}")
                lines.append("")
                for edge in outgoing:
                    if edge.relation.value != relation:
                        continue
                    stance = edge.properties.get("stance")
                    suffix = f" · _{stance}_" if stance else ""
                    lines.append(f"- {self._link(edge.target)} · w={edge.weight}{suffix}")
                lines.append("")
        else:
            lines.append("_none_")
            lines.append("")

        lines.append("## Synapses In")
        lines.append("")
        if incoming:
            for relation in sorted({e.relation.value for e in incoming}):
                lines.append(f"### {relation}")
                lines.append("")
                for edge in incoming:
                    if edge.relation.value != relation:
                        continue
                    lines.append(f"- {self._link(edge.source)} · w={edge.weight}")
                lines.append("")
        else:
            lines.append("_none_")
            lines.append("")

        lines.append("## Local Graph")
        lines.append("")
        lines.append("```mermaid")
        lines.append("graph LR")
        for edge in outgoing:
            lines.append(f"    {self._mermaid_id(node.id)} -->|{edge.relation}| {self._mermaid_id(edge.target)}")
        for edge in incoming:
            lines.append(f"    {self._mermaid_id(edge.source)} -->|{edge.relation}| {self._mermaid_id(node.id)}")
        if not outgoing and not incoming:
            lines.append("    isolated[isolated]")
        for nid in [node.id] + [e.target for e in outgoing] + [e.source for e in incoming]:
            lines.append(f"    class {self._mermaid_id(nid)} internal-link;")
        lines.append("```")
        lines.append("")
        lines.append(f"Back to [[SYNAPSE-INDEX|Synapse Index]]")
        lines.append("")
        return "\n".join(lines)

    def _render_index_note(self) -> str:
        fd = self.to_force_directed_json()
        lines: List[str] = ["---"]
        lines.append("title: Synapse Index")
        lines.append("synapse_graph: " + _yaml_scalar(self.graph_id))
        lines.append(f"node_count: {fd['metrics']['node_count']}")
        lines.append(f"edge_count: {fd['metrics']['edge_count']}")
        lines.append("tags:")
        lines.append("  - synapse/index")
        lines.append("---")
        lines.append("")
        lines.append("# Synapse Index")
        lines.append("")
        lines.append(
            f"Directed graph `{self.graph_id}` · {fd['metrics']['node_count']} nodes · "
            f"{fd['metrics']['edge_count']} edges · density {fd['metrics']['density']}"
        )
        lines.append("")
        ungrounded = fd["metrics"]["ungrounded_claim_ids"]
        refuted = fd["metrics"]["refuted_claim_ids"]
        if ungrounded:
            lines.append("> [!danger] Unanchored claims")
            lines.append("> " + ", ".join(f"[[{self._note_names[c]}|{c}]]" for c in ungrounded))
            lines.append("")
        if refuted:
            lines.append("> [!failure] Refuted claims")
            lines.append("> " + ", ".join(f"[[{self._note_names[c]}|{c}]]" for c in refuted))
            lines.append("")
        for cluster in fd["clusters"]:
            lines.append(f"## {cluster['label']} ({cluster['size']})")
            lines.append("")
            for nid in cluster["node_ids"]:
                lines.append(f"- {self._link(nid)}")
            lines.append("")
        lines.append("```mermaid")
        lines.append("graph TD")
        for cluster in fd["clusters"]:
            cid = self._mermaid_id(cluster["id"])
            lines.append(f"    {cid}['{cluster['label']} ({cluster['size']})']")
            for nid in cluster["node_ids"][:8]:
                lines.append(f"    {cid} --- {self._mermaid_id(nid)}")
            if len(cluster["node_ids"]) > 8:
                lines.append(f"    {cid} --- more['+{len(cluster['node_ids']) - 8} more']")
        lines.append("```")
        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _mermaid_id(node_id: str) -> str:
        safe = _UNSAFE_NAME_CHARS.sub("_", node_id)
        safe = re.sub(r"^[^A-Za-z0-9]+", "", safe) or "n"
        return safe[:40]

    # -- integrity --------------------------------------------------------

    def validate(self) -> Dict[str, Any]:
        """전체 무결성 검사 — 끝단 호출부(러너/검열)가 게이트로 쓴다."""
        problems_text: List[str] = []
        problems: List[str] = problems_text
        for node in self.nodes():
            missing = [k for k in NODE_REQUIRED_PROPERTIES[node.kind] if node.properties.get(k) is None]
            for group in _REQUIRED_ANY_OF.get(node.kind, ()):
                if all(node.properties.get(k) is None for k in group):
                    missing.append("one of " + "|".join(group))
            if missing:
                problems.append(f"node {node.id!r} ({node.kind.value}) missing {missing}")
        for edge in self.edges():
            if edge.source not in self._nodes:
                problems.append(f"edge {edge.id!r} source {edge.source!r} missing")
            if edge.target not in self._nodes:
                problems.append(f"edge {edge.id!r} target {edge.target!r} missing")
            allowed_sources, allowed_targets = RELATION_SCHEMA[edge.relation]
            if self._nodes[edge.source].kind not in allowed_sources or self._nodes[edge.target].kind not in allowed_targets:
                problems.append(f"edge {edge.id!r} violates {edge.relation.value} schema")
        for node in self.nodes():
            for extension in self._extensions:
                problems = list(extension.validate_node(node.kind.value)) or []
                problems += list(extension.validate_taxon(node.kind.value, node.properties)) or []
                for problem in problems:
                    problems_text.append(f"[{getattr(extension, 'profile_id', '?')}] {problem}")
        for edge in self.edges():
            for extension in self._extensions:
                for problem in list(extension.validate_edge(edge.relation.value)) or []:
                    problems_text.append(f"[{getattr(extension, 'profile_id', '?')}] {problem}")

        names: Dict[str, List[str]] = {}
        for node_id, note in self._note_names.items():
            names.setdefault(note, []).append(node_id)
        for note, owners in names.items():
            if len(owners) > 1:
                problems.append(f"note name collision {note!r} across {sorted(owners)}")
        return {
            "ok": not problems_text,
            "graph_id": self.graph_id,
            "node_count": len(self._nodes),
            "edge_count": len(self._edges),
            "domain_profiles": self.domain_profiles,
            "problems": problems_text,
            "sha256": sha256_obj(self.to_dict()),
        }


def _safe_yaml_key(key: str) -> str:
    cleaned = _UNSAFE_NAME_CHARS.sub("_", str(key)).strip("_")
    return cleaned or "prop"


def _md_cell(value: Any) -> str:
    text = "null" if value is None else str(value)
    text = text.replace("|", "\\|").replace("\n", " ")
    return text[:200] + ("…" if len(text) > 200 else "")

# ---------------------------------------------------------------------------
# Axis C: `.science` bundle ingestion (실제 연구 작업 → 시냅스 노드)
# ---------------------------------------------------------------------------

#: 실행 레코드 → 노드 종류. 실행이 스스로 `kind` 를 선언하면 그걸 따른다.
_EXECUTION_KIND_DEFAULT = NodeKind.SIMULATION

#: 실행 → method 자동 도출 규칙 버전. 노드에 박아서 '누가 이 methods 를 썼는가' 를 남긴다.
METHOD_DRAFTING_RULE = "derived_from_executions_v1"

_MAX_DRAFT_CHARS = 1600


def draft_methods_markdown(
    analysis_id: Any,
    executions: Sequence[Dict[str, Any]],
    claims: Sequence[Dict[str, Any]],
) -> str:
    """실행 원장에서 methods 절을 **자동 도출**한다 (수작업 작성 금지).

    손으로 쓴 methods 는 원장과 어긋난다. 여기서는 실행 레코드의 엔진·격리·타임아웃·
    입출력 해시·소요시간만을 근거로 문장을 만든다. 실행이 0건이면 빈 절을 돌려주고
    호출부가 그 사실을 드러내도록 한다 — 없는 절차서를 지어내지 않는다.
    """
    execs = [e for e in (executions or []) if isinstance(e, dict)]
    if not execs:
        return ""

    lines = [
        f"### Methods (auto-derived from the execution ledger — `{METHOD_DRAFTING_RULE}`)",
        "",
        f"Analysis ID: `{analysis_id}`. {len(execs)} recorded execution(s), "
        f"{len(claims or [])} claim(s).",
        "",
        "| # | engine | isolation | timeout (s) | duration (s) | exit | code sha256 | input sha256 | result sha256 |",
        "| ---: | :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |",
    ]
    for i, e in enumerate(execs):
        isolation = e.get("isolation") or {}
        iso_txt = "zero_host_contamination" if isolation.get("zero_host_contamination") else str(
            isolation.get("engine") or isolation.get("reason") or "unverified"
        )

        def digest(key: str) -> str:
            value = e.get(key)
            return f"`{str(value)[:12]}`" if value else "—"

        lines.append(
            f"| {i} | `{e.get('engine') or '—'}` | {iso_txt} | {_num(e.get('timeout_sec'))} | "
            f"{_num(e.get('duration_s'))} | {_num(e.get('exit_code'))} | {digest('code_sha256')} | "
            f"{digest('input_sha256')} | {digest('result_sha256')} |"
        )
    text = "\n".join(lines)
    return text[:_MAX_DRAFT_CHARS] + ("…" if len(text) > _MAX_DRAFT_CHARS else "")


def _num(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _bundle_token(value: Any) -> str:
    token = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value if value is not None else ""))
    return token or "unnamed"


def add_bundle_to_graph(graph: "SynapseGraph", bundle: Dict[str, Any]) -> Dict[str, Any]:
    """`.science` 원장(dict, `read_science_bundle` 산출)을 시냅스 그래프 노드로 승격한다.

    배선되는 것:
      - claim        → CLAIM 노드
      - claim.evidence_metrics → OBSERVATION 노드 + GROUNDED_BY  (이게 진짜 실증 닻)
      - execution    → SIMULATION(기본) / 선언된 kind 노드 + REPRODUCES(대상 claim)
      - execution    → METHOD_APPLIED → METHOD 노드 (**자동 도출**, 수작업 금지)
      - sweep        → SWEEP 노드 + SWEPT_OVER(멤버 실행) + METHOD_APPLIED
      - method       → METHOD 노드 (원장 기록본 우선, 없으면 자동 도출)
      - reference    → REFERENCE 노드 + CHECKED_AGAINST

    무결성이 깨진 번장은 승격하지 않고 그 사실을 stats 로 돌려준다.
    """
    bundle = dict(bundle or {})
    integrity = bundle.get("integrity")
    integrity = integrity if isinstance(integrity, dict) else {}
    if integrity and not integrity.get("ok", False):
        return {
            "ingested": False,
            "reason": "bundle integrity check failed",
            "problems": list(integrity.get("problems") or []),
            "analysis_id": bundle.get("analysis_id"),
        }

    prefix = _bundle_token(bundle.get("analysis_id"))
    source_path = str(bundle.get("path") or bundle.get("name") or "")
    created = bundle.get("created_utc")
    stats: Dict[str, Any] = {
        "ingested": True,
        "analysis_id": bundle.get("analysis_id"),
        "claims": 0, "observations": 0, "executions": 0, "methods": 0,
        "sweeps": 0, "references": 0, "grounded": 0, "reproduces": 0, "skipped": [],
    }

    claims = [c for c in (bundle.get("claims") or []) if isinstance(c, dict)]
    executions = [e for e in (bundle.get("executions") or []) if isinstance(e, dict)]
    sweeps = [s for s in (bundle.get("sweeps") or []) if isinstance(s, dict)]
    methods = [m for m in (bundle.get("methods") or []) if isinstance(m, dict)]
    references = [r for r in (bundle.get("references") or []) if isinstance(r, dict)]

    # --- claims + observations ------------------------------------------
    claim_ids: List[str] = []
    for index, claim in enumerate(claims):
        claim_key = _bundle_token(claim.get("id") or f"claim_{index}")
        node_id = f"claim:{prefix}:{claim_key}"
        confidence = claim.get("confidence")
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            # 원장에 신뢰도가 없으면 지어내지 않고 0.5 로 두고 'basis=absent' 를 남긴다
            confidence = 0.5
        graph.add_node(
            node_id, NodeKind.CLAIM,
            _shorten(str(claim.get("statement") or claim_key), 120),
            {
                "statement": _shorten(str(claim.get("statement") or ""), 600),
                "confidence": max(0.0, min(1.0, float(confidence))),
                "confidence_basis": "bundle:claim.confidence" if claim.get("confidence") is not None
                else "absent in bundle → neutral 0.5 (not fabricated)",
                "bundle_analysis_id": bundle.get("analysis_id"),
                "source": source_path,
                "created_utc": created,
            },
        )
        claim_ids.append(node_id)
        stats["claims"] += 1

        metrics = claim.get("evidence_metrics")
        if isinstance(metrics, dict) and metrics:
            for metric_name, metric_value in sorted(metrics.items()):
                obs_id = f"observation:{prefix}:{claim_key}:{_bundle_token(metric_name)}"
                graph.add_node(
                    obs_id, NodeKind.OBSERVATION,
                    f"{metric_name} = {metric_value}",
                    {
                        "metric_name": str(metric_name),
                        "value": metric_value,
                        "from_claim_id": node_id,
                        "figure": claim.get("figure"),
                        "bundle_analysis_id": bundle.get("analysis_id"),
                        "source": source_path,
                        "created_utc": created,
                    },
                )
                # claim 의 실증 닻이 실제로 여기서 생긴다
                graph.ground_claim_with_dataset(node_id, obs_id, 0.0)
                stats["observations"] += 1
                stats["grounded"] += 1

    # --- method (기록본 우선, 없으면 실행 원장에서 자동 도출) ------------
    method_id = f"method:{prefix}"
    draft = draft_methods_markdown(bundle.get("analysis_id"), executions, claims)
    recorded = methods[0] if methods else {}
    if recorded or draft:
        graph.add_node(
            method_id, NodeKind.METHOD,
            _shorten(str(recorded.get("title") or f"Methods — {bundle.get('analysis_id')}"), 120),
            {
                "title": str(recorded.get("title") or f"Methods — {bundle.get('analysis_id')}"),
                "auto_drafted": True,
                "drafting_rule": METHOD_DRAFTING_RULE,
                "draft_source": "bundle:methods.json" if recorded else "derived_from:executions.json",
                "draft_markdown": _shorten(str(recorded.get("draft_markdown") or draft), _MAX_DRAFT_CHARS),
                "execution_count": len(executions),
                "input_sha256s": [e.get("input_sha256") for e in executions if e.get("input_sha256")],
                "result_sha256s": [e.get("result_sha256") for e in executions if e.get("result_sha256")],
                "engines": sorted({str(e.get("engine")) for e in executions if e.get("engine")}),
                "timeouts": [e.get("timeout_sec") for e in executions if e.get("timeout_sec") is not None],
                "bundle_analysis_id": bundle.get("analysis_id"),
                "source": source_path,
                "created_utc": created,
            },
        )
        stats["methods"] += 1
    else:
        stats["skipped"].append("method: no executions and no recorded methods — nothing to derive")

    # --- executions -----------------------------------------------------
    execution_ids: List[str] = []
    for index, execution in enumerate(executions):
        raw_kind = execution.get("kind")
        try:
            kind = resolve_node_kind(raw_kind) if raw_kind else _EXECUTION_KIND_DEFAULT
        except GraphIntegrityError:
            kind = _EXECUTION_KIND_DEFAULT
            stats["skipped"].append(f"execution[{index}]: unknown kind {raw_kind!r} → default")
        node_id = f"run:{prefix}:{index:02d}"
        target_claim = claim_ids[0] if claim_ids else None
        label_bits = [str(execution.get("analysis_id") or f"run {index}")]
        if execution.get("engine"):
            label_bits.append(str(execution["engine"]))
        graph.add_node(
            node_id, kind, " · ".join(label_bits)[:120],
            {
                # SIMULATION 은 sequence 를 필수로 요구하지 않지만(실행 레코드에는 없으므로)
                # 'sequence' 대신 실행 문맥을 넣고, 필수 스키마는 kind 별로 완화한다.
                "statement": str(execution.get("analysis_id") or f"run {index}"),
                "status": execution.get("status"),
                "engine": execution.get("engine"),
                "exit_code": execution.get("exit_code"),
                "timeout_sec": execution.get("timeout_sec"),
                "duration_s": execution.get("duration_s"),
                "code_sha256": execution.get("code_sha256"),
                "input_sha256": execution.get("input_sha256"),
                "result_sha256": execution.get("result_sha256"),
                "isolation": execution.get("isolation"),
                "bundle_analysis_id": bundle.get("analysis_id"),
                "source": source_path,
                "created_utc": created,
            },
        )
        execution_ids.append(node_id)
        stats["executions"] += 1

        if method_id in graph:
            graph.add_edge(node_id, method_id, RelationKind.METHOD_APPLIED)
        if target_claim and execution.get("status") == "success":
            graph.add_edge(
                node_id, target_claim, RelationKind.REPRODUCES,
                properties={"result_sha256": execution.get("result_sha256")},
            )
            stats["reproduces"] += 1

    # --- sweeps ---------------------------------------------------------
    for index, sweep in enumerate(sweeps):
        node_id = f"sweep:{prefix}:{index:02d}"
        graph.add_node(
            node_id, NodeKind.SWEEP,
            _shorten(str(sweep.get("parameter") or sweep.get("id") or f"sweep {index}"), 120),
            {
                "parameter": str(sweep.get("parameter") or "unspecified"),
                "grid": sweep.get("grid"),
                "points": len(execution_ids),
                "summary": sweep.get("summary"),
                "bundle_analysis_id": bundle.get("analysis_id"),
                "source": source_path,
                "created_utc": created,
            },
        )
        stats["sweeps"] += 1
        if method_id in graph:
            graph.add_edge(node_id, method_id, RelationKind.METHOD_APPLIED)
        for member in execution_ids:
            graph.add_edge(node_id, member, RelationKind.SWEPT_OVER)

    # --- references -----------------------------------------------------
    for index, reference in enumerate(references):
        node_id = f"reference:{prefix}:{index:02d}"
        graph.add_node(
            node_id, NodeKind.REFERENCE,
            _shorten(str(reference.get("citation") or reference.get("id") or f"ref {index}"), 120),
            {
                "citation": str(reference.get("citation") or reference.get("id") or "unspecified"),
                "verdict": str(reference.get("verdict") or "UNVERIFIED"),
                "checked_at": reference.get("checked_at"),
                "bundle_analysis_id": bundle.get("analysis_id"),
                "source": source_path,
            },
        )
        stats["references"] += 1
        for claim_id in claim_ids:
            graph.add_edge(claim_id, node_id, RelationKind.CHECKED_AGAINST)

    # --- bundle 자체를 CoC 증거 블록으로 앵커 --------------------------
    bundle_hash = bundle.get("bundle_hash")
    if bundle_hash:
        ev_id = f"evidence:{prefix}"
        graph.add_node(
            ev_id, NodeKind.EVIDENCE, str(bundle.get("analysis_id") or prefix),
            {
                "evidence_id": str(bundle.get("analysis_id") or prefix),
                "sha256_hash": str(bundle_hash),
                "manifest_anchored": False,  # MANIFELF 동결은 agy 책임(결정 4)
                "path": source_path,
                "format": bundle.get("format"),
                "created_utc": created,
                "source": source_path,
            },
        )
        for node_id in claim_ids + execution_ids + ([method_id] if method_id in graph else []):
            graph.add_edge(node_id, ev_id, RelationKind.ANCHORED_IN)

    return stats


def _shorten(text: str, limit: int) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit] + "…"
