# Virtual-cell candidate separation gate — summary

- Result schema: `drylab.candidate_gate.result.v1`
- Gate version: `0.1.0`
- `candidates_sha256`: `b94c0a5d00e58fbd87d6c5c0aebe452e4faea83bbd9c4f35a858d099957dc0b6`
- `rules_sha256`: `1c999e7ec11fd0b3c449a816087ea8703bb3261c59afeb5159d9f7669ee856fa`
- `models_sha256`: `65660e682df4dc0513a30f94fce69e2147f9e6c136e26feeef8dc7266d72657d`
- `output_payload_sha256`: `e66c87e58144d7839cae69928e9f8378e9bba7a472fa109bd844188c236dffe8`

## License and release policy

- Public allowed model licenses: apache-2.0, mit, bsd-2-clause, bsd-3-clause, cc0-1.0
- Restricted license patterns: agpl, gpl, health-ai-developer-foundations, unspecified, unknown, internal, non-commercial, cc-by-nc
- Restricted models: personal research allowed = `true`, public release allowed = `false`
- Unknown/unclassified licenses: personal research allowed = `true`, public release allowed = `false` (fail-closed)

## Model candidate separation

| model | license (local evidence) | public release | personal research | reasons |
|---|---|---|---|---|
| cardiac-electrophysiology | GPL-3.0 -> verification/reference only, never redistributed (gitignored) | false | true | restricted_model_license:GPL-3.0 -> verification/reference only, never redistributed (gitignored) |
| catfish-cellflow-surrogate-v1 | internal-derived-unknown-upstream | false | true | unknown_or_unspecified_model_license:internal-derived-unknown-upstream; upstream_public_exclusion:geneformer-v1-10m:unknown_or_unspecified_model_license:unknown |
| cellgemma-e4b | Apache-2.0 | true | true | - |
| chemdfm-v1.5-8b | AGPL-3.0 | false | true | restricted_model_license:AGPL-3.0 |
| geneformer-v1-10m | unknown | false | true | unknown_or_unspecified_model_license:unknown |
| geneformer-v2-104m | unknown | false | true | unknown_or_unspecified_model_license:unknown |
| ohara-rudy-cipa-v1-2017 | unspecified in the workspace (no license statement) -> do not redistribute; gitignored | false | true | unknown_or_unspecified_model_license:unspecified in the workspace (no license statement) -> do not redistribute; gitignored |
| txgemma-2b-predict | Health AI Developer Foundations | false | true | restricted_model_license:Health AI Developer Foundations |
| virtual-cell-transcriptome-diffusion | internal-no-license-file | false | true | unknown_or_unspecified_model_license:internal-no-license-file |

## Perturbation candidate summary

| kind | total | selected | public | private_only | rejected |
|---|---|---|---|---|---|
| all | 394 | 80 | 30 | 50 | 314 |
| drug | 94 | 30 | 30 | 0 | 64 |
| gene | 300 | 50 | 0 | 50 | 250 |

## Policy rules applied

- `drug`: top_k=30, rank_by=`mw` (asc)
  - required_fields: status, mw, logp, tpsa, hbd, hba
  - bounds: hba>=0, hbd>=0, mw>=100, hba<=10, hbd<=5, logp<=5, mw<=500, rotatable_bonds<=10, tpsa<=140
  - allowed_values: status in [MAPPED]
- `gene`: top_k=50, rank_by=`control_mean` (desc)
  - required_fields: control_mean, control_var
  - bounds: control_mean>=0.5, control_var>=0, control_mean<=10

## Public candidates

