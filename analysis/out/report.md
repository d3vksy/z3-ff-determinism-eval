# Numbers recomputed from the result CSV files

## Integrity (main)

| item | value |
|---|---|
| rows | 2342 |
| duplicate rows | 0 |
| pairs whose status differs between runs | 0 |
| sat rows / model check ok | 333 / 333 |
| statuses other than sat, unsat, timeout, memout | 0 |
| timeout runs / min cpu:wall | 285 / 0.9980 |
| queries (B1, C1, both) | 170 (132, 45, 7) |
| free-output queries (B1, C1) | 6 (2, 4) |

## Table 4: results per configuration (first run)

| tier | config | sat (structural) | unsat | solved | timeout | memout | PAR-2 (s) |
|---|---|---|---|---|---|---|---|
| B1 (132) | z3ff | 8 (2) | 75 | 83 | 21 | 28 | 222.8 |
| B1 (132) | z3ff_nouniq | 8 (2) | 75 | 83 | 21 | 28 | 222.8 |
| B1 (132) | cvc5ff_gb | 8 (2) | 55 | 63 | 57 | 12 | 317.0 |
| B1 (132) | cvc5ff_split | 4 (1) | 63 | 67 | 57 | 8 | 296.5 |
| B1 (132) | cvc5ff_split_bitsum | 4 (1) | 63 | 67 | 57 | 8 | 296.5 |
| C1 (45) | z3ff | 14 (3) | 11 | 25 | 10 | 10 | 269.5 |
| C1 (45) | z3ff_nouniq | 14 (3) | 11 | 25 | 10 | 10 | 269.5 |
| C1 (45) | cvc5ff_gb | 12 (1) | 4 | 16 | 16 | 13 | 388.8 |
| C1 (45) | cvc5ff_split | 10 (1) | 6 | 16 | 19 | 10 | 389.5 |
| C1 (45) | cvc5ff_split_bitsum | 10 (1) | 6 | 16 | 19 | 10 | 389.4 |
| all (170) | z3ff | 18 (5) | 86 | 104 | 31 | 35 | 233.7 |
| all (170) | z3ff_nouniq | 18 (5) | 86 | 104 | 31 | 35 | 233.7 |
| all (170) | cvc5ff_gb | 16 (3) | 59 | 75 | 70 | 25 | 338.5 |
| all (170) | cvc5ff_split | 12 (2) | 69 | 81 | 71 | 18 | 315.7 |
| all (170) | cvc5ff_split_bitsum | 12 (2) | 69 | 81 | 71 | 18 | 315.7 |

## Agreement and overlap

| item | value |
|---|---|
| answered by Z3 and cvc5 | 83 |
| cvc5 union | 88 |
| any | 109 |
| none | 61 |
| Z3 only (unsat, structural sat, other sat) | 21 (19, 2, 0) |
| cvc5 only | 5 |
| gb only / split only | 7 / 13 |
| queries with both sat and unsat among all 7 configs | 0 |
| z3ff vs z3ff_nouniq: queries with different status | 0 |
| split vs split+bitsum: queries with different status | 0 |
| non-structural sat: z3ff / gb / split | 13 / 13 / 10 |
| non-structural sat: z3ff set equals gb set | True |
| cvc5-only sat queries | 0 |

| cvc5-only query | tier | solved by | answer | z3ff |
|---|---|---|---|---|
| b1:circomlib/BabyDbl@babyjub | B1 | cvc5ff_gb | unsat | memout |
| b1:circomlib/CompConstant@compconstant | B1 | cvc5ff_split+cvc5ff_split_bitsum | unsat | timeout |
| b1:circomlib/Sign@sign | B1 | cvc5ff_split+cvc5ff_split_bitsum | unsat | timeout |
| b1:circomlibex/Num2BitsNeg@bitify@circomlib_8 | B1 | cvc5ff_gb+cvc5ff_split+cvc5ff_split_bitsum | unsat | timeout |
| c1:inference-labs-inc__subnet-2-circom__koukyosyumei_clamp_comparator_overflow | C1 | cvc5ff_split+cvc5ff_split_bitsum | unsat | timeout |

