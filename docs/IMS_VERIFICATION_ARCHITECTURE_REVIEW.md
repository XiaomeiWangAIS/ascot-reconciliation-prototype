# AIC IMS transaction verification — architecture review

**Review date:** 27 October 2026. **Branch:** `feature/revise-sun-allocation-matching`.

**Status: proposal only.** This review covers the current working tree, including the uncommitted approved v6.2 implementation and separately isolated diagnostics. It authorizes no matching change, source adapter promotion, code movement, workbook edit, merge, commit, or push. Only this document is added by this task.

## 1. Recommendation

The system should be centered on **verification of the AIC IMS transaction population**. Concur/SUN is one evidence source. Absence of Concur support is a source outcome, not proof of an IMS error, and need not become a human task until other applicable evidence routes have been considered. Unused Concur rows are not reconciliation exceptions merely because IMS does not claim them.

A small additive refactor is worthwhile before further matcher expansion. A broad rewrite is unnecessary. Keep the tested matcher behind a Concur evidence interface; add an IMS-level record and decision boundary above it; separate the Concur residual from the final human-review queue. Extract the stable internal controls only after those interfaces have demonstrated parity. Do not build a universal matcher or a speculative State Payments parser.

The monthly cash-expense episode remains the accountability and finalization unit. The IMS parent is the primary **transaction verification** object within that episode. Those responsibilities coexist: verifying a payment does not independently establish its accounting treatment or authorize a final JE.

## 2. Audit scope and evidence

Read-only inspection covered all `src/ascot` modules, current verifier/export functions, sanitizer classification and allocation linkage, test coverage, current output record fields, manifests, the master decision memo, and the source/shadow evaluation scripts. The repository currently uses flat Python modules and function-based batch processing; no reusable evidence-router framework exists.

Primary references:

- [Master rules and decisions](ASCOT_AIC_CURRENT_RULES_AND_DECISIONS.md), including versioned and superseded sections.
- [Current verifier](../src/ascot/verify_ims_sun.py), especially `ims_preverification`, `sun_eligibility`, `allocation_candidates`, `native_concur_invoices`, `concur_invoice_plans`, `resolve_invoice_claims`, `verify_transactions`, `export_results`, and `main`.
- [Current matching specification](ims_sun_verification.md) and [v6.2 results](ims_sun_v6_2_results.md).
- [IMS sanitizer](../src/ascot/sanitize_aic_ims.py), [IMS QA](../src/ascot/qa_aic_ims.py), [SUN sanitizer](../src/ascot/sanitize_sun_jnl.py), and their processing/QA manifests under `data/processed`.
- [Previous Day/WF control](../src/ascot/reconcile_previous_day_to_wf.py), [IMS/WF control](../src/ascot/reconcile_current_month_ims_to_wf.py), and their tests.
- [Rejection gate](../src/ascot/review_rejections.py), [synthetic cash-expense skeleton](../src/ascot/aic_cash_reconciliation.py), and [synthetic assessment workflow](../src/ascot/workflow.py).
- [Concur alternative-source diagnostic](../data/validation/concur_new_july/evaluate_source.py), [same-account/day screen](../data/validation/concur_new_july/screen_netted_payments.py), and [residual vendor/day shadow](../data/validation/concur_new_july/residual_vendor_day.py).

Documentation chronology matters. The master memo's high-level flow still says actual-cleared-date-only eligibility, while its later v6.1 section and executable code also admit narrowly defined truly blank parents. Older memo sections quote superseded v5 counts. The v6.2 specification also says the new Concur workbook was unavailable; subsequent diagnostics inspect it. These are documentation consistency issues, not permission to change executable rules. This review uses current code and dated evidence, preserves that history, and leaves those other documents unchanged as requested.

## 3. Current architecture

```mermaid
flowchart TD
    I[IMS workbook] --> SI[Locked IMS sanitizer and QA]
    SI --> IP[Canonical IMS parents and linked allocations]
    W[WF and Previous Day workbooks] --> SW[Separate locked sanitizers and QA]
    SW --> BC[Previous Day/WF and IMS/WF upstream controls]
    IP --> BC
    C[Historical SUN workbook] --> SC[Locked SUN sanitizer]
    SC --> CE[Canonical SUN accounting rows]
    IP --> V[verify_ims_sun.py]
    CE --> V
    V --> IC[IMS internal and eligibility results]
    V --> AR[Allocation candidates, support and reuse audit]
    AR --> PR[All allocations plus parent net-zero]
    PR --> EX[Concur-specific results and review file]
    PR --> BP[Backup proposals and SUN JE evidence export]
```

