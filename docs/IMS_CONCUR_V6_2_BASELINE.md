# IMS–Concur v6.2 behavioral baseline

Freeze date: 27 October 2026. Original branch: `feature/revise-sun-allocation-matching`.

This document records the approved matcher baseline before architecture work. The commit titled `Freeze IMS-Concur v6.2 matching baseline` is the reference commit; its exact SHA is reported as `V6_2_BASELINE_SHA` after committing. The architecture branch must start at that SHA. No merge or matcher refactor is part of this freeze.

## Validation

Command: `.venv/bin/python -m pytest -q` — **179 passed in 8.56s**. This includes isolated diagnostic tests; their presence does not approve the diagnostic rules.

Fresh documented approved-rule ablation/historical benchmark run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.july_concur_benchmark.evaluate_invoice_rules --output-dir data/validation/july_concur_benchmark/processed/v6_2_baseline_freeze
```

Fresh documented July workbook replication:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.new_july_2026.run_july_allocation_validation --output-dir data/validation/new_july_2026/processed/v6_2_baseline_freeze
```

Both commands passed, including protected-input checks. Use a fresh output-directory name on later reruns; runners refuse to overwrite artifacts. The full fresh approved-rule result exactly equals the previously saved Jan–Jul v6.2 `verification_results.jsonl`, including decisions and evidence.

## Expected approved behavior

| Metric | Historical July SUN JNL | Alternative ConcurSUNNewJuly |
|---|---:|---:|
| IMS parents | 137 | 137 |
| Eligible parents | 117 | 117 |
| Supported parents | 56 | 56 |
| Support rate | 47.86% | 47.86% |
| Human-review parents | 61 | 61 |
| Supported allocations | 68 | 65 |
| Backup proposals | 63 | 63 |
| JE evidence rows | 64 | 64 |
| Gold parents supported | 56/76 | 56/76 |
| Complete-gold support | 56/73 (76.71%) | 56/73 (76.71%) |
| Gold allocation rows supported | 68/87 | 65/87 |

Historical July SUN JNL is the production/default source. Alternative-source metrics use the isolated diagnostic adapter, not a production schema change. Its saved confirmed run was reused after checking every recorded input hash against the current source/canonical/adapter/verifier inputs. Three changed Concur Amount cells account for the allocation difference. Neither aggregation shadow is enabled.

Jan–Jul approved historical result: **172 supported / 731 eligible parents**, 559 residual parents and 208 supported allocations. Jan–Jun remains 116 supported parents. The separate July IMS validation workbook has 136 parents but the same 117 eligible and 56 supported parents, 68 supported allocations, 63 proposals and 64 JE rows.

Benchmark labels remain positive-only: 76 parents, 73 complete parent populations, 87 allocation rows. Precision cannot be calculated. Versus the pre-invoice-rule baseline, the approved implementation loses no supported parents/allocations and introduces no new ambiguity or reuse pairs.

## Scope and pending decisions

Approved code includes v6.1 narrowly defined truly blank-date eligibility, v6.2 coherent invoice sibling context, and controlled source-preserving parent Account inheritance. Locked sanitizers, explicit-status exclusions, internal-only void controls, exact accounting/vendor support requirements, parent net-zero, payment/check policy, ambiguity and evidence reuse remain unchanged.

Payment-day/accounting and residual vendor/day grouping remain isolated shadows. Direct Debit equivalence remains pending Ascot confirmation. Cross-dimension payment reconstruction, State Payments source rules, mixed-source coverage, extraction completeness, new-format production adapters, automated JE insertion and architectural status/routing changes remain pending. The architecture review is a proposal only.

The baseline commit preserves source, tests, diagnostic runners and human-readable documentation. It excludes raw workbooks and generated/canonical/evaluation outputs under ignored data directories. Those evidence datasets must be retained separately with their manifests to reproduce data-dependent tests and validation; a Git checkout alone does not supply them. The benchmark evaluator also requires the audited v6.1 results and confirmed positive-label crosswalk artifacts. No ignored artifacts are force-added.

The unrelated `docs/payment_type_sensitivity.md` heading edit is preserved separately in a named Git stash rather than included in this baseline.

## Input fingerprints from the fresh benchmark run

These identify the locally retained input snapshots; they do not embed workbook contents or generated row-level data in Git.

| Input | SHA256 |
|---|---|
| `data/processed/verification/ims_to_sun_v6_1_rerun/verification_results.jsonl` | `cfb64bccd1f3555f679344743773a7d6977332571018028769c72f95f7fab641` |
| `data/processed/aic_ims_all_months_transactions.csv` | `48366280960dd6add389270319aca7d41f0541701ae7fce16f7e28e818ed551d` |
| `data/processed/aic_ims_all_months_allocations.csv` | `3166ea672ddcc1f1c54d38451a79e92b474adbbd991f4baeda77a5f51e1ae73a` |
| `data/processed/sun_jnl/sun_jnl_2026-01.csv` | `d3fdee031ab4469782621517dea1f707c2bf32a5368ce7dcff98020a079574da` |
| `data/processed/sun_jnl/sun_jnl_2026-02.csv` | `2b5abd8b5035a81c002913eb112c88cf5ed5f9db7f8094c1ac5ed040a0580498` |
| `data/processed/sun_jnl/sun_jnl_2026-03.csv` | `c7b32364ccc6913e6f300bceb09a562ab17cbb554c1a9bb591c1d6fe77a42410` |
| `data/processed/sun_jnl/sun_jnl_2026-04.csv` | `fce456634179923a13ccc3c3ac7134b7f019d0012d02b504ef7c0c76bfce15be` |
| `data/processed/sun_jnl/sun_jnl_2026-05.csv` | `3ec7894e2c95f2244c9c99fa38c427c832bfe71f4e339326d3eef2bc2bce9f00` |
| `data/processed/sun_jnl/sun_jnl_2026-06.csv` | `372df7a984cad0636ebb1016df74647206a6d61a5dc24edd5e5ab0268a1ec5d6` |
| `data/processed/sun_jnl/sun_jnl_2026-07.csv` | `347cf75f05333139da72378f2f330c655f3a3e2bfe18610e63c06980d672e883` |
| `data/validation/july_concur_benchmark/processed/evaluation_confirmed/benchmark_manifest.json` | `71737238cb67fa247e62fcb44f3375691710990ca0fa0db3c1392a0b40463a0e` |
| `/workspaces/ascot-reconciliation-prototype/src/ascot/verify_ims_sun.py` | `fde608540de7da7a2a9e30cc6a497cdeb125eab8a0ef36da5d1d38f2516be368` |
| `/workspaces/ascot-reconciliation-prototype/data/validation/july_concur_benchmark/evaluate_invoice_rules.py` | `2bb2a466158e04b332adb64263d52f00c83c9e51d6a696dc82051a272899363e` |
