"""ode_picker.py — ODE 카드 2단계 뽑기 (결정적 필터 + AI 선택 메뉴).

Stage 1 (코드, 결정적): 태그 → needs → disqualifiers → 출력매칭 순으로
  20개든 100개든 2~3개로 축소. LLM 판단 없음.
Stage 2 (AI): 축소된 메뉴 중에서만 선택. 선택지는 항상 2~3개.
검증: 뽑은 카드의 produces가 질문의 desired_outputs와 안 맞으면 거부.
이유 기록: 뽑은 이유를 AI-M-LEDGER에 남기기 위한 reason 엔트리 생성.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CARDS_PATH = REPO_ROOT / "evidence" / "ODE-CARDS.json"

MAX_MENU = 3


def load_cards(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = Path(path) if path is not None else DEFAULT_CARDS_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    return list(data.get("cards", []))


def stage1_filter(
    cards: List[Dict[str, Any]],
    question_tags: List[str] | None = None,
    desired_outputs: List[str] | None = None,
    missing_params: List[str] | None = None,
    allow_acquisition: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """결정적 1단계 필터. (kept, dropped_with_reasons) 반환.
    
    allow_acquisition=True인 경우, 미보유 분석 과제 발견 시 AI 카드 획득 엔진을
    호출하여 필요한 카드를 자율 합성 및 획득한 후 메뉴에 편입한다.
    """
    qtags = {t.strip() for t in (question_tags or []) if t.strip()}
    douts = {o.strip() for o in (desired_outputs or []) if o.strip()}
    missing = {m.strip() for m in (missing_params or []) if m.strip()}
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    for card in cards:
        pick = card.get("pick", {}) or {}
        ctags = set(pick.get("tags", []) or [])
        needs = set(pick.get("needs", []) or [])
        produces = set(pick.get("produces", []) or [])
        # 1) 태그: 질문 태그가 있으면 교집합 필수
        if qtags and not (ctags & qtags):
            dropped.append({"ode_id": card.get("ode_id"), "reason": f"tag mismatch (card {sorted(ctags)} vs Q {sorted(qtags)})"})
            continue
        # 2) needs: 결측 파라미터가 needs에 있으면 탈락 (NULL 카드는 이 조건에서 빠짐)
        # needs 표기는 'kd_nm(+basis)'처럼 주석 포함이므로 부분일치로 판정
        hit = {m for m in missing if any(m in n or n in m for n in needs)}
        if hit:
            dropped.append({"ode_id": card.get("ode_id"), "reason": f"missing params {sorted(hit)} (NULL → 탈락)"})
            continue
        # 3) 출력매칭: 원하는 출력이 있으면 produces 교집합 필수
        if douts and not (produces & douts):
            dropped.append({"ode_id": card.get("ode_id"), "reason": f"output mismatch (card {sorted(produces)} vs want {sorted(douts)})"})
            continue
        kept.append(card)

    # 미보유 시 자율 카드 획득: 등록된 executor가 있을 때만 카드가 생긴다.
    # 미구현 과제는 카드를 합성하지 않고 이유를 남긴다 (fail-closed).
    if not kept and allow_acquisition and douts:
        try:
            from .card_acquisition import (
                CardSynthesisError,
                acquire_and_register_card,
                diagnose_gap,
                synthesize_card_spec,
            )
            has_gap, gap_reason = diagnose_gap(
                cards, desired_outputs=list(douts), question_tags=list(qtags))
            if has_gap:
                try:
                    synth_card = synthesize_card_spec(
                        desired_outputs=list(douts), question_tags=list(qtags))
                except CardSynthesisError as exc:
                    dropped.append({
                        "ode_id": "CARD-ACQUISITION-UNAVAILABLE",
                        "reason": str(exc),
                    })
                else:
                    ok, note, acquired = acquire_and_register_card(
                        synth_card, in_memory_cards=cards)
                    if ok:
                        kept.append(acquired)
                    else:
                        dropped.append({
                            "ode_id": synth_card.get("ode_id", "CARD-ACQUISITION-REJECTED"),
                            "reason": note,
                        })
            else:
                dropped.append({
                    "ode_id": "CARD-ACQUISITION-SKIPPED",
                    "reason": gap_reason,
                })
        except Exception as exc:
            dropped.append({"ode_id": "CARD-ACQUISITION-FAILED", "reason": str(exc)})

    return kept[:MAX_MENU], dropped


def build_ai_menu(shortlist: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Stage 2용 LLM 메뉴: 2~3개로 축소된 선택지만 전달."""
    menu = []
    for card in shortlist[:MAX_MENU]:
        pick = card.get("pick", {}) or {}
        menu.append({
            "ode_id": card.get("ode_id"),
            "tags": pick.get("tags", []),
            "produces": pick.get("produces", []),
            "needs": pick.get("needs", []),
            "forbidden_use": pick.get("forbidden_use", []),
            "origin": card.get("origin"),
        })
    return menu


def verify_pick(card: Dict[str, Any], desired_outputs: List[str]) -> Tuple[bool, str]:
    """뽑은 카드의 produces가 질문 출력과 맞는지 검증. 안 맞으면 거부."""
    douts = {o.strip() for o in desired_outputs if o.strip()}
    if not douts:
        return True, "no desired outputs → pass"
    produces = set((card.get("pick", {}) or {}).get("produces", []) or [])
    if produces & douts:
        return True, f"output match {sorted(produces & douts)}"
    return False, f"output mismatch: card produces {sorted(produces)} vs want {sorted(douts)} → 다시 뽑기"


def ledger_reason(question: str, card_id: str, stage1_dropped: List[Dict[str, Any]], verify_note: str) -> Dict[str, Any]:
    return {
        "question": question,
        "picked": card_id,
        "stage1_dropped": stage1_dropped,
        "verify": verify_note,
    }
