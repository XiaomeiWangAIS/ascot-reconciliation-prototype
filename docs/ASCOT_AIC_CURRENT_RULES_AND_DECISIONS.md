# Ascot AIC — current rules and decisions

As of **2026-10-28**. This is the master working-memory and rule-governance document for the reconciliation prototype. It consolidates current decisions; it does not change executable rules or rewrite historical results. Relative paths below resolve from the repository root unless linked explicitly.

## Current production AIC workflow — LOCKED and manually accepted

The stable monthly command is `python -m ascot.reconcile_aic`, delegating to the accepted `src/ascot/run_aic_workpaper.py` runner. Usage is documented in [Run monthly AIC reconciliation](RUN_MONTHLY_AIC_RECONCILIATION.md) and [README](../README.md). Three real monthly workbooks are required: Resource Pro Cash, Concur, and State Payments. The manually separated Concur-supported and State-Payment-supported IMS workbooks are positive-label validation fixtures only, never required production inputs.

The complete canonical IMS population goes through the unchanged Concur verifier first. Concur-supported parents are removed before the unchanged STATE_PAYMENTS_1.1 verifier runs. Ownership is exclusive; evidence reuse and duplicate backup evidence fail validation. Source matching rules remain those locked in their feature specifications.

The output is `<Month> <Year> Resource Pro Cash_concur_state.xlsx`, preserving the Resource Pro workbook rather than rebuilding IMS. Exactly one far-right `unverified` column contains literal `unverified` only where human review is required; all other entries are blank. Passing internal void controls remain blank. The accepted July policy defers all 14 Outstanding parents with blanks. No highlight or exception worksheet is required. Immediately after IMS come `concur payments + <Month>` and `state payments + <Month>`, containing only accepted original source rows, all original columns in original order. Other original sheets remain in their original relative order. Reserved backup tabs are replaced on rerun and the existing flag column is reused; overwriting an existing output requires an explicit option. The original Resource Pro workbook is never overwritten.

Historical architecture/diagnostic statements below about unimplemented routing or workbook automation describe their original stage and are superseded for this accepted integration scope. They do not supersede current matching rules. Broader routing, UI, re-upload and final JE assembly remain outside this stage.

July acceptance uses the currently supplied source files: 137 parents, Concur ownership 114, State Payments ownership 0, three review flags, six passing internal-only cases and 14 deferred Outstanding parents. The project owner confirmed that State Payments validation evidence was accidentally included in the Concur input. Consequently all 28 State Payments gold parents are claimed by Concur under upstream priority; this is an input-overlap explanation, not a change in source matching or an independent confirmation of intended business-source ownership. The State Payments standalone 20/28 acceptance remains historical feature evidence. Gold labels do not control routing or establish precision. Corrected future inputs may produce different ownership counts.

**Current Concur feature decision:** **CURRENT LOCKED DESIGN** is IMS-centered, vendor-first, parent-payment reconstruction using `DIRECT_VENDOR_AMOUNT` and `VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT`. The authoritative feature specification is [Concur-supported IMS payment verification](ims_sun_verification.md). **IMPLEMENTED, rules 7.0:** production `verify_ims_sun.py` delegates to vendor-first parent matching; the SUPERSEDED v6.2 DESIGN remains reproducible at `b1e40b61013a061adbd55c09933080409d132465`. Earlier allocation-first general identity is **SUPERSEDED FOR GENERAL PAYMENT MATCHING**; historical rules/results remain below. Architecture expansion is paused; this decision adds no routing, State Payments, review infrastructure or workbook automation.

## 1. Purpose, authority, and status legend

Use this document to distinguish accepted rules from unresolved business meanings and experiments. Component reports retain their original evidence and chronology. If code, a report, and this memo disagree, record and investigate the discrepancy rather than silently choosing the result with the highest automation rate.

| Status | Meaning |
|---|---|
| **LOCKED** | Accepted project rule or design with stated empirical evidence. Implementation/QA status is recorded separately: a locked design may await production migration. Acceptance does not imply that unresolved business meanings or unimplemented behavior have been approved/deployed. |
| **PENDING ASCOT CONFIRMATION** | Evidence suggests a change may be appropriate, but Ascot has not confirmed the business rule. No production change is authorized by the evidence alone. |
| **DIAGNOSTIC / EXPERIMENTAL** | Sensitivity analysis, counterfactual, validation experiment, or proposed analysis. Must not silently become production logic. |
| **SUPERSEDED** | An earlier interpretation, implementation, or report-stage conclusion replaced by later evidence/decisions. Retained for provenance, no longer current. |

The historical `Ascot_AIC_Automation_Project_Memory_Memo_2026-09-15` was created outside the repository and was unavailable during the initial consolidation. The project owner subsequently supplied its foundational decisions in this conversation on 2026-10-26. Those decisions originated in earlier development discussions before the current repository documentation existed and are now migrated into this master memo, checked against current code and reports. This supplied history is decision provenance, not a claim that the original memo was recovered or independently inspected. No September memo was overwritten or deleted; preserve it as historical provenance if later supplied.

**LOCKED governance/design** below includes these explicitly established historical principles. That label records an accepted design constraint, not a claim that every workflow stage has been implemented and tested. Component implementation claims retain their specific QA/test evidence and limitations. No supplied foundational principle conflicts with newer repository evidence; none requires a new **SUPERSEDED** designation in this migration.

Repository chronology also matters: several core controls were committed on September 13–14, while later SUN and validation work is present in the working tree without corresponding commit history. Filesystem dates are not evidence of business approval. The change log below separates known dated commits from evidence reviewed on this memo's date.

## 2. Non-negotiable empirical-development principles — LOCKED

`inspect actual files → characterize real structure/month-to-month variation → design sanitizer → run → QA → lock`

For cross-source reconciliation:

`inspect actual empirical relationship → characterize patterns/exceptions → only then design production reconciliation logic`