## Solve times (median of three runs)

| config | solved | <= 1 s | > 1 s | max (s) | in 250-300 s |
|---|---|---|---|---|---|
| z3ff | 104 | 99 | 5 | 101.86 | 0 |
| z3ff_nouniq | 104 | 99 | 5 | 101.16 | 0 |
| cvc5ff_gb | 75 | 61 | 14 | 151.08 | 0 |
| cvc5ff_split | 81 | 71 | 10 | 95.89 | 0 |
| cvc5ff_split_bitsum | 81 | 71 | 10 | 95.47 | 0 |

| z3ff > 1 s | tier | query |
|---|---|---|
| 4.16 | C1 | c1:selfxyz__self__zksecurity_missing_boolean_constraints_in_the_merkle_tree_path_leads_to_an_attacker_being_able_to_craft_a_fake_merkle_proof_for_an_arbitrary_leaf |
| 5.05 | C1 | c1:succinctlabs__telepathy-circuits__veridise_template_CoreVerifyPubkeyG1_does_not_perform_input_validation_simplified |
| 6.59 | C1 | c1:worm-privacy__proof-of-burn__koukyosyumei_spend_missing_range_check |
| 7.83 | C1 | c1:Unirep__Unirep__veridise_missing_range_checks_on_comparison_circuits |
| 101.86 | C1 | c1:semaphore-protocol__semaphore__veridise_no_zero_value_validation |

B1 queries solved by split: 67; time sum split 137.8 s, split+bitsum 138.6 s

| memout rows (first run, main configs) | how the solver ended | rows |
|---|---|---|
| cvc5 | exit 1 | 29 |
| cvc5 | signal 6 | 32 |
| z3ff | exit 101 | 70 |

## B1 templates

templates: 72; largest: Pedersen 20, Num2BitsNeg 10, Num2Bits 10, Bits2Num 10

| config | all instances solved | no instance solved |
|---|---|---|
| z3ff | 48 | 21 |
| cvc5ff_gb | 39 | 25 |
| cvc5ff_split | 39 | 28 |

B1 Z3-only queries: 13 from 8 templates; B1 cvc5-only: 4 from 4 templates

## Table 5: confirmation of unsat answers

| group | queries | all | some | none | out of scope | proved by propagation | certified or proved |
|---|---|---|---|---|---|---|---|
| both | 67 | 53 | 1 | 13 | 0 | 58 | 66 |
| Z3 only | 19 | 0 | 0 | 16 | 3 | 18 | 18 |
| cvc5 only | 5 | 0 | 1 | 4 | 0 | 2 | 2 |
| total | 91 | 53 | 2 | 33 | 3 | 78 | 86 |

| propagation check | value |
|---|---|
| circuits proved deterministic | 87 of 170 |
| queries with a sat answer that are proved (must be 0) | 0 |
| unsat queries: certified only / proved only / both | 8 / 33 / 45 |
| queries without an answer that are proved | 9 of 61 |

| proved without a solver answer | tier | constraints | z3ff | gb | split |
|---|---|---|---|---|---|
| b1:circomlibex/Main@main@circomlib | B1 | 204465 | memout | memout | timeout |
| b1:circomlibex/Num2Bits@bitify@circomlib_128 | B1 | 129 | timeout | timeout | timeout |
| b1:circomlibex/Num2Bits@bitify@circomlib_253 | B1 | 254 | timeout | timeout | timeout |
| b1:circomlibex/Sha256_2@sha256_2@circomlib | B1 | 204462 | memout | memout | timeout |
| b1:circomlibex/Sha256compression@sha256compression@circomlib | B1 | 202784 | memout | memout | timeout |
| b1:circomlibex/SigmaPlus@sigmaplus@circomlib | B1 | 1027 | timeout | timeout | timeout |
| b1:circomlibex/T1@t1@circomlib | B1 | 772 | timeout | timeout | timeout |
| b1:circomlibex/T2@t2@circomlib | B1 | 706 | timeout | timeout | timeout |
| c1:Moonsong-Labs__zksync-social-login-circuit__openzeppelin_non_determinism_of_some_inputs | C1 | 103520 | timeout | memout | memout |