- `drug` Adenine rank=1 mw=135.12999999999997 obligations=attribution,share_alike
- `drug` Salicylic acid rank=2 mw=138.12199999999999 obligations=attribution,share_alike
- `drug` 8-Hydroxyquinoline rank=3 mw=145.16099999999997 obligations=attribution,share_alike
- `drug` Thymol rank=4 mw=150.22099999999998 obligations=attribution,share_alike
- `drug` Allantoin rank=5 mw=158.117 obligations=attribution,share_alike
- `drug` Sodium Salicylate rank=6 mw=160.10399999999998 obligations=attribution,share_alike
- `drug` Pyridoxine rank=7 mw=169.17999999999998 obligations=attribution,share_alike
- `drug` Pyridoxine (hydrochloride) rank=8 mw=169.17999999999998 obligations=attribution,share_alike
- `drug` Norepinephrine (hydrochloride) rank=9 mw=169.18 obligations=attribution,share_alike
- `drug` Gallic acid rank=10 mw=170.11999999999998 obligations=attribution,share_alike
- `drug` Gallic acid (hydrate) rank=11 mw=170.11999999999998 obligations=attribution,share_alike
- `drug` Hexylresorcinol rank=12 mw=194.274 obligations=attribution,share_alike
- `drug` Lipoic acid rank=13 mw=206.33199999999994 obligations=attribution,share_alike
- `drug` Ciclopirox rank=14 mw=207.27299999999994 obligations=attribution,share_alike
- `drug` Resveratrol rank=15 mw=228.24699999999999 obligations=attribution,share_alike
- `drug` Clonidine (hydrochloride) rank=16 mw=230.09799999999998 obligations=attribution,share_alike
- `drug` Lidocaine (hydrochloride) rank=17 mw=234.343 obligations=attribution,share_alike
- `drug` Anethole trithione rank=18 mw=240.374 obligations=attribution,share_alike
- `drug` Busulfan rank=19 mw=246.30599999999998 obligations=attribution,share_alike
- `drug` Gemfibrozil rank=20 mw=250.33799999999994 obligations=attribution,share_alike
- `drug` Adenosine rank=21 mw=267.245 obligations=attribution,share_alike
- `drug` Sulfisoxazole rank=22 mw=267.31 obligations=attribution,share_alike
- `drug` Riluzole hydrochloride rank=23 mw=270.66299999999995 obligations=attribution,share_alike
- `drug` Tolcapone rank=24 mw=273.244 obligations=attribution,share_alike
- `drug` Trifluridine rank=25 mw=296.201 obligations=attribution,share_alike
- `drug` Tofacitinib rank=26 mw=312.3770000000001 obligations=attribution,share_alike
- `drug` Tofacitinib (citrate) rank=27 mw=312.3770000000001 obligations=attribution,share_alike
- `drug` Olanzapine rank=28 mw=312.4420000000001 obligations=attribution,share_alike
- `drug` Fluvoxamine (maleate) rank=29 mw=318.339 obligations=attribution,share_alike
- `drug` Acetohexamide rank=30 mw=324.40200000000016 obligations=attribution,share_alike

## Private-only candidates (personal research allowed, public excluded)

- count: 50 (gene=50)
- `gene` VIM rank=1 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` HMGB2 rank=2 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` HDAC1 rank=3 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` MARCKSL1 rank=4 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` DCK rank=5 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` STAU2 rank=6 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` GPBP1L1 rank=7 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` DEK rank=8 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` PA2G4 rank=9 reason=`data_license_not_public_cleared:internal-research-only`
- `gene` C11orf58 rank=10 reason=`data_license_not_public_cleared:internal-research-only`
- ... 40 more private-only candidates

## Exclusion reason counts

### model_public_exclusion_reason_counts

- `restricted_model_license:AGPL-3.0`: 1
- `restricted_model_license:GPL-3.0 -> verification/reference only, never redistributed (gitignored)`: 1
- `restricted_model_license:Health AI Developer Foundations`: 1
- `unknown_or_unspecified_model_license:internal-derived-unknown-upstream`: 1
- `unknown_or_unspecified_model_license:internal-no-license-file`: 1
- `unknown_or_unspecified_model_license:unknown`: 2
- `unknown_or_unspecified_model_license:unspecified in the workspace (no license statement) -> do not redistribute; gitignored`: 1
- `upstream_public_exclusion:geneformer-v1-10m:unknown_or_unspecified_model_license:unknown`: 1

### candidate_public_exclusion_reason_counts

- `data_license_not_public_cleared:internal-research-only`: 300
- `model_public_exclusion:virtual-cell-transcriptome-diffusion:unknown_or_unspecified_model_license:internal-no-license-file`: 300

### candidate_rejection_reason_counts

