# Architecture Step 2 — IMS-centered verification coordinator

**Historical architecture-step record.** The frozen v6.2 parity assertions below describe this step before matcher migration. Current production rules 7.0 use the [CURRENT LOCKED DESIGN](ims_sun_verification.md): parent-payment evidence relationships with independent IMS internal controls. The source-attempt/coordinator architecture introduced here is retained; no additional evidence source or broader architecture is added. Historical metrics are not current acceptance.


Implemented on `feature/ims-verification-architecture`, 27 October 2026. Behavioral baseline: `b1e40b61013a061adbd55c09933080409d132465`.

## Scope and APIs

IMS parents are the verification population. The new [`verify_ims_transactions.py`](../src/ascot/verify_ims_transactions.py) accepts complete canonical IMS parents and linked allocations, calls the Step 1 Concur facade once for the entire population, and interprets its unchanged detailed results. It does not call any low-level Concur matching or eligibility functions. All original source modules and matcher behavior remain unchanged.

New functions:

- `verify_ims_transactions(ims_rows, sun_rows, allocations, *, run_id=None)` returns `records`, the unchanged `concur` facade bundle, canonical snapshot IDs, run ID and the configured source list.
- `summarize_ims_records(records)` reports totals and chronologically ordered monthly populations.
- `export_ims_results(output_dir, result, input_paths=())` writes only new artifacts into a new directory. Existing directories are rejected.

The [`verification_records.py`](../src/ascot/verification_records.py) module gains `IMSControl`, `IMSOverallVerification` and `IMSVerificationRecord`. The Step 1 `EvidenceAttempt` schema and Concur facade are unchanged. This contract extension does not introduce State Payments, a general evidence router, mixed-source claims or a final review queue.

## IMS record, schema version 1.0

```text
schema_version
run_id
accounting_period
ims_transaction_id
ims_snapshot_ref             canonical content snapshot ID plus original workbook/sheet/row
allocation_refs              every linked allocation ID and source location
lifecycle                    raw/normalized dates/status, internal-only flag,
                             deferred/excluded display flag and Concur exclusion reason
internal_controls[]          applicability, PASSED/FAILED/NOT_APPLICABLE,
                             reasons and original control details
evidence_attempts.CONCUR     complete Step 1 source attempt with detailed-result reference
overall_verification        policy_version, VERIFIED/UNRESOLVED, verification_basis,
                             blocking_reasons and accepted relationship references
routing_complete
review.status               NOT_EVALUATED
```

The IMS record references detailed Concur evidence instead of flattening it. The returned facade bundle retains every original allocation, candidate, derivation, ambiguity/reuse record and evidence assignment. Persistent detail and relationship sidecars make those references resolvable after the run.

Canonical snapshot IDs hash sorted parent/allocation records; Concur snapshot IDs hash the supplied canonical evidence. Default run IDs are deterministic over both snapshots, source rules version and decision-policy version. An explicit nonempty run ID can be supplied in memory. File-level hashes are also recorded by the CLI manifest. These identify source snapshots, not permanent economic identities across changed exports.

## Internal controls and overall decision

The coordinator projects existing detailed controls rather than rewriting their algorithms:

| Control | Applicability and interpretation |
|---|---|
| `CANONICAL_PARENT_ALLOCATION_LINKAGE` | Passed when the existing full-batch verifier completes its identifier/link/period validations. Invalid canonical linkage raises before publication; it is not silently repaired. |
| `IMS_VOID_OR_CLEARING_CONTROL` | Original `ims_internal_control`, including clearing validation, blank-date NOT_APPLICABLE, or the exact Same Month Void group control. Original failure reasons and group membership are retained. |
| `LINKED_ALLOCATION_COMPLETENESS` | For non-Same-Month-Void parents: linked allocations must exist and the legacy numeric allocation total must be available. This checks the canonical linked population; source extraction completeness remains a separate sanitizer/QA responsibility. |
| `PARENT_ALLOCATION_NET_ZERO` | For non-Same-Month-Void parents: use the existing `allocation_net_passed` and net value without recalculating tolerance or Amounts. |

