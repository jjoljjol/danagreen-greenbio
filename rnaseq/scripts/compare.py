#!/usr/bin/env python3
"""Compare hybrid aligner SAM/junctions against STAR SAM/JJ.out on the same slice."""
import argparse, re, json, sys
from collections import Counter, defaultdict

CIG_RE = re.compile(r'(\d+)([MIDNSHP=X])')

def parse_primary_sam(path, wanted_qnames=None):
    recs = {}
    for line in open(path):
        if line.startswith('@'):
            continue
        f = line.rstrip('\n').split('\t')
        if len(f) < 11:
            continue
        flag = int(f[1])
        if flag & 0x900:
            continue
        qn = f[0]
        if wanted_qnames is not None and qn not in wanted_qnames:
            continue
        is_r2 = 1 if (flag & 0x80) else 0
        mapped = (flag & 4) == 0
        rec = {
            'flag': flag, 'rname': f[2], 'pos': int(f[3]), 'mapq': int(f[4]),
            'cigar': f[5], 'mapped': mapped,
        }
        recs[(qn, is_r2)] = rec
    return recs

def cigar_junctions(chrom, pos, cigar, flag=None):
    # Coordinate-only junction key. A read's alignment flag does not determine the
    # gene strand in a non-stranded paired-end library; gene strand is taken from
    # the annotation/TSV when needed.
    out = []
    ref = pos
    for n, op in CIG_RE.findall(cigar):
        n = int(n)
        if op in 'MDN=X':
            if op == 'N':
                out.append((chrom, ref, ref + n - 1))
            ref += n
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--star-sam', required=True)
    ap.add_argument('--hyb-sam', required=True)
    ap.add_argument('--hyb-junc', required=True)
    ap.add_argument('--star-sj', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()

    # Use hybrid SAM to define the exact set of read names (slice).
    hyb_raw = []
    qnames = set()
    for line in open(a.hyb_sam):
        if line.startswith('@'):
            continue
        f = line.rstrip('\n').split('\t')
        qnames.add(f[0])
        if len(f) >= 11:
            flag = int(f[1])
            if not (flag & 0x900):
                hyb_raw.append(f)
    hyb = parse_primary_sam(a.hyb_sam, qnames)
    star = parse_primary_sam(a.star_sam, qnames)

    keys = sorted(hyb.keys())
    n_reads = len(keys)
    n_pairs = len(qnames)
    star_map = {k: v for k, v in star.items() if v['mapped']}
    hyb_map = {k: v for k, v in hyb.items() if v['mapped']}
    star_mapped_n = len(star_map)
    hyb_mapped_n = len(hyb_map)
    both = set(star_map) & set(hyb_map)
    star_only = set(star_map) - set(hyb_map)
    hyb_only = set(hyb_map) - set(star_map)

    # Pair-level mapping
    star_pair = set()
    hyb_pair = set()
    star_pair_both = set()
    hyb_pair_both = set()
    by_pair = defaultdict(dict)
    for (qn, is_r2), v in star_map.items():
        by_pair[qn].setdefault('star', {})[is_r2] = v
    for (qn, is_r2), v in hyb_map.items():
        by_pair[qn].setdefault('hyb', {})[is_r2] = v
    for qn, d in by_pair.items():
        if d.get('star'): star_pair.add(qn)
        if d.get('hyb'): hyb_pair.add(qn)
        if len(d.get('star', {})) == 2: star_pair_both.add(qn)
        if len(d.get('hyb', {})) == 2: hyb_pair_both.add(qn)

    same_chr = same_strand = exact = w10 = w100 = 0
    n_both = 0
    splice_agree = 0
    splice_star = splice_hyb = 0
    per_read_jacc = []
    for k in both:
        s, h = star_map[k], hyb_map[k]
        n_both += 1
        s_spl = 'N' in s['cigar']
        h_spl = 'N' in h['cigar']
        if s_spl: splice_star += 1
        if h_spl: splice_hyb += 1
        sj = set(cigar_junctions(s['rname'], s['pos'], s['cigar'], s['flag']))
        hj = set(cigar_junctions(h['rname'], h['pos'], h['cigar'], h['flag']))
        if sj == hj:
            splice_agree += 1
        if s['rname'] == h['rname']:
            same_chr += 1
            d = abs(s['pos'] - h['pos'])
            if d == 0: exact += 1
            if d <= 10: w10 += 1
            if d <= 100: w100 += 1
            if (bool(s['flag'] & 16)) == (bool(h['flag'] & 16)): same_strand += 1

    # Junction sets from all primary alignments in the slice (coordinates only)
    star_j = Counter()
    hyb_j = Counter()
    for k, v in star_map.items():
        for j in cigar_junctions(v['rname'], v['pos'], v['cigar'], v['flag']):
            star_j[j] += 1
    for k, v in hyb_map.items():
        for j in cigar_junctions(v['rname'], v['pos'], v['cigar'], v['flag']):
            hyb_j[j] += 1
    star_set = set(star_j)
    hyb_set = set(hyb_j)
    shared_j = star_set & hyb_set
    recall = 100.0 * len(shared_j) / len(star_set) if star_set else 0.0
    precision = 100.0 * len(shared_j) / len(hyb_set) if hyb_set else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0

    # Multi-junction read recovery (reads with >=2 N operations in CIGAR)
    star_multi_reads = 0
    hyb_multi_reads = 0
    star_multi_recovered = 0
    hyb_multi_all_star = 0
    for k, s in star_map.items():
        sj = cigar_junctions(s['rname'], s['pos'], s['cigar'], s['flag'])
        if len(sj) >= 2:
            star_multi_reads += 1
            h = hyb_map.get(k)
            if h:
                hj_list = cigar_junctions(h['rname'], h['pos'], h['cigar'], h['flag'])
                if len(hj_list) >= 2 and set(sj) <= set(hj_list):
                    star_multi_recovered += 1
    for k, h in hyb_map.items():
        hj = cigar_junctions(h['rname'], h['pos'], h['cigar'], h['flag'])
        if len(hj) >= 2:
            hyb_multi_reads += 1
            s = star_map.get(k)
            if s:
                sj_list = cigar_junctions(s['rname'], s['pos'], s['cigar'], s['flag'])
                if sj_list and set(sj_list) <= set(hj):
                    hyb_multi_all_star += 1

    # Check hybrid junction TSV matches junctions derived from its SAM
    tsv_set = set()
    for line in open(a.hyb_junc):
        if line.startswith('chrom\t'):
            continue
        f = line.rstrip('\n').split('\t')
        if len(f) >= 4:
            tsv_set.add((f[0], int(f[1]), int(f[2]), f[3]))
    tsv_coord_set = {(c, s, e) for c, s, e, _ in tsv_set}
    tsv_match = len(tsv_coord_set & hyb_set), len(tsv_coord_set), len(hyb_set)

    # Optional: compare TSV stranded junctions to STAR SJ.out.tab
    star_sj_note = None
    if a.star_sj:
        sj_tab = set()
        for line in open(a.star_sj):
            f = line.rstrip('\n').split('\t')
            if len(f) < 6:
                continue
            strand = '+' if f[3] == '1' else ('-' if f[3] == '2' else '.')
            sj_tab.add((f[0], int(f[1]), int(f[2]), strand))
        # slice junctions observed by STAR with a strand from SJ.out.tab
        star_slice_stranded = set()
        sj_coord_to_strand = {}
        for c, s, e, st in sj_tab:
            sj_coord_to_strand.setdefault((c, s, e), set()).add(st)
        for jc in star_set:
            strands = sj_coord_to_strand.get(jc, {'.'})
            for st in strands:
                star_slice_stranded.add((jc[0], jc[1], jc[2], st))
        hyb_tsv_stranded = tsv_set
        shared_str = star_slice_stranded & hyb_tsv_stranded
        star_sj_note = {
            'star_sj_tab_unique_all_20k': len(sj_tab),
            'star_slice_stranded_unique': len(star_slice_stranded),
            'hyb_tsv_stranded_unique': len(hyb_tsv_stranded),
            'shared_stranded': len(shared_str),
            'stranded_recall_pct': round(100.0 * len(shared_str) / len(star_slice_stranded), 2) if star_slice_stranded else 0,
            'stranded_precision_pct': round(100.0 * len(shared_str) / len(hyb_tsv_stranded), 2) if hyb_tsv_stranded else 0,
        }

    res = {
        'pairs': n_pairs,
        'reads': n_reads,
        'star_mapped_reads': star_mapped_n,
        'hyb_mapped_reads': hyb_mapped_n,
        'star_mapped_rate_pct': round(100.0 * star_mapped_n / n_reads, 2) if n_reads else 0,
        'hyb_mapped_rate_pct': round(100.0 * hyb_mapped_n / n_reads, 2) if n_reads else 0,
        'both_mapped': len(both),
        'star_only': len(star_only),
        'hyb_only': len(hyb_only),
        'star_mapped_pairs': len(star_pair),
        'hyb_mapped_pairs': len(hyb_pair),
        'star_both_mates_pairs': len(star_pair_both),
        'hyb_both_mates_pairs': len(hyb_pair_both),
        'shared_same_chrom_pct': round(100.0 * same_chr / n_both, 2) if n_both else 0,
        'shared_same_strand_pct': round(100.0 * same_strand / n_both, 2) if n_both else 0,
        'shared_exact_start_pct': round(100.0 * exact / n_both, 2) if n_both else 0,
        'shared_within10_pct': round(100.0 * w10 / n_both, 2) if n_both else 0,
        'shared_within100_pct': round(100.0 * w100 / n_both, 2) if n_both else 0,
        'shared_spliced_flag_agree_pct': round(100.0 * splice_agree / n_both, 2) if n_both else 0,
        'shared_reads_star_spliced': splice_star,
        'shared_reads_hyb_spliced': splice_hyb,
        'star_junction_observations': sum(star_j.values()),
        'hyb_junction_observations': sum(hyb_j.values()),
        'star_unique_junctions': len(star_set),
        'hyb_unique_junctions': len(hyb_set),
        'shared_unique_junctions': len(shared_j),
        'junction_recall_vs_star_pct': round(recall, 2),
        'junction_precision_vs_star_pct': round(precision, 2),
        'junction_f1_pct': round(f1, 2),
        'star_reads_ge2_junctions': star_multi_reads,
        'hyb_reads_ge2_junctions': hyb_multi_reads,
        'star_multi_reads_all_junctions_recovered': star_multi_recovered,
        'star_multi_read_recovery_pct': round(100.0 * star_multi_recovered / star_multi_reads, 2) if star_multi_reads else 0,
        'hyb_multi_reads_containing_all_star_junctions': hyb_multi_all_star,
        'hyb_tsv_junctions': len(tsv_set),
        'hyb_tsv_match_counts': tsv_match,
        'star_sj_tab_note': star_sj_note,
    }
    print(json.dumps(res, indent=2))
    if a.out:
        with open(a.out, 'w') as f:
            json.dump(res, f, indent=2)

if __name__ == '__main__':
    main()