| unsat, neither certified nor proved | tier | group | certificate |
|---|---|---|---|
| b1:circomlib/BabyDbl@babyjub | B1 | cvc5 only | some |
| b1:circomlibex/Num2BitsNeg@bitify@circomlib_8 | B1 | cvc5 only | none |
| c1:banyancomputer__hot-proofs-blake3-circom__koukyosyumei_checkdepth_comparator_overflow | C1 | both | some |
| c1:inference-labs-inc__subnet-2-circom__koukyosyumei_clamp_comparator_overflow | C1 | cvc5 only | none |
| c1:selfxyz__self__zksecurity_missing_boolean_constraints_in_the_merkle_tree_path_leads_to_an_attacker_being_able_to_craft_a_fake_merkle_proof_for_an_arbitrary_leaf | C1 | Z3 only | out of scope |

| item | value |
|---|---|
| certificate rows | 676 |
| valid certificates (unsat queries / sat controls) | 84 (81 / 3) |
| issued certificates rejected by the checker | 0 |
| result counts | budget 54, certificate 84, no_refutation 346, size_exceeded 4, skipped_after_budget 188 |
| sat control queries / fully certified | 18 / 0 |

unsat queries not fully certified: 38 (budget 34, no refutation 1, out of scope 3)

B1 fully certified: 51 queries, constraints 1-114, median 4
B1 not fully certified: 28 queries, constraints 9-1502, median 37.5

| Z3-only unsat | tier | constraints | certificate | propagation | nobit | alloff |
|---|---|---|---|---|---|---|
| b1:circomlib/Poseidon@poseidon | B1 | 761 | none | proved | unsat | unsat |
| b1:circomlibex/BinSub@binsub@circomlib_16 | B1 | 18 | none | proved | unsat | unsat |
| b1:circomlibex/BinSum@binsum@circomlib_32_2 | B1 | 34 | none | proved | unsat | unsat |
| b1:circomlibex/BinSum@binsum@circomlib_32_5 | B1 | 36 | none | proved | unsat | unsat |
| b1:circomlibex/Num2Bits@bitify@circomlib_16 | B1 | 17 | none | proved | unsat | unsat |
| b1:circomlibex/Num2Bits@bitify@circomlib_32 | B1 | 33 | none | proved | unsat | unsat |
| b1:circomlibex/Num2Bits@bitify@circomlib_64 | B1 | 65 | none | proved | unsat | unsat |
| b1:circomlibex/SMTHash1@smthash_mimc@circomlib | B1 | 740 | none | proved | unsat | unsat |
| b1:circomlibex/SMTHash1@smthash_poseidon@circomlib | B1 | 930 | none | proved | unsat | unsat |
| b1:circomlibex/SMTHash2@smthash_mimc@circomlib | B1 | 740 | none | proved | unsat | unsat |
| b1:circomlibex/SMTHash2@smthash_poseidon@circomlib | B1 | 764 | none | proved | unsat | unsat |
| b1:circomlibex/SMTProcessorLevel@smtprocessorlevel@circomlib | B1 | 1502 | none | proved | unsat | unsat |
| b1:circomlibex/SMTVerifierLevel@smtverifierlevel@circomlib | B1 | 751 | none | proved | unsat | unsat |
| c1:Rate-Limiting-Nullifier__circom-rln__veridise_spammers_may_slash_themselves | C1 | 581 | none | proved | unsat | unsat |
| c1:Unirep__Unirep__veridise_missing_range_checks_on_comparison_circuits | C1 | 1981 | none | proved | unsat | unsat |
| c1:selfxyz__self__zksecurity_missing_boolean_constraints_in_the_merkle_tree_path_leads_to_an_attacker_being_able_to_craft_a_fake_merkle_proof_for_an_arbitrary_leaf | C1 | 3136 | out of scope | no | unsat | unsat |
| c1:selfxyz__self__zksecurity_second_pre_image_attacks_on_packbytesandposeidon_may_be_used_to_register_arbitrary_passports_and_dsc_certificates | C1 | 1168 | none | proved | unsat | unsat |
| c1:semaphore-protocol__semaphore__veridise_no_zero_value_validation | C1 | 17689 | out of scope | proved | unsat | unsat |
| c1:worm-privacy__proof-of-burn__koukyosyumei_spend_missing_range_check | C1 | 3804 | out of scope | proved | unsat | unsat |

