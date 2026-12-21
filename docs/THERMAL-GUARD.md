# 발열 가드 원칙

> GPU 공통 발열 가드 템플릿의 구현 코드는 지재권 사유로 비공개다. 이 문서는 운영 원칙과 원본 기록만 정리한다.

## 1. 원칙

- **온도 센서**: CPU Tctl과 GPU edge 온도를 함께 읽는다. 센서 값이 없거나 비정상이면 fail-closed로 중단한다.
- **임계값**: 80°C 이상에서 pause, 75°C 이하에서 resume, 95°C 이상이 **연속 2회** 관측될 때 abort한다. 1초 순간값으로 즉시 중단하지 않는다.
- **반응 지점**: 청크·epoch 경계에서 온도를 확인한다. 긴 단일 커널을 즉시 선점하지 않는다는 한계를 문서화한다.
- **1코어 상한**: Python과 컨테이너가 동시에 도는 작업은 같은 CPU 코어에 고정한다.
- **기록**: pause/resume 횟수, 최고 온도, abort 여부, 샘플 수, 잘못된 센서 샘플 수를 결과 JSON에 남긴다.
- **상태 저장·재개**: 청크 상태를 원자적으로 저장해 중단 후 이어서 실행한다.

## 2. 원본 실행 기록(요약)

- 300L GPU 시나리오·OAT·MC·2차 OAT·검증 단계 최고 Tctl 68.125°C, GPU edge 53°C, abort 0건.
- 가상세포 GPU: Tctl 최대 87.125°C, GPU edge 63°C, 80°C 가드 일시정지 발생, 95°C 중단 없음.
- 사업계획 보완: media_cost peak 70.25°C, CPS peak 86.875°C, abort 0건.
- 펩타이드 결합 G1/G2: Tctl peak 71.0–82.75°C, abort False.
- RNA-seq 표준 분석: 실제 샘플 정렬 peak Tctl 88.0–92.1°C, 80°C 가드 pause 6–34회. 원본 기록이며 공개 저장소에서 재실행하지 않는다.

## 3. 공개 범위

- 발열 가드 구현 코드(`gpu_template.py`, `thermal_supervisor.py` 등)는 공개하지 않는다.
- 원본 결과 JSON의 온도·pause·abort 기록은 결과 요약으로 남긴다.
- `reuse_existing` RNA-seq 설정은 `verification.skip=true`로 검증 없이 게이트·리포트만 검토할 수 있다.