Before writing sanitizer, parser, data-ingestion, or reconciliation logic for an Ascot source, inspect actual underlying data across relevant periods/samples. Documentation, SOPs, transcripts, screenshots, data-request documents, employee explanations, and assumptions can guide inspection but cannot establish workbook structure or machine-readable production rules by themselves. Never infer headers, row boundaries, formulas, continuation logic, field semantics, matching rules, or exception behavior from documentation alone. Flag unresolved structures and business meanings. Preserve raw evidence and provenance; historical/manual corrections must not silently become permanent machine rules. Do not infer a rule merely because it improves historical automation. A status promotion requires documented evidence, validation, and a material decision; business-rule changes also require the relevant Ascot confirmation.

**LOCKED governance:** this is a human-accountable reconciliation system. Automate clear, rule-supported cases; route missing, conflicting, ambiguous, or judgment-sensitive evidence to human review. Human intervention on one item must not stop unaffected automation. Preserve source evidence, exception history, material decisions, reviewer identity/rationale, and final accountability. Evidential reliability takes precedence over automation rate.

**LOCKED allocation of work:** a task is not inherently automated or augmented. Allocate work at the particular task episode / decision instance according to evidence completeness, uncertainty, and accountability requirements. Human judgment can define rules, provide evidence, interpret exceptions, revise rules, review results, and approve accounting treatment; it is not merely a fallback for machine failure. One identifiable human owner remains accountable for consequential reconciliation/accounting decisions. The automation boundary may evolve with evidence, process knowledge, and organizational conditions, through explicit rule provenance and governance rather than silent learning from human corrections.

**LOCKED material accountability record:** preserve material decisions, supporting source records, exception history, and an audit trail sufficient to explain consequential conclusions. Do not attempt to log every machine micro-action. Multiple plausible interpretations remain human review; arbitrary search order or “first match wins” cannot settle identity. A higher match rate is not a better control when achieved through weaker identity assumptions, arbitrary thresholds, evidence reuse, or unsupported combinations. Supporting evidence must not be reused across independent transactions in a way that purports to prove two different payments.

**LOCKED general processing:** use parsed accounting periods for Jan → Feb → … ordering, never arbitrary filesystem order. Historical Excel colors may remain presentation/provenance metadata, while production accounting logic consumes explicit normalized categories such as `category="IMS"`. Workbooks can contain huge formatted-but-empty regions: parsing must be memory-efficient and limited to meaningful data regions/columns where empirical inspection justifies the limits. Streaming and bounded-column approaches in `sanitize_aic_wf.py` and XML streaming in `sanitize_aic_ims.py` support this principle; it does not authorize uninspected fixed cutoffs that could discard real transactions.

Implementation boundary: `src/ascot/workflow.py` illustrates episode ownership, material judgment, and final approval using synthetic data; its illustrative LLM confidence threshold is **DIAGNOSTIC / EXPERIMENTAL**, not an Ascot accounting policy. `shared_records/TX001.json` is a prototype record, not historical reconciliation proof. The current modules do not establish a fully integrated, deployed orchestration or immutable exception-history store. In particular, `review_rejections.py` replaces an item's current review within the episode; preserving historical revisions remains a governance obligation, not a claimed implemented audit log.

## 3. Current end-to-end architecture — LOCKED design

1. Inspect and preserve monthly source workbooks; process in true accounting-period order. Sanitize WF, Previous Day, IMS, and SUN into separate canonical populations with source-row provenance and QA/manifests.
2. Run Previous Day → WF deterministic completeness control, including duplicate groups.
3. Independently run current-month IMS → WF aggregate control using explicit WF IMS categories and normalized IMS actual-cleared statuses. This does not establish individual IMS/WF identities.
4. Evaluate IMS internal controls, including Same Month Void period/absolute-amount groups. Void rows stop here for SUN purposes.
5. For applicable IMS parents, the current Concur feature design is the vendor-first payment reconstruction specified in section 4. Production rules 7.0 implement this design; retained v6.1 eligibility includes the narrow truly blank-parent path. Preserve unsupported, ambiguous, conflicting and excluded source outcomes distinctly. This updates the feature reference, not the surrounding workflow architecture.
6. Account for every rejection; escalate unknowns. Review exceptions and material human decisions before accountable finalization. A finalization gate does not freeze unrelated processing.

These are distinct controls and populations; passing one does not prove another or establish source completeness beyond the inspected exports.

### Working AIC Cash Expense workflow — LOCKED conceptual architecture

The earlier episode-level architecture remains current:

1. Ingest and normalize inputs.
2. Run upstream integrity checks: Previous Day ↔ AIC WF and current-month AIC IMS ↔ WF IMS-category population.
3. Perform rejection review.
4. Resolve transactions using evidence and classification, including the scoped IMS/SUN controls above where applicable.
5. Establish the resolved transaction population.
6. Prepare a proposed journal entry.
7. Run final accounting/control checks.
8. Resolve exceptions affecting the relevant output.
9. Obtain responsible-person review.
10. Mark the JE ready or the episode formally unresolved.

Resource Pro controls are upstream integrity checks. Once differences are resolved or formally dispositioned, proceed to substantive accounting work rather than extending Resource Pro automation for its own sake. Formal disposition records the evidence, reviewer, and effect on finalization; it does not silently convert a failed control into a pass or authorize unsupported accounting.

These stages express conceptual responsibilities, not a rigid global stop at each step. Complete evidence plus a deterministic rule permits machine continuation. Missing, conflicting, ambiguous, unsupported, or judgment-sensitive evidence routes the particular decision to human review. An unresolved exception may block the relevant final accounting output while unaffected processing continues. Rejection finalization remains governed by the specific gate described below.

Evidence and implementation boundary: `src/ascot/aic_cash_reconciliation.py` is explicitly a **synthetic version-0 end-to-end skeleton**, with transaction resolution, exception queue, proposed JE, final controls, and responsible-person approval. Together with `workflow.py` and `review_rejections.py`, it supports the historical architecture, but does not demonstrate a fully integrated production workflow, complete accounting rules, or a production-ready JE generator. Illustrative synthetic accounting treatments are **DIAGNOSTIC / EXPERIMENTAL**, not newly locked business rules.

## 4. Current LOCKED components and rules

### AIC WF — LOCKED sanitizer

Main cash activity and ZBA/sweep activity are structurally separated. Subtotal/control rows are metadata, not transactions. Historical fill information can be normalized into explicit categories at the source boundary; downstream production rules consume category metadata, not raw RGB/fill values. File and consolidated output ordering uses accounting periods, not alphabetical month names.

