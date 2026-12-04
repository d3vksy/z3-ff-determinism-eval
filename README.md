# z3-ff-determinism-eval

Evaluation harness for finite-field SMT solvers on determinism queries of zero-knowledge circuits.
It compares the native finite-field solver of Z3 5.3.3 with cvc5 1.4.2 on 170 queries built from Circom
circuits, checks every `sat` model independently, and tries to confirm `unsat` answers with certificates
and with other solvers.

Status: the code is complete and the cloud run of 2026-11-30 to 2026-12-01 is finished. Its output is under
`results/` (see [Results](#results)).

Preprint: Suyun Kim, "Evaluating the Native Finite-Field Solver of Z3 5.3 for Determinism Checking of
Zero-Knowledge Circuits," Zenodo, 2026. https://doi.org/10.5281/zenodo.24766634. Version 1 of the preprint
cites commit `b53b1de` of this repository (tag `paper-v1`); the revised manuscript cites `de6e71e` (tag
`paper-v2`), which adds the propagation check, the option diagnostics, and the per-configuration
confirmation table of `analysis/out/report.md`.

## Layout

```
ffeval/                 the harness (Python >= 3.6, standard library only)
  cli.py                commands and the order of the stages
  config.py             pinned tools, solver configurations, limits, CSV columns
  tools.py              download the solver binaries and verify their SHA-256
  r1cs.py               R1CS -> two-copy determinism query (SMT-LIB QF_FF)
  queries.py            query sets: the 170 queries, external suites, copies for Yices
  execute.py            one solver process under the limits; status rules
  runner.py             measured runs (pinning, order, repeats, calibration probe)
  modelcheck.py         independent model checks (Python integers mod p)
  certify.py            Z3 (ff-certify) certificates and their stand-alone check
  propagate.py          determinism check on R1CS by propagation, without a solver
  selftest.py           known-answer checks run before any measurement
  machine.py            machine record, choice of CPUs, preflight
  calibration.py        statistics of the calibration probes
  summary.py            counts, PAR-2, agreement, timing quality
  util.py               logging, hashing
data/
  queries.csv           the 170 queries: SHA-256, tier, size, circuit names
  r1cs_bundle.tar.gz    the R1CS files the queries are rebuilt from
tests/                  unit tests
analysis/
  report.py             every table and in-text number, recomputed from results/*.csv
  cactus.py             Figure 1 (queries solved within a given time), needs matplotlib
  r1cs_digest.py, .mjs  digests of the R1CS files as read by ffeval and by the r1csfile package
  per_output.py         one query per output for a given query, solved with Z3 and cvc5
  propagate.py          the propagation check on the 170 circuits of the bundle
  option_probe.py       diagnostic runs of Z3 with single options changed
  out/                  outputs of these scripts for the committed results
vm.sh                   helper for a cloud VM (setup, Yices build, QED2 download, full chain, packing)
```

## Experiments

| Command | What runs | Output folder |
|---|---|---|
| `main` | 170 queries x 5 main configurations, certificates for `unsat`, runs 2-3 for solved pairs, 2 ablations | `out/main/` |
| `z541` | the same queries with Z3 5.4.1 (default configuration) | `out/z541/` |
| `suite` | an external folder of `.smt2` files with `z3ff`, `cvc5ff_gb`, `cvc5ff_split` | `out/suite_<name>/` |
| `mem16` | the (query, configuration) pairs that ended in `memout` in `main`, with 16384 MiB | `out/mem16_16384/` |
| `yices` | the queries whose only answer in `main` was `unsat` from one solver, with Yices 2 (MCSat) | `out/yices/` |

Configurations (`ffeval/config.py`):

| Name | Solver | Options |
|---|---|---|
| `z3ff` | Z3 5.3.3 | default |
| `z3ff_nouniq` | Z3 5.3.3 | `smt.ff.unique=false` |
| `cvc5ff_gb` | cvc5 1.4.2 | `--produce-models` |
| `cvc5ff_split` | cvc5 1.4.2 | `--produce-models --ff-solver=split` |
| `cvc5ff_split_bitsum` | cvc5 1.4.2 | `--produce-models --ff-solver=split --ff-bitsum` |
| `z3ff_nobit` (ablation) | Z3 5.3.3 | `smt.ff.bit_propagation=false smt.ff.bit_bounds=false` |
| `z3ff_alloff` (ablation) | Z3 5.3.3 | the 16 Boolean `smt.ff.*` options that are on by default, all off |
| `z3ff_541` | Z3 5.4.1 | default |
| `yices_mcsat` | Yices 2 | default; the query's logic line is changed to `QF_FFA` |

Run conditions: 300 s wall clock and `RLIMIT_AS` 8192 MiB per run, one pinned CPU per solver, seed 20261107.
All configurations of a query run back to back on the same CPU in shuffled order. Every pair is run once;
pairs solved in run 1 are run twice more. `timeout`, `memout`, `unknown`, `error` and `crash` are counted
separately and never as `unsat`.

## Reproduce

Requirements: Linux, x86-64 (aarch64 is pinned but untested), Python 3.6+, internet access to PyPI, GitHub
and Zenodo, about 10 GiB of memory per parallel run and 20 GiB of disk.

```bash
python3 -m unittest discover -s tests     # unit tests
python3 -m ffeval check                   # tools, query rebuild (170 hashes), self-test; measures nothing
python3 -m ffeval main --bg               # the main experiment, in the background
python3 -m ffeval status                  # progress
```

On a fresh cloud VM, `vm.sh` runs everything in order:

```bash
bash vm.sh setup && bash vm.sh check
bash vm.sh yices          # builds Yices 2 with MCSat
bash vm.sh qed2           # downloads the CAV'24 artifact and extracts the QED2 family
bash vm.sh trial          # 10 queries through every experiment
bash vm.sh start          # main -> z541 -> suite -> mem16 -> yices, in the background
bash vm.sh pack           # results_<date>.tar.gz with SHA256SUMS
```

The run for the paper uses a Google Cloud `n2-highmem-8` VM created with `--threads-per-core=1`
(4 physical cores, 64 GiB), Ubuntu 24.04, three solver runs in parallel.

## Output files

Each experiment folder holds:

| File | Content |
|---|---|
| `results.csv` | one row per (query, configuration, run): status, wall and CPU time, peak memory, model check, CPU number |
| `ffcert.csv` (`main`) | one row per output of an `unsat` query: certificate result and checker verdict |
| `calibration.csv` | time of a fixed workload on the solver's CPU right before each recorded run |
| `run_info.json` | machine record, tool hashes, source hashes of this package, parameters, events, anomalies, summary |
| `run.log` | the log |
| `suite_index.csv` (`suite`) | SHA-256, path and `:status` annotation of every file of the suite |

## Results

`results/` is the unpacked output of `vm.sh pack` for the run on a Google Cloud `n2-highmem-8` VM
(Intel Cascade Lake, 4 cores with SMT off, 62.8 GiB, Ubuntu 24.04.5, kernel 7.0.0-1018-gcp), three solver runs
in parallel. `results/SHA256SUMS` lists every file; `results/env_record.txt` and `results/vm_facts.txt`
describe the machine.

Solved queries in run 1 (300 s, 8192 MiB):

| Configuration | 170 determinism queries | QED2 family (100 unique files) |
|---|---|---|
| `z3ff` | 104 (18 sat, 86 unsat) | 71 (6 sat, 65 unsat) |
| `z3ff_nouniq` | 104 (18 sat, 86 unsat) | - |
| `cvc5ff_gb` | 75 (16 sat, 59 unsat) | 38 (5 sat, 33 unsat) |
| `cvc5ff_split` | 81 (12 sat, 69 unsat) | 60 (3 sat, 57 unsat) |
| `cvc5ff_split_bitsum` | 81 (12 sat, 69 unsat) | - |
| `z3ff_541` | 104 (18 sat, 86 unsat) | - |

- No query was answered `sat` by one configuration and `unsat` by another. All 429 `sat` rows passed the
  independent model check (333 in `main`, 54 in `z541`, 42 in `suite_qed2`).
- Runs 2 and 3 never changed a status.
- Of the 91 queries with an `unsat` answer, 53 are fully certified; 19 are `unsat` for Z3 only and 5 for
  cvc5 only.
- The propagation check (see [Analysis](#analysis)) proves 78 of these 91 queries, 18 of the 19 Z3-only ones
  among them; 86 are fully certified or proved. It also proves 9 circuits whose queries no configuration
  answered.
- `yices`: Yices 2.8.0 answered 1 of these 24 queries within the limits (BabyDbl, `unsat`, one of the five
  cvc5-only queries) and none of the 19 Z3-only queries.
- `mem16`: none of the 131 pairs that hit the 8192 MiB limit was solved with 16384 MiB.
- Ablations on the 104 queries solved by `z3ff`: `z3ff_nobit` solves 94, `z3ff_alloff` 103. In the option
  diagnostics, the 10 queries lost by `z3ff_nobit` are answered again when `smt.ff.root_split` is off as well.

`results/main/run_info.json` records one anomaly, `cert_tamper`. It comes from the first version of the
negative test of the certificate checker, which expected a certificate with one changed coefficient to be
rejected; such a certificate can still be a valid refutation. The test was replaced (commit `d0982d5`) and
rerun on the same certificates: all ten invalid variants were rejected (`ffcert.tamper_test` in the same file).

## Analysis

```bash
python3 analysis/propagate.py > analysis/out/propagation.csv   # propagation check, about 15 s, no solver
python3 analysis/report.py > analysis/out/report.md           # tables and numbers
python3 analysis/cactus.py analysis/out/fig1_cactus.svg        # Figure 1 (also .pdf or .png)
```

`report.py` and `cactus.py` read the CSV files under `results/`; `report.py` also reads
`analysis/out/propagation.csv` and `analysis/out/option_probe.csv`. `report.py` uses the standard library;
`cactus.py` also needs matplotlib (tested with 3.11.2).

Propagation check (`ffeval/propagate.py`): a wire of the R1CS is determined when any two satisfying
assignments with the same inputs give it the same value. Inputs are determined; a wire becomes determined
through a constraint that is linear in it with a nonzero constant coefficient once all other wires of the
constraint are determined, or through a linear constraint over Boolean wires whose coefficients are distinct
powers of two (times a common factor) and whose sum cannot wrap around the prime. If every output is
determined, the determinism query is unsat. The check is sound and incomplete, uses no solver, and reads the
R1CS files of the bundle, not the query files. It proves 87 of the 170 circuits, none of them a circuit with
a sat answer; the tests in `tests/test_ffeval.py` include systems that it must not prove.

Option diagnostics (`analysis/option_probe.py`): statuses and statistics of Z3 5.3.3 with single options
changed, used to explain the ablation. The committed `analysis/out/option_probe.csv` comes from a run on
2026-12-04 on a different machine than the experiments (2 vCPUs, 30 s and 4 GiB per run, one run at a time).
It is not timing data.

```bash
python3 analysis/option_probe.py <z3> > analysis/out/option_probe.csv
```

Two statements of the paper rest on material that is not stored in this repository: the comparison of the
R1CS parser output with the constraints printed by circom for the 178 B1 circuits, and the preliminary runs
on other machines that the paper mentions under external validity.

R1CS parser cross-check: the 170 R1CS files of the bundle are read once by `ffeval.r1cs` and once by the
independent `r1csfile` package (0.0.48); the two digest lists must be identical.

```bash
mkdir -p b && tar xzf data/r1cs_bundle.tar.gz -C b
npm i --no-save --prefix analysis r1csfile@0.0.48
node analysis/r1cs_digest.mjs b/r1cs > js.txt && python3 analysis/r1cs_digest.py b/r1cs > py.txt && cmp js.txt py.txt
```

On 2026-12-02 the lists were identical for all 170 files (1,128,981 constraints); see `analysis/out/r1cs_digest.txt`.
The check covers the header fields and every coefficient of every constraint, not the query generation after parsing.

Per-output queries (`analysis/out/per_output_edwards2montgomery.txt`): for Edwards2Montgomery the full query is sat,
the query on output 0 is unsat for Z3, cvc5 gb and cvc5 split, and the query on output 1 is sat with checked models.

```bash
python3 analysis/per_output.py da4e642c7c7c06f4 <z3> <cvc5> 60
```

## Pinned tools

| Tool | Source | SHA-256 of the binary (x86-64) |
|---|---|---|
| Z3 5.3.3 | PyPI wheel `z3-solver` 5.3.3.0 | `f6aa070c73728253a404a4a6f3f97b6d5306f61c215150f3ccaaaa709b326470` |
| cvc5 1.4.2 | official release, `cvc5-Linux-x86_64-static-gpl.zip` (contains CoCoA) | `754bc9abb49bcd2ae095bf07a9ba2f68759bf0f232e71f601ac642f802a59fc8` |
| certificate checker | `scripts/ff_certificate.py` of the Z3 5.3.3 source distribution | `f407434e934dd57abd7860cb41ed8f249a22d7ee1c561c34a3d5a30c6dc27c92` |
| Z3 5.4.1 | PyPI wheel `z3-solver` 5.4.1.0 | `ae76a37c8eb5dc0cf62ce8990f2335a9c3d1b43e43106ef4bd722dfbcc26190a` |
| Yices 2 | built from source by `vm.sh yices` (tag `yices-2.8.0`, libpoly `v0.2.1`) | recorded in `run_info.json` |

A download whose hash differs stops the run.

## Data

| Tier | Source | Queries |
|---|---|---|
| B1 | Picus benchmarks `circomlib-cff5ab6`, `circomlibex-cff5ab6` (Veridise/Picus, commit `138b151`) | 132 |
| C1 | Circom under-constrained bugs of zkbugs (zksecurity/zkbugs, commit `212cc50`) | 45 |

Seven queries occur in both tiers, which gives 170 unique queries. The circuits were compiled with
circom 2.2.3 and `--O0`. `data/r1cs_bundle.tar.gz` (SHA-256
`0f310c3f943e2af27a47f55c129013cc70579ee13e8a3b5f0783f8b1ecc1e4fa`) holds the resulting R1CS files; the
harness rebuilds each query from them and compares its SHA-256 with `data/queries.csv`.

The R1CS files are derived from third-party circuits under their own licenses (circomlib at the pinned
commit is GPL-3.0-or-later; the zkbugs entries come from 24 projects). They are not covered by this
repository's license.

The external suite used for `suite` is the QED2 family of the artifact of "Split Gröbner Bases for
Satisfiability Modulo Finite Fields" (CAV 2024), Zenodo record 10917330. It is downloaded by `vm.sh qed2`
and not stored here.

## Verification

Done on a 2-vCPU, 7.8 GiB machine (2026-11-30):

- Unit tests pass (10 tests at that date; 11 since commit `d0982d5`, 16 with the propagation check).
- `check`: all 170 queries rebuild to the recorded SHA-256; the self-test passes (21 cases).
- The package was compared with the single-file script of an earlier preliminary run
  (`kcse_server_run.py`, version 2026-11-27.1) on 10 queries with a 20 s / 1024 MiB limit: the 113 result
  rows and the 52 certificate rows are identical in status, order, model check and certificate verdict, and
  the CSV header is the same.
- `z541`, `mem16`, `suite` and `yices` were run on a small scale; an interrupted run resumed without
  duplicate rows. For `suite`, the answers on the finite-field regression files of the Yices 2 repository
  match the expected answers and all `sat` models pass the generic model check.

Not verified:

- The model output format of Yices 2: it returned no `sat` answer in the run.
- `vm.sh trial` and `vm.sh start` were not used; the chain was started by hand. At the time of the run
  `vm.sh qed2` did not find the QED2 family by itself: in the artifact it is the folder
  `experiments/benchmarks/smt2/picus` (101 files, two of them identical). The script was changed afterwards
  to extract that folder (commit `4bbbe6c`); a rerun of the changed command is not recorded here.

## License

The code in this repository is released under the MIT License (see `LICENSE`). The data under `data/` is
derived from third-party work and keeps the licenses of its sources.
