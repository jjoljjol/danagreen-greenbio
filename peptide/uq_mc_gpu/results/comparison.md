# UQ Monte Carlo GPU conversion — CPU/GPU comparison

## Workload

- E2E MC UQ: 4 candidates x N=10,000 samples; each sample runs the QSP RK4 ODE (480 steps).
- CPU baseline: original `drylab_e2e_mc_uq.sample_inputs` + `run_e2e_mc_uq_pipeline._solve_*_fast`.
- GPU: vectorized sampler + RK4 ODE, 2,500-sample chunks, per-chunk seed.

## Distribution-level tolerances

- n exact; mean rel <= 0.01; sd rel <= 0.1; quantile rel <= 0.02; CI90 rel <= 0.02.
- KD bands: mean rel <= 0.05; sd rel <= 0.1; quantile/CI90 rel <= 0.05.
- Same-sample ODE parity max abs diff <= 1e-06.
- Distribution checks use raw arrays (unrounded); rounded 4-decimal bands are kept in JSON for reference.

## Per-candidate results (raw arrays)

| candidate | metric | CPU mean | GPU mean | mean rel | CPU sd | GPU sd | sd rel | CI90 CPU | CI90 GPU | gates CPU/GPU | PASS |
|---|---|---:|---:|---:|---:|---:|---:|---|---|---|---|
| BKN-VIAGA-V1 | peak_icp_map | 0.792839 | 0.79322 | 0.0004804 | 0.0139294 | 0.0131303 | 0.05737 | [0.7689, 0.8033] | [0.7705, 0.8033] | {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} / {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} | True |
| BKN-VIAGA-C8 | peak_icp_map | 0.804348 | 0.80434 | 9.822e-06 | 0.00120008 | 0.00122524 | 0.02053 | [0.8023, 0.8054] | [0.8022, 0.8054] | {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} / {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} | True |
| BKN-IGF-M | hypertrophy_fold | 209.554 | 209.575 | 0.0001008 | 3.14777 | 3.12521 | 0.007166 | [203.97, 214.02] | [204.01, 214.1] | {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} / {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} | True |
| BKN-FGF-M | hypertrophy_fold | 210.733 | 210.799 | 0.0003144 | 2.82054 | 2.81248 | 0.002859 | [205.61, 214.8] | [205.7, 214.84] | {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} / {'M1_reproducibility': True, 'M2_convergence': True, 'M3_monotonicity': True, 'M4_phys_range': True} | True |

## Checks

- Distribution-level comparison PASS: True
- CPU baseline reproduces existing `EXP-E2E-MC-UQ-01`: True
- Same-sample ODE parity PASS: True
- Resume determinism (partial + resume vs fresh): PASS=True (digest_equal=True, arrays_exact_equal=True)
- Thermal guard synthetic state-machine test: PASS=True
- Overall all_PASS: True

## Performance / memory / thermal

- CPU compute: 68.448482 s; GPU compute: 4.723846 s; compute speedup: 14.49x
- CPU wall: 194.529582 s; GPU wall: 6.825159 s; wall speedup: 28.502x
- CPU RSS peak: 542.59 MB; GPU RSS peak: 1098.97 MB; GPU peak allocation: 1.053 MB
- cpu thermal: peak Tctl=88.125C, peak GPU edge=51.0C, pause=80, resume=79, abort=False
- gpu thermal: peak Tctl=81.0C, peak GPU edge=56.0C, pause=2, resume=2, abort=False

## Small-N limitation (N=100 probe)

- CPU compute: 0.69248 s; GPU compute: 2.210062 s; speedup: 0.313x; GPU slower: True
- For tiny N, Python/torch kernel-launch overhead dominates; GPU benefit is small or negative.

## Notes

- CPU/GPU RNG streams are independent; distribution-level tolerances absorb Monte Carlo noise.
- Same-sample ODE parity isolates the ODE implementation from RNG differences.
- GPU compute includes sampling + ODE per chunk; CPU compute includes sampling once + ODE chunks.
- Existing code/evidence were not modified; all outputs are under this experiment directory.
