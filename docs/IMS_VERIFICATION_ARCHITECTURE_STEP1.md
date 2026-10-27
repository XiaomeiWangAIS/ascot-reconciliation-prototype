# Architecture Step 1 — Concur evidence-attempt facade

**Historical architecture-step record.** The frozen v6.2 parity assertions below describe this step before matcher migration. Current production rules 7.0 use the [CURRENT LOCKED DESIGN](ims_sun_verification.md): parent-payment evidence relationships with independent IMS internal controls. The source-attempt/coordinator architecture introduced here is retained; no additional evidence source or broader architecture is added. Historical metrics are not current acceptance.


Implemented on `feature/ims-verification-architecture`, 27 October 2026.
Behavioral reference: **`b1e40b61013a061adbd55c09933080409d132465`**.

This is an additive interface around approved v6.2. No existing source module, legacy output, CLI, matcher rule, or business-rule memo is changed. There is no overall IMS decision, router, State Payments implementation, cross-source claims layer, or new source adapter.

## Modules and API

- [`verification_records.py`](../src/ascot/verification_records.py): plain `TypedDict` contracts and string-literal vocabularies; no framework or runtime persistence.
- [`concur_evidence.py`](../src/ascot/concur_evidence.py): `verify_concur_evidence(ims_rows, sun_rows, allocations)` calls the unchanged `verify_ims_sun.verify_transactions` once for the entire batch, then projects results. `project_concur_results(results, sun_rows)` also permits projection of an already completed legacy run without rerunning or altering its matcher.
- [`test_concur_evidence.py`](../tests/test_concur_evidence.py): mapping, provenance, population, frozen-code and exact legacy-export parity tests.

The architecture review already proposes these module names, so it remains unchanged. The new API returns a JSON-serializable bundle:

```text
attempts             one EvidenceAttempt per supplied IMS parent, in legacy order
legacy_results       unchanged detailed parent result list
detailed_results     content-addressed result key → original detailed parent record
relationships        content-addressed relationship key → supported allocation relationship
```

`legacy_results` can still be passed directly to legacy `export_results`; the facade writes no files. `detailed_results` references those same in-memory records. Treat the returned records as audit data: no persistence or immutable-object framework is introduced.

## EvidenceAttempt schema, version 1.0

| Field | Meaning |
|---|---|
| `schema_version` | `1.0`; independent of matcher rules version |
| `ims_transaction_id` | Existing canonical IMS parent ID |
| `source_id` | `CONCUR` |
| `source_rules_version` | Copied from the legacy parent result, currently `6.2` |
| `attempted` | Exact legacy `sun_evidence_attempted` |
| `applicable` | Exact legacy `sun_eligible` |
| `execution_status` | `COMPLETED` for an attempted legacy search, otherwise `SKIPPED` |
| `support_status` | Source-level mapping below; never overall `VERIFIED` |
| `coverage` | `FULL`, `PARTIAL`, or `NONE` as defined below |
| `reason_codes` | All original parent reasons, sorted; additionally includes the explicit source exclusion reason for ineligible parents |
| `relationship_refs` | Sorted keys of supported allocation relationships |
| `evidence_refs` | Distinct, sorted accepted allocation evidence references: original source file, sheet, row |
| `detailed_result_ref` | Deterministic key to the complete unchanged parent result |

The neutral vocabulary also reserves `NOT_RUN` and `ERROR` support/execution values for future explicit boundary handling. Step 1 does not invent availability routing or convert exceptions into source results. TypedDict provides a lightweight static contract, not a new schema-validation engine.

## Exact legacy mapping

| Legacy outcome | Support status | Coverage | Attempted / applicable |
|---|---|---|---|
| `sun_eligible=false`, including passed or failed Same Month Void | `NOT_APPLICABLE` | `NONE` | false / false |
| Complete `sun_support_status=SUPPORTED` parent | `SUPPORTED` | `FULL` | true / true |
| Eligible review with `MULTIPLE_PLAUSIBLE_MATCHES` or `SUN_ROW_REUSE_CONFLICT` | `AMBIGUOUS` | `PARTIAL` if any allocation remains supported; otherwise `NONE` | true / true |
| Other eligible review, including no support, dimension/vendor/payment conflict or net failure | `NOT_SUPPORTED` | `PARTIAL` if any allocation remains supported; otherwise `NONE` | true / true |

The projection reads the actual source-specific fields; it does not reinterpret legacy `status=VERIFIED` or copy legacy human-review routing into an overall decision. Original reasons, internal controls, exclusion basis, original/active candidates, derived Accounts, reuse conflicts and parent net calculations remain available in the detailed record.

`PARTIAL` means accepted allocation evidence exists without complete parent support. It also covers the important case where all allocations have support but the parent fails net-zero. It must not be read as “some arbitrary fraction of the parent Amount is verified.” `FULL` is assigned only from legacy complete parent support.

Candidate/reserved evidence is not labelled accepted in `evidence_refs`. Its complete original/active candidate references remain in `detailed_results`, including under ambiguous and partially supported parents. Nothing is discarded or released for reuse.

### Missing source and execution errors

