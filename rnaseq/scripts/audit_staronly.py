#!/usr/bin/env python3
"""STAR-only junction distribution/root-cause classification from existing SJ.out.tab,
hybrid junction TSV, and STAR primary multi-intron support TSV. No new alignment."""
import sys, os, json, bisect
from collections import Counter, defaultdict

SAMPLES = ['2D-post_a','2D-post_b','2D-post_c','2D-WC_B2_a','2D-WC_B2_b','2D-WC_B2_c']
BASE = 'data/rnaseq'
ROOT = '.'
OUT = os.path.join(ROOT,'out','audit')

def support_bin(n):
    if n <= 2: return '1-2'
    if n <= 9: return '3-9'
    return '10+'
def intron_bin(n):
    if n <= 200: return '<=200'
    if n <= 1000: return '201-1000'
    if n <= 10000: return '1001-10000'
    return '>10000'
def overhang_bin(n):
    if n <= 10: return '<=10'
    if n <= 20: return '11-20'
    if n <= 30: return '21-30'
    return '>30'
def gap_bin(n):
    if n == 0: return '0'
    if n <= 50: return '1-50'
    if n <= 500: return '51-500'
    if n <= 5000: return '501-5000'
    return '>5000'
def multi_cat(single, multi):
    if single == 0 and multi == 0: return 'no_STAR_alignment_support'
    if multi == 0: return 'single_only'
    if single == 0: return 'multi_only'
    return 'both'

