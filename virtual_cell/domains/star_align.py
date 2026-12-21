"""star_align.py — TOOL-STAR-ALIGN 실제 실행 어댑터 (외부 바이너리 호출).

ODE-CARDS의 STAR 카드는 execution: external (본 저장소 실행 아님)이다.
본 모듈이 그 "붙이기" 지점이다. 원칙은 카드의 fail_closed 그대로:

- 참조게놈 종 불일치 → 거부 (인간 인덱스로 메기 정렬 금지).
- 게놈 인덱스 없음 → 실행 불가.
- 바이너리 없음 → 실행 불가 (모의 정렬값 생성 금지 — INCONCLUSIVE로 반환).
- 매핑률 저조 → 후단에서 inconclusive (호출자가 판정, 임계값 인자).

성공 시 BAM + Log.final.out 파싱 결과 반환. 모든 경로는 결정적이며,
본 모듈은 정렬값을 발명하지 않는다 (바이너리 stdout 파싱만).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

STAR_CARD_ID = "TOOL-STAR-ALIGN"
REQUIRED_INDEX_FILES = ("Genome", "SA", "SAindex")


def find_star(binary: str = "STAR") -> Optional[str]:
    """STAR 바이너리 경로 또는 None (없으면 실행 불가)."""
    return shutil.which(binary)


def check_inputs(fastq: Sequence[str], genome_dir: str,
                 species: str, index_species: str) -> tuple[bool, str]:
    """실행 전 입력 검증. (ok, note) 반환."""
    fq = [str(f).strip() for f in (fastq or []) if str(f).strip()]
    if not fq:
        return False, "fastq 목록 비어 있음 → 실행 불가"
    missing = [f for f in fq if not Path(f).is_file()]
    if missing:
        return False, f"fastq 없음 {missing[:3]} → 실행 불가"
    gdir = Path(str(genome_dir or "").strip())
    if not gdir.is_dir():
        return False, f"genome_index 디렉터리 없음 ({genome_dir!r}) → 실행 불가"
    absent = [f for f in REQUIRED_INDEX_FILES if not (gdir / f).exists()]
    if absent:
        return False, f"게놈 인덱스 파일 없음 {absent} → 실행 불가"
    sp, isp = str(species or "").strip().lower(), str(index_species or "").strip().lower()
    if not sp or not isp:
        return False, "종(species/index_species) 미지정 → 실행 불가"
    if sp != isp:
        return False, f"참조게놈 종 불일치 (시료 {sp} vs 인덱스 {isp}) → 거부"
    return True, f"입력 OK (fastq {len(fq)}건, 인덱스 {gdir}, 종 {sp})"


def parse_log_final(text: str) -> Dict[str, Any]:
    """STAR Log.final.out 파싱. 키 없으면 None (발명 금지)."""
    out: Dict[str, Any] = {"uniquely_mapped_pct": None,
                           "multimapped_pct": None, "input_reads": None}
    for line in (text or "").splitlines():
        if "|" not in line:
            continue
        k, _, v = line.partition("|")
        k, v = k.strip(), v.strip().rstrip("%")
        try:
            if k == "Number of input reads":
                out["input_reads"] = int(v)
            elif k == "Uniquely mapped reads %":
                out["uniquely_mapped_pct"] = float(v)
            elif k == "% of reads mapped to multiple loci":
                out["multimapped_pct"] = float(v)
        except ValueError:
            continue
    return out


def run_star(fastq: Sequence[str], genome_dir: str, out_prefix: str,
             *, threads: int = 1, binary: str = "STAR",
             timeout_s: float = 3600.0) -> Dict[str, Any]:
    """STAR 실행 + Log.final.out 파싱. 실패는 예외 (호출자가 INCONCLUSIVE 처리)."""
    star = find_star(binary)
    if star is None:
        raise RuntimeError(f"STAR 바이너리 없음 ({binary!r}) → 실행 불가")
    fq = [str(f) for f in fastq]
    cmd = [star, "--genomeDir", str(genome_dir), "--readFilesIn", *fq,
           "--outFileNamePrefix", str(out_prefix),
           "--runThreadN", str(max(1, int(threads)))]
    gz = [str(f).endswith(".gz") for f in fq]
    if any(gz) and not all(gz):
        raise RuntimeError("압축/비압축 fastq 혼합 → 실행 거부 (지정 모호)")
    if all(gz):
        cmd += ["--readFilesCommand", "zcat"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"STAR 타임아웃 ({timeout_s}s) → 중단") from e
    if proc.returncode != 0:
        raise RuntimeError(f"STAR exit {proc.returncode}: {proc.stderr[-500:]}")
    logf = Path(f"{out_prefix}Log.final.out")
    if not logf.is_file():
        raise RuntimeError(f"Log.final.out 없음 ({logf}) → 결과 불신뢰")
    return {"cmd": cmd,
            "bam": f"{out_prefix}Aligned.sortedByCoord.out.bam",
            "log": parse_log_final(logf.read_text(encoding="utf-8")),
            "execution_site": "host-star-binary"}
