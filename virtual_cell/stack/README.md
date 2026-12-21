# in-silico 통합 운영 스택 — 공개 요약

`STACK_SUMMARY.md`는 후보 게이트 → 가상세포 → GRN 스윕 → UQ 4단계 통합 스택의 결과 요약이다.

- 공개: `STACK_SUMMARY.md`(원본 기준 4단계 smoke 4/4 PASS, 대형 워크로드 14.49–1,519.99× 가속, 라이선스 게이트로 공개/비공개 분리)
- 공개 제외: `scripts/run_stack_smoke.py`(GPU 통합 러너), `scripts/check_stack.py`, `results/*.json`·`smoke_report.*`(내부 경로·해시 상세 포함)

GPU 핵심 구현은 지재권 사유로 비공개다. 후보 게이트는 공개 저장소에서 CPU로 직접 실행할 수 있다.