def analyze(sample, write=True):
    sj_path = os.path.join(BASE,'alignments',f'{sample}_SJ.out.tab')
    hyb_path = os.path.join(OUT,'..','full_samples',sample,f'{sample}_junctions.tsv')
    multi_path = os.path.join(OUT,f'{sample}_junction_multi.tsv')
    hyb = defaultdict(list)
    hyb_set = set()
    hyb_n = 0
    with open(hyb_path) as f:
        for line in f:
            if not line.strip(): continue
            p = line.rstrip('\n').split('\t')
            if p[0] == 'chrom': continue
            chrom = p[0]; s = int(p[1]); e = int(p[2])
            hyb_n += 1
            hyb_set.add((chrom,s,e))
            hyb[chrom].append((s,e))
    for c in hyb: hyb[c].sort()
    hyb_starts = {c: [x[0] for x in v] for c,v in hyb.items()}
    multi_map = {}
    if os.path.exists(multi_path):
        with open(multi_path) as f:
            hdr = next(f, None)
            for line in f:
                p = line.rstrip('\n').split('\t')
                if len(p) < 5: continue
                multi_map[(p[0], int(p[1]), int(p[2]))] = (int(p[3]), int(p[4]))
    def nearest_gap(chrom, s, e):
        arr = hyb.get(chrom)
        if not arr: return None
        st = hyb_starts[chrom]
        i = bisect.bisect_left(st, s)
        best = None
        for j in range(max(0,i-3), min(len(arr), i+4)):
            hs,he = arr[j]
            if e < hs: d = hs - e
            elif he < s: d = s - he
            else: d = 0
            if best is None or d < best: best = d
        return best
    rows = []
    missing_multi = 0
    total_sj = 0
    with open(sj_path) as f:
        for line in f:
            if not line.strip(): continue
            total_sj += 1
            p = line.rstrip('\n').split('\t')
            if len(p) < 9: continue
            chrom = p[0]; s = int(p[1]); e = int(p[2])
            if (chrom,s,e) in hyb_set: continue
            strand, motif, annot, uniq, multi, over = map(int, p[3:9])
            support = uniq + multi
            intron_len = e - s + 1
            if (chrom,s,e) in multi_map:
                single_align, multi_align = multi_map[(chrom,s,e)]
            else:
                missing_multi += 1; single_align = multi_align = -1
            g = nearest_gap(chrom,s,e)
            rows.append({
                'chrom':chrom,'start':s,'end':e,'strand':strand,'motif':motif,'annotated':annot,
                'star_unique_reads':uniq,'star_multi_reads':multi,'star_support':support,
                'intron_len':intron_len,'max_overhang':over,'nearest_hybrid_gap_bp':g,
                'support_bin':support_bin(support),'intron_bin':intron_bin(intron_len),
                'overhang_bin':overhang_bin(over),'gap_bin':gap_bin(g) if g is not None else 'NA',
                'canonical_gtag': (motif in (1,2)),
                'multi_intron': None if multi_align < 0 else (multi_align > 0),
                'multi_intron_cat': None if multi_align < 0 else multi_cat(single_align, multi_align),
                'single_align': single_align, 'multi_align': multi_align,
            })
    def ctab(fn):
        c = Counter()
        for r in rows: c[fn(r)] += 1
        return {str(k):v for k,v in sorted(c.items(), key=lambda kv: str(kv[0]))}
    sbins = ['1-2','3-9','10+']
    def cross(f1, f2, order2=None, order1=None):
        cc = defaultdict(Counter)
        for r in rows: cc[f1(r)][f2(r)] += 1
        out = {}
        keys1 = order1 if order1 is not None else sorted(cc.keys(), key=str)
        for a in keys1:
            vals = cc.get(a, Counter())
            if order2 is not None:
                out[str(a)] = {str(b): int(vals.get(b,0)) for b in order2}
            else:
                out[str(a)] = {str(b): int(v) for b,v in sorted(vals.items(), key=lambda kv: str(kv[0]))}
        return out
    def cause(r):
        # mutually exclusive primary cause
        if r['star_support'] <= 2: return 'low_support_1-2'
        if r['motif'] not in (1,2): return 'noncanonical_motif_support>=3'
        if r['annotated'] == 0: return 'novel_canonical_GT-AG_support>=3'
        return 'annotated_canonical_GT-AG_support>=3'
    res = {
        'sample': sample,
        'total_star_sj': total_sj,
        'hybrid_junctions_tsv': hyb_n,
        'missed_star_only_total': len(rows),
        'missing_multi_tsv_rows': missing_multi,
        'definitions': {
            'missed': 'STAR SJ.out.tab junction coordinate (chrom,start,end) not present in hybrid TSV coordinate set',
            'support': 'STAR SJ col7 uniq_reads + col8 multi_reads',
            'support_bins': sbins,
            'canonical_gtag': 'STAR motif code 1 (GT/AG) or 2 (CT/AC, reverse-complement canonical GT-AG)',
            'intron_length': 'end - start + 1 = CIGAR N gap size (bp)',
            'max_overhang': 'STAR SJ col9 maximum spliced alignment overhang (bp); proxy for anchor support',
            'nearest_hybrid_gap': 'minimum genomic interval distance (bp) to any hybrid junction on same chromosome (0 if overlapping/adjacent)',
            'multi_intron': 'STAR alignment (primary + secondary; supplementary excluded) CIGAR has >=2 N operations and supports this junction; single/multi counts from direct BAM pass',
        },
        'counts': {
            'annotated': {str(k):int(v) for k,v in Counter(r['annotated'] for r in rows).items()},
            'canonical_gtag': {str(k):int(v) for k,v in Counter(r['canonical_gtag'] for r in rows).items()},
            'motif_code': {str(k):int(v) for k,v in Counter(r['motif'] for r in rows).items()},
            'support_bin': {b:int(sum(1 for r in rows if r['support_bin']==b)) for b in sbins},
            'intron_bin': {b:int(sum(1 for r in rows if r['intron_bin']==b)) for b in ['<=200','201-1000','1001-10000','>10000']},
            'overhang_bin': {b:int(sum(1 for r in rows if r['overhang_bin']==b)) for b in ['<=10','11-20','21-30','>30']},
            'gap_bin': {b:int(sum(1 for r in rows if r['gap_bin']==b)) for b in ['0','1-50','51-500','501-5000','>5000','NA']},
            'multi_intron': {str(k):int(v) for k,v in Counter(r['multi_intron'] for r in rows).items()},
            'multi_intron_cat': {str(k):int(v) for k,v in Counter(r['multi_intron_cat'] for r in rows).items()},
            'cause': {str(k):int(v) for k,v in Counter(cause(r) for r in rows).items()},
        },
        'crosstabs': {
            'support_x_annotated': cross(lambda r:r['support_bin'], lambda r:r['annotated'], order1=sbins, order2=[0,1]),
            'support_x_canonical_gtag': cross(lambda r:r['support_bin'], lambda r:r['canonical_gtag'], order1=sbins, order2=[False,True]),
            'support_x_motif_code': cross(lambda r:r['support_bin'], lambda r:r['motif'], order1=sbins),
            'support_x_intron_bin': cross(lambda r:r['support_bin'], lambda r:r['intron_bin'], order1=sbins, order2=['<=200','201-1000','1001-10000','>10000']),
            'support_x_overhang_bin': cross(lambda r:r['support_bin'], lambda r:r['overhang_bin'], order1=sbins, order2=['<=10','11-20','21-30','>30']),
            'support_x_gap_bin': cross(lambda r:r['support_bin'], lambda r:r['gap_bin'], order1=sbins, order2=['0','1-50','51-500','501-5000','>5000','NA']),
            'support_x_multi_intron': cross(lambda r:r['support_bin'], lambda r:str(r['multi_intron']), order1=sbins, order2=['False','True','None']),
            'support_x_multi_intron_cat': cross(lambda r:r['support_bin'], lambda r:str(r['multi_intron_cat']), order1=sbins),
            'annotated_x_canonical_gtag': cross(lambda r:r['annotated'], lambda r:r['canonical_gtag'], order1=[0,1], order2=[False,True]),
            'intron_bin_x_canonical_gtag': cross(lambda r:r['intron_bin'], lambda r:r['canonical_gtag'], order1=['<=200','201-1000','1001-10000','>10000'], order2=[False,True]),
            'annotated_x_multi_intron': cross(lambda r:r['annotated'], lambda r:str(r['multi_intron']), order1=[0,1], order2=['False','True','None']),
        },
        'cause_x_support': cross(cause, lambda r:r['support_bin'], order1=['low_support_1-2','noncanonical_motif_support>=3','novel_canonical_GT-AG_support>=3','annotated_canonical_GT-AG_support>=3'], order2=sbins),
        'cause_x_annotated': cross(cause, lambda r:r['annotated'], order1=['low_support_1-2','noncanonical_motif_support>=3','novel_canonical_GT-AG_support>=3','annotated_canonical_GT-AG_support>=3'], order2=[0,1]),
        'cause_x_multi_intron': cross(cause, lambda r:str(r['multi_intron']), order1=['low_support_1-2','noncanonical_motif_support>=3','novel_canonical_GT-AG_support>=3','annotated_canonical_GT-AG_support>=3'], order2=['False','True','None']),
    }
    # multi-intron alignment support totals among primary supported missed junctions
    tot_single = sum(r['single_align'] for r in rows if r['single_align']>0)
    tot_multi = sum(r['multi_align'] for r in rows if r['multi_align']>0)
    res['multi_intron_alignment_counts'] = {'single_intron_alignments':tot_single,'multi_intron_alignments':tot_multi}
    if write:
        with open(os.path.join(OUT,f'{sample}_staronly_junction_audit.json'),'w') as f:
            json.dump(res,f,indent=2)
    return res

if __name__ == '__main__':
    samples = sys.argv[1:] or SAMPLES
    for s in samples:
        r = analyze(s)
        print(s, 'missed', r['missed_star_only_total'], 'support', r['counts']['support_bin'],
              'annot', r['counts']['annotated'], 'gtag', r['counts']['canonical_gtag'],
              'multi_cat', r['counts']['multi_intron_cat'])