## Ablation

| config | queries | sat | unsat | solved | timeout | memout | PAR-2 (s) |
|---|---|---|---|---|---|---|---|
| z3ff_nobit | 104 | 18 | 76 | 94 | 10 | 0 | 59.0 |
| z3ff_alloff | 104 | 17 | 86 | 103 | 1 | 0 | 7.0 |

| lost by z3ff_nobit | tier | status | gb | split | other ablation |
|---|---|---|---|---|---|
| b1:circomlibex/GreaterEqThan@comparators@circomlib_16 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/GreaterEqThan@comparators@circomlib_32 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/GreaterEqThan@comparators@circomlib_8 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/GreaterThan@comparators@circomlib_16 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/GreaterThan@comparators@circomlib_32 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/GreaterThan@comparators@circomlib_8 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/LessEqThan@comparators@circomlib_16 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/LessEqThan@comparators@circomlib_32 | B1 | timeout | timeout | unsat | unsat |
| b1:circomlibex/LessEqThan@comparators@circomlib_8 | B1 | timeout | timeout | unsat | unsat |
| c1:banyancomputer__hot-proofs-blake3-circom__koukyosyumei_checkdepth_comparator_overflow | C1 | timeout | timeout | unsat | unsat |

| lost by z3ff_alloff | tier | status | gb | split | other ablation |
|---|---|---|---|---|---|
| b1:circomlib/Pedersen@pedersen | B1 | timeout | sat | timeout | sat |

queries whose answer changed between sat and unsat under ablation: 0

## C1

| item | value |
|---|---|
| sat by any config (structural) | 14 (3) |
| non-structural sat: z3ff / gb / split | 11 / 11 / 9 |
| structural sat: z3ff / any cvc5 | 3 / 1 |
| unsat: Z3 only / cvc5 only (configs) | 6 / 1 (cvc5ff_split+cvc5ff_split_bitsum) |
| Z3-only unsat: certificate verdicts | {'none': 3, 'out of scope': 3} |
| solved by no config | 19 |

## Table 7: how each verdict is handled

| verdict | queries |
|---|---|
| sat, model checked | 18 |
| unsat, certified or proved by propagation | 86 |
| unsat, neither, Z3 and cvc5 agree | 1 |
| unsat, neither, one of Z3/cvc5 only | 4 |
| no answer, proved by propagation | 9 |
| no answer | 52 |

## Table 8: confirmation level of the answers of each configuration

| config | solved | sat, model checked | unsat, all certificates valid | unsat, certified or proved | confirmed | unsat, neither, Z3 and cvc5 agree | unsat, neither, one of Z3/cvc5 only | of which Yices2 unsat |
|---|---|---|---|---|---|---|---|---|
| z3ff | 104 | 18 | 53 | 84 | 102 | 1 | 1 | 0 |
| z3ff_nouniq | 104 | 18 | 53 | 84 | 102 | 1 | 1 | 0 |
| cvc5ff_gb | 75 | 16 | 53 | 57 | 73 | 0 | 2 | 1 |
| cvc5ff_split | 81 | 12 | 52 | 66 | 78 | 1 | 2 | 0 |
| cvc5ff_split_bitsum | 81 | 12 | 52 | 66 | 78 | 1 | 2 | 0 |
| cvc5 (any of 3) | 88 | 16 | 53 | 68 | 84 | 1 | 3 | 1 |

## Timing quality

| item | value |
|---|---|
| calibration runs | 2342 |
| calibration ms: min / p05 / median / p95 / max | 68.1 / 68.7 / 69.4 / 71.1 / 84.7 |
| p95 / p05 | 1.034 |
| pairs with all three runs >= 5 s | 32 |
| max / median ratio of slowest to fastest run | 1.089 / 1.013 |

## Z3 5.4.1

