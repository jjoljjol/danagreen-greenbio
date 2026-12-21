# GRN 용량 스윕 — 공개 입력·결과 요약

GPU 스윕 구현은 지재권 사유로 비공개다. 이 폴더에는 입력 필터 규격과 비교 결과만 둔다.

- `inputs/sweep_filter.json`: GRN 스윕 필터 입력 규격
- `inputs/input_manifest.json`: 입력 설명(경로는 `data/...` 상대경로로 정리)
- `results/comparison.md`, `results/comparison.json`: CPU vs GPU 비교 결과 기록

## 공개 제외

`scripts/grn_sweep_gpu.py`, `scripts/build_inputs.py`, `scripts/compare_results.py`, 원본 README(내부 구현·경로), 대용량 `.npz` 입력·출력, OmniPath 원본 스냅샷.

## 재현 참고

OmniPath 공개 스냅샷과 세포 데이터를 각 라이선스에 따라 확보한 뒤 필터 규격을 적용한다. CPU 기준 GRN 추론 코드는 `virtual_cell/domains/grn_inference.py`에 있다.
