"""rnaseq_pipeline.py — FASTQ → (BAM + 정수 카운트) 또는 Salmon quant 계획기.

SOP-INSILICO-CARD-001의 듀얼 트랙(BAM + unmapped FASTQ + Log.final.out)을
유지하면서, BAM이 필요 없는 DEG 전용 경로는 전사체 준정렬(Salmon)로 분기한다.
이 모듈은 **계획·게이트·파싱**만 담당하고 실제 실행은
``shared-services/runners/run_rnaseq_fastq_pipeline.py`` 가 한다.

정직성 규칙
-----------
* 도구가 없으면 계획이 ``blocked`` 로 끝난다 — 모의 정렬/카운트를 만들지 않는다.
* 모든 임계값은 호출자가 정하고 ledger 에 그대로 기록한다. 생물학적 상수가 아니다.
* Salmon 카운트는 추정치(비정수)다. 정수 행렬이 필요한 DESeq2 경로는 BAM 트랙을
  쓰거나 tximport 를 써야 하며, 이 모듈은 ``count_type`` 으로 그 사실을 노출한다.

속도 관련 결정(근거)
-------------------
* fastp: 단일 패스 QC+어댑터+품질절단, ``--thread``. quant 트랙은
  ``--stdout --interleaved`` 로 중간 FASTQ 를 디스크에 쓰지 않는다.
* STAR: ``--outSAMtype BAM SortedByCoordinate`` 로 SAM 텍스트를 남기지 않고,
  인덱스 구축 시에만 ``--genomeSAsparseD`` 를 적용한다(매핑 시에는 인덱스가 고정).
* BAM 인덱스: ``samtools index -@ N``. sambamba 가 있으면 더 빠르지만 없어도
  멀티스레드로 충분하다.
* unmapped FASTQ: ``pigz -p N`` 병렬 압축(없으면 파이썬 gzip 폴백, 기록에 남김).
* 카운트: featureCounts ``-Q 20 -p -B`` — MAPQ<20 다중매핑 노이즈 제거.
"""

from __future__ import annotations

import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .star_align import parse_log_final

#: 고유 정렬률 게이트(%). 호출자가 바꿀 수 있고 ledger 에 기록된다.
DEFAULT_MIN_MAPPED_PCT = 75.0
#: fastp 통과 리드 비율 게이트(0~1). 마찬가지로 호출자 값.
DEFAULT_MIN_FASTP_PASS_RATE = 0.5
#: featureCounts MAPQ 하한.
DEFAULT_MAPQ_MIN = 20
#: STAR BAM 정렬 RAM 상한(8 GiB) — 초과분은 ``--limitBAMsortRAM`` 로 제한.
STAR_BAM_SORT_RAM_CAP = 8 * 1024**3
#: STAR 인덱스 크기 추정 배수(genome FASTA 대비). 경험적 추정이며 측정값이 아니다.
STAR_INDEX_BYTES_PER_GENOME_BYTE = 9


@dataclass(frozen=True)
class Toolchain:
    """실행에 필요한 외부 바이너리 경로. None = 없음(fail-closed)."""

    fastp: Optional[str] = None
    star: Optional[str] = None
    samtools: Optional[str] = None
    featurecounts: Optional[str] = None
    salmon: Optional[str] = None
    pigz: Optional[str] = None

    def missing_for(self, assay: str) -> List[str]:
        if assay == "bam":
            need = {"fastp": self.fastp, "STAR": self.star,
                    "samtools": self.samtools, "featureCounts": self.featurecounts}
        elif assay == "quant":
            need = {"fastp": self.fastp, "salmon": self.salmon}
        else:
            raise ValueError(f"unknown assay: {assay!r} (bam|quant)")
        return [name for name, path in need.items() if not path]

    def as_dict(self) -> Dict[str, Optional[str]]:
        return {"fastp": self.fastp, "STAR": self.star, "samtools": self.samtools,
                "featureCounts": self.featurecounts, "salmon": self.salmon,
                "pigz": self.pigz}


