# 펩타이드 분자 거리·결합에너지·친화도 GPU 검증 — 결과 요약

GPU 핵심 구현은 지재권 사유로 비공개다. 이 문서에는 결과 요약만 둔다. GPU 엔진·워커·통합 스크립트(`scripts/`, `engine_integration/`), 시험 코드, 원본 상세 SUMMARY는 저장소에 없다.

## 원본 기록 요약

- 검증 결과: **3/3 PASS (G1, G2, G3)**
- 전수 17항목 분류: 가능(GPU-native) 7 / 불가능(하드웨어 한계) 3 / 불가능하지만 대체 가능 7
- **G1** (분자 거리 + LJ+Coulomb 에너지):
  - 3KFD TβRII 1033 atoms × YYVGR 63 atoms = 65,079 pairs
  - CPU 대비 최대 절대차: LJ(no cutoff) 1.68e-7, LJ(cutoff 8Å) 3.38e-7, LJ+Coulomb(cutoff 8Å) 3.25e-7 kcal/mol
  - 극단 clash 포즈 상대오차 2.55e-16
  - 속도: 65k pairs 단건 CPU 0.001510 s vs GPU fp32 0.000760 s(1.99×), fp64 0.000443 s(3.41×)
- **G2** (접촉/충돌 친화도 + 2단계 gate/refine):
  - 실입력 CPU vs GPU 완전 일치: delta_g -5.7, contacts 19, clashes 0
  - 2000 synthetic poses: survivor 326, 상위 64 refine. CPU 1코어 패리티 25 poses에서 gate mismatch 0, refine 최대 절대차 3.95e-7 kcal/mol
  - best pose #963: heuristic -5.7, exact -38.957218 kcal/mol
- **G3**: 하드웨어 실측(gfx1150, 20 CU, device memory 81,920 MB, FP32 2.108 TFLOPS, D2D 207.35 GB/s)과 인벤토리 분류

## 한계와 미확인

- G1/G2 실입력 포즈는 도킹 포즈가 아닌 box-centered 결정론적 검증 포즈이며, 2000 poses는 합성 스케일 시험이다.
- G1은 단순화 LJ+Coulomb 모델이며 전체 force field/MM-GBSA/FEP가 아니다. G2 affinity는 물리적 ΔG가 아닌 경량 접촉/충돌 프록시다.
- 원본 경로에 `results/g1~g3` 결과 JSON이 없어 공개 저장소에 포함하지 못했다(미확인). 위 수치는 원본 SUMMARY 기록이다.
- CPU 대안: `peptide/libs/drylab_biophysics.py`, `drylab_docking.py`, `drylab_peptide.py`의 CPU 계산을 사용할 수 있다.
