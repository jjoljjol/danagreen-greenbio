# 300L 문헌 기반 배양 공정 디지털 트윈

## 공개 내용

- `scripts/twin_300l.py`: 11-state ODE·기하·pH/CO2/열/전단 방정식 CPU 모델
- `scripts/parameter_db.py`: 파라미터 DB 생성·조회 코드
- `inputs/`: 300L·배지·스케일업·사업계획 시나리오 입력 JSON
- `results/`: 파라미터 DB(92개), 가정 등록부(39개), 시나리오·민감도·검증 결과, CPU 기준 결과(`cpu_reference/`), GPU 스윕·가정 확장·테스트 기록 JSON

## 공개 제외

- HIP 커널: `hip_300l_kernels.hip`, `hip_ode_kernels.hip`
- GPU 엔진·템플릿·러너: `gpu_300l_engine.py`, `gpu_template.py`, `gpu_twin_engine.py`, `run_300l_scenarios.py`, `extend_assumption_sensitivity.py`, `validate_300l.py`
- GPU 실행 재개 state, `bin/*.so`, 원본 SUMMARY의 빌드 명령

GPU 핵심 구현은 지재권 사유로 비공개다. 공개 저장소에는 GPU 실행 결과 JSON과 CPU 모델만 둔다.

## 결과 요약(원본 기록)

- 파라미터 92개, 가정 39개, 문헌 근거 비율 0.435
- 기준선 최종 세포밀도 약 26.63M cells/mL, MC P5/P50/P95 = 2.50M / 8.40M / 25.76M cells/mL
- CPU vs GPU 동치: 시나리오 상대오차 1.89e-15, MC 상대오차 9.26e-14, 50L vs 300L 상대오차 3.59e-5 (모두 PASS)
- 원본 자동 테스트 19/19 PASS, C1–C6 6/6 PASS. 단 GPU `.so`·state 파일이 없어 클린 클론에서 GPU 테스트 3건은 재실행할 수 없다(원본 `results/test_report.json` 참조)

## CPU 확인

```bash
PYTHONPATH=digital_twin/libs:digital_twin/literature_300l/scripts \
  python3 -c "import twin_300l, parameter_db; print('ok')"
```