These are separate batch tools rather than one integrated production orchestrator. The LangGraph examples illustrate episode ownership, exceptions and final approval using synthetic records; they do not connect the locked canonical pipelines into a deployed workflow.

### What already works architecturally

- IMS sanitization distinguishes source parents from supplemental allocations and control/balance rows. Stable source provenance, raw values and linkage remain available. Supplemental rows do not inflate the payment population.
- `verify_transactions` starts from IMS parents, validates identifiers and allocation linkage/periods, and returns one parent result for every supplied IMS parent, including Concur-ineligible parents. It does not require every Concur row to be consumed.
- Individual allocation outcomes remain visible under incomplete parents. Full-parent support requires all linked allocations and signed-source-plus-allocation net-zero validation.
- Same Month Void controls are already internal-only. Neither passed nor failed void rows search or reserve SUN evidence.
- Candidates, vendor triangulation, effective versus original Account, dependency rollback, ambiguous claims and final reuse conflicts remain auditable.
- Exports are proposals/evidence, not edits to raw workbooks or automatic JE insertion. Input/output hashes and rule versions are recorded.
- The earlier upstream controls are distinct from supporting-evidence verification. Preserve that separation.

### Where the current design is coupled

1. `verify_ims_sun.py` combines IMS validation, source eligibility, Concur scope, Concur matching, claim adjudication, parent completion, status assignment, summary/export and CLI ingestion.
2. `status=VERIFIED` is assigned from Concur parent support. This is a legacy component-level conclusion, not a combined decision across evidence sources. `sun_verification_status` currently mirrors `sun_support_status`.
3. `human_review_required.jsonl` is the **eligible Concur residual**, not an evidence-routed final queue. It excludes Concur-ineligible parents; it cannot account for the entire IMS population by itself.
4. `ims_internal_control` records clearing/void controls, while `allocation_net_passed` is calculated elsewhere. It is not a complete summary of all applicable IMS controls.
5. `main` rejects missing SUN periods globally. That is reasonable for a complete Concur component rerun, but unsuitable as the future system-wide response when another source is available.
6. `aic_population` hard-codes historical `Page1_1` and the full AIC company/bank tuple. `export_results` repeats those historical scope constants in its manifest. New formats currently require isolated adapter/binding accommodations.
7. Backup proposals hard-code `Concur report`, and JE evidence exports are SUN-specific. Those are valid source-specific outputs, but cannot serve as universal completion outputs.
8. The synthetic skeleton requires Concur input and treats `state_payment_in_concur` as a preclassified condition. It contains no independently inspected State Payments evidence matcher. Its `accounting_ready` and JE decisions must not be mistaken for implemented payment verification.
9. The rejection gate evaluates review items supplied to it; an empty list passes. It does not independently prove that all source rejections have been discovered. It replaces the current item review rather than preserving an append-only revision history.

## 4. Corrected architecture and responsibility

```mermaid
flowchart TD
    IMS[Canonical AIC IMS parents and allocations] --> CORE[IMS identity, lifecycle and internal controls]
    CORE --> ROUTER[Evidence router]
    CF[Concur formats] --> CA[Format-specific adapters]
    CA --> CV[Concur evidence verifier]
    SF[Inspected State Payments source] --> SA[State-specific adapter and verifier]
    ROUTER --> CV
    ROUTER --> SA
    ROUTER --> FUT[Future source verifier]
    CV --> COMB[Combined attempts, coverage and evidence claims]
    SA --> COMB
    FUT --> COMB
    COMB --> DEC[IMS overall decision]
    DEC --> VERIFIED[VERIFIED with verification basis]
    DEC --> UNRESOLVED[UNRESOLVED with routing completeness]
    UNRESOLVED --> REVIEW[Actionable residual human review]
    VERIFIED --> ACCOUNT[Separate accounting readiness and proposed outputs]
    REVIEW --> ACCOUNT
    ACCOUNT --> FINAL[Episode controls and accountable final approval]
```

Upstream WF/Previous Day and IMS/WF controls feed the episode controls and relevant blockers; they do not establish individual payment identities. A missing or conflicting record must not stop unrelated transactions from being processed.

The top-level run must retain one record per relevant canonical IMS source parent, including outstanding, returned, void and other lifecycle states. Do not silently narrow that inventory to the Concur-eligible subset or recreate parents from benchmark rows. Record the canonical population snapshot and applicability separately. Balance-forward/control rows and orphan supplemental QA findings remain separate artifacts linked to affected scope; they are not invented IMS payments.

## 5. Grain, dimensions and dates

