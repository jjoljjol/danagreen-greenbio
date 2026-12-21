# GRN sweep GPU conversion — CPU/GPU comparison

## Workloads

| workload | profiles | edges | CPU compute sec | GPU compute sec | compute speedup | CPU wall sec | GPU wall sec | exact match | max abs diff | CPU RSS MB | GPU RSS MB | GPU peak MB | GPU slower? |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| full_edge | 64 | 14807 | 6.938745 | 0.004565 | 1519.988x | 15.517299 | 3.161419 | True | 0.0 | 798.11 | 1011.53 | 14.292 | False |
| gate_target | 64 | 69 | 1.268938 | 0.003176 | 399.54x | 9.443004 | 2.224504 | True | 0.0 | 783.94 | 1004.2 | 5.08 | False |

## Checks

- CPU/GPU exact parity (integer milliweights, edge order, directions, profiles): full_edge=True, gate_target=True
- Resume determinism (partial + resume vs fresh): PASS=True (digest_equal=True, weights_exact_equal=True)
- Gate filter reuse: PASS=True (selected=50, public=0, private_only=50, rejected=250, gate_target_edges=69)
- Thermal guard synthetic state-machine test: PASS=True
- Overall all_PASS: True

## Thermal guard (live runs)

- full_edge cpu: peak Tctl=95.0C, peak GPU edge=51.0C, events=7 (pause=4, resume=3, abort=False)
- full_edge gpu: peak Tctl=86.125C, peak GPU edge=54.0C, events=2 (pause=1, resume=1, abort=False)
- gate_target cpu: peak Tctl=85.0C, peak GPU edge=51.0C, events=5 (pause=3, resume=2, abort=False)
- gate_target gpu: peak Tctl=85.0C, peak GPU edge=52.0C, events=2 (pause=1, resume=1, abort=False)

## Reference dose-sweep baseline (read-only)

- Existing VCC2025 co-expression damping sweep has 7 dose levels + 2 anchors; MAE minimum point `coexpr_dose060` (post mass 0.600, MAE 0.077952), published hops=0 MAE 0.086246, coexpr@0.5 MAE 0.315230.
- This turn did not rerun the VCC2025 dose sweep; it used the existing result as baseline context and implemented the new GRN target/edge sweep on the real OmniPath snapshot + context_A profiles.

## Notes

- `gate_target` is small (69 edges) and is reported honestly even if GPU is slower than CPU; in this run both workloads were faster on GPU, so no GPU-slower interval was observed.
- Compute time excludes warmup and thermal pauses; wall time includes them. CPU baseline calls the original Python `GRNInferenceDomain.infer_dynamic_grn` with dict input; GPU path is vectorized, so the speedup includes both device and vectorization effects.
- Exact parity uses integer milliweights (`round(weight*1000)`) to avoid float representation noise.
- Existing code/results were not modified; all outputs are under this experiment directory.