| item | value |
|---|---|
| queries with a status different from 5.3.3 | 0 |
| status counts | {'unsat': 86, 'memout': 35, 'timeout': 31, 'sat': 18} |
| solved by both | 104 |
| time ratio 5.4.1 / 5.3.3: min / median / max | 0.953 / 1.000 / 1.081 |
| sum of median times (s): 5.4.1 / 5.3.3 | 135.2 / 134.4 |

## QED2 family (100 unique files)

| config | sat | unsat | solved | timeout | memout | PAR-2 (s) | solved within 10 s | > 1 s | max (s) |
|---|---|---|---|---|---|---|---|---|---|
| z3ff | 6 | 65 | 71 | 10 | 19 | 174.1 | 71 | 0 | 0.6 |
| cvc5ff_split | 3 | 57 | 60 | 32 | 8 | 240.9 | 58 | 11 | 44.0 |
| cvc5ff_gb | 5 | 33 | 38 | 54 | 8 | 372.9 | 37 | 7 | 73.2 |

| item | value |
|---|---|
| all three / any / none | 34 / 74 / 26 |
| Z3 only (unsat, sat) / cvc5 only | 10 (9, 1) / 3 |
| split only / gb only | 26 / 4 |
| queries with both sat and unsat | 0 |
| sat rows / model check ok | 42 / 42 |
| max RSS of a solved z3ff run (MiB) | 64 |

## QED2 files and the B1 queries of the same-named circuits

| item | value |
|---|---|
| QED2 files / file names that are also B1 circomlibex circuit names | 101 / 101 |
| QED2 files with the same SHA-256 as one of the 170 queries | 0 |

| config | solved in both | only our query | only QED2 file | neither |
|---|---|---|---|---|
| z3ff | 59 | 0 | 12 | 29 |
| cvc5ff_gb | 38 | 2 | 0 | 60 |
| cvc5ff_split | 44 | 0 | 16 | 40 |

| circuit with different answers | our query (5 main configs) | QED2 file (3 configs) |
|---|---|---|
| Edwards2Montgomery@montgomery@circomlib | sat | unsat |

## 16 GiB sensitivity

| config | pairs | solved | timeout | memout | median max RSS (MiB) |
|---|---|---|---|---|---|
| z3ff | 35 | 0 | 34 | 1 | 10737 |
| z3ff_nouniq | 35 | 0 | 34 | 1 | 10786 |
| cvc5ff_gb | 25 | 0 | 6 | 19 | 16367 |
| cvc5ff_split | 18 | 0 | 3 | 15 | 16375 |
| cvc5ff_split_bitsum | 18 | 0 | 3 | 15 | 16375 |
| total (48 queries) | 131 | 0 | 80 | 51 |  |

## Yices2 cross-check

| target | queries | unsat | sat | timeout | memout |
|---|---|---|---|---|---|
| Z3-only unsat | 19 | 0 | 0 | 19 | 0 |
| cvc5-only unsat | 5 | 1 | 0 | 3 | 1 |

| query answered by Yices | status per run | wall (s) |
|---|---|---|
| b1:circomlib/BabyDbl@babyjub | {1: 'unsat', 2: 'unsat', 3: 'unsat'} | 263.3, 263.7, 262.5 |

## Option diagnostics (30 s per run, another machine; statuses and statistics only)

| options | queries | same answer as the main run | no answer | runs with ff-unique counters |
|---|---|---|---|---|
| default | 104 | 103 | 1 | 103 |
| smt.ff.unique=false | 104 | 103 | 1 | 0 |

queries whose answer differs between the two option sets: 0

| options (queries lost by z3ff_nobit) | queries | unsat | sat | no answer |
|---|---|---|---|---|
| smt.ff.bit_bounds=false | 10 | 10 | 0 | 0 |
| smt.ff.bit_propagation=false | 10 | 0 | 0 | 10 |
| smt.ff.bit_propagation=false smt.ff.bit_bounds=false | 10 | 0 | 0 | 10 |
| smt.ff.bit_propagation=false smt.ff.root_split=false | 10 | 10 | 0 | 0 |
| smt.ff.bit_propagation=false smt.ff.bit_bounds=false smt.ff.root_split=false | 10 | 10 | 0 | 0 |