### Payment versus accounting allocation

IMS is approximately payment/bank-flow grain: a parent usually represents one outgoing payment, with linked workpaper allocations. This is a working model, not proof that upstream aggregate WF control identified one specific bank row per parent.

Concur/SUN is often accounting-allocation grain. Several rows, invoices, Accounts, Cost Centers or classifications can represent one payment. Therefore **many Concur rows → one IMS payment** is legitimate in principle. The source verifier must establish that relationship from approved evidence, not assume a universal one-to-one join. Conversely, a Concur amount equalling a parent Credit does not authorize dropping the parent's linked allocation structure.

The current matcher targets canonical allocation Amounts, then requires full-parent completeness. A future approved payment-level relationship should identify its target grain and explicit allocation coverage. It must not manufacture individual allocation matches from a parent-level sum or discard unrepresented allocations. Mixing partial coverage across evidence sources also needs an explicit coverage rule before automation.

### Account and Cost Center classification

| Relationship or control | Current role | Architectural recommendation |
|---|---|---|
| Direct allocation support | Populated exact Account and Cost Center are mandatory accounting evidence, with Amount and vendor | Retain as the current method's contract; do not turn them into a universal payment identity key |
| Legacy complete-reference group for one allocation | Common exact dimensions define its current group | Keep unchanged as a narrow Concur method |
| Native coherent invoice context | Invoice can span dimensions; each IMS allocation still matches its own dimensions | Preserve existing separation of invoice identity and allocation evidence |
| Controlled parent Account inheritance | Derived Account only under approved complete-invoice safeguards; original value remains blank | Retain original, effective and derivation fields; no general inheritance or Cost Center imputation |
| Parent signed amount plus allocations | Amount completeness control; dimensions are retained metadata, not proof of correct classification | Keep independent of external evidence and avoid claiming it validates GL treatment |
| Same Month Void | No Account/Cost Center requirement | Preserve exact period/absolute-amount netting and internal-only scope |
| Netted payment reconstruction | Dimensions can differ economically; residual shadow ignores equality | A potential source-specific method, not yet approved. Preserve every differing dimension and do not globally remove current requirements |
| Canonical source storage / JE preparation | Accounting metadata and inputs to separate accounting decisions | Preserve faithfully; payment support alone cannot authorize accounting reassignment |

The present architecture over-promotes dimensions **if its single accounting-first candidate gate is treated as the exhaustive definition of Concur payment support**. It does not follow that the existing gate is wrong for its approved methods. Introduce method boundaries before considering a distinct approved payment-reconstruction rule.

### Date semantics

| Date | Meaning / current use | Must not imply |
|---|---|---|
| IMS transaction date | Source transaction timing and provenance | Equality with Concur Paid Date |
| IMS Date Cleared / normalized status | Clearing evidence and current Concur eligibility; preserve raw status/date tokens | That a supplemental blank date creates an ineligible parent; that all blank parents are valid |
| Concur Paid Date | Source payment context; a valid date is required by current candidates; coherent native invoices require a shared date | Equality with either IMS date |
| Shared Concur Paid Date in an aggregation | Hypothesis that contributing Concur rows belong together | Independent proof of a common payment or permission to combine dates |
| Accounting period | Current matching population boundary | Permission to introduce cross-period matching using date proximity |

Preserve current v6.1 eligibility exactly: valid cleared/multiple dates, or the narrow authorized truly blank normal-parent path with usable linked allocations. Explicit non-date statuses remain excluded from Concur. Outstanding/returned statuses may have lifecycle implications for the overall record; this review does not authorize searching them with another source or treating them as bad payments.

## 6. Concur evidence hierarchy

This is a conceptual hierarchy of evidence strength, **not** a new greedy processing order.

| Layer | Implementation and approval | Decision behavior |
|---|---|---|
| A. Direct allocation support | `allocation_candidates`: one row, exact accounting dimensions and Amount, then existing normalized vendor and payment checks | Preserve all rivals; exact rows do not automatically win over other valid interpretations |
| B1. Complete explicit reference group | All rows in the current source/period/vendor/reference/account/center group; absent totals retain legacy compatibility; supplied totals require coherent invoice structure | No arbitrary subsets, forced totals or reference-only inference |
| B2. Native invoice and linked-allocation context | `native_concur_invoices`, `concur_invoice_plans`; approved sibling context and controlled Account inheritance | Explicit reconciliation and coverage, unique anchors, dependency-aware rollback, then payment/reuse checks |
| C1. Same-account/day aggregation | `screen_netted_payments.py`; diagnostic only | Entire same-date/accounting/payment bucket; literal vendor equality in that experiment is stricter than current normalized identity |
| C2. Residual vendor/day aggregation | `residual_vendor_day.py`; diagnostic only | After approved methods and reservations, entire remaining normalized-vendor/date bucket; dimensions/references/totals may differ; one simultaneous pass |