def detect_toolchain(
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Toolchain:
    """PATH 에서 도구를 찾는다. 없으면 None 으로 남겨 계획이 blocked 되게 한다."""
    finder = which or shutil.which
    return Toolchain(
        fastp=finder("fastp"),
        star=finder("STAR"),
        samtools=finder("samtools"),
        featurecounts=finder("featureCounts"),
        salmon=finder("salmon"),
        pigz=finder("pigz"),
    )


def choose_threads(requested: Optional[int], nproc: int) -> int:
    """요청 스레드를 [1, nproc] 로 제한한다(0/음수/과다 요청 방지)."""
    cpu = max(1, int(nproc))
    if requested is None:
        return cpu
    return max(1, min(int(requested), cpu))


def choose_star_bam_ram(total_ram_bytes: int, requested: Optional[int] = None) -> int:
    """BAM 정렬 RAM = min(요청, 8 GiB, 가용 RAM 의 40%)."""
    avail = max(0, int(total_ram_bytes))
    cap = int(avail * 0.4)
    want = int(requested) if requested else STAR_BAM_SORT_RAM_CAP
    return max(256 * 1024**2, min(want, STAR_BAM_SORT_RAM_CAP, cap))


def estimate_star_index_bytes(genome_fasta_bytes: int) -> int:
    """게놈 FASTA 크기 → STAR 인덱스 크기 추정(경험적 배수, 측정 아님)."""
    return max(0, int(genome_fasta_bytes)) * STAR_INDEX_BYTES_PER_GENOME_BYTE


def choose_star_sparse_d(estimated_index_bytes: int, total_ram_bytes: int) -> int:
    """인덱스가 RAM 을 압박하면 sparse SA 를 켠다(1=full, 2/3=sparse).

    규칙(휴리스틱, ledger 에 근거와 함께 기록): 추정 인덱스가 RAM 의 25% 초과면
    2, 50% 초과면 3. 노트북(125 GB)에서는 인간 인덱스(~28 GB)도 25% 미만이라
    full SA(1)가 선택된다 — 무조건 sparse 를 켜면 민감도만 잃는다.
    """
    ram = max(1, int(total_ram_bytes))
    frac = max(0, int(estimated_index_bytes)) / ram
    if frac > 0.5:
        return 3
    if frac > 0.25:
        return 2
    return 1


def fastp_command(
    binary: str,
    r1: str,
    r2: str,
    *,
    threads: int,
    json_path: str,
    html_path: str,
    out1: Optional[str] = None,
    out2: Optional[str] = None,
    interleaved_stdout: bool = False,
    quality: int = 20,
) -> List[str]:
    """fastp 단일 패스 명령. Q<quality> 슬라이딩 윈도우 절단을 명시한다."""
    cmd = [
        binary, "-i", str(r1), "-I", str(r2),
        "--detect_adapter_for_pe",
        "-q", str(quality),
        "--cut_right", "--cut_window_size", "4", "--cut_mean_quality", str(quality),
        "--thread", str(max(1, int(threads))),
        "--json", str(json_path), "--html", str(html_path),
    ]
    if interleaved_stdout:
        # fastp 의 --stdout 은 PE 입력에서 자동으로 interleaved FASTQ 를 낸다
        # (--interleaved 는 fastp 옵션이 아니다: 입력용은 --interleaved_in).
        if out1 or out2:
            raise ValueError("interleaved_stdout cannot be combined with output files")
        cmd += ["--stdout"]
    else:
        if not (out1 and out2):
            raise ValueError("file output requires out1 and out2")
        cmd += ["-o", str(out1), "-O", str(out2)]
    return cmd


def star_index_command(
    binary: str,
    genome_fasta: str,
    gtf: Optional[str],
    genome_dir: str,
    *,
    threads: int,
    sa_sparse_d: int = 1,
    sa_index_nbases: Optional[int] = None,
) -> List[str]:
    """STAR genomeGenerate. sparse SA 는 인덱스 구축 시에만 의미가 있다.

    ``sa_index_nbases`` 는 소형 게놈(바이러스/합성 픽스처)에서 STAR 기본값 14 가
    너무 커서 인덱스 생성이 실패하는 것을 막는다(인간 게놈은 기본값 유지).
    """
    cmd = [
        binary, "--runMode", "genomeGenerate",
        "--runThreadN", str(max(1, int(threads))),
        "--genomeDir", str(genome_dir),
        "--genomeFastaFiles", str(genome_fasta),
        "--genomeSAsparseD", str(max(1, int(sa_sparse_d))),
    ]
    if sa_index_nbases is not None:
        cmd += ["--genomeSAindexNbases", str(int(sa_index_nbases))]
    if gtf:
        cmd += ["--sjdbGTFfile", str(gtf)]
    return cmd


def star_map_command(
    binary: str,
    genome_dir: str,
    r1: str,
    r2: str,
    *,
    prefix: str,
    threads: int,
    bam_sort_ram: int,
) -> List[str]:
    """STAR 단일 패스 듀얼 트랙: 정렬 BAM + unmapped FASTQ + Log.final.out."""
    return [
        binary,
        "--runThreadN", str(max(1, int(threads))),
        "--genomeDir", str(genome_dir),
        "--readFilesIn", str(r1), str(r2),
        "--readFilesCommand", "zcat",
        "--outFileNamePrefix", str(prefix),
        "--outSAMtype", "BAM", "SortedByCoordinate",
        "--limitBAMsortRAM", str(max(256 * 1024**2, int(bam_sort_ram))),
        "--outReadsUnmapped", "Fastx",
        "--outSAMunmapped", "Within", "KeepPairs",
    ]


def samtools_index_command(binary: str, bam: str, *, threads: int) -> List[str]:
    """좌표 정렬 BAM 인덱스. 단일 스레드 samtools 대신 -@ 를 쓴다."""
    return [binary, "index", "-@", str(max(1, int(threads))), str(bam)]


def featurecounts_command(
    binary: str,
    bams: Sequence[str],
    gtf: str,
    out_path: str,
    *,
    threads: int,
    mapq: int = DEFAULT_MAPQ_MIN,
) -> List[str]:
    """featureCounts: paired fragment, MAPQ 하한, 원시 정수 카운트."""
    if not bams:
        raise ValueError("featureCounts requires at least one BAM")
    return [
        binary,
        "-T", str(max(1, int(threads))),
        "-p", "-B",
        "-Q", str(int(mapq)),
        "-a", str(gtf),
        "-o", str(out_path),
        *[str(b) for b in bams],
    ]


def salmon_index_command(binary: str, transcriptome: str, index_dir: str,
                         *, threads: int, k: int = 31) -> List[str]:
    return [binary, "index", "-t", str(transcriptome), "-i", str(index_dir),
            "-k", str(int(k)), "-p", str(max(1, int(threads)))]


def salmon_quant_command(binary: str, index_dir: str, out_dir: str,
                         *, threads: int) -> List[str]:
    """interleaved FASTQ 를 stdin 으로 받는 Salmon quant.

    Salmon 2.x(piscem)는 ``-r -`` 를 파일명 '-' 로 해석해 실패하므로
    ``/dev/stdin`` 을 쓴다(검증: salmon 2.12.0 에서 100% quantified).
    """
    return [binary, "quant", "-i", str(index_dir), "-l", "A", "-r", "/dev/stdin",
            "--validateMappings", "-p", str(max(1, int(threads))),
            "-o", str(out_dir)]


def parse_fastp_qc(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """fastp JSON → 통과 리드/비율/중복률. 키가 없으면 None (발명 금지)."""
    summary = payload.get("summary") or {}
    before = (summary.get("before_filtering") or {}).get("total_reads")
    after = (summary.get("after_filtering") or {}).get("total_reads")
    dup = (payload.get("duplication") or {}).get("rate")
    rate = None
    if isinstance(before, (int, float)) and before > 0 and isinstance(after, (int, float)):
        rate = float(after) / float(before)
    return {"reads_before": before, "reads_after": after,
            "pass_rate": rate, "duplication_rate": dup}


def fastp_gate(qc: Mapping[str, Any], min_pass_rate: float) -> Dict[str, Any]:
    rate = qc.get("pass_rate")
    ok = rate is not None and float(rate) >= float(min_pass_rate)
    return {"ok": ok, "pass_rate": rate, "min_pass_rate": float(min_pass_rate),
            "reason": None if ok else "fastp 통과 리드 비율이 임계값 미만"}


def mapping_gate(log: Mapping[str, Any], min_unique_pct: float) -> Dict[str, Any]:
    pct = log.get("uniquely_mapped_pct")
    ok = pct is not None and float(pct) >= float(min_unique_pct)
    return {"ok": ok, "uniquely_mapped_pct": pct,
            "min_unique_pct": float(min_unique_pct),
            "reason": None if ok else "고유 정렬률이 임계값 미만"}


def parse_salmon_meta(meta: Mapping[str, Any]) -> Dict[str, Any]:
    """Salmon aux_info/meta_info.json → 처리/매핑 리드와 비율."""
    processed = meta.get("num_processed")
    mapped = meta.get("num_mapped")
    pct = meta.get("percent_mapped")
    if pct is None and isinstance(processed, (int, float)) and processed:
        pct = 100.0 * float(mapped or 0) / float(processed)
    return {"num_processed": processed, "num_mapped": mapped,
            "percent_mapped": pct}


def read_featurecounts_counts(path: str | Path) -> Dict[str, Any]:
    """featureCounts 출력 → {genes, samples, counts}. 비정수 카운트는 거부한다."""
    text = Path(path).read_text(encoding="utf-8")
    header: Optional[List[str]] = None
    genes: List[str] = []
    rows: List[List[int]] = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.rstrip("\n").split("\t")
        if header is None:
            header = fields
            continue
        if len(fields) != len(header):
            raise ValueError(f"featureCounts row has {len(fields)} fields, expected {len(header)}")
        genes.append(fields[0])
        counts: List[int] = []
        for raw in fields[6:]:
            token = raw.strip()
            if not token.isdigit():
                raise ValueError(f"non-integer count {token!r} for gene {fields[0]!r}; "
                                 "raw integer counts are required")
            counts.append(int(token))
        rows.append(counts)
    if header is None or len(header) < 7:
        raise ValueError("featureCounts header missing or too short")
    samples = [Path(col).name.replace("_Aligned.sortedByCoord.out.bam", "")
               for col in header[6:]]
    return {"genes": genes, "samples": samples, "counts": rows,
            "count_type": "raw_integer"}


def write_count_matrix(path: str | Path, genes: Sequence[str], samples: Sequence[str],
                       counts: Sequence[Sequence[Any]]) -> None:
    """Gene × Sample TSV. 값은 그대로 쓴다(정수/추정치 모두 가능)."""
    if len(counts) != len(genes):
        raise ValueError("counts rows must match genes")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("gene_id\t" + "\t".join(samples) + "\n")
        for gene, row in zip(genes, counts):
            if len(row) != len(samples):
                raise ValueError(f"row for {gene} has {len(row)} values, expected {len(samples)}")
            fh.write(str(gene) + "\t" + "\t".join(str(v) for v in row) + "\n")


def load_tx2gene(path: str | Path) -> Dict[str, str]:
    """tx2gene TSV(transcript_id, gene_id) — 헤더가 있으면 건너뛴다."""
    mapping: Dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            raise ValueError(f"tx2gene row needs 2 columns: {line!r}")
        tx, gene = parts[0].strip(), parts[1].strip()
        if tx.lower() in {"transcript", "transcript_id", "tx"}:
            continue
        mapping[tx] = gene
    return mapping


def aggregate_quant_to_gene(quant_sf: str | Path, tx2gene: Mapping[str, str],
                            *, round_counts: bool = False) -> Dict[str, Any]:
    """Salmon quant.sf → gene 수준 합산. 정수 여부를 숨기지 않는다.

    NumReads/TPM 은 추정치다. ``round_counts`` 는 명시적 요청일 때만 반올림하며
    ``count_type`` 에 ``rounded_estimated`` 로 남긴다.
    """
    genes_order: List[str] = []
    tpm: Dict[str, float] = {}
    reads: Dict[str, float] = {}
    unmapped_tx: List[str] = []
    text = Path(quant_sf).read_text(encoding="utf-8")
    header: Optional[List[str]] = None
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if header is None:
            header = fields
            continue
        if len(fields) < 4:
            raise ValueError(f"quant.sf row too short: {line!r}")
        name = fields[0]
        gene = tx2gene.get(name)
        if gene is None:
            unmapped_tx.append(name)
            continue
        if gene not in tpm:
            genes_order.append(gene)
            tpm[gene] = 0.0
            reads[gene] = 0.0
        tpm[gene] += float(fields[3])
        reads[gene] += float(fields[4]) if len(fields) > 4 else 0.0
    counts = []
    for gene in genes_order:
        value = reads[gene]
        counts.append(int(round(value)) if round_counts else value)
    return {"genes": genes_order, "counts": counts, "tpm": [tpm[g] for g in genes_order],
            "count_type": "rounded_estimated" if round_counts else "estimated_fractional",
            "unmapped_transcripts": unmapped_tx}


def plan_pipeline(
    *,
    assay: str,
    samples: Sequence[Mapping[str, str]],
    project_dir: str | Path,
    tools: Toolchain,
    threads: int,
    total_ram_bytes: int,
    star_index: Optional[str] = None,
    star_genome_fasta: Optional[str] = None,
    gtf: Optional[str] = None,
    transcriptome: Optional[str] = None,
    salmon_index: Optional[str] = None,
    min_mapped_pct: float = DEFAULT_MIN_MAPPED_PCT,
    min_fastp_pass_rate: float = DEFAULT_MIN_FASTP_PASS_RATE,
    mapq: int = DEFAULT_MAPQ_MIN,
    bam_sort_ram: Optional[int] = None,
    keep_intermediates: bool = False,
) -> Dict[str, Any]:
    """실행 계획을 만든다. 도구/입력이 없으면 status=blocked (실행 금지)."""
    if assay not in {"bam", "quant"}:
        raise ValueError(f"unknown assay: {assay!r} (bam|quant)")
    if not samples:
        raise ValueError("no samples: FASTQ pair detection returned nothing")

    missing_tools = tools.missing_for(assay)
    missing_inputs: List[str] = []
    decisions: Dict[str, Any] = {
        "threads": int(threads),
        "keep_intermediates": bool(keep_intermediates),
    }
    if assay == "bam":
        decisions["star_bam_sort_ram_bytes"] = choose_star_bam_ram(total_ram_bytes, bam_sort_ram)

    if assay == "bam":
        if not gtf:
            missing_inputs.append("gtf")
        if star_index:
            if not Path(star_index, "SAindex").exists():
                missing_inputs.append(f"star_index_missing_SAindex:{star_index}")
        elif not star_genome_fasta:
            missing_inputs.append("star_index_or_genome_fasta")
        elif not Path(star_genome_fasta).exists():
            missing_inputs.append(f"star_genome_fasta_missing:{star_genome_fasta}")
    else:
        idx = salmon_index
        if idx and not Path(idx).exists():
            missing_inputs.append(f"salmon_index_missing:{idx}")
            idx = None
        if not idx:
            if not transcriptome or not Path(transcriptome).exists():
                missing_inputs.append("salmon_index_or_transcriptome")
        if transcriptome and not Path(transcriptome).exists():
            missing_inputs.append(f"transcriptome_missing:{transcriptome}")

    if gtf and not Path(gtf).exists():
        missing_inputs.append(f"gtf_missing:{gtf}")

    out_root = Path(project_dir)
    qc_dir = out_root / "qc_results"
    planned_star_index = star_index or (str(out_root / "star_index")
                                        if star_genome_fasta else None)
    steps: List[Dict[str, Any]] = []
    for sample in samples:
        name = str(sample["sample"])
        r1, r2 = str(sample["r1"]), str(sample["r2"])
        entry: Dict[str, Any] = {"sample": name, "fastp": None, "align": None}
        if tools.fastp:
            if assay == "quant":
                entry["fastp"] = fastp_command(
                    tools.fastp, r1, r2, threads=threads,
                    json_path=str(qc_dir / f"{name}_fastp.json"),
                    html_path=str(qc_dir / f"{name}_fastp.html"),
                    interleaved_stdout=True)
            else:
                entry["fastp"] = fastp_command(
                    tools.fastp, r1, r2, threads=threads,
                    json_path=str(qc_dir / f"{name}_fastp.json"),
                    html_path=str(qc_dir / f"{name}_fastp.html"),
                    out1=str(out_root / "02_trimmed_data" / f"{name}_trimmed_1.fastq.gz"),
                    out2=str(out_root / "02_trimmed_data" / f"{name}_trimmed_2.fastq.gz"))
        if assay == "quant":
            if tools.salmon and (salmon_index or transcriptome):
                idx = salmon_index or str(out_root / "salmon_index")
                entry["align"] = salmon_quant_command(
                    tools.salmon, idx, str(out_root / "03_quant" / name), threads=threads)
        else:
            if tools.star and planned_star_index and gtf:
                entry["align"] = star_map_command(
                    tools.star, planned_star_index,
                    str(out_root / "02_trimmed_data" / f"{name}_trimmed_1.fastq.gz"),
                    str(out_root / "02_trimmed_data" / f"{name}_trimmed_2.fastq.gz"),
                    prefix=str(out_root / "03_alignments" / f"{name}_"),
                    threads=threads,
                    bam_sort_ram=decisions["star_bam_sort_ram_bytes"])
        steps.append(entry)

    index_steps: List[Dict[str, Any]] = []
    if assay == "quant" and not salmon_index and transcriptome:
        index_steps.append({
            "id": "salmon_index",
            "command": salmon_index_command(
                tools.salmon or "salmon", transcriptome,
                str(out_root / "salmon_index"), threads=threads),
        })
    if assay == "bam" and star_genome_fasta and gtf and not star_index:
        genome_bytes = Path(star_genome_fasta).stat().st_size
        est_index = estimate_star_index_bytes(genome_bytes)
        sparse = choose_star_sparse_d(est_index, total_ram_bytes)
        sa_nbases = None
        if genome_bytes < 100_000_000:  # 소형 게놈: STAR 기본 14 가 과대
            sa_nbases = max(4, min(14, int(math.log2(max(2, genome_bytes)) / 2 - 1)))
        decisions.update({
            "star_index_estimated_bytes": est_index,
            "star_genome_bytes": genome_bytes,
            "star_sa_sparse_d": sparse,
            "star_sa_index_nbases": sa_nbases,
            "star_sa_sparse_basis": "estimated_index/RAM heuristic (not measured)",
        })
        index_steps.append({
            "id": "star_genome_generate",
            "command": star_index_command(
                tools.star or "STAR", star_genome_fasta, gtf,
                str(out_root / "star_index"), threads=threads, sa_sparse_d=sparse,
                sa_index_nbases=sa_nbases),
        })
    elif assay == "bam" and star_index:
        decisions.setdefault("star_sa_sparse_d", None)
        decisions["star_sa_sparse_basis"] = (
            "index is prebuilt; sparse SA is fixed at genomeGenerate time and cannot be "
            "changed at mapping time")

    status = "ready" if not missing_tools and not missing_inputs else "blocked"
    return {
        "assay": assay,
        "project_dir": str(out_root),
        "status": status,
        "missing_tools": missing_tools,
        "missing_inputs": missing_inputs,
        "tools": tools.as_dict(),
        "decisions": decisions,
        "index_steps": index_steps,
        "steps": steps,
        "thresholds": {
            "min_mapped_pct": float(min_mapped_pct),
            "min_fastp_pass_rate": float(min_fastp_pass_rate),
            "mapq_min": int(mapq),
        },
    }


def read_star_log(path: str | Path) -> Dict[str, Any]:
    return parse_log_final(Path(path).read_text(encoding="utf-8"))
