# assistant — AI 연구 도우미 공개 모듈

## 공개 범위

`assistant/modules/`의 CPU 모듈만 공개한다.

- `agent_cli.py`: 실행 중인 에이전트 감지·override
- `ai_m_ledger.py`: append-only AI-M 판정 원장과 체인 검증
- `agentic_reasoning.py`: 후보 유전자·근거 추론 helper

## 공개 제외

`assistant/dashboard/` 전체(내부 Mission Control 대시보드, 내부 작업공간·증거 경로와 운영 화면). 내부 정보 포함으로 공개하지 않는다.

## 확인

`tests/test_smoke.py`가 AI-M 원장 체인과 에이전트 CLI override를 CPU로 검증한다.