Approved methods retain their joint ambiguity and reuse evaluation. Candidate ordering, source row order and proximity must not choose winners. Should a residual method later be approved, its input must be an explicit unused/reserved population with a recorded reservation policy; it cannot infer availability from final supported parents alone. Supported allocations under incomplete parents and unresolved plausible claims also reserve evidence.

The residual shadow's latest July result is 60/76 gold parents and 69/87 gold allocations versus the new-source approved baseline 56/76 and 65/87, plus three non-gold parents. This is a diagnostic result, not a revised production baseline. It recovers four gold parents also seen in the earlier aggregation screen, does not recover R73 under its whole-vendor/day constraint, and has no successful July cross-Account witness. Jan–Jun additions lack gold validation. Positive labels do not identify precision. Neither experiment is imported into the proposed default Concur module.

## 7. Source adapters and State Payments

### Concur format boundary

Use `source format → inspected adapter → canonical Concur evidence → Concur verifier`. Keep `sanitize_sun_jnl.py` locked for historical `Page1_1`; do not generalize it speculatively to new layouts. An adapter must preserve source file/sheet/row, raw values, Amount, vendor, dimensions, dates, references, payment information, entity/bank fields and nullable optional fields. `Total Amount` is optional structural evidence, never the canonical payment Amount or a mandatory field for all Concur methods.

Separate a **source dataset descriptor** from individual evidence rows: adapter/schema version, source hash, accounting period, declared/observed entity scope, available fields, QA results, extraction coverage and limitations. Historical exact bank-code scope remains unchanged. A new format lacking Bank Account Code needs independently justified scoped selection; never synthesize the code from a bank name. The July diagnostic's exact company/bank-name selection and validated unlabeled date column are format-specific findings, not generic aliases.

Future adapters must fail visibly on unknown structure or missing required semantics. Missing caches are not calculated from Total Amount. Do not infer new headers or dates from successful matches. The matcher consumes a validated evidence dataset and scope descriptor; it should not need dynamic module loading, monkey-patched source gates, or rewriting hard-coded export manifests. Those mechanisms remain acceptable isolated experiments, not the target interface.

### Future State Payments evidence

No independent State Payments sanitizer/verifier was found. The synthetic skeleton explicitly says state-payment information currently comes through Concur, and does not use the historical inbox/template. This user's architectural clarification establishes a future modular evidence responsibility; it does not establish a current machine-readable State Payments layout or restore an obsolete procedure.

Before implementation, inspect actual State Payments sources and periods, authoritative identifiers, amounts/signs, payee identity, entity scope, lifecycle/eligibility, relationship grain, duplicates, cancellation semantics and completeness. Then implement its adapter and verifier using its own empirical rules. Reuse the attempt/provenance/claim contract, **not Concur's Account/Cost Center, Trans Ref, Total Amount or payment-policy assumptions**.

State Payments may be a distinct business evidence route even if some backing records arrive through Concur. Preserve underlying evidence lineage so the same Concur payment cannot be independently reused through two differently named routes. Source availability and authority are configuration/evidence questions, not facts to infer from a category label.

## 8. Proposed status model and compatibility

Use two decision axes: **overall payment verification** and **review routing**. Keep lifecycle/applicability, control results and accounting readiness separate. Do not introduce a single enum mixing `VERIFIED`, `UNRESOLVED` and `HUMAN_REVIEW_REQUIRED` as equivalent levels.

### Evidence attempt

Propose a source-neutral `support_status`: `SUPPORTED`, `NOT_SUPPORTED`, `AMBIGUOUS`, `NOT_APPLICABLE`, `NOT_RUN`, or `ERROR`. These are proposed new contract values, not renames to existing exports. Retain source-specific reason codes and evidence details. Human-facing labels can say “Supported by Concur” or “Not supported by Concur.” Distinguish no support, invalid input, payment conflict, incomplete coverage and reuse in reasons rather than declaring accounting failure.

Also record `attempted`, applicability/basis, execution status, search scope/completeness, and coverage (`NONE`, `PARTIAL`, `FULL`). Missing input is `NOT_RUN` with `SOURCE_UNAVAILABLE` or an execution error, not `NOT_APPLICABLE` and not “searched, no match.” An unimplemented State Payments route must never appear as searched. A route skipped because already adequately verified is explicitly `NOT_RUN` with its skip reason.

