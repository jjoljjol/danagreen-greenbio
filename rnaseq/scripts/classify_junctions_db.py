#!/usr/bin/env python3
"""Classify aligner junction TSVs against annotation and measurement junction databases.

Categories (primary match):
  annotated             : matches >=1 annotation DB (strand-aware when DB has strand)
  known_but_unannotated : not annotation-matched, matches >=1 measurement DB
  truly_novel           : matches neither annotation nor measurement DB

Input junction TSV: chrom, intron_start, intron_end, strand, support, donor_acceptor (tab, header)
DB TSV: chrom, start, end[, strand].  DBs without strand are matched strand-agnostically.
All strand-agnostic results are also computed/reported as a sensitivity check.
"""
import argparse, os, sys, gzip, json, hashlib, csv
from collections import defaultdict, Counter

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()

def load_db(path):
    sw, sa = set(), set()
    has_strand = False
    n = 0
    with open(path) as f:
        for line in f:
            if not line.strip() or line.startswith('#'): continue
            p = line.rstrip('\n').split('\t')
            if p[0].lower() == 'chrom': continue
            if len(p) < 3: continue
            try:
                ch, s, e = p[0], int(p[1]), int(p[2])
            except ValueError:
                continue
            sa.add((ch, s, e)); n += 1
            if len(p) >= 4 and p[3] in ('+', '-'):
                has_strand = True
                sw.add((ch, s, e, p[3]))
    return {'path': path, 'sw': sw, 'sa': sa, 'has_strand': has_strand, 'n': n}

def parse_db_args(items):
    dbs = []
    for item in items or []:
        if ':' not in item:
            raise SystemExit(f'DB argument must be NAME:PATH, got: {item}')
        name, path = item.split(':', 1)
        d = load_db(path); d['name'] = name
        dbs.append(d)
    return dbs

def match_db(key_sw, key_sa, db):
    # primary: strand-aware if DB has strand, otherwise strand-agnostic
    if db['has_strand']:
        primary = key_sw in db['sw']
    else:
        primary = key_sa in db['sa']
    agnostic = key_sa in db['sa']
    return primary, agnostic

def sample_from_path(path):
    b = os.path.basename(path)
    if b.endswith('_junctions.tsv'): return b[:-len('_junctions.tsv')]
    if b.endswith('.tsv'): return b[:-4]
    return b