The sanitizer followed actual January–July inspection. The observed recurring layout is **main cash-transaction block → subtotal/control row → spacer → secondary ZBA/sweep block**. Identify the separation from the observed subtotal/control boundary and transaction descriptions, not a fixed number of blank rows or an assumed “large blank gap = ZBA” rule. Unexpected post-subtotal activity remains visible for QA rather than being forced into the sweep population. This is corroborated by the locked-design comments, `detect_sum_formula`, section classification in `sanitize_aic_wf.py`, and monthly boundary/section checks in `aic_wf_qa_report.json`.

Evidence: `src/ascot/sanitize_aic_wf.py`, `qa_aic_wf.py`, and `extract_aic_wf_legacy_categories.py`; `data/processed/aic_wf_processing_manifest.json`, `aic_wf_qa_report.json`, and `aic_wf_legacy_category_manifest.json`. QA reports **93 passes, 0 warnings, 0 failures** across Jan–Jul; **1,514** transactions. Per-workbook transaction, control-row, validation, and presentation artifacts retain the source boundary and historical legend.

### AIC IMS — LOCKED sanitizer for inspected Jan–Jul structure

Source transactions, allocation/supplemental rows, balance-forward rows, and void/status semantics remain distinct. Allocation rows must link to source transactions rather than inflate payment counts. `Date Cleared` normalization distinguishes actual clearing evidence from outstanding, returned, void, blank, and other status text. Numeric signs and source amounts remain separate from workpaper allocations.

Evidence: `src/ascot/sanitize_aic_ims.py` (including `classify_row`, `parse_date_cleared`, allocation linkage), `qa_aic_ims.py`; `data/processed/aic_ims_processing_manifest.json`, `aic_ims_qa_report.json`, and `aic_ims_all_months_{rows,transactions,allocations}.csv`. QA reports **128 passes, 0 warnings, 0 failures**; **1,099** source transactions. Locking the inspected structure is not universal compatibility: the new July export required an isolated adapter, described below.

### Previous Day → WF — LOCKED deterministic completeness control

Preserve duplicate groups; do not invent one-to-one identities within indistinguishable duplicates. Historical Jan–Jul reconciles **1,514 vs 1,514**, comprising **1,512 unique-match transactions** and **one two-transaction duplicate group** in July, with **0 exceptions** and all seven periods passing.

Evidence: `src/ascot/sanitize_previous_day.py`, `qa_previous_day.py`, `inspect_previous_day_wf_alignment.py`, `reconcile_previous_day_to_wf.py`; `tests/test_reconcile_previous_day_to_wf.py`; `data/processed/previous_day_wf_alignment_inspection.json`, `wf_previous_day_processing_manifest.json`, `wf_previous_day_qa_report.json`, and `reconciliation/previous_day_to_wf/all_months_summary.json` plus group/exception CSVs.

### Current-month IMS → WF — LOCKED aggregate control

WF population is explicitly categorized `IMS`. IMS population is source transactions normalized as `cleared` or `multiple_cleared_dates`; outstanding, returned, same-month void, blank, and other non-cleared statuses are excluded. The historical amount control compares WF IMS total with **ABS(IMS cleared Credit total)**, with zero tolerance; it does not sum supplemental workpaper allocations or force transaction-level matching. Unexpected cleared non-credit records remain exceptions.

Jan **+300.00** and Feb **−2,220.00** (WF minus normalized IMS outflow) are genuine historical control exceptions, not coding errors. March–July reconcile at zero variance. Do not insert corrective offsets or broaden populations to erase these differences.

Evidence: `src/ascot/inspect_current_month_ims_wf_control.py`, `reconcile_current_month_ims_to_wf.py`; `tests/test_reconcile_current_month_ims_to_wf.py`; `data/processed/inspection/current_month_ims_to_wf/` and `data/processed/reconciliation/current_month_ims_to_wf/{reconciliation_report.json,monthly_reconciliation.csv,exceptions.csv,wf_ims_population.csv,ims_cleared_population.csv}`.

### Rejection review — LOCKED finalization design

Every rejection must be accounted for and explained. Unknown rejections require escalation and escalation notes; they cannot disappear as unclassified leftovers. Incomplete review can block finalization, while `blocks_workflow=False` permits unrelated work. The implemented gate can accept an accounted-for, explained, properly escalated unknown; it does not require inventing a resolved cause before recording escalation.

Evidence: `src/ascot/review_rejections.py`, particularly `evaluate_rejection_review`, `record_rejection_review`, and `check_rejection_finalization_gate`. This module includes a demonstration; no dedicated rejection test file is present. Do not misrepresent the other component tests as comprehensive end-to-end rejection validation.

### SUN JNL — LOCKED sanitizer

Canonical source is **`Page1_1`**. Other sheets are extracts or edited working copies and must not simply be appended. Preserve allocation-line grain, negative/zero amounts, repeated totals as separate fields, exact duplicate occurrences, nullable source values, raw fields, and source provenance. No arbitrary deduplication or aggregation. Preserve AIC, AICRE, AAIC, and other entities separately; sanitization itself retains all companies.

Inspection covered **seven workbooks / 31 sheets**. QA reconciles **6,276 input allocation lines → 6,276 sanitized rows**. Missing values, retained duplicates, and March/June coverage limitations are source warnings, not permission to repair source values from working copies.

Evidence: [structure inspection](sun_jnl_structure_inspection.md), [sanitizer QA](sun_jnl_sanitizer_qa.md), `src/ascot/sanitize_sun_jnl.py`, `tests/test_sanitize_sun_jnl.py`, and `data/processed/sun_jnl/sun_jnl_manifest.json` with seven monthly CSVs.

### Same Month Void — LOCKED IMS-internal control only

Group normalized `same_month_void` rows by **same accounting period + absolute canonical `source_signed_amount`**, using exact Decimal arithmetic and valid nonzero amounts. Two opposite-signed members netting to zero pass as `SAME_MONTH_VOID_NET_ZERO`. Repeated-amount groups netting to zero pass as `SAME_MONTH_VOID_NET_ZERO_GROUP`, preserving all member IDs without arbitrary one-to-one pairings. Invalid or unbalanced groups fail as `VOID_NOT_NETTED_TO_ZERO`.