### Overall decision

Propose `overall_verification_status = VERIFIED | UNRESOLVED`, `verification_basis`, `routing_complete`, and a separate review record containing `human_review_required` and actionable reasons. Until a run completes, lack of a current verification decision is a processing state, not a final exception.

Decision rules:

1. Required IMS controls and source coverage are evaluated for the transaction's lifecycle. A failed applicable amount/completeness control cannot be repaired by finding external evidence.
2. A full, approved, unambiguous, non-reused support relationship from an applicable source can establish external support. Concur non-support alone does not veto valid State Payments support.
3. A pending Concur candidate is not silently erased if another source supports the parent. Preserve it and its reservations. A mere source miss is different from a material contradiction or shared-evidence ownership issue; the latter needs an explicit disposition before verification if it affects the selected support.
4. Initially require one source to establish full required coverage. Do not automatically union partial Concur and State Payments allocations, choose between conflicting amounts, or double-count corroboration. Mixed-source coverage/precedence is a later business decision.
5. If no source supports the payment, record `UNRESOLVED`; set human review once configured applicable automated routes are completed or explicitly unavailable/dispositioned. Keep lifecycle-deferred items visible without automatically demanding immediate review. Availability never pretends that a search occurred.
6. Same Month Void is an internal-only disposition with no external evidence obligation. A proposed future overall decision may express a passed void as `VERIFIED` with `verification_basis=IMS_INTERNAL_VOID_CONTROL`, provided this limited scope is explicit. A failed void remains unresolved. This is a proposed mapping for the new record, not a change to legacy void outputs and not a claim of external payment verification.

### Backward-compatible projection

| Existing field/output | Current meaning | New compatible treatment |
|---|---|---|
| `sun_support_status=SUPPORTED` | Complete Concur allocation support plus parent net-zero | A Concur attempt with full support; new overall decision also evaluates core controls and claim ownership |
| Eligible `sun_support_status=HUMAN_REVIEW_REQUIRED` | Concur cannot complete support | `NOT_SUPPORTED` or `AMBIGUOUS` attempt with original reasons; continue evidence routing |
| `sun_support_status=NOT_APPLICABLE` | Excluded from this Concur search | Source applicability only; retain parent in overall inventory |
| Legacy `status=VERIFIED` | Concur component completion | Preserve in legacy exports; do not read it as the new combined status |
| Legacy excluded `status=HUMAN_REVIEW_REQUIRED` | Broad legacy routing, even for passed voids | Do not copy into the final review flag; project explicit lifecycle/control fields |
| `human_review_required.jsonl` | Eligible Concur residual only | Keep file unchanged for existing consumers; label its scope in new metadata and add a distinct final queue later |
| `reason_code` | First lexical reason, not business priority | Preserve; use all reasons and blocker scope for combined decisions |

New summary denominators must separately report all IMS parents, source-eligible/searched parents, per-source support, overall verified/unresolved, deferred/excluded lifecycle items, and final review. A Concur support rate is not the system automation rate.

## 9. Proposed combined evidence record

Prefer an additive versioned record that references the existing detailed allocation evidence rather than flattening or replacing it. The following is an illustrative contract, not an implementation mandate:

```text
record_schema_version / run_id / accounting_period
ims_transaction_id
ims_snapshot_ref                 canonical input hash and original workbook/sheet/row
allocation_refs                 every canonical linked allocation, unchanged
lifecycle                       original cleared/status/date information and applicability
internal_controls[]             control ID, applicability, status, basis, member IDs, reasons
evidence_attempts[source_id][]   source snapshot, rules version, approval status, attempted,
                                applicability, execution/support status, coverage,
                                source reasons, detailed result reference
support_relationships[]         relationship ID, source/method, target grain,
                                covered parent/allocation IDs, all evidence refs,
                                sums/differences, dates, original/effective dimensions,
                                derivations and uniqueness proof
evidence_claims[]               evidence identity, owner, reserved/committed/contested state,
                                dependencies and any explicit sharing authorization
overall_verification            status, basis, accepted relationship IDs, blockers,
                                routing completeness and decision-policy version
review                          required, actionable reasons, disposition/history references
accounting_output_refs          proposals/evidence only; separate readiness/approval
```

Amounts remain Decimal text with their original/raw representations available. Source record identity includes source namespace, input snapshot hash and exact sheet/row, not row number alone. Preserve the current path/sheet/row key for compatibility; do not replace it in the existing matcher during the first refactor. Row-based IMS IDs are stable within a canonical snapshot, not across different workbook layouts; preserve audited crosswalks rather than silently regenerating IDs.

