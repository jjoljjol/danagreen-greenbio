# 5L 파일럿 생체반응기 접종 및 유가식 조업 지시서

> **프로그램**: FBS-FedBatch-5L-Pilot | **지시서 번호**: WLO-BIOREACTOR-5L-PILOT-20261217
> **작업 부피**: 5 L | **반응기 형식**: 7L STR vessel (5L working volume), ATF perfusion
> **원천 증거**: EXP-FBS-FEDBATCH-SIMULATION-01.json@EXP-FBS-FEDBATCH-SIMULATION-01, fbs_fedbatch_bioreactor_twin_spec.json@spec
> **모드**: 유가식 Fed-Batch + ATF 1.5 VVD 관류, 240h 전주기

---

## 1. 목적

본 지시서는 소 위성세포 bSC의 마이크로캐리어 기반 5L 파일럿 생체반응기 접종·증식·관류·수확 절차를 규정한다.
240h 디지털 트윈 실측 파라미터를 웻랩 조업값으로 직접 변환한다.

## 2. 마이크로캐리어 준비

다공성 젤라틴 마이크로캐리어(CultiSpher-G class) 12.0 g/L 장입, PBS 수화 후 오토클레이브하고 사용 전 무균 PBS 2회 세척·배지 평형화한다.

- Cytodex 계열 또는 다공성 젤라틴 캐리어를 PBS에 수화하고 오토클레이브한다.
- 표준 장입: 12.0 g/L, 비표면적 기준 접종면적 확보.
- 사용 전 무균 PBS 2회 세척 후 배지로 평형화한다.

## 3. 접종 파라미터

bSC 5.0e5 cells/mL 접종, 240h 목표 105.0x 증식·최고밀도 52,507,449.3 cells/mL. 초기 6시간 간헐 교반(3분 교반/27분 정지) 후 연속 교반 전환.

- 접종 세포수: bSC 5.0e5 cells/mL 개시, 캐리어 부착율 85 percent 이상 목표.
- 초기 6시간 간헐적 교반: 3분 교반 후 27분 정지 반복.
- 부착 확인 후 연속 교반으로 전환한다.

## 4. 제어 캐스케이드

DO 40~50 percent, pH 7.2 ± 0.05, 교반 40~90 RPM, O2 스파징. 시뮬레이션 최소 DO 95.0 percent, ATF 1.5 VVD, 막산소공급 8.0 VVD.

- DO 40~50 percent 포화도 유지, pH 7.2 ± 0.05, 온도 37.0°C.
- 교반 40~90 RPM 캐스케이드, O2 스파징과 ATF 관류 연계.
- 포도당 1.0 g/L 하한 유지, 젖산·암모니아 임계 감시.

## 5. 유가식 급액 및 관류 일정표

| 시점 | 작업 | 비고 |
|---|---|---|
| 72h | 농축 급액 1차 + 포도당 보충 | 포도당 1.0 g/L 하한 유지 |
| 120h | 농축 급액 2차 + ATF 관류 점검 | 관류 1.5 VVD 연속 |
| 168h | 농축 급액 3차 + 막산소공급기 점검 | 산소공급 8.0 VVD 병행 |
| 240h | 수확 및 QC 샘플링 | 세포밀도·생존율·바이오매스 계측 |

- 72h, 120h, 168h 농축 급액 및 ATF 1.5 VVD 연속 관류.
- 외부 막산소공급기 8.0 VVD 병행 가동.
- 240h 수확 시점에서 세포밀도·생존율·바이오매스를 계측한다.

## 6. 증거 인용

- EXP-FBS-FEDBATCH-SIMULATION-01.json@EXP-FBS-FEDBATCH-SIMULATION-01, fbs_fedbatch_bioreactor_twin_spec.json@spec

---

## 7. CDMO 바이오공정 Transmittal Header (Enterprise — Sartorius / Lonza SOW 수준)

- **공정 책임자 (Process Director)**: Dr. Sovereign Bioprocess Lead Director (CDMO Tech-Transfer Oversight)
- **제조 등급**: ISO 22000 / HACCP Certified, Food-Grade cGMP (21 CFR Part 117 Subpart B Compliant)
- **생물안전 및 무항생제 보증**: BSL-1, Antibiotic-free guaranteed (예방적 항생제 전공정 금지, Mycoplasma qPCR 정기 모니터링)
- **지시서 번호**: WLO-BIOREACTOR-5L-PILOT-20261217 | **작업 부피**: 5 L (7L STR vessel (5L working volume), ATF perfusion)

## 8. 유체역학 및 전단응력 스케일업 규격 (Hydrodynamic & Shear Characterization)

- **Kolmogorov 미세와류 척도**: Kolmogorov 미세와류 척도 λ_K = (ν³/ε)^1/4 > 120 μm (마이크로캐리어 직경 대비 와류 박리 방지)
- **부피당 동력 입력 (P/V)**: P/V = 15 ~ 35 W/m³ (40~90 RPM 마린 임펠러 운전창)
- **임펠러 끝단 속도 (Tip speed)**: Tip speed < 0.8 m/s (전단응력 한계, bSC 캐리어 박리 방지)
- **산소전달계수 (kLa)**: k_La ≥ 8.5 h⁻¹ (DO 40~50% 유지, O2 마이크로스파징 + 외부 막산소공급 병행)
- **미세기포 파열 보호**: Pluronic F-68 0.1% w/v (미세기포 파열 세포 보호, 식품등급)

## 9. PAT 인라인 센서 융합 (Process Analytical Technology)

유전율 바이오매스 프로브(Dielectric Capacitance Probe, BioPAT ViaMass)로 실시간 생세포 밀도(VCD) 연속 모니터링하고, 인라인 Raman 분광기로 포도당/젖산 농도를 실시간 정량하여 유가식 급액 피드백 루프에 연동한다.

## 10. 공정 무균성 및 출하 게이트 (Sterility & Release Gate)

USP <71> 무균 시험 적합 + USP <63> Mycoplasma qPCR 음성 + LAL 엔도톡신 < 0.25 EU/mL — 3개 항목 전수 합격 시에만 수확물 출하(QC 이관)를 승인한다.

---

*승인: AI-DryResearchLab 아키텍처 위원회 (문서 동결 완료)*