Do not substitute whole-month netting. No shared reference, exact date, adjacency, vendor, account, or cost center is required. Arithmetic cancellation does not prove unique economic pairing or correct accounting dimensions.

**After internal evaluation, neither passed nor failed Same Month Void rows enter SUN verification, generate candidates, claim SUN evidence, or join SUN reuse conflicts.** No SUN support obligation remains for those rows.

Evidence: [void structure inspection](same_month_void_structure_inspection.md), `src/ascot/verify_ims_sun.py::ims_preverification`, [current specification and preserved rules version 5](ims_sun_verification.md), and `tests/test_verify_ims_sun.py` tests for exact netting, internal-only pairs, repeated groups, and historical population separation. The inspection identified **38 flagged rows / 19 apparent pair slots**, including repeated amounts and alternative live-payment arithmetic; its exploratory pairing recommendations are not additional current requirements.

### Concur-supported IMS payments — CURRENT LOCKED DESIGN

**Owner design-lock instruction, 2026-10-27, after clean July validation.** The primary object is an IMS parent payment; Concur provides supporting evidence. This is not symmetric reconciliation: not every IMS payment needs a Concur counterpart, not every Concur row must be used, and absent support is not an accounting failure. State Payments and other future sources are outside this feature.

> Concur-supported IMS verification is IMS-centered, vendor-first, payment-level reconstruction: determine whether an IMS parent payment can be reliably supported by a unique direct Concur Amount or a unique complete residual exact-vendor/Concur-Paid-Date group, without requiring common accounting dimensions or IMS/Concur date equality.

The **two locked production relationship methods**, in order, are:

1. **`DIRECT_VENDOR_AMOUNT`:** existing deterministic exact normalized parent-vendor boundary; a unique unused, uniquely owned Concur row whose Amount equals the parent payment Amount. No fuzzy names, nearest-date choice, first-match selection, Account equality or Cost Center equality.
2. **`VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT`:** for payments not uniquely resolved directly, use the remaining unused exact-vendor rows; group by Concur Paid Date and sum **every Amount in the complete residual group**. A unique matching group with unique evidence ownership supports the payment. Do not split the group by Account, Cost Center, Trans Ref or Total Amount.

IMS is payment/bank-flow grain; Concur can be accounting/payment-detail grain. **Many Concur rows → one IMS payment is normal**, including different accounting dimensions, references and totals. These are retained supporting/accounting information, not universal payment-identity requirements. The important group-date condition is **Concur dates equal each other**, not IMS Transaction Date or Date Cleared equal Concur Paid Date. Existing Decimal precision tolerance is unchanged.


**Principal empirical design validation:** `AIC IMS Concur Payments July 2026.xlsx` is the finalized positive parent-payment population; all **76 parents** are gold positives, with **87 physical data rows / 11 supplementals**. `ConcurSUNNewJuly.xlsx` supplies **190 AIC detail rows**. The standalone two-stage rule recovers **74/76 = 97.37%**, comprising **60 direct + 14 same-date netted**, with **2 ambiguous and 0 other unresolved**. On the same new Concur source v6.2 recovers **56/76 = 73.68%**: both 56, only v6.2 0, only new design 18, neither 2. Accepted evidence is non-reused and full input reversal preserves results. Among successful netted groups, Accounts differ in 4, Cost Centers in 5, references in 11 and Total Amounts in 10.

This positive-only benchmark directly validates the intended payment relationship structure, not precision over the full IMS population. Unlisted parents are not negatives. The earlier 73-complete-allocation denominator describes original workpaper allocation coverage, not the validity of the 76 finalized parent-payment positives. Historical allocation-focused diagnoses remain as dated evidence.

**Meaning of support:** reliable evidence for the IMS payment, not proof of accounting classification, correct Account/Cost Center, final JE readiness or monthly reconciliation completion. IMS internal controls remain separate. No source eligibility, void, sanitizer, entity/bank scope or internal net-zero policy is changed by this documentation task.