An evidence relationship explicitly says whether it supports one allocation, a complete parent, or a controlled internal group. Detailed original and active candidates remain available, including rejected alternatives and `search_complete` scope. Multiple attempts/reruns must not overwrite earlier conclusions or reviewer decisions. A normalized source status must never discard specific evidence of a conflict.

## 10. Reuse and evidence routing

**Reuse belongs at both levels.**

Inside Concur, retain the current population-wide two-pass claims, unresolved reservations and dependency-aware invoice rollback. The router must submit the complete eligible source population for adjudication, not loop over parents with fresh evidence pools. Otherwise two individually successful calls could reuse the same row.

At the combined layer, validate all accepted relationships against an evidence-claim registry. Detect duplicate underlying evidence across adapters, source aliases and re-exports when authoritative lineage establishes identity. Do not deduplicate equal-valued rows: identical-looking occurrences can be legitimate distinct source records. Preserve source occurrences and link proven aliases explicitly.

Reservations and committed uses are different. A supported allocation under an incomplete parent retains its claim. Ambiguous/payment-conflicting candidates may reserve rows. Releasing such a reservation requires recorded adjudication, not a router preference for another source. Alternative-source verification must not free contested Concur evidence for another IMS parent without an explicit claim-resolution policy. Independent corroboration can be retained, but cannot multiply the economic coverage.

Initially the registry can be a deterministic in-memory run artifact plus a hashed claims export; no database or general event system is necessary. Cross-run persistence, reviewer override history and multi-user finalization need design when actual workflow integration begins. Never infer sharing authorization from a successful sum or a common parent alone.

Human review consumes the routed residual **and material control/conflict issues**, preserving attempted sources and why each did not complete support. It must also account for applicable non-Concur lifecycle/control failures that the existing Concur-only review export omits. Source errors can be reviewed or rerun without stopping unaffected work. The broader rejection-finalization queue remains distinct: it may contain WF/episode items that are not IMS verification parents.

## 11. Concrete module boundaries and migration map

Keep the repository's flat module convention initially. These names are proposed; no files below are created by this review.

```text
src/ascot/
    sanitize_aic_ims.py              unchanged
    sanitize_sun_jnl.py              unchanged historical adapter
    ...existing WF/Previous Day sanitizers, QA and aggregate controls...
    verify_ims_sun.py                compatibility API/CLI and existing matcher initially
    verification_records.py         additive attempt/relationship/overall contracts
    concur_evidence.py               wrapper over approved matcher; explicit dataset scope
    ims_internal_controls.py        later extraction of unchanged control functions
    evidence_claims.py              shared claim validation, source lineage and run audit
    verify_ims_transactions.py      small batch coordinator, routing and overall decisions
    unresolved_queue.py             final routed residual projection
    review_rejections.py            existing separate finalization gate
```

When State Payments is inspected, add `sanitize_state_payments.py` (or a source-specific adapter name) and `state_payment_evidence.py`. A separate `evidence_router.py` becomes useful only when there are multiple real routes; initially routing and decision functions can live in `verify_ims_transactions.py`. Move to `controls/`, `evidence/`, `verification/`, `review/` packages only when complexity justifies it. A directory rename does not establish a behavioral boundary.