- `above_max:hba=11 (max 10)`: 1
- `above_max:hba=13 (max 10)`: 1
- `above_max:hba=14 (max 10)`: 3
- `above_max:hba=15 (max 10)`: 1
- `above_max:hba=16 (max 10)`: 3
- `above_max:hbd=10 (max 5)`: 1
- `above_max:hbd=17 (max 5)`: 1
- `above_max:hbd=6 (max 5)`: 3
- `above_max:hbd=8 (max 5)`: 4
- `above_max:hbd=9 (max 5)`: 2
- `above_max:logp=5.093080000000005 (max 5)`: 1
- `above_max:logp=5.144700000000002 (max 5)`: 1
- `above_max:logp=5.228400000000005 (max 5)`: 1
- `above_max:logp=5.307700000000004 (max 5)`: 1
- `above_max:logp=5.376700000000004 (max 5)`: 1
- `above_max:logp=5.602600000000005 (max 5)`: 1
- `above_max:logp=5.666100000000006 (max 5)`: 1
- `above_max:logp=5.722400000000007 (max 5)`: 1
- `above_max:logp=5.750840000000004 (max 5)`: 1
- `above_max:logp=5.905200000000007 (max 5)`: 1
- `above_max:logp=5.932480000000006 (max 5)`: 1
- `above_max:logp=5.938620000000005 (max 5)`: 1
- `above_max:logp=6.180600000000006 (max 5)`: 1
- `above_max:logp=6.412600000000007 (max 5)`: 1
- `above_max:logp=6.445800000000009 (max 5)`: 1
- `above_max:logp=6.859400000000011 (max 5)`: 1
- `above_max:logp=6.87390000000001 (max 5)`: 1
- `above_max:mw=1030.3029999999999 (max 500)`: 1
- `above_max:mw=1047.2269999999999 (max 500)`: 1
- `above_max:mw=1269.4330000000004 (max 500)`: 1
- `above_max:mw=516.7190000000004 (max 500)`: 1
- `above_max:mw=525.6570000000003 (max 500)`: 1
- `above_max:mw=530.5140000000001 (max 500)`: 1
- `above_max:mw=536.5450000000003 (max 500)`: 1
- `above_max:mw=545.6290000000006 (max 500)`: 1
- `above_max:mw=551.7690000000002 (max 500)`: 1
- `above_max:mw=557.0540000000001 (max 500)`: 1
- `above_max:mw=592.6930000000003 (max 500)`: 1
- `above_max:mw=604.1300000000001 (max 500)`: 1
- `above_max:mw=606.7190000000004 (max 500)`: 1
- `above_max:mw=608.7350000000004 (max 500)`: 1
- `above_max:mw=623.6420000000002 (max 500)`: 1
- `above_max:mw=625.5620000000002 (max 500)`: 1
- `above_max:mw=653.5800000000003 (max 500)`: 1
- `above_max:mw=670.8550000000001 (max 500)`: 1
- `above_max:mw=720.9620000000002 (max 500)`: 1
- `above_max:mw=748.9960000000002 (max 500)`: 1
- `above_max:mw=766.8080000000006 (max 500)`: 1
- `above_max:mw=767.9060000000001 (max 500)`: 1
- `above_max:mw=807.8900000000004 (max 500)`: 1
- `above_max:mw=857.0039999999995 (max 500)`: 1
- `above_max:mw=888.9289999999999 (max 500)`: 1
- `above_max:mw=909.0680000000003 (max 500)`: 1
- `above_max:mw=914.1870000000001 (max 500)`: 1
- `above_max:rotatable_bonds=11 (max 10)`: 3
- `above_max:rotatable_bonds=12 (max 10)`: 4
- `above_max:rotatable_bonds=13 (max 10)`: 1
- `above_max:rotatable_bonds=14 (max 10)`: 1
- `above_max:rotatable_bonds=16 (max 10)`: 1
- `above_max:rotatable_bonds=17 (max 10)`: 2
- `above_max:rotatable_bonds=19 (max 10)`: 1
- `above_max:rotatable_bonds=20 (max 10)`: 1
- `above_max:rotatable_bonds=31 (max 10)`: 1
- `above_max:tpsa=145.78 (max 140)`: 1
- `above_max:tpsa=145.91 (max 140)`: 1
- `above_max:tpsa=146.13000000000002 (max 140)`: 1
- `above_max:tpsa=152.69 (max 140)`: 1
- `above_max:tpsa=158.82 (max 140)`: 1
- `above_max:tpsa=163.18 (max 140)`: 1
- `above_max:tpsa=166.74999999999997 (max 140)`: 1
- `above_max:tpsa=176.60999999999999 (max 140)`: 1
- `above_max:tpsa=180.07999999999998 (max 140)`: 1
- `above_max:tpsa=181.61999999999998 (max 140)`: 1
- `above_max:tpsa=187.12 (max 140)`: 1
- `above_max:tpsa=195.42999999999995 (max 140)`: 1
- `above_max:tpsa=213.28 (max 140)`: 1
- `above_max:tpsa=216.5 (max 140)`: 1
- `above_max:tpsa=217.31 (max 140)`: 1
- `above_max:tpsa=224.44999999999996 (max 140)`: 1
- `above_max:tpsa=228.69999999999996 (max 140)`: 1
- `above_max:tpsa=241.95999999999992 (max 140)`: 1
- `above_max:tpsa=250.90999999999997 (max 140)`: 1
- `above_max:tpsa=252.18 (max 140)`: 1
- `above_max:tpsa=253.11 (max 140)`: 1
- `above_max:tpsa=267.4 (max 140)`: 1
- `above_max:tpsa=281.2 (max 140)`: 1
- `above_max:tpsa=337.03999999999996 (max 140)`: 1
- `above_max:tpsa=389.03 (max 140)`: 1
- `above_max:tpsa=495.8899999999999 (max 140)`: 1
- `below_min:control_mean=0.0001506841799709946 (min 0.5)`: 1
- `below_min:control_mean=0.0017015988705679774 (min 0.5)`: 1
- `below_min:control_mean=0.006200151052325964 (min 0.5)`: 1
- `below_min:control_mean=0.008545665070414543 (min 0.5)`: 1
- `below_min:control_mean=0.01996857486665249 (min 0.5)`: 1
- `below_min:control_mean=0.020677173510193825 (min 0.5)`: 1
- `below_min:control_mean=0.02146892063319683 (min 0.5)`: 1
- `below_min:control_mean=0.026579326018691063 (min 0.5)`: 1
- `below_min:control_mean=0.05955479294061661 (min 0.5)`: 1
- `below_min:control_mean=0.07285952568054199 (min 0.5)`: 1
- `below_min:control_mean=0.09076730906963348 (min 0.5)`: 1
- `below_min:control_mean=0.10631711035966873 (min 0.5)`: 1
- `below_min:control_mean=0.1280640959739685 (min 0.5)`: 1
- `below_min:control_mean=0.12811307609081268 (min 0.5)`: 1
- `below_min:control_mean=0.13151909410953522 (min 0.5)`: 1
- `below_min:control_mean=0.1441093236207962 (min 0.5)`: 1
- `below_min:control_mean=0.14687630534172058 (min 0.5)`: 1
- `below_min:control_mean=0.15686345100402832 (min 0.5)`: 1
- `below_min:control_mean=0.1577213704586029 (min 0.5)`: 1
- `below_min:control_mean=0.1659483164548874 (min 0.5)`: 1
- `below_min:control_mean=0.1720821112394333 (min 0.5)`: 1
- `below_min:control_mean=0.17605824768543243 (min 0.5)`: 1
- `below_min:control_mean=0.17862433195114136 (min 0.5)`: 1
- `below_min:control_mean=0.18192864954471588 (min 0.5)`: 1
- `below_min:control_mean=0.20993106067180634 (min 0.5)`: 1
- `below_min:control_mean=0.2199578583240509 (min 0.5)`: 1
- `below_min:control_mean=0.2218901515007019 (min 0.5)`: 1
- `below_min:control_mean=0.23182284832000732 (min 0.5)`: 1
- `below_min:control_mean=0.23968414962291718 (min 0.5)`: 1
- `below_min:control_mean=0.24204516410827637 (min 0.5)`: 1
- `below_min:control_mean=0.2685248851776123 (min 0.5)`: 1
- `below_min:control_mean=0.28122690320014954 (min 0.5)`: 1
- `below_min:control_mean=0.2856728434562683 (min 0.5)`: 1
- `below_min:control_mean=0.2871094048023224 (min 0.5)`: 1
- `below_min:control_mean=0.29254356026649475 (min 0.5)`: 1
- `below_min:control_mean=0.2925533652305603 (min 0.5)`: 1
- `below_min:control_mean=0.301929235458374 (min 0.5)`: 1
- `below_min:control_mean=0.3050215244293213 (min 0.5)`: 1
- `below_min:control_mean=0.3068300485610962 (min 0.5)`: 1
- `below_min:control_mean=0.3073600232601166 (min 0.5)`: 1
- `below_min:control_mean=0.31128042936325073 (min 0.5)`: 1
- `below_min:control_mean=0.31201425194740295 (min 0.5)`: 1
- `below_min:control_mean=0.3186495304107666 (min 0.5)`: 1
- `below_min:control_mean=0.32043206691741943 (min 0.5)`: 1
- `below_min:control_mean=0.3209075927734375 (min 0.5)`: 1
- `below_min:control_mean=0.3280382454395294 (min 0.5)`: 1
- `below_min:control_mean=0.32858753204345703 (min 0.5)`: 1
- `below_min:control_mean=0.3319675922393799 (min 0.5)`: 1
- `below_min:control_mean=0.3320751190185547 (min 0.5)`: 1
- `below_min:control_mean=0.3396347761154175 (min 0.5)`: 1
- `below_min:control_mean=0.3441247344017029 (min 0.5)`: 1
- `below_min:control_mean=0.3445049226284027 (min 0.5)`: 1
- `below_min:control_mean=0.3449276089668274 (min 0.5)`: 1
- `below_min:control_mean=0.3473678529262543 (min 0.5)`: 1
- `below_min:control_mean=0.3566000759601593 (min 0.5)`: 1
- `below_min:control_mean=0.36054718494415283 (min 0.5)`: 1
- `below_min:control_mean=0.36241254210472107 (min 0.5)`: 1
- `below_min:control_mean=0.36244913935661316 (min 0.5)`: 1
- `below_min:control_mean=0.36567914485931396 (min 0.5)`: 1
- `below_min:control_mean=0.3660854697227478 (min 0.5)`: 1
- `below_min:control_mean=0.369215190410614 (min 0.5)`: 1
- `below_min:control_mean=0.37120047211647034 (min 0.5)`: 1
- `below_min:control_mean=0.3740410804748535 (min 0.5)`: 1
- `below_min:control_mean=0.3838631510734558 (min 0.5)`: 1
- `below_min:control_mean=0.39450669288635254 (min 0.5)`: 1
- `below_min:control_mean=0.395877480506897 (min 0.5)`: 1
- `below_min:control_mean=0.3984389007091522 (min 0.5)`: 1
- `below_min:control_mean=0.40067994594573975 (min 0.5)`: 1
- `below_min:control_mean=0.40403851866722107 (min 0.5)`: 1
- `below_min:control_mean=0.4043717086315155 (min 0.5)`: 1
- `below_min:control_mean=0.4052351713180542 (min 0.5)`: 1
- `below_min:control_mean=0.41479483246803284 (min 0.5)`: 1
- `below_min:control_mean=0.41577133536338806 (min 0.5)`: 1
- `below_min:control_mean=0.415833443403244 (min 0.5)`: 1
- `below_min:control_mean=0.4269311726093292 (min 0.5)`: 1
- `below_min:control_mean=0.42791616916656494 (min 0.5)`: 1
- `below_min:control_mean=0.42872947454452515 (min 0.5)`: 1
- `below_min:control_mean=0.43180525302886963 (min 0.5)`: 1
- `below_min:control_mean=0.43247053027153015 (min 0.5)`: 1
- `below_min:control_mean=0.4379958510398865 (min 0.5)`: 1
- `below_min:control_mean=0.4412401020526886 (min 0.5)`: 1
- `below_min:control_mean=0.44175174832344055 (min 0.5)`: 1
- `below_min:control_mean=0.44699686765670776 (min 0.5)`: 1
- `below_min:control_mean=0.4520852863788605 (min 0.5)`: 1
- `below_min:control_mean=0.45799919962882996 (min 0.5)`: 1
- `below_min:control_mean=0.4624336063861847 (min 0.5)`: 1
- `below_min:control_mean=0.4672999978065491 (min 0.5)`: 1
- `below_min:control_mean=0.47201406955718994 (min 0.5)`: 1
- `below_min:control_mean=0.4756307899951935 (min 0.5)`: 1
- `below_min:control_mean=0.47630900144577026 (min 0.5)`: 1
- `below_min:control_mean=0.4818460941314697 (min 0.5)`: 1
- `below_min:control_mean=0.4859123229980469 (min 0.5)`: 1
- `below_min:control_mean=0.48657116293907166 (min 0.5)`: 1
- `below_min:control_mean=0.48790907859802246 (min 0.5)`: 1
- `below_min:control_mean=0.48913249373435974 (min 0.5)`: 1
- `below_min:control_mean=0.48946675658226013 (min 0.5)`: 1
- `below_min:control_mean=0.4977478086948395 (min 0.5)`: 1
- `below_min:control_mean=0.49971091747283936 (min 0.5)`: 1
- `below_min:mw=77.152 (min 100)`: 1
- `below_top_k:rank=100>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=101>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=102>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=103>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=104>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=105>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=106>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=107>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=108>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=109>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=110>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=111>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=112>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=113>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=114>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=115>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=116>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=117>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=118>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=119>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=120>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=121>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=122>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=123>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=124>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=125>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=126>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=127>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=128>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=129>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=130>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=131>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=132>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=133>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=134>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=135>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=136>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=137>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=138>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=139>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=140>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=141>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=142>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=143>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=144>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=145>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=146>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=147>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=148>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=149>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=150>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=151>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=152>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=153>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=154>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=155>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=156>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=157>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=158>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=159>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=160>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=161>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=162>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=163>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=164>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=165>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=166>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=167>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=168>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=169>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=170>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=171>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=172>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=173>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=174>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=175>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=176>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=177>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=178>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=179>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=180>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=181>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=182>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=183>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=184>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=185>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=186>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=187>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=188>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=189>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=190>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=191>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=192>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=193>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=194>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=195>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=196>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=197>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=198>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=199>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=200>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=201>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=202>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=31>top_k=30 by mw asc`: 1
- `below_top_k:rank=32>top_k=30 by mw asc`: 1
- `below_top_k:rank=33>top_k=30 by mw asc`: 1
- `below_top_k:rank=34>top_k=30 by mw asc`: 1
- `below_top_k:rank=35>top_k=30 by mw asc`: 1
- `below_top_k:rank=36>top_k=30 by mw asc`: 1
- `below_top_k:rank=37>top_k=30 by mw asc`: 1
- `below_top_k:rank=38>top_k=30 by mw asc`: 1
- `below_top_k:rank=39>top_k=30 by mw asc`: 1
- `below_top_k:rank=40>top_k=30 by mw asc`: 1
- `below_top_k:rank=41>top_k=30 by mw asc`: 1
- `below_top_k:rank=42>top_k=30 by mw asc`: 1
- `below_top_k:rank=43>top_k=30 by mw asc`: 1
- `below_top_k:rank=44>top_k=30 by mw asc`: 1
- `below_top_k:rank=45>top_k=30 by mw asc`: 1
- `below_top_k:rank=46>top_k=30 by mw asc`: 1
- `below_top_k:rank=47>top_k=30 by mw asc`: 1
- `below_top_k:rank=51>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=52>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=53>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=54>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=55>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=56>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=57>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=58>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=59>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=60>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=61>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=62>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=63>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=64>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=65>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=66>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=67>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=68>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=69>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=70>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=71>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=72>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=73>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=74>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=75>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=76>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=77>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=78>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=79>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=80>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=81>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=82>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=83>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=84>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=85>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=86>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=87>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=88>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=89>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=90>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=91>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=92>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=93>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=94>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=95>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=96>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=97>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=98>top_k=50 by control_mean desc`: 1
- `below_top_k:rank=99>top_k=50 by control_mean desc`: 1

## Notes and limits

- License facts come only from local model-store metadata/README files. Unknown or unclassified licenses fail closed for public release and require legal review.
- Restricted-license models can stay in the personal-research output, but every such candidate is marked `private_only` with an explicit exclusion reason and cannot enter public output.
- Candidate policy bounds are transparent screening rules, not biological efficacy claims.
- Same input files produce the same canonical `output_payload_sha256`; runtime metrics live only in `state.json`.