def pct(n, d):
    return round(100.0 * n / d, 4) if d else None

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--inputs', nargs='+', required=True, help='junction TSV files')
    ap.add_argument('--annotation', action='append', default=[], metavar='NAME:TSV', help='annotation intron DB')
    ap.add_argument('--measurement', action='append', default=[], metavar='NAME:TSV', help='measurement junction DB')
    ap.add_argument('--outdir', default='out/junctiondb')
    ap.add_argument('--high-support', type=int, default=3)
    ap.add_argument('--canonical-motif', default='GT-AG')
    ap.add_argument('--keep-classified', action='store_true', help='write per-sample classified TSV.gz')
    args = ap.parse_args()

    annotations = parse_db_args(args.annotation)
    measurements = parse_db_args(args.measurement)
    if not annotations and not measurements:
        raise SystemExit('Need at least one --annotation or --measurement DB')
    all_dbs = annotations + measurements
    os.makedirs(os.path.join(args.outdir, 'results'), exist_ok=True)
    resdir = os.path.join(args.outdir, 'results')

    db_info = []
    for typ, dbs in (('annotation', annotations), ('measurement', measurements)):
        for d in dbs:
            db_info.append({'name': d['name'], 'type': typ, 'path': d['path'], 'sha256': sha256_file(d['path']),
                            'has_strand': d['has_strand'], 'unique_coords': len(d['sa']),
                            'unique_strand_aware': len(d['sw']) if d['has_strand'] else None,
                            'primary_match_mode': 'strand-aware' if d['has_strand'] else 'strand-agnostic (DB has no strand)'})
    json.dump({'databases': db_info, 'high_support': args.high_support, 'canonical_motif': args.canonical_motif},
              open(os.path.join(resdir, 'db_registry.json'), 'w'), indent=2)

    per_sample = {}
    alias_rows = []
    overlap_rows = []
    strata_rows = []
    union_novel_all = Counter()
    all_priority = defaultdict(dict)  # key -> {sample: support}

    for inp in args.inputs:
        sample = sample_from_path(inp)
        counts = Counter()
        db_primary = Counter(); db_agnostic = Counter(); db_sole = Counter(); db_sw_mismatch = Counter()
        pair_inter = Counter()
        strata = Counter()
        novel_keys = set()
        sample_priority_count = 0
        rows = []
        with open(inp) as f:
            header = f.readline().rstrip('\n').split('\t')
            if len(header) < 6:
                raise SystemExit(f'Unexpected header in {inp}: {header}')
            for line in f:
                if not line.strip(): continue
                p = line.rstrip('\n').split('\t')
                if len(p) < 6: continue
                chrom, s, e, strand, support, motif = p[0], int(p[1]), int(p[2]), p[3], int(p[4]), p[5]
                ksw, ksa = (chrom, s, e, strand), (chrom, s, e)
                flags_p = {}; flags_a = {}
                for d in all_dbs:
                    pr, ag = match_db(ksw, ksa, d)
                    flags_p[d['name']] = pr; flags_a[d['name']] = ag
                    if pr: db_primary[d['name']] += 1
                    if ag: db_agnostic[d['name']] += 1
                    if d['has_strand'] and ag and not pr: db_sw_mismatch[d['name']] += 1
                matched_names = [d['name'] for d in all_dbs if flags_p[d['name']]]
                if len(matched_names) == 1: db_sole[matched_names[0]] += 1
                # pair intersections
                names = [d['name'] for d in all_dbs]
                for i in range(len(names)):
                    for j in range(i + 1, len(names)):
                        if flags_p[names[i]] and flags_p[names[j]]:
                            pair_inter[names[i] + '&' + names[j]] += 1
                ann_match = any(flags_p[d['name']] for d in annotations)
                meas_match = any(flags_p[d['name']] for d in measurements)
                ann_sa_match = any(flags_a[d['name']] for d in annotations)
                meas_sa_match = any(flags_a[d['name']] for d in measurements)
                cat = 'annotated' if ann_match else ('known_but_unannotated' if meas_match else 'truly_novel')
                cat_sa = 'annotated' if ann_sa_match else ('known_but_unannotated' if meas_sa_match else 'truly_novel')
                canonical = (motif == args.canonical_motif)
                sup_stratum = 'support_1_2' if support <= 2 else f'support_ge{args.high_support}'
                counts['total'] += 1
                counts['all_dbs'] += 1 if all(flags_p[d['name']] for d in all_dbs) else 0
                counts['all_annotations'] += 1 if (annotations and all(flags_p[d['name']] for d in annotations)) else 0
                counts['all_measurements'] += 1 if (measurements and all(flags_p[d['name']] for d in measurements)) else 0
                counts['any_annotation'] += 1 if ann_match else 0
                counts['any_measurement'] += 1 if meas_match else 0
                counts['both_annotation_measurement'] += 1 if (ann_match and meas_match) else 0
                counts['cat_' + cat] += 1
                counts['cat_sa_' + cat_sa] += 1
                counts['sup1'] += 1 if support == 1 else 0
                counts['sup2'] += 1 if support == 2 else 0
                counts['sup_ge3'] += 1 if support >= args.high_support else 0
                counts['canonical'] += 1 if canonical else 0
                counts['noncanonical'] += 1 if not canonical else 0
                strata[(cat, sup_stratum, 'canonical' if canonical else 'noncanonical')] += 1
                strata[(cat, sup_stratum, 'all')] += 1
                strata[(cat, 'all', 'canonical' if canonical else 'noncanonical')] += 1
                strata[(cat, 'all', 'all')] += 1
                if cat == 'truly_novel':
                    novel_keys.add(ksa)
                    if canonical and support >= args.high_support:
                        sample_priority_count += 1
                        pkey = (chrom, s, e, strand)
                        all_priority[pkey][sample] = support
                if args.keep_classified:
                    row = [sample, chrom, s, e, strand, support, motif,
                           'canonical' if canonical else 'noncanonical', sup_stratum]
                    row += [1 if flags_p[d['name']] else 0 for d in all_dbs]
                    row += [1 if flags_a[d['name']] else 0 for d in all_dbs]
                    row += [1 if ann_match else 0, 1 if meas_match else 0, cat, cat_sa]
                    rows.append('\t'.join(map(str, row)))
        total = counts['total']
        def cp(key): return counts[key]
        per = {
            'input': inp, 'sample': sample, 'rows': total,
            'categories': {c: {'n': counts['cat_'+c], 'pct': pct(counts['cat_'+c], total)} for c in ('annotated','known_but_unannotated','truly_novel')},
            'categories_strand_agnostic_sensitivity': {c: {'n': counts['cat_sa_'+c], 'pct': pct(counts['cat_sa_'+c], total)} for c in ('annotated','known_but_unannotated','truly_novel')},
            'support': {'support_1': counts['sup1'], 'support_2': counts['sup2'], 'support_ge%d'%args.high_support: counts['sup_ge3']},
            'canonical_motif': {'canonical': counts['canonical'], 'noncanonical': counts['noncanonical']},
            'db_primary_matches': dict(db_primary), 'db_agnostic_matches': dict(db_agnostic),
            'db_sole_matches': dict(db_sole), 'db_coord_match_strand_mismatch': dict(db_sw_mismatch),
            'pair_intersections': dict(pair_inter),
            'priority_truly_novel_canonical_support_ge%d'%args.high_support: sample_priority_count,
            'priority_truly_novel_canonical_support_ge%d_pct'%args.high_support: pct(sample_priority_count, total),
            'unique_truly_novel_coordinate_count': len(novel_keys),
        }
        per_sample[sample] = per
        for d in all_dbs:
            alias_rows.append([sample, d['name'], 'annotation' if d in annotations else 'measurement',
                               'yes' if d['has_strand'] else 'no', 'strand-aware' if d['has_strand'] else 'strand-agnostic',
                               db_primary[d['name']], pct(db_primary[d['name']], total),
                               db_agnostic[d['name']], pct(db_agnostic[d['name']], total),
                               db_sole[d['name']], db_sw_mismatch[d['name']] if d['has_strand'] else ''])
        ov = {'sample': sample, 'rows': total}
        for d in all_dbs:
            ov['n_' + d['name']] = db_primary[d['name']]
        # all DB pairs and all-DB intersection
        for k, v in sorted(pair_inter.items()): ov['pair_' + k] = v
        ov['n_any_annotation'] = counts['any_annotation']
        ov['n_any_measurement'] = counts['any_measurement']
        ov['n_both_annotation_measurement'] = counts['both_annotation_measurement']
        ov['n_all_annotations'] = counts['all_annotations']
        ov['n_all_measurements'] = counts['all_measurements']
        ov['n_all_dbs'] = counts['all_dbs']
        ov['n_known_but_unannotated'] = counts['cat_known_but_unannotated']
        ov['n_truly_novel'] = counts['cat_truly_novel']
        ov['n_annotation_strand_agnostic'] = counts['cat_sa_annotated']
        overlap_rows.append(ov)
        for c in ('annotated','known_but_unannotated','truly_novel'):
            for ss, ssname in (('support_1_2','support_1_2'), (f'support_ge{args.high_support}', f'support_ge{args.high_support}'), ('all','all')):
                for canon, canonname in (('canonical','canonical_GT_AG'), ('noncanonical','noncanonical'), ('all','all')):
                    n = strata[(c, ss, canon)]
                    if n:
                        strata_rows.append([sample, c, ssname, canonname, n, pct(n, total)])
        if args.keep_classified:
            outp = os.path.join(resdir, sample + '_junction_db_classified.tsv.gz')
            with gzip.open(outp, 'wt') as g:
                hdr = ['sample','chrom','intron_start','intron_end','strand','support','donor_acceptor','canonical','support_stratum']
                hdr += [d['name']+'_primary' for d in all_dbs] + [d['name']+'_agnostic' for d in all_dbs]
                hdr += ['annotation_any_primary','measurement_any_primary','category_primary','category_strand_agnostic']
                g.write('\t'.join(hdr)+'\n')
                for r in rows: g.write(r+'\n')
            per['classified_tsv_gz'] = outp
        union_novel_all.update(novel_keys.intersection(novel_keys)) # no-op; union tracked below

    # union/overlap across samples for novel keys is not stored globally; priority table is
    # write per-sample summary table
    sample_names = list(per_sample.keys())
    with open(os.path.join(resdir, 'per_sample_summary.tsv'), 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['sample','total_junctions','annotated_n','annotated_pct','known_but_unannotated_n','known_but_unannotated_pct',
                    'truly_novel_n','truly_novel_pct','novel_support1_2','novel_support_ge3','novel_canonical','novel_noncanonical',
                    'annotated_support1_2','annotated_support_ge3','known_support1_2','known_support_ge3',
                    'priority_truly_novel_canonical_support_ge3','priority_pct'])
        strata_map = {(r[0], r[1], r[2], r[3]): r[4] for r in strata_rows}
        for s in sample_names:
            p = per_sample[s]; c = p['categories']
            def st(cat, ss, canon): return strata_map.get((s, cat, ss, canon), 0)
            w.writerow([s, p['rows'], c['annotated']['n'], c['annotated']['pct'], c['known_but_unannotated']['n'], c['known_but_unannotated']['pct'],
                        c['truly_novel']['n'], c['truly_novel']['pct'],
                        st('truly_novel','support_1_2','all'), st('truly_novel','support_ge3','all'),
                        st('truly_novel','all','canonical_GT_AG'), st('truly_novel','all','noncanonical'),
                        st('annotated','support_1_2','all'), st('annotated','support_ge3','all'),
                        st('known_but_unannotated','support_1_2','all'), st('known_but_unannotated','support_ge3','all'),
                        p['priority_truly_novel_canonical_support_ge%d'%args.high_support], p['priority_truly_novel_canonical_support_ge%d_pct'%args.high_support]])
    with open(os.path.join(resdir, 'db_alias_summary.tsv'), 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['sample','db','db_type','has_strand','primary_match_mode','matched_primary_n','matched_primary_pct',
                    'matched_agnostic_n','matched_agnostic_pct','sole_match_n','coordinate_match_strand_mismatch_n'])
        w.writerows(alias_rows)
    with open(os.path.join(resdir, 'db_overlap_summary.tsv'), 'w', newline='') as f:
        keys = []
        for r in overlap_rows:
            for k in r:
                if k not in keys: keys.append(k)
        w = csv.DictWriter(f, fieldnames=keys, delimiter='\t', extrasaction='ignore')
        w.writeheader(); w.writerows(overlap_rows)
    with open(os.path.join(resdir, 'strata_summary.tsv'), 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['sample','category','support_stratum','motif_class','n','pct_of_sample_rows'])
        w.writerows(strata_rows)
    # priority candidate union table
    prio_rows = []
    for (chrom, s, e, strand), smap in all_priority.items():
        prio_rows.append([chrom, s, e, strand, args.canonical_motif, len(smap), max(smap.values()), sum(smap.values()),
                          ';'.join(f'{k}:{v}' for k, v in sorted(smap.items()))])
    prio_rows.sort(key=lambda r: (-r[5], -r[6], -r[7], r[0], r[1], r[2]))
    prio_path = os.path.join(resdir, f'priority_candidates_truly_novel_canonical_GT-AG_support_ge{args.high_support}.tsv')
    with open(prio_path, 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['chrom','intron_start','intron_end','strand','donor_acceptor','n_samples','max_support','total_support','sample_supports'])
        w.writerows(prio_rows)
    # cross-sample priority sharing
    share_dist = Counter(r[5] for r in prio_rows)
    cross = {'samples': sample_names, 'priority_row_count': len(prio_rows),
             'priority_detected_in_n_samples': {str(k): share_dist.get(k, 0) for k in range(1, len(sample_names)+1)},
             'priority_shared_all_samples': share_dist.get(len(sample_names), 0),
             'per_sample_priority_counts': {s: per_sample[s]['priority_truly_novel_canonical_support_ge%d'%args.high_support] for s in sample_names}}
    with open(os.path.join(resdir, 'cross_sample_summary.tsv'), 'w', newline='') as f:
        w = csv.writer(f, delimiter='\t'); w.writerow(['n_samples_detected','priority_candidates'])
        for k in range(1, len(sample_names)+1): w.writerow([k, share_dist.get(k, 0)])
    out = {'sample_summaries': per_sample, 'cross_sample_priority': cross,
           'db_registry': db_info, 'high_support': args.high_support, 'canonical_motif': args.canonical_motif,
           'priority_candidates_tsv': prio_path}
    json.dump(out, open(os.path.join(resdir, 'classification_summary.json'), 'w'), indent=2)
    print('DONE', len(per_sample), 'samples; priority candidates:', len(prio_rows))

if __name__ == '__main__':
    main()