| Existing component | Classification | Proposed destination / smallest action |
|---|---|---|
| `sanitize_aic_ims.py` / `qa_aic_ims.py` | Correct, validated core input boundary | Keep unchanged; consume canonical parent/allocation snapshots and QA references |
| WF/Previous Day sanitizers, QA and `extract_aic_wf_legacy_categories.py` | Correct upstream source/control boundaries | Keep explicit categories, exact source grain, duplicates and provenance; no integration rewrite |
| `reconcile_previous_day_to_wf.py` / `reconcile_current_month_ims_to_wf.py` | Correct distinct controls | Keep names and arithmetic; attach summaries/exceptions at episode boundary, not Concur support |
| Inspection modules for those controls | Reusable diagnostics | Keep outside production evidence adjudication |
| `ims_preverification`, `clearing_dates`, `truly_blank_date_cleared` | Core logic located in Concur module | Later extract unchanged to `ims_internal_controls.py`; re-export old symbols |
| `sun_eligibility` | Source applicability policy with IMS facts | Keep as Concur eligibility initially; do not turn it into a universal source gate |
| Parent identifier/link validation and final allocation-net calculation | Core invariants located in source verifier | First expose existing results; later extract a pure helper with parity, without changing sanitizer linkage |
| `aic_population` / input-scope constants | Concur historical dataset selection | Keep historical behavior; eventually inject validated scope at wrapper boundary with format-specific manifest metadata |
| `allocation_candidates`, `identity_evidence`, `payment_agrees`, native invoice plans and claim resolution | Source-specific logic, logically reusable | Keep approved methods intact behind `concur_evidence.py`; payment semantics are not a universal source contract |
| `verify_transactions` | Useful batch API but mixed responsibilities | Wrap first; later delegate core checks while retaining three-argument API and legacy result shape |
| `inspect_ims_sun_allocations.py` | Reusable source diagnostic with imports coupled to verifier | Leave operational; preserve imports/re-exports when helpers move |
| `allocation_sun_support.jsonl` | Correct detailed allocation audit | Keep; reference it from new source attempts, do not drop partially supported lines |
| `verification_results.jsonl` | Rich reusable Concur component record with misleading overall aliases | Preserve legacy record; add separate combined output rather than changing meanings in place |
| `human_review_required.jsonl` | Misnamed when treated as final system queue | Preserve compatibility; new coordinator later writes `unresolved_ims_transactions.jsonl` and final review projection |
| `aic_ims_backup_updates.csv` | Correct Concur-specific proposals | Keep `Concur report` proposals only for fully Concur-supported parents; other sources must not inherit that label |
| `matched_sun_je_backup.csv` | Correct Concur evidence export, not a JE builder | Preserve all source rows and original/effective dimensions; future combined index references source-specific evidence |
| `verification_summary.json` / `verification_manifest.json` | Reusable audit, source-specific assumptions | Preserve old outputs; new run manifest distinguishes adapter, matcher, control, decision and shadow versions, scope and availability |
| `review_rejections.py` | Separate finalization responsibility, partial implementation | Keep gate behavior; later verify rejection-population completeness and preserve review revisions before integration |
| `aic_cash_reconciliation.py` / `workflow.py` | Synthetic episode/LLM prototypes | Retain as examples; do not import interactive/API/demo execution into a deterministic batch coordinator |
| July adapters, benchmark evaluators and shadow scripts under `data/validation` | Isolated empirical work | Keep diagnostic-only; no default production imports or promotion through a refactor |
| Master memo and historical reports | Governance and dated evidence | Reference now; update conceptual flow and stale current statements in a separate approved documentation change, retaining chronology |

Do not combine `money` implementations or tolerances across modules as cosmetic cleanup. The verifier's `0.00001` precision-noise tolerance, exact void arithmetic, cent-based upstream accounting controls and sanitizer/QA tolerances serve different purposes.

## 12. Minimal refactor sequence and acceptance gates

| Step | Small reviewable change | Required proof before proceeding |
|---|---|---|
| 0. This review | Establish IMS-first ownership, source versus overall statuses, method approval boundaries | Documentation only; no executable changes |
| 1. Add records and Concur facade | Add a versioned source-attempt projection/wrapper around existing `verify_transactions`; keep legacy API/CLI/exports intact | Identical parent/allocation decisions, candidates, evidence rows, eligibility, void results, reuse and exports on frozen historical/new-source fixtures |
| 2. Add a thin IMS coordinator | One record per canonical parent; Concur is the only implemented evidence route; add overall policy and source availability explicitly | Population conservation, no fabricated attempts, source miss not renamed accounting error, passed/failed void scope, lifecycle exclusions retained; compare legacy output separately |
| 3. Separate final review projection and audit boundary | Add source-residual versus overall-residual outputs and a combined claims/provenance manifest; preserve current Concur proposal/export behavior | No queue omission of control failures; no Concur label on other-source completion; conflicts, partial support and missing sources remain visible; no changed workbook contents |
| 4. Extract core controls only if needed | Move existing pure clearing/void/control arithmetic behind compatibility re-exports | Exact control records and source decisions before/after, including derived-account checks that currently consult parent balance |
| 5. State Payments integration later | Inspect source, implement its own adapter/verifier, then explicit multi-source routing and claim adjudication | Positive and negative/source-conflict examples, applicability and authority decisions, cross-source duplicate evidence checks, final residual review tests |

Steps 1–3 can be small additive changes; do not move every matcher function first. An unavailable optional source must no longer globally abort IMS verification, while the legacy Concur CLI may keep its existing complete-period requirement. Overall status policy should be explicitly reviewed when step 2 is implemented; a refactor must not silently change what historic `VERIFIED` counts mean.

