# 가상세포 모델/perturbation 후보 분리 게이트 (Rust, CPU)

GPU 없이 CPU 1코어에서 실행되는 경량 결정론적 후보 분리 게이트다. Rust 표준 라이브러리만 사용하며 외부 crate는 없다.

## 동작

- 입력:
  - `inputs/candidates.json`: 약물 perturbation 94개 + CRISPR 타깃 유전자 300개 = 후보 394개
  - `inputs/models.json`: 모델 후보 9개와 라이선스 근거
  - `inputs/rules.json`: 공개 허용 라이선스·제한 패턴·수치 경계·`top_k` 규칙
- 출력(`--out-dir`): `gate_result.json`(후보·모델별 결정, 공개/비공개/제외 목록, 제외 사유, 입력·출력 SHA-256), `SUMMARY.md`, `state.json`(CPU 친화도, RSS, Tctl, 소요시간, 해시), 필요 시 로그
- 정책: 라이선스 제한·미상 모델은 **개인 연구 허용, 공개 제외(fail-closed)**. 상류 모델 제한은 하류 모델로 전파한다. 공개 가능 후보는 데이터 라이선스 의무(attribution/share_alike)를 기록한다.

## 실제 입력 실행 결과(공개 입력 기준)

- 모델 9개: 공개 가능 1개(`cellgemma-e4b`), 비공개 연구 전용 8개, 연구 불가 제외 0개
- 후보 394개: 선택 80개 = 공개 30개(약물) + 비공개 50개(유전자), 제외 314개(사유 기록)
- 결정성: 동일 입력 2회 실행 결과 바이트 동일
- 자동 검증: **27/27 PASS** (`results/verification.json`)
- 실행 시간: 약 8 ms, peak RSS 약 10.7 MB (1코어 고정)

## 재현 명령

```bash
cd virtual_cell/candidate_gate
cd rust_gate && cargo test --offline && cargo build --release --offline && cd ..
taskset -c 0 rust_gate/target/release/candidate-gate \
  --candidates inputs/candidates.json \
  --rules inputs/rules.json \
  --models inputs/models.json \
  --out-dir /tmp/candidate_gate_out
python3 scripts/test_gate.py
```

`scripts/test_gate.py`는 `results/verification.json`을 갱신하고 `results/tests/`에 임시 산출물을 만든다. `results/real_run1`, `results/real_run2`는 공개 입력 기준 실행 결과다. `scripts/export_inputs.py`는 원본 워크스페이스 데이터가 있어야 실행되는 입력 생성 참조 코드다.

## 한계

- 라이선스는 모델 저장소의 로컬 README/MANIFEST 근거만 사용했다. 원격 최신 약관·법무 검토를 대신하지 않는다.
- 수치 경계와 `top_k`는 투명한 정책 예시이며 생물학적 효능 예측이 아니다.
- 이 게이트는 후보 메타데이터·라이선스 규칙만 평가하며 virtual_cell 모델 추론을 새로 실행하지 않는다.
- VCC 유전자 후보는 내부 모델 라이선스 미상으로 공개 불가·개인 연구용으로 분류했다.
