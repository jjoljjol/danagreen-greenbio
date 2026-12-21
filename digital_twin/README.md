# digital_twin — 바이오리액터·배양육 디지털 트윈 (공개 범위)

이 디렉터리에는 CPU 모델 라이브러리, 입력 스펙, 결과 요약, CPU 기준 결과만 둔다. GPU HIP 커널·GPU 엔진·GPU 러너·빌드 스크립트는 지재권 사유로 비공개다.

## 포함 범위

- `libs/`: CPU 바이오리액터 디지털 트윈, 다중우주 브리지, 스케일업 스윕, 웻랩 주문, 세포 바이오제조, 배양육 시뮬레이터·검증, 배지 최적화, 시뮬레이션 러너 라이브러리
- `literature_300l/`: 문헌 기반 300L 공정 트윈의 입력·CPU 모델(`scripts/twin_300l.py`, `parameter_db.py`)·파라미터 DB·가정 등록부·검증/시나리오/민감도 결과 JSON
- `gpu_20261217/`: GPU 전환 실험의 입력 스펙, CPU 기준 결과, GPU 결과 요약 JSON
- `business_plan_gaps_20261217/`: 사업계획 보완 6개 기능의 입력·결과 요약, CPU 모델(`scripts/ph_extended_twin.py`, `scripts/surrogate_v1.py`)

## 공개 제외

HIP/ROCm 커널(`*.hip`), `gpu_template.py`, `gpu_twin_engine.py`, `gpu_300l_engine.py`, GPU 실행 러너, GPU 검증 스크립트, 바이너리 빌드 명령·내부 경로가 있는 원본 SUMMARY/GPU_BLOCKERS 문서. 전체 목록은 `PUBLIC_SCOPE.md` §3을 본다.

## CPU 확인

```bash
PYTHONPATH=digital_twin/libs:digital_twin/literature_300l/scripts \
  python3 -c "import twin_300l, parameter_db, drylab_bioreactor_digital_twin; print('ok')"
```

결과 해석은 `ASSUMPTIONS.md`, `VERIFICATION.md`, `docs/`를 본다. 웻랩 실측은 포함하지 않는다.