New tests should target contract behavior rather than mirror implementation: Concur unsupported but another approved source fully supports; no source implemented/available; material contradictory source evidence; supported allocation under incomplete parent; shared evidence via source aliases; passed and failed internal-only voids; lifecycle-deferred records; overall verified but JE/accounting readiness still blocked. Use clearly synthetic source results for future-route contract tests, not a pretend State Payments parser.

Existing test assets remain the regression base: `test_verify_ims_sun.py` covers direct/group candidates, eligibility/void exclusions, payment policy, parent completeness, source-preserving derivation, context rollback, reuse, historical conservation and deterministic exports. `test_sanitize_sun_jnl.py` covers inspected layouts/amounts/provenance. The two reconciliation test files protect upstream controls. `test_july_benchmark_shadows.py` and the isolated residual tests protect experiments, not their production approval. Locked IMS/WF/Previous Day QA reports complement tests; they are not full workflow certification. No dedicated rejection-population completeness or end-to-end multi-source integration test currently establishes those future claims.

Use versioned output directories and frozen input/output hashes for parity; do not overwrite historic results to make a migration appear identical. Rule versions and adapter/decision schema versions must evolve independently. Run existing tests plus relevant new contract tests when code is changed. This documentation-only task does not need to rerun pipelines or regenerate artifacts.

## 13. Components and behavior to leave untouched

- Locked IMS sanitizer, raw status/date handling, parent/allocation linkage, source IDs and canonical values.
- Historical SUN sanitizer and inspected canonical sheet selection; all existing WF/Previous Day source boundaries and QA.
- Same Month Void exact internal groups, no forced pairing, and no external claims for void rows.
- Current allocation accounting rules, native invoice coherence, controlled derived Account, effective/original provenance, payment/check veto, ambiguity and dependency-aware reuse behavior.
- Final complete-parent net-zero validation and the prohibition on dropping inconvenient linked allocations.
- Upstream aggregate control populations and genuine January/February differences; do not force offsets or invent individual IMS/WF matches.
- Existing files, legacy statuses, exports and manifests during the first additive wrapper step. Backup changes remain proposals and JE insertion remains manual/pending.
- Human accountability and rejection-finalization obligations; synthetic accounting or LLM confidence thresholds remain illustrative.

## 14. Business decisions that remain pending

| Topic | What must be established before production change |
|---|---|
| Netted payment support across dimensions | Approved relationship grain, independent payment identity evidence, full bucket/reservation policy, negatives and additional labelled periods; no promotion based on recall alone |
| Account/Cost Center relaxation | Which relationship methods can use them as metadata rather than mandatory evidence; no blanket removal from direct/invoice methods |
| Direct Debit versus ACH/Wire and checks | Confirm business meanings and any narrow equivalence; preserve current veto until approved |
| Many IMS allocations supported by one evidence row | Explicit allocation/coverage relationship and authorized sharing; arithmetic alone does not permit row reuse |
| Partial support across multiple evidence sources | Coverage algebra, overlapping claims, amount differences, corroboration, material conflicts and authority; initially require one source's full support |
| State Payments | Actual current source, schema, provenance, source authority, scope, eligibility and identity rules; no assumed email/template restoration |
| Cross-format Concur ingestion | Inspected adapters, missing bank fields/date semantics, stored formula-cache policy and independent entity-scope proof |
| Source completeness | March/June extraction limitations and other missing exports; absence of evidence is not a negative label |
| Blank-date eligibility | Existing narrow approved path remains; no empirical historical blank-parent support population establishes broader eligibility |
| Cross-period payment relationships | Not currently enabled; preserve period boundaries unless separately evidenced and approved |
| Void and lifecycle overall display | Explicit internal-only verification basis versus normal external support; preserve existing control/exclusion behavior |
| Review and final accounting action | Persistent decision history, accountable owner, source-rejection completeness, authoritative accounting mappings and final JE integration |

## 15. Final recommendation and change scope

**A small code refactor is justified; a matcher rewrite is not.** First add (1) a Concur facade and source-attempt projection, (2) an IMS-centered combined record/coordinator, and (3) a separate final residual-review and claims-audit projection. Extract unchanged internal controls as a fourth step only when it reduces actual coupling. Preserve backward compatibility throughout.

Wait for real State Payments development before implementing its parser, a general source registry/router, cross-source coverage composition, persistent claim storage, or package-wide reorganization. Keep locked sanitizers, approved matching/control arithmetic, upstream controls and workbook proposal boundaries untouched.

This task adds only `docs/IMS_VERIFICATION_ARCHITECTURE_REVIEW.md`. Existing working-tree changes and diagnostic artifacts remain as found. No production logic, memo, tests, data, source workbook, manifest or historical output is updated; no merge, commit or push is performed.