Same Month Void keeps its approved internal-only scope. Its existing group control is applicable; ordinary allocation completeness/net checks are NOT_APPLICABLE to this internal-only disposition. Their observed legacy values remain visible as diagnostic details, but are not promoted into new void obligations. Neither passed nor failed void rows search or claim Concur evidence.

Decision policy **`IMS_CONCUR_ONLY_1.0`**:

1. Every required applicable internal control must pass.
2. A non-void parent with Concur `SUPPORTED / FULL` and a completed source route is `VERIFIED`, basis **`CONCUR_FULL_SUPPORT`**.
3. A passed Same Month Void control is `VERIFIED`, basis **`IMS_INTERNAL_VOID_CONTROL`**. This is internal cancellation control, not external payment verification.
4. Every other parent is `UNRESOLVED`. Preserve applicable control blockers and source reasons separately. A source miss is never renamed `FAILED`; full source support cannot repair a failed applicable internal control.

Partial allocation evidence remains partial, including when Amounts match but the parent net fails. Any supported allocation relationship remains in the source attempt; the overall record accepts parent-support relationship references only when verification uses full Concur support.

`UNRESOLVED` is not an accounting-error classification or final human-review decision. No accounting-readiness, JE-finalization or workbook-update permission is inferred from `VERIFIED`. Upstream controls, accounting classification, rejections and accountable final approval remain separate responsibilities.

## Routing, lifecycle and review

The only configured external source is **`CONCUR`**. There is no State Payments attempt: an unimplemented route is absent, not searched and not `NOT_SUPPORTED`.

`routing_complete=true` means that the configured Concur route either completed its search (including no support or ambiguity) or explicitly returned inapplicable/skipped. It does not mean the parent is supported or every conceivable future source was searched. A NOT_RUN/ERROR route would leave routing incomplete; contract tests cover that distinction using synthetic facade results without implementing a new source.

The existing Step 1 boundary remains: missing canonical source input or execution errors raise before a completed batch is published. The CLI rejects absent required monthly Concur data rather than fabricating searches. Explicitly supplied empty evidence in the in-memory API represents a known empty dataset, preserving the facade distinction. No new availability/error-routing subsystem is implemented.

Outstanding, Returned, other lifecycle statuses and the existing narrow blank-parent path remain in the parent inventory. The `lifecycle.deferred_or_excluded` summary flag counts non-void parents inapplicable to the current Concur route; it is not a universal exclusion from future evidence sources. Existing failed clearing/control observations remain explicit without implying accounting error.

Every record has `review.status=NOT_EVALUATED`. There is no `review_required=true` projection, final actionable review queue or residual export in this step. Routing completeness describes the current configured sources; final human-review routing remains Step 3.

## Population conservation

The coordinator starts from the supplied canonical parent list. Supplemental allocations remain linked references and are not extra parents. Balance/control and supplemental row kinds supplied as parents are rejected, rather than silently filtered or counted as transactions.

Explicit assertions require matching parent/attempt counts and IDs, unique parent IDs, matching detailed parent identity and exactly one output record per canonical input parent. Parent order is preserved. The historical CLI run conserved **1,099/1,099** parents, with every output ID present exactly once.

## New output artifacts

