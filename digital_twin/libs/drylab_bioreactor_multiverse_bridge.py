# ponytail:
# Module: drylab_bioreactor_multiverse_bridge
# Purpose: High-Performance Python ↔ Mojo Bridge for Bioreactor Multiverse & Monte Carlo Sweeps
# Status: v1.0 — 2026-09-18
# Integrates Mojo 1.0 SIMD bare-metal core with DryLab Bioreactor Digital Twin

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

__all__ = [
    "is_mojo_bioreactor_available",
    "run_bioreactor_multiverse_mojo",
    "run_bioreactor_multiverse_python",
    "run_bioreactor_multiverse",
    "benchmark_mojo_vs_python",
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MOJO_SCRIPT_PATH = PROJECT_ROOT / "shared-services" / "libs" / "drylab_bioreactor_multiverse.mojo"


def _find_mojo_bin() -> Optional[str]:
    """Mojo 실행 파일 경로 탐색."""
    env_bin = os.environ.get("MOJO_BIN", "")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    local_bin = Path.home() / ".local/bin/mojo"
    if local_bin.exists():
        return str(local_bin)
    return shutil.which("mojo")


def is_mojo_bioreactor_available() -> bool:
    """Mojo 바이너리와 커널 스크립트가 가용한지 확인."""
    return bool(_find_mojo_bin() and MOJO_SCRIPT_PATH.exists())


def run_bioreactor_multiverse_mojo(sweep_count: int = 10000) -> Dict[str, Any]:
    """Mojo 1.0 고성능 커널을 직접 호출하여 대규모 멀티버스 파라미터 스윕 실행."""
    mojo_bin = _find_mojo_bin()
    if not mojo_bin or not MOJO_SCRIPT_PATH.exists():
        raise RuntimeError("Mojo 바이너리 또는 drylab_bioreactor_multiverse.mojo 커널을 찾을 수 없습니다.")

    t0 = time.perf_counter()
    proc = subprocess.run(
        [mojo_bin, str(MOJO_SCRIPT_PATH)],
        capture_output=True,
        text=True,
        check=True,
    )
    t1 = time.perf_counter()

    stdout = proc.stdout
    # JSON_OUTPUT 파싱
    parsed_json: Dict[str, Any] = {}
    if "--- JSON_OUTPUT ---" in stdout:
        json_part = stdout.split("--- JSON_OUTPUT ---")[-1].strip()
        try:
            parsed_json = json.loads(json_part)
        except Exception:
            parsed_json = {}

    return {
        "engine": "MOJO_1.0_SIMD",
        "sweep_count": sweep_count,
        "wall_time_seconds": round(t1 - t0, 4),
        "kernel_time_seconds": parsed_json.get("elapsed_seconds", round(t1 - t0, 4)),
        "simulations_per_second": parsed_json.get("simulations_per_second", 0),
        "single_trajectory_us": parsed_json.get("single_trajectory_us", 0.0),
        "optimal_hits": parsed_json.get("optimal_hits", 0),
        "optimal_ratio_pct": round((parsed_json.get("optimal_hits", 0) / max(1, sweep_count)) * 100.0, 2),
        "raw_stdout": stdout.strip(),
    }


def run_bioreactor_multiverse_python(sweep_count: int = 1000) -> Dict[str, Any]:
    """순수 파이썬 폴백/비교용 멀티버스 시뮬레이션."""
    t0 = time.perf_counter()
    optimal_hits = 0
    total_biomass = 0.0

    steps = int(120.0 / 0.2) # 600 steps
    dt = 0.2

    for i in range(sweep_count):
        kla = 10.0 + (float(i % 100) / 10.0)
        d_rate = 0.03 + (float((i * 7) % 50) / 1000.0)
        x_cap = 3.0e7 + (float((i * 13) % 40) * 1.0e6)

        x = 5.0e5
        s = 6.0
        do_c = 0.20
        l = 0.1

        for _ in range(steps):
            term_s = s / (0.50 + s)
            term_o = do_c / (0.05 + do_c)
            term_l = 1.0 / (1.0 + (l / 3.50) ** 2.0)
            confl = x / x_cap
            inhib = max(0.05, 1.0 - confl * confl)
            mu = 0.038 * term_s * term_o * term_l * inhib

            dx = (mu - 0.0015) * x
            qs = mu / 2.5e8
            ds = -qs * x + d_rate * (40.0 - s)
            ddo = kla * (0.22 - do_c) - (7.2e-12 * x * 1000.0)
            dl = qs * 1.25 * x - d_rate * l

            x += dx * dt
            s = max(0.05, s + ds * dt)
            do_c = max(0.005, do_c + ddo * dt)
            l += dl * dt

        total_biomass += x
        if x >= 1.2e7:
            optimal_hits += 1

    t1 = time.perf_counter()
    elapsed = max(1e-6, t1 - t0)

    return {
        "engine": "PYTHON_FALLBACK",
        "sweep_count": sweep_count,
        "wall_time_seconds": round(elapsed, 4),
        "kernel_time_seconds": round(elapsed, 4),
        "simulations_per_second": int(sweep_count / elapsed),
        "single_trajectory_us": round((elapsed / sweep_count) * 1.0e6, 2),
        "optimal_hits": optimal_hits,
        "optimal_ratio_pct": round((optimal_hits / max(1, sweep_count)) * 100.0, 2),
    }


def run_bioreactor_multiverse(
    sweep_count: int = 10000,
    prefer_mojo: bool = True,
) -> Dict[str, Any]:
    """가용 환경에 따라 Mojo 또는 Python 멀티버스 엔진 자동 선택 실행."""
    if prefer_mojo and is_mojo_bioreactor_available():
        return run_bioreactor_multiverse_mojo(sweep_count=sweep_count)
    return run_bioreactor_multiverse_python(sweep_count=min(sweep_count, 2000))


def benchmark_mojo_vs_python(sweep_count: int = 1000) -> Dict[str, Any]:
    """Mojo vs Python 멀티버스 시뮬레이션 처리 속도 정밀 비교 벤치마크."""
    py_res = run_bioreactor_multiverse_python(sweep_count=sweep_count)
    if is_mojo_bioreactor_available():
        mojo_res = run_bioreactor_multiverse_mojo(sweep_count=sweep_count)
        # 단위 시뮬레이션 처리율(throughput: simulations/second) 기준 정규화 가속 배율
        py_rate = max(1.0, float(py_res["simulations_per_second"]))
        mojo_rate = max(1.0, float(mojo_res["simulations_per_second"]))
        speedup = round(mojo_rate / py_rate, 1)
        return {
            "comparison": "Mojo vs Python",
            "sweep_count": sweep_count,
            "python": py_res,
            "mojo": mojo_res,
            "speedup_factor": speedup,
        }
    return {
        "comparison": "Python Only (Mojo unavailable)",
        "python": py_res,
        "speedup_factor": 1.0,
    }


if __name__ == "__main__":
    print("Mojo available:", is_mojo_bioreactor_available())
    res = run_bioreactor_multiverse(sweep_count=10000)
    print("Engine:", res["engine"])
    print("Wall time:", res["wall_time_seconds"], "s")
    print("Throughput:", res["simulations_per_second"], "sims/s")