The facade accepts canonical records, not workbook paths or source loaders. Explicit `sun_rows=[]` means an available, empty dataset and receives the legacy no-support result. `sun_rows=None` raises a clear `TypeError` indicating unavailable input. Legacy validation and execution errors propagate without a partial success bundle; they do not become `NOT_SUPPORTED` attempts. No source `NOT_RUN`/`ERROR` attempt is manufactured for failed calls in this step. A future boundary can add that explicit policy separately.

Population conservation applies to every successfully completed batch: one attempt per input parent, including Concur-ineligible and Same Month Void parents. Internal-only void failure remains in its detailed control record; source inapplicability is not a statement that the internal control passed.

## Relationship identity and provenance

Each already-supported allocation produces one relationship with `target_grain=IMS_ALLOCATION`, its parent ID and covered allocation ID. A fully supported parent references all its supported allocation relationships. Incomplete parents retain their supported allocation relationships without claiming parent completion.

Relationships contain:

- Existing matching method and full canonical allocation provenance.
- Every matched canonical Concur row, unchanged, and its source file/sheet/row reference.
- Original/effective/derived Account and derivation record where present.
- IMS allocation Amount, actual matched evidence Amount sum and difference, calculated only as audit metadata after legacy support is decided.
- Parent source provenance and unchanged parent net-zero result.
- Reference to the complete detailed result, including any invoice IDs, invoice context, ambiguity and claim dependencies.

Existing allocation/invoice IDs remain intact. The matcher has no universal support-relationship ID, so facade IDs are `CONCUR:result:<SHA256>` and `CONCUR:relationship:<SHA256>` over deterministic JSON (sorted keys, fixed separators, no timestamps). Identical results/proofs have identical IDs; changed provenance or proof changes the content ID. They identify these result snapshots, not permanent economic identities across source re-exports. No cross-format deduplication or evidence-sharing policy is introduced.

## Parity evidence

**Full suite:** `.venv/bin/python -m pytest -q` → **211 passed in 16.56s**, including **32 new facade/parity tests**.

Tests load the matcher directly from the frozen Git object into an isolated module and compare the entire nested result with facade-returned `legacy_results`. They also assert that the current matcher file is byte-identical to that Git object. Synthetic cases cover full support, no evidence, ambiguous/reused evidence, partial and partially ambiguous support, failed parent net-zero, passed/failed voids, outstanding and truly blank parents, unchanged payment conflict, and controlled Account inheritance.

The full-data parity test verifies frozen input/crosswalk hashes, then compares all **1,099 parents**, **731 eligible parents**, **172 supported parents**, **208 supported allocations**, void outcomes, candidate/claim/evidence assignments and net results against the frozen matcher. It exports both results to the same temporary destination and compares every byte of all seven legacy files, including proposals, JE rows, summaries and manifests. This is stronger than matching headline counts. Local data-dependent tests explicitly skip when the ignored frozen input/manifest artifacts are unavailable; they did not skip in this run.

Additional mapping/contract tests prove JSON serialization, deterministic relationship IDs, unchanged source inputs, preserved partial evidence, provenance-sensitive IDs, error propagation and complete parent conservation.

### Fresh documented validation

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.july_concur_benchmark.evaluate_invoice_rules --output-dir data/validation/july_concur_benchmark/processed/architecture_step1
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.new_july_2026.run_july_allocation_validation --output-dir data/validation/new_july_2026/processed/architecture_step1
```

Both passed with the same frozen inputs. The benchmark's complete Jan–Jul `combined_results.jsonl` and `comparison_summary.json` are byte-identical to the freeze run. The separate July workbook replication retains 136 parents, 117 eligible, 56 supported, 68 supported allocations, 63 proposals and 64 JE evidence rows. Reruns require fresh output directory names; existing artifacts are not overwritten.

| Historical July SUN / benchmark metric | Frozen v6.2 | Step 1 |
|---|---:|---:|
| IMS parents | 137 | 137 |
| Eligible parents | 117 | 117 |
| Supported parents | 56 | 56 |
| Parent support rate | 47.86% | 47.86% |
| Residual eligible parents | 61 | 61 |
| Supported allocations | 68 | 68 |
| Backup proposals | 63 | 63 |
| JE evidence rows | 64 | 64 |
| Gold parents supported | 56/76 | 56/76 |
| Complete-gold recall | 56/73 = 76.71% | 56/73 = 76.71% |
| Gold allocations supported | 68/87 | 68/87 |

The positive-only benchmark does not establish precision. The alternative July Concur schema remains behind its existing diagnostic adapter; this facade does not accept historical-incompatible sheets or relax entity scope. Neither aggregation shadow is enabled.

## Unchanged behavior and stopping point

All pre-existing `src/ascot` files were compared byte-for-byte with the frozen commit and remain unchanged. Matching rules, source normalization, eligibility, void controls, invoice context, derived Account logic, payment policy, ambiguity, evidence reuse, parent completeness, tolerance, Backup proposals, JE evidence exports and legacy APIs/CLI/statuses/filenames/manifests remain authoritative and untouched.

The main architecture issues exposed are allocation support without parent completion, explicit inapplicability despite legacy broad review routing, and source path/row IDs being scoped to an input snapshot. The additive projection documents those distinctions without resolving future routing, cross-source coverage or source-alias policy.

Step 1 stops here. No overall IMS status, State Payments, final unresolved queue, evidence router, cross-source registry, matcher extraction, merge or business-rule change is included.
