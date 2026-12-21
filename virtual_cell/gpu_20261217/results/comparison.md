# Virtual cell GPU conversion comparison

Overall PASS: **True**

## Model forward (real Tahoe/Census pair, 200 x 1995 genes)

- val_tokens: max_abs=9.537e-07, PASS=True
- val_out: max_abs=9.537e-07, PASS=True
- val_lora: max_abs=9.537e-07, PASS=True
- val_denoise: max_abs=1.073e-06, PASS=True
- wRDA loss CPU=0.83264165, GPU=0.83264166
- denoiser loss CPU=1.32664230, GPU=1.32664230
- compute sec CPU=1.1120, GPU=1.4068, speedup=0.790x

## Catfish CellFlow surrogate inference

- MSE train CPU=0.01351693, GPU=0.01351694; existing meta=0.01351693
- held-out toxic MSE CPU=4.477852, GPU=4.477853
- pred max_abs train=2.384e-06, held=7.153e-07
- median inference sec CPU=0.002517, GPU=0.005563, speedup=0.452x

## Catfish CellFlow training benchmark

- epochs=1000, final MSE CPU=0.01590004, GPU=0.01540353
- trained-pred max_abs (informational, not PASS gate)=7.898e-02
- training sec CPU=54.507, GPU=50.922, speedup=1.070x

- one-step gradient probe: grad max_abs_diff=4.768e-07 (6216 params), loss diff=0.000e+00, PASS=True

## Transcriptome cascade + NB sampling (context_A, 18,533 genes, 8 targets, 400 cells)

- ACTB: n_degs=5676/5676 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0006, sparsity_abs=0.00027, fano_abs=0.0024, mean_r=0.99597, CPU=0.286s/GPU=0.043s, PASS=True
- IGF1R: n_degs=5556/5556 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0007, sparsity_abs=0.00009, fano_abs=0.0006, mean_r=0.99587, CPU=0.274s/GPU=0.012s, PASS=True
- MYC: n_degs=5025/5025 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0021, sparsity_abs=0.00027, fano_abs=0.0001, mean_r=0.99603, CPU=0.268s/GPU=0.012s, PASS=True
- TP53: n_degs=2035/2035 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0004, sparsity_abs=0.00008, fano_abs=0.0000, mean_r=0.99615, CPU=0.277s/GPU=0.012s, PASS=True
- MKI67: n_degs=5900/5900 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0002, sparsity_abs=0.00018, fano_abs=0.0022, mean_r=0.99559, CPU=0.296s/GPU=0.013s, PASS=True
- EGFR: n_degs=1033/1033 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0010, sparsity_abs=0.00007, fano_abs=0.0013, mean_r=0.99641, CPU=0.267s/GPU=0.013s, PASS=True
- MTOR: n_degs=5924/5924 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0000, sparsity_abs=0.00011, fano_abs=0.0016, mean_r=0.99581, CPU=0.278s/GPU=0.012s, PASS=True
- AKT1: n_degs=5947/5947 deg_set=True, mean_max_abs=2.384e-07, disp_max_abs=0.000e+00, cells_sum_rel=0.0005, sparsity_abs=0.00010, fano_abs=0.0009, mean_r=0.99561, CPU=0.264s/GPU=0.012s, PASS=True
- total sec CPU=2.210, GPU=0.130, speedup=17.02x

## Resume / determinism

- model: PASS=True
- transcriptome: PASS=True
- flow_training: PASS=True, resumed_from_epoch=500
- thermal guard unit test PASS=True

## Environment / thermal

- cpu: device=None, cpu0_only=True, peak_Tctl=86.0C, peak_GPU_edge=54.0C, thermal_events=5/abort=False, RSS=1224.56MB, GPU_peak=0.0MB
- gpu: device=AMD Radeon 8060S Graphics, cpu0_only=True, peak_Tctl=81.25C, peak_GPU_edge=59.0C, thermal_events=2/abort=False, RSS=2064.28MB, GPU_peak=230.375MB
- cpu_flow: device=None, cpu0_only=True, peak_Tctl=86.0C, peak_GPU_edge=58.0C, thermal_events=38/abort=False, RSS=1224.56MB, GPU_peak=0.0MB
- gpu_flow: device=AMD Radeon 8060S Graphics, cpu0_only=True, peak_Tctl=83.875C, peak_GPU_edge=60.0C, thermal_events=32/abort=False, RSS=1461.06MB, GPU_peak=41.863MB
- cpu_transcriptome: device=None, cpu0_only=True, peak_Tctl=86.0C, peak_GPU_edge=58.0C, thermal_events=45/abort=False, RSS=1224.56MB, GPU_peak=0.0MB
- gpu_transcriptome: device=AMD Radeon 8060S Graphics, cpu0_only=True, peak_Tctl=87.125C, peak_GPU_edge=63.0C, thermal_events=26/abort=False, RSS=2788.08MB, GPU_peak=128.926MB

## Limitations

- CPU baseline for model/flow was executed with the same new runner protocol under the CPU venv; original existing CPU evidence (200x339) differs in gene count from the current real cache (200x1995 after QC), so current re-run is the comparable baseline. The existing catfish checkpoint MSE was reproduced exactly by the CPU path.
- Model parity compares an 8-cell full-gene validation slice for all layers plus full-dataset aggregate scalars; it does not save full 200x1995x32 tensors for every chunk.
- Transcriptome deterministic outputs are compared to 1e-4; Negative Binomial sample arrays use different CPU/GPU RNGs, so stochastic outputs are compared with distribution-level tolerances (cells_sum relative <= 2%, sparsity abs <= 0.005, Fano abs <= 0.05, per-gene sample-mean Pearson r >= 0.99 for 400 cells).
- Thermal guard was run live (Tctl crossed 80 C and live pauses/resumes were recorded) and its state machine was tested synthetically; no 95 C abort occurred.
- GNN prior (torch_geometric absent in ROCm venv) and diffusers reverse sampling were not included in this benchmark; LatentCellDenoiser forward was benchmarked directly.
- Flow training benchmark uses the real exported Geneformer-derived 7x7 decode prior and 1000 epochs (not the existing full 3000-epoch production retrain); one-step gradient parity is verified to 1e-4, while full training is compared by final MSE tolerance because Adam steps amplify floating-order differences.
- No raw data, checkpoint weights, or restricted-license model files are copied to public outputs; only derived metrics and inputs manifest are stored in this experiment directory.