Historical run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m src.ascot.verify_ims_transactions --output-dir data/processed/verification/ims_transactions_step2_confirmed
```

The canonical CSV loader handles UTF-8 BOM headers, matching the legacy canonical reader. A CLI regression test covers this input boundary.

Only the following new files are written under that new directory:

- `ims_verification_records.jsonl`
- `ims_verification_summary.json`
- `ims_verification_manifest.json`
- `concur_attempt_details.jsonl` — content-addressed references to complete unchanged Concur results
- `concur_support_relationships.jsonl` — unchanged Step 1 allocation support relationships

The manifest records source/code hashes, canonical snapshots, policy version, configured routes and new output hashes. These generated outputs remain ignored by Git. The coordinator does not call legacy `export_results`, overwrite any legacy artifact, propose extra Backup rows or insert JE evidence into a workbook.

## January–July results

| Month | IMS parents | Concur applicable / searched | Concur supported | Internal-only verified | Overall VERIFIED | Overall UNRESOLVED | Lifecycle deferred/excluded |
|---|---:|---:|---:|---:|---:|---:|---:|
| January | 355 | 110 / 110 | 28 | 0 | 28 | 327 | 245 |
| February | 116 | 104 / 104 | 23 | 0 | 23 | 93 | 12 |
| March | 133 | 100 / 100 | 19 | 0 | 19 | 114 | 33 |
| April | 159 | 123 / 123 | 12 | 26 | 38 | 121 | 10 |
| May | 83 | 75 / 75 | 9 | 2 | 11 | 72 | 6 |
| June | 116 | 102 / 102 | 25 | 4 | 29 | 87 | 10 |
| July | 137 | 117 / 117 | 56 | 6 | 62 | 75 | 14 |
| **Total** | **1,099** | **731 / 731** | **172** | **38** | **210** | **889** | **330** |

Routing is complete under the Concur-only configuration for all 1,099 records. The 38 internal-only verifications count canonical void records, not 38 independently externally supported outgoing payments. Overall verified/unresolved denominators are all IMS parents; Concur counts use their separate eligible/searched population. No final automation rate is claimed: State Payments and other future routes are not implemented.

## Regression and parity evidence

**Full suite:** `.venv/bin/python -m pytest -q` → **238 passed in 10.42s**, including **27 new coordinator tests**. The earlier Step 1 parity tests remain unchanged.

Tests cover all requested source/lifecycle mappings, complete parent conservation, blank-parent support, no fake State Payments route, no final review decision, failed applicable controls despite synthetic full Concur support, allocation/net failure, passed and failed voids, explicit route incompleteness, canonical row-type rejection, deterministic IDs, new-output-only export, resolvable sidecars, manifest hashes and overwrite protection. The failed-control test also ensures that an IMS control failure does not falsely claim Concur lacked support.

The full-data test compares every nested Concur result with the matcher loaded from the frozen Git object and compares all seven legacy export files byte-for-byte, including Backup and JE evidence populations. The historical CLI's 1,099 persisted Concur details were independently compared to the frozen full-data result and are exactly equal. All production modules present in the frozen commit remain byte-identical to it.

Fresh existing v6.2 validation commands, with unchanged frozen inputs:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.july_concur_benchmark.evaluate_invoice_rules --output-dir data/validation/july_concur_benchmark/processed/architecture_step2
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.new_july_2026.run_july_allocation_validation --output-dir data/validation/new_july_2026/processed/architecture_step2
```

Both passed. Benchmark `combined_results.jsonl` and `comparison_summary.json` are byte-identical to the freeze run. The separate July workbook replication reports zero eligible parent/evidence or allocation changes against the historical population, with its existing excluded-row/layout differences unchanged. Use fresh output-directory names for future runs.

| Legacy historical July metric | Frozen v6.2 | Step 2 |
|---|---:|---:|
| Concur-supported parents / eligible | 56/117 | 56/117 |
| Supported allocations | 68 | 68 |
| Concur residual eligible parents | 61 | 61 |
| Backup proposals | 63 | 63 |
| JE evidence rows | 64 | 64 |
| Gold parents supported | 56/76 | 56/76 |
| Complete-gold support | 56/73 | 56/73 |
| Gold allocations supported | 68/87 | 68/87 |

The additional six overall verified July void records do not change Concur support, claims, review exports or benchmark recall. The positive-only benchmark does not identify precision.

## Boundaries and remaining ambiguity

The key policy distinction is that an internal-only void disposition does not require ordinary external allocation support, while an ordinary parent does. This mapping is now explicit only in the new IMS layer; legacy void results are untouched. Clearing/lifecycle observations and externally supported allocation evidence remain distinct from source completeness and accounting readiness.

Routing completeness is deliberately relative to the currently configured route set. It must not become “all possible evidence exhausted” or automatically trigger human review. Future State Payments applicability, source availability routing, mixed-source coverage, cross-source reservation release, final review and accounting finalization remain separate steps.

No matcher functions were moved or changed. No diagnostic netted-payment rule was promoted. No master decision memo, legacy output or CLI, locked sanitizer, source workbook or frozen expected result was changed. No commit, merge or push is part of this implementation task.