**Implementation status — CURRENT LOCKED DESIGN IMPLEMENTED, rules 7.0.** The production matcher and parent-level Concur facade now reproduce the clean July 74/76 diagnostic (60 direct, 14 netted, two NAIC ambiguities) with no evidence reuse. General matching no longer applies the old payment/check, accounting-dimension or allocation-completeness identity vetoes. Existing lifecycle and parent/allocation controls remain independent. See [production implementation and acceptance](ims_sun_verification.md#8-production-implementation-and-acceptance) and the committed acceptance report.

Evidence: [standalone runner](../data/validation/concur_new_july/benchmark_vendor_first_payments.py), [focused tests](../data/validation/concur_new_july/test_vendor_first_payments.py), [complete 76-parent CSV](../data/validation/concur_new_july/processed/vendor_first_payments_final/gold_payment_cases.csv), [detailed evaluation](../data/validation/concur_new_july/processed/vendor_first_payments_final/evaluation_report.md), and explicit owner design-lock instruction. Existing reports and immutable behavioral baseline are preserved.

### IMS → SUN — frozen v6.2 implementation; SUPERSEDED FOR GENERAL PAYMENT MATCHING

**APPROVED AT THE v6.2 STAGE / FROZEN EXECUTABLE IMPLEMENTATION:** the owner authorized two general structural rules after Codex empirical inspection, July positive-label benchmark evaluation, and manual human review of the underlying Concur/SUN source. That approval superseded diagnostic-only status for those two narrowly defined rules at that stage; it did not then approve broader payment-day batching or payment-method equivalence. The current general payment design above subsequently supersedes the allocation-first framing; the old executable is preserved in Git history and is no longer production acceptance.

**Explicit Concur invoice context:** same vendor + nonempty Trans Ref + same finite Total Amount + compatible paid date/raw payment context, with all invoice Amounts reconciling to Total Amount and each IMS allocation's accounting dimensions agreeing. Neither Trans Ref alone nor Total Amount alone is sufficient. A unique pre-inference sibling anchor can resolve another allocation only through one complete, unique, non-reused invoice structure. Label: `SIBLING_CONCUR_INVOICE_CONTEXT`.

**Controlled parent-Account inheritance:** a genuinely blank linked supplemental child Account may use the populated parent Account as a derived matching attribute only with no contradictory populated sibling Accounts, unique Amount/Cost Center/vendor evidence, one coherent common invoice covering the entire balanced parent, common matching SUN Account, and no ambiguity/reuse. Preserve the original blank, derived matching Account, parent provenance, derivation method and all SUN proof. Never alter raw or canonical IMS values. Label: `CONTROLLED_PARENT_ACCOUNT_INHERITANCE`.

The SUN schema already preserves Decimal `total_amount` and raw source JSON. Missing totals do not enable inference; no total is invented. Historical exact/legacy behavior remains available when totals are absent. Coherent grouping plus allocation/parent reconciliation is required; neither rule permits arbitrary subset sums. If invoice evidence is contested, withdraw dependent inference and restore rivals before completing the reuse audit. No greedy winner is chosen.

Eligibility remains 6.1 below. Same Month Void remains internal-only. Final full-parent net-zero remains mandatory. **Direct Debit → ACH remains PENDING ASCOT CONFIRMATION; Category-2 batching across different invoice references remains DIAGNOSTIC ONLY.** Approval is not permission for aliases, fuzzy thresholds, accounting-dimension bypass or manual-label overfitting.

Evidence and provenance: [current specification](ims_sun_verification.md), [July benchmark diagnosis](ims_sun_july_benchmark_evaluation.md), source inspection printed during manual review, and explicit owner production approval in this session. Current results use separately versioned `ims_to_sun_v6_2`, July `allocation_v6_2`, and `approved_invoice_rules_v6_2_final` artifacts. Historical diagnostic reports remain preserved and describe their earlier policy state.

### IMS → SUN — retained executable eligibility correction, rules version 6.1

**Current instruction, 2026-10-27:** retain Date Cleared logic and admit genuine canonical `blank` status alongside valid `cleared` and `multiple_cleared_dates`. For blank dates, require an empty preserved raw field and no date tokens, a normal source transaction, and at least one linked usable allocation (finite Amount, populated Account and Cost Center). Evaluate all linked allocations for final support; do not skip unusable companions. Blank is distinct from missing/invalid status and all explicit business status text. `outstanding`, `returned`, `same_month_void`, `void_reference` and other explicit non-date text remain SUN-ineligible. Same Month Void stays IMS-internal.

Record `sun_eligibility_basis` as actual dates or truly blank. Blank dates assert no actual clearing evidence; their date-evidence control is NOT_APPLICABLE, while SUN support can pass independently. Allocation accounting, vendor/payment checks, reuse conflicts and final parent net-zero remain unchanged. No sanitizer changes. This supersedes version-6 dated-only eligibility, not the allocation design.

Evidence: [current specification and preserved history](ims_sun_verification.md), verifier/inspection eligibility helper, and **118 passing tests**. Versioned outputs preserve old results and manual review workbook: `ims_to_sun_v6_1`, `ims_sun_allocation_inspection_v6_1`, and July `allocation_v6_1_confirmed`. Historical inputs contain no blank statuses, so Jan–Jul and validation July outcomes remain identical to version 6; the newly eligible path is validated synthetically. Payment relaxation remains **DIAGNOSTIC / PENDING ASCOT CONFIRMATION**.

### IMS → SUN — historical allocation rules v6; SUPERSEDED FOR GENERAL PAYMENT MATCHING

The allocation design below records the earlier model retained by the frozen v6.2 implementation, not the current general payment-reconstruction design. Its dated-only eligibility statements were already superseded by version 6.1. Narrow allocation relationships and historical diagnostics remain useful; their accounting-first gate is not the current universal payment identity.

**Historical LOCKED design revision at the v6 stage, 2026-10-27:** SUN JNL is a Concur-derived supporting source with known extraction errors outside project scope. SUN is not absolute truth; absent support does not mean IMS is wrong. The then-current Date Cleared eligibility was only genuine `cleared` / `multiple_cleared_dates`; Same Month Void was IMS-internal only. Date equality was not required.

Reuse canonical linked allocations without changing the locked sanitizer. Match allocation **Amount + Account + Cost Center** first, then triangulate vendor/payee identity; populated allocation descriptions take precedence over parent payee. Exact normalization only; no fuzzy thresholds. Missing dimensions remain review. Supplemental rows with blank Credit still contribute their Amount. Enumerate exact SUN rows and complete explicit invoice-reference groups only, supported by observed April/June/July splits. No arbitrary subsets, parent-Credit target, first-match-wins, or ordering tie-breaks. Preserve exact AIC filter and two-pass reuse auditing, including unresolved plausible candidates. Do not enable many-to-one evidence reuse without business proof.

Final IMS-internal completeness validation is signed **parent Credit + sum(all linked Amounts) = 0**, using the existing precision tolerance. A parent is fully `SUPPORTED` only when every allocation has reliable SUN support and final net-zero passes. `SUPPORTED` denotes supporting evidence, not independent accounting correctness. Consolidate every remaining eligible parent into `HUMAN_REVIEW_REQUIRED`, retaining detailed overlapping reasons. Exclusions remain `NOT_APPLICABLE`.

Fully supported parents alone produce proposed `Backup = "Concur report"` updates for all linked workpaper allocation rows and matched SUN evidence for later JE backup. Do not modify raw workbooks. Automatic insertion into the July JE workbook remains **PENDING / MANUAL**. Payment type remains enforced through `payment_agrees`; relaxation remains **DIAGNOSTIC / PENDING ASCOT CONFIRMATION**, separate from allocation accounting logic.

Evidence: [version 6 specification](ims_sun_verification.md), [allocation inspection and results](ims_sun_allocation_inspection.md), verifier/inspection modules and tests. Default ignored artifacts: `data/processed/verification/ims_to_sun_v6/`; manifests hash canonical inputs and every exported result. Jan–Jul: **171 fully supported parents / 731 eligible**, **204 supported allocations**, **560 residual parents**, **196 backup proposals**, **201 JE SUN rows**. July: **55 / 117**, **64 supported allocations**, **62 residual parents**, **58 proposals**, **59 JE rows**. Supported allocations under incomplete parents do not enter completion exports.

### IMS → SUN — SUPERSEDED conservative rules version 5 (historical)

The following describes historical parent-Credit matching and historical results, retained for provenance. Its matching unit, vendor-first scope and bounded ordered sum search are superseded by version 6 above. Unchanged eligibility, void controls, AIC filter and payment enforcement continue to apply.


- Only statuses `cleared` / `multiple_cleared_dates` with valid actual normalized date tokens enter verification. A `cleared` row must have one distinct date. Status text with date-like content does not override exclusion.
- Same accounting period; exact scope: company **AIC**, bank **AIC Disbursements (2693)**, code **13012085**, sheet **Page1_1**.
- Exact normalized vendor identity (case/punctuation/whitespace normalization). No fuzzy vendor matching or undocumented vendor aliases.
- One-to-one or one-to-many amount support; sum SUN allocation `amount`, including negative lines, with existing **0.00001** precision tolerance. Amount coincidence alone is insufficient.
- Preserve current bounded candidate design: ordered contiguous spans up to **18** positions, or one internal gap with a shared nonempty exact invoice reference; **64** vendor-row / **256** reconciled-candidate safeguards. Incomplete searches require review. No arbitrary monthly subsets, fixed day cutoff, or exact-date equality requirement. Date/order ranking never resolves multiple plausible alternatives.
- **Payment/check identity remains a hard production requirement**: electronic method agreement, or exact IMS Check reference against raw SUN Payment Type. No unapproved payment-method equivalences.
- Ambiguity, conflicting evidence, absent support, and competing SUN claims go to human review. Two-pass reuse auditing includes unresolved candidates; SUN evidence cannot be reused across independent IMS transactions. No greedy assignment to force completion.

Evidence: `src/ascot/verify_ims_sun.py`, `tests/test_verify_ims_sun.py`, [verification specification](ims_sun_verification.md), and `data/processed/verification/ims_to_sun/{verification_manifest.json,verification_summary.json,verification_results.jsonl}`. Manifest records version, hashes, scope, bounds, tolerance, and eligibility. Of **1,099** source records, **731** are eligible; current rules verify **324/731**. Excluded records retain legacy whole-record `HUMAN_REVIEW_REQUIRED` routing but explicit SUN status `NOT_APPLICABLE`. Use `sun_eligible` / `sun_verification_status` for SUN performance; exclusions are not failed SUN matches.

## 5. PENDING ASCOT CONFIRMATION items

**Payment-type meaning — PENDING ASCOT CONFIRMATION**, supported by the earlier **DIAGNOSTIC / EXPERIMENTAL** results below. IMS `Direct Debit` frequently corresponds to SUN `ACH` or `Wire`; business meaning, check-reference semantics and exceptions remain distinct questions. The historical v6.2 veto remains reproducible in Git; rules 7.0 no longer apply it as a payment-identity condition. The newly locked vendor-first relationship design and its 74/76 benchmark must not be described as a payment-method equivalence: that diagnostic did not apply the old veto. The production migration explicitly replaces the old veto on the general payment path without asserting payment-method equivalence.

**Source/business exceptions — PENDING ASCOT CONFIRMATION:** explain Jan +300 and Feb −2,220; confirm March and June SUN export completeness; establish authoritative treatment of edited working-sheet values and missing accounts; explain void accounting-dimension discrepancies and repeated cancellation structures where business interpretation matters. These questions do not alter the locked canonical-sheet or internal net-zero rules.

## 6. DIAGNOSTIC / EXPERIMENTAL findings

### Historical payment/check sensitivity — DIAGNOSTIC / EXPERIMENTAL; not current feature metrics

The counts below belong to the earlier implementation stage. They are preserved evidence, not the new 76-parent clean payment benchmark or current v6.2 rates. Current design and implementation status are stated in section 4.

A separate in-memory verifier module disabled **only `payment_agrees`**, holding eligibility, exact names, period/entity scope, dates/order, amounts, candidate bounds, ambiguity handling, and non-reuse constant. No production rule was changed.

| Eligible population | Current production verified | Shadow without payment/check veto |
|---|---:|---:|
| Historical Jan–Jul | 324/731 (44.32%) | 401/731 (54.86%) |
| June | 60/102 (58.82%) | 90/102 (88.24%) |
| Historical July | 73/117 (62.39%) | 109/117 (93.16%) |
| Newly received July file | 73/117 (62.39%) | 109/117 (93.16%) |

Historical gain: **77**, with **0 previously verified lost**, **0 new candidate combinations**, and **0 new reuse conflicts**. **313 unsupported** and **17 reuse-conflict transactions** remain unresolved historically. Removing the veto exposes some previously masked ambiguity in already unresolved cases; it does not justify forcing those cases through. New July retains four unsupported and four reuse-conflict cases in the shadow.

Evidence: [historical sensitivity report](payment_type_sensitivity.md), which retains individual IMS/SUN witnesses; `data/validation/new_july_2026/processed/payment_type_comparison/{comparison_summary.json,run_a_current_results.jsonl,run_b_shadow_results.jsonl}`. Shadow `payment_identity_agrees=True` reflects bypass, not factual agreement of source fields.

### New July file — DIAGNOSTIC / EXPERIMENTAL new-file validation / replication check

This is **not a strict statistical holdout** and not out-of-sample generalization evidence. It tests stability when essentially the same underlying transactions arrive in a new source export/workpaper. Both policies reproduce historical July outcomes and selected SUN evidence for all **117 eligible** transactions, with **0 corresponding eligible outcome/evidence differences**.

The new workbook has **136** source transactions vs **137** historically: one outstanding Washington **−7,774.00** entry is absent; it was never SUN-eligible. New population: **116 cleared + 1 multiple-cleared-dates + 6 same-month void + 13 outstanding**, with **151 allocation records**. Row-based IDs shift for **77/136** shared transactions; comparison uses a unique business-key crosswalk, not arbitrary row pairing. All six voids pass three internal pairs and remain outside SUN.

The locked IMS sanitizer was not changed. A validation-only adapter explicitly excludes identified **G154 SUM footer**, assigns independently established **2026-07**, and isolates outputs. These are **DIAGNOSTIC / EXPERIMENTAL adapter accommodations**, not a general production footer/filename rule.

Evidence: [completed new-file report](../data/validation/new_july_2026/july_holdout_validation.md), `data/validation/new_july_2026/run_july_holdout.py`, `processed/adapter_manifest.json`, `processed/verification/transaction_comparison.jsonl`, verification outputs, and payment comparison artifacts under that directory. Existing filenames containing `holdout` are preserved historical labels; they do not establish statistical independence.

### Vendor-name design decision — LOCKED conservative boundary

Do **not** introduce Jaccard/fuzzy vendor-name matching simply to increase automation. Exact normalized names already support **109/117 July** in the payment-isolated diagnostic. That is evidence against an immediate need to loosen identity, not an approved 93.16% production rate. Uncertain semantic identity can remain human review. No arbitrary hard-coded similarity thresholds or aliases are current production rules.

An LLM-assisted human-review mechanism for semantic name resolution may be evaluated separately as **DIAGNOSTIC / EXPERIMENTAL** if needed; no such production mechanism is established by the current verifier/tests. This records the current governance direction, not a claim that an LLM name-resolution experiment has already passed validation.

## 7. SUPERSEDED interpretations and report stages

| SUPERSEDED position | Why replaced / current boundary | Provenance |
|---|---|---|
| Amount + Account + Cost Center as the universal Concur payment identity; allocation-first matching as the general model | **SUPERSEDED FOR GENERAL PAYMENT MATCHING** by IMS-centered exact-vendor parent-payment reconstruction. Narrow allocation-specific methods remain historical/diagnostic tools, not mandatory gates for the two locked payment methods. | Explicit owner design lock after the clean July benchmark; current `ims_sun_verification.md`. |
| All cross-reference/date-group payment reconstruction is only an unconfirmed idea | The specific `VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT` design is now locked alongside `DIRECT_VENDOR_AMOUNT`. This does not promote arbitrary subsets or every earlier residual/aggregation experiment. Production rules 7.0 now implement the two methods; v6.2 is historical. | July clean pair, standalone 74/76 evaluation and owner instruction. |
| Treating the finalized July workbook solely as selected allocation labels when defining gold parent support | Owner clarified that all 76 represented parent payments are finalized positives. The earlier 73-complete figure remains a historical original-allocation-coverage measure, not a reduced gold payment denominator. | Current task's gold-role clarification and vendor-first benchmark. |
| Sending Same Month Void groups or positive/negative identity-context members to SUN, or allowing special void reuse | Version 5 limits voids to IMS-internal control; only actual-dated rows search/claim SUN. | `docs/ims_sun_verification.md`; verifier version 5 and internal-only void tests. |
| Mandatory shared reference for void cancellation | Inspection found zero shared explicit identifiers across 19 apparent pair slots; current control uses period/absolute amount and exact net zero. | `docs/same_month_void_structure_inspection.md`; `ims_preverification`. |
| Exploratory void graph/reciprocal-uniqueness recommendations as if they were implemented rules | Inspection proposals do not override the accepted pair/group net-zero control. Vendor/date/account similarity is not mandatory. | Same inspection vs version 5 implementation. |
| Earlier July report's “NOT RUN” as the latest validation outcome | Correct at initial compatibility stop; later isolated adapter enabled completed validation without changing production sanitization. | `data/validation/july_2026/july_holdout_validation.md` retained; completed report in `new_july_2026/`. |
| SUN inspection's “future sanitizer” / unresolved canonical-sheet selection as current implementation status | Subsequent sanitizer and QA use `Page1_1`; edited extracts remain evidence, not replacement sources. | SUN inspection → sanitizer QA → manifest/tests. |

Whole-month void netting, append-all-sheet SUN ingestion, arbitrary deduplication, fuzzy thresholds, and promoting manual corrections are prohibited alternatives; their presence as cautions here does **not** assert they were previously approved implementations. Likewise, “holdout” terminology in old artifacts is not a current statistical claim.

## 8. Open business questions and promotion requirements

| Status | Question / next required evidence |
|---|---|
| **PENDING ASCOT CONFIRMATION** | Are IMS Direct Debit / SUN ACH or Wire labels different representations of the same business event? Is payment type supplementary? What must remain mandatory for checks and numeric SUN payment fields? The legacy helper remains historical; current vendor-first matching does not call it or infer label equivalence. |
| **CURRENT LOCKED DESIGN / IMPLEMENTED rules 7.0** | Production implements the two parent-payment methods and population-wide ambiguity/reuse safeguards. Payment/check and allocation-completeness identity vetoes have been replaced on the general path; independent internal controls remain. See current acceptance report. |
| **PENDING ASCOT CONFIRMATION** | What causes Jan/Feb aggregate differences, and how should they be resolved/accounted for without hiding historical exceptions? |
| **PENDING ASCOT CONFIRMATION** | Are March/June SUN populations complete? Which source corrections are authoritative, including missing accounts and edited extracts? Preserve original values and explicit approvals. |
| **PENDING ASCOT CONFIRMATION** | What do repeated void structures, live/reissued payment alternatives, and the inspected June Lockton account discrepancy mean economically? Internal zero-net pass does not answer these accounting questions. |
| **DIAGNOSTIC / EXPERIMENTAL** | If semantic vendor resolution becomes necessary, define and evaluate a separate human-review mechanism with evidence and accountability before considering production integration. |
| **DIAGNOSTIC / EXPERIMENTAL** | Characterize future export/footer/filename variation before generalizing the new July adapter into production sanitization. |

For each eventual decision, record date, responsible decision-maker/reviewer, evidence, affected scope, tests/QA, and superseded rule. Preserve historical results and distinguish newly run versions. No unresolved question is resolved merely by this memo's creation.

## 9. Source-of-truth and verification index

The component sections above identify code, tests, reports, and manifests together. Operational evidence roots are `data/raw/` (original historical workbooks), `data/processed/` (canonical outputs and historical controls), and `data/validation/new_july_2026/` (isolated new-file experiment). Manifests/hashes establish which inputs produced each run; report prose alone is insufficient to infer a new rule.

| Component | Primary test / independent QA evidence |
|---|---|
| WF sanitizer/categories | `src/ascot/qa_aic_wf.py`; `data/processed/aic_wf_qa_report.json`; processing/category manifests |
| IMS sanitizer | `src/ascot/qa_aic_ims.py`; `data/processed/aic_ims_qa_report.json`; processing manifest and monthly validation JSONs |
| Previous Day / completeness | `src/ascot/qa_previous_day.py`; `tests/test_reconcile_previous_day_to_wf.py`; all-month summary/groups |
| IMS → WF | `tests/test_reconcile_current_month_ims_to_wf.py`; inspection reconstruction and reconciliation report/populations |
| Rejections / accountability | `src/ascot/review_rejections.py` evaluation/gate/demo; synthetic workflow/episode record; dedicated automated coverage not established |
| SUN sanitizer | `tests/test_sanitize_sun_jnl.py`; structure/QA reports; SUN manifest |
| Current Concur payment-verification design | `docs/ims_sun_verification.md`; clean July pair; `data/validation/concur_new_july/benchmark_vendor_first_payments.py`, focused tests and `processed/vendor_first_payments_final/` evidence. Design locked and implemented; production acceptance 74/76. |
| Void and IMS → SUN | `tests/test_verify_ims_sun.py`, including historical witnesses and no-search/no-reuse exclusion tests; rules-v5 manifest/results |
| Payment sensitivity / new July | Historical witness report; isolated adapter manifest; business-key crosswalk; A/B JSONL results and comparison summary |

## 10. Change log

| Date | Status / evidence-backed record |
|---|---|
| 2026-09-13 | Repository history records the basic synthetic routing workflow; **DIAGNOSTIC / EXPERIMENTAL** example thresholds do not establish accounting policy. |
| 2026-09-14 | Repository commits record AIC cash controls, current-month IMS/WF validation, and rejection finalization control. Current accepted controls are **LOCKED** as scoped above. |
| 2026-09-15 | Requested historical memo provenance date; file not located. No contents reconstructed or historical artifact altered. |
| 2026-10-26 | Reviewed existing later SUN inspection/sanitization/QA, void inspection, rules-v5 code/tests/manifests, sensitivity evidence, and completed July validation. Consolidated **LOCKED** internal-only void handling; marked prior SUN-void routing **SUPERSEDED**. Recorded payment relaxation as **PENDING ASCOT CONFIRMATION** supported only by **DIAGNOSTIC / EXPERIMENTAL** runs. Corrected current interpretation of July to replication, and recorded the **LOCKED** no-fuzzy-threshold design boundary. This is the review/consolidation date, not an invented date of prior business approval. |
| 2026-10-26 — historical-principle migration | Project owner supplied earlier decisions from the outside-repository historical memo/development discussions. Carried forward **LOCKED** empirical inspection, episode/decision-level allocation, human ownership and material audit trail, general processing, WF structural boundaries, upstream-control-to-JE architecture, exception routing, and evidence/matching governance. Checked against sanitizer code, QA, synthetic workflow skeleton, rejection gate, and current verifier. No newly supplied principle required **SUPERSEDED** status; existing superseded component rules in section 7 remain unchanged. |

| 2026-10-27 — allocation revision | Superseded parent-Credit SUN matching after Jan–Jul allocation inspection; implemented allocation accounting-first support, final parent net-zero, residual review, proposal and JE exports. Kept eligibility/sanitizer/payment enforcement unchanged. Historical v5 documentation/results retained; payment relaxation still pending. |

| 2026-10-27 — blank eligibility correction | Version 6.1 admits normal IMS transactions with truly blank Date Cleared and usable linked allocations alongside actual-date records. Explicit statuses remain excluded; allocation matching, payment, reuse and net-zero rules stay unchanged. No blank statuses exist in historical inputs; reruns reproduce prior results. Synthetic blank-path coverage added; full suite 118 passed. |

| 2026-10-27 — approved native invoice rules | Version 6.2 promotes explicit Trans Ref + Total Amount invoice context and strictly controlled parent-Account inheritance after empirical inspection, positive-label benchmark and human source review. Raw Accounts remain unchanged; reuse dependency rollback and final net-zero required. Payment-day batching and Direct Debit → ACH are not promoted. |

| 2026-10-27 — Concur payment feature design pinned after clean July benchmark | Explicit owner instruction locks IMS-centered, vendor-first parent-payment reconstruction: `DIRECT_VENDOR_AMOUNT` then complete residual `VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT`. Account/Cost Center/Trans Ref/Total Amount and IMS date equality are not universal payment identity. General allocation-first framing is superseded; all historical evidence is preserved. Clean gold: 74/76 (60 direct, 14 netted, 2 ambiguous), versus v6.2 56/76 on the same source. **DESIGN PINNED; PRODUCTION MATCHER NOT YET MIGRATED.** Architecture work stays paused; this is documentation-only. |
| 2026-10-27 — Concur production migration and feature acceptance | **CURRENT LOCKED DESIGN IMPLEMENTED, rules 7.0.** Production parent-payment matching and facade reproduce 74/76 (60 direct, 14 netted, two NAIC ambiguities) on the clean July pair. Lifecycle/internal allocation controls remain separate. Historical v6.2 tests execute the frozen Git object rather than imposing parity on current code. See [acceptance record](CONCUR_VENDOR_FIRST_ACCEPTANCE.md). No State Payments, merge or additional source. |

Historical validation on 2026-10-26: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider` — **77 passed**. This verifies the current suite, not unresolved business meanings or unimplemented orchestration. Reviewed `git diff` and the new-file diff; a before/after content-hash inventory confirmed that this memo is the only added file and no existing non-cache project file changed. The pre-existing deletion of `src/ascot/inspect_current_month_control_variances.py` and other pre-existing untracked work were left untouched.

Historical documentation-only consolidation: no sanitizer, reconciliation/verifier code, tests, source workbook, manifest, or historical report/output is changed by this memo.

Historical-principle migration validation: reviewed the incremental before/after memo diff and `git diff`; content-hash comparison confirmed that only this documentation file changed during the migration. The 77-test result above belongs to the initial consolidation; tests were not rerun for this prose-only update.

Allocation revision validation on 2026-10-27: full suite `.venv/bin/python -m pytest -q` — **83 passed**. This revision changes executable matching logic, tests and documentation; the preceding documentation-only statements describe the earlier consolidation. See the version-6 inspection report for historical counts and limitations.
