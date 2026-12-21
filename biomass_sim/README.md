# biomass_sim — 배양육 바이오매스 몬테카를로 결과 요약

## 공개 범위

- `results/biomass_sim_gpu_result.json`: 배양육 바이오매스 GPU 몬테카를로 실행의 결과 요약(입력 프로토콜, GPU 요약, CPU 비교, 열 기록)
- 공개 제외: `scripts/biomass_sim_gpu.py`(PyTorch GPU 배치 몬테카를로 구현, 지재권 사유), 내부 경로가 있는 원본 주석

원본 CPU 배양육 시뮬레이터 파일(`biomass_simulator.py`)은 원본 작업 공간에 없어 미확인이다. 이 저장소에서 GPU 시뮬레이션을 재실행할 수 없다.

## 결과 확인

```bash
python3 -c "import json; d=json.load(open('biomass_sim/results/biomass_sim_gpu_result.json')); print(d.get('gpu_summary', d.get('compare')))"
```

수치는 원본 실행 기록이며 웻랩 실측이 아니다.
