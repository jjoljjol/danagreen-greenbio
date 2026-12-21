# 동적 앙상블 나노펩타이드 — 공개 설정 예시

GPU·외부 MD/도킹 도구를 호출하는 동적 앙상블 구현은 지재권 사유로 비공개다. 이 폴더에는 설정 입출력 예시만 둔다.

- `configs/dynamic_ensemble_peptide_screen.example.json`: top-N 후보 스크린 설정 예시
- `configs/dynamic_ensemble_peptide_audit_loop.example.json`: 감사 루프 설정 예시

## 공개 제외

`dynamic_ensemble_peptide.py`, `dynamic_ensemble_audit_loop.py`, `workers/worker_dynamic_ensemble_peptide.py`, 구현 상세 문서 `DYNAMIC-ENSEMBLE-PEPTIDE-*.md`.

## 원본 기록 요약

- 기능: top-N 나노펩타이드 후보를 도킹 포즈·짧은 MD·UV·안정성 앙상블로 평가하고, 재현 가능한 리포트를 생성
- GPU·외부 도구: Vina-GPU 2.1, GROMACS HIP, ThermoMPNN, OpenMM OpenCL 등(바이너리·가중치 미포함)
- 설정 필드: `mode`, `stage_dir`, `receptor_pdbqt`, `peptide_pose_pdbqt`, `pocket_center`, `box_size`, `seed_motif`, `top_n`, `replicates`, `start_poses`, `prod_ps`, `batch_ranks`, `candidate_id`

설정 파일의 상대경로는 예시이며 실제 입력 파일 경로로 바꿔 사용한다. 공개 저장소에서는 이 파이프라인을 실행할 수 없다.
