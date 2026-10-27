# Concur-supported IMS payment verification — CURRENT LOCKED DESIGN

**Design decision recorded 27 October 2026, after the clean July payment benchmark and explicit owner instruction to lock this design.** This document is the current Concur feature specification. Earlier specifications below are historical implementation records, not competing current general matching designs.

**CURRENT LOCKED DESIGN — IMPLEMENTED, rules 7.0.** `verify_ims_sun.verify_transactions` now runs production parent-payment reconstruction in `src/ascot/concur_payments.py`. The Concur facade projects one relationship per supported parent, without asserting allocation-level evidence. Production acceptance on the clean July pair is **74/76: 60 direct, 14 netted, 2 ambiguous, 0 other unresolved**, exactly agreeing with the independent diagnostic. The v6.2 allocation-first implementation is **SUPERSEDED v6.2 DESIGN**, reproducible at `b1e40b61013a061adbd55c09933080409d132465`; parity with it is not current acceptance. Existing lifecycle and internal controls remain separate and unchanged.

## 1. Business objective and relationship grain — CURRENT LOCKED DESIGN

> Concur-supported IMS verification is IMS-centered, vendor-first, payment-level reconstruction: determine whether an IMS parent payment can be reliably supported by a unique direct Concur Amount or a unique complete residual exact-vendor/Concur-Paid-Date group, without requiring common accounting dimensions or IMS/Concur date equality.

The primary object is an **IMS transaction**, not a Concur row or an IMS allocation. This is not symmetric IMS ↔ Concur reconciliation: not every IMS transaction must appear in Concur, not every Concur row must be used, and absence of Concur support does not establish that IMS is wrong. Concur is one supporting-evidence source; future sources such as State Payments are outside this feature.

IMS is approximately **payment / bank-flow grain**: one amount leaves the bank. Concur is often finer **accounting/payment-detail grain**. One IMS payment may legitimately be represented by one or many Concur rows, including rows with different Accounts, Cost Centers, Trans Refs, Total Amounts and accounting classifications. **Many Concur rows → one IMS payment is a normal relationship.**

Use the canonical IMS **parent payment Amount**, not each linked allocation Amount, as the reconstruction target. In the July benchmark this is the magnitude of the canonical negative parent Credit. Preserve linked allocations and original signed amounts; they are not extra payment parents. `Total Amount` must never substitute for the Concur `Amount` being summed.

## 2. The two locked production relationship methods

### Stage 1 — exact normalized vendor boundary

Normalize the IMS parent vendor and Concur vendor with the existing deterministic `identity()` normalization: case, punctuation and whitespace handling only. Require exact equality of the resulting identities. Preserve both raw and normalized vendor names. No fuzzy similarity, aliases, substring matching or manually chosen vendor exceptions.

### Stage 2 — `DIRECT_VENDOR_AMOUNT`

Within the exact-vendor population, find unused Concur rows whose **Amount equals the IMS parent payment Amount**, using the existing Decimal precision tolerance `0.00001` for Excel precision noise.

Exactly one valid, uniquely owned evidence row establishes `DIRECT_VENDOR_AMOUNT`, subject to the common ambiguity/reuse audit. Do not require Account equality, Cost Center equality, IMS transaction-date equality or IMS Date Cleared equality with Concur Paid Date. Multiple equal-Amount rows remain competing interpretations; row order, first match and date proximity cannot choose a winner.

### Stage 3 — `VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT`

For transactions not uniquely resolved directly, take the remaining unused Concur rows for that exact normalized vendor and group them by **Concur Paid Date**. A netted group contains two or more component rows. Sum the `Amount` of **every row in the complete relevant residual vendor/date group**.

Exactly one complete group whose sum equals the IMS payment Amount establishes `VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT`, subject to the same ownership and ambiguity audit. Do not subdivide the group by Account, Cost Center, Trans Ref or Total Amount. Those fields are not additional group keys or universal vetoes. Do not mix dates, infer missing Amounts or manufacture a total from another field.

The sequence is direct relationships first, their evidence reserved, then whole residual date groups. It is **not** the older allocation-first matcher followed by an optional vendor/day repair pass. Still-plausible direct rivals are not erased merely because a date-group sum exists.

## 3. Date semantics and accounting information — LOCKED

The netted condition is **Concur component Paid Dates equal each other**. It is not Concur Paid Date equal to either IMS date. IMS transaction date and Date Cleared must both remain available for interpretation; neither is a nearest-date tie-breaker.

```text
IMS Vendor A, July 9:                         243,750
Concur Vendor A, Paid Date July 10:           168,750
Concur Vendor A, Paid Date July 10:            75,000
                                             -------
                                             243,750
```

That date difference does not invalidate the relationship. Every successful July relationship happened to have a Concur Paid Date 1–4 days after IMS Transaction Date; this observation is not a new date-distance rule.

**Account, Cost Center, Trans Ref and Total Amount are not universal payment-identity requirements.** Preserve them as accounting/supporting information for diagnostics, workpapers, interpretation and accounting classification. Different values must not automatically reject a legitimate payment reconstruction. A shared `Total Amount` or reference is not required, and neither is a replacement for summing actual component Amounts.

## 4. Complete groups, ambiguity and evidence consumption — LOCKED

- No arbitrary subset-sum, convenient row removal, source-row adjacency or date-proximity selection. The whole relevant residual vendor/date group reconciles or it does not. Subset-sum may explain an unresolved case diagnostically, but cannot confer support.
- Evaluate direct candidates and competing IMS claims across the supplied population before reserving uniquely owned direct evidence. Do not let processing order select a winner.
- Evaluate residual groups and their competing claims together. Multiple matching date groups, multiple direct rows, a competing plausible direct/netted interpretation, or multiple IMS claims on the same evidence remain ambiguous.
- A Concur row cannot independently support multiple IMS payments without a separately authorized future relationship. Preserve conflicted claims; do not release or reassign them greedily to improve recall.
- A relationship is supported only after uniqueness and non-reuse are established. Benchmark parent/row IDs describe witnesses, not production matching exceptions. Gold membership is an evaluation boundary, not a future matching predicate.

The July diagnostic makes simultaneous provisional direct reservations and audits all remaining whole-date-group rivals; it does not iteratively release disputed direct rows and rematch until a convenient answer appears. This describes the validated two-stage experiment, not an additional matching method.


## 5. July clean benchmark — principal design validation

The owner has explicitly clarified the roles of:

- `AIC IMS Concur Payments July 2026.xlsx`: finalized **positive IMS parent payments** known by accountants to be supportable by Concur. All **76 represented parents** are positives, including parents whose filtered workpaper does not reproduce every original allocation row. The denominator is 76, not the earlier allocation-completeness subset of 73.
- `ConcurSUNNewJuly.xlsx`: the Concur backup population used to reconstruct those relationships; **190 AIC detail rows** are used. Eight summary/annotation rows are excluded from 198 nonempty rows after the header. Scope is the inspected AIC company/disbursement-bank population, not unrelated entities.

The IMS workbook has **87 physical data rows: 76 parents and 11 supplemental rows**. Absence from that workbook never labels another IMS parent negative. Unused Concur rows are not exceptions.

| Metric | Current executable v6.2 on new Concur source | Current locked vendor-first design, diagnostic result |
|---|---:|---:|
| Gold IMS parents | 76 | 76 |
| Uniquely supported | 56 | **74** |
| Gold parent recall | 73.68% | **97.37%** |
| Direct / one-row relationships | 51 | **60** |
| Same-date netted / multi-row relationships | 5 | **14** |
| Ambiguous | 2 | **2** |
| Other unresolved | 18 | **0** |

Both recover **56**; only v6.2 **0**; only vendor-first **18**; neither / ambiguous **2**. The production matcher and independent diagnostic accept **99 distinct Concur rows**, with **zero reuse among accepted relationships**; four $21 evidence rows remain contested by the two NAIC parents. Reversing both input populations produces identical results.

Among the 14 successful netted payments, **4** span different Accounts, **5** different Cost Centers, **11** different Trans Refs and **10** different Total Amounts. Cross-Account witnesses are R17/R20/R29/R73; cross-Cost-Center witnesses are R5/R20/R73/R124/R126 (all use prefix `IMS-2026-07-`). These are empirical examples, not hard-coded rules.

**Positive-only limitation:** this validates the intended relationship structure among finalized Concur-supported IMS payments. It does not establish precision over the full IMS population or label unlisted parents as false positives/negatives. The benchmark's claim competition is scoped to its gold parents; full-population validation remains a migration check, not a new matching heuristic.

The 18 recovered cases had historical v6.2 primary reasons: nine no-support, eight payment-type conflicts and one missing-accounting-fields case. Production now targets parent payment Amounts and does not apply the superseded payment/check, accounting-dimension or full-allocation-support identity vetoes. This implements the locked payment relationship; it does not declare payment-method labels equivalent. Parent/allocation net-zero and lifecycle controls still determine overall IMS verification separately.

Reproducer: [`benchmark_vendor_first_payments.py`](../data/validation/concur_new_july/benchmark_vendor_first_payments.py). Thirteen focused diagnostic tests passed during the evaluation. Run with a fresh output directory:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m data.validation.concur_new_july.benchmark_vendor_first_payments --output-dir data/validation/concur_new_july/processed/vendor_first_design_replay
```

Retained evidence: [76-parent CSV](../data/validation/concur_new_july/processed/vendor_first_payments_final/gold_payment_cases.csv), [complete evaluation](../data/validation/concur_new_july/processed/vendor_first_payments_final/evaluation_report.md), [metrics and exact transition IDs](../data/validation/concur_new_july/processed/vendor_first_payments_final/summary.json), and [hash manifest](../data/validation/concur_new_july/processed/vendor_first_payments_final/manifest.json). These are ignored local artifacts; the runner and specification preserve the method and expected diagnostic metrics without committing raw workbooks/generated outputs.

## 6. Supersession, verified meaning and unchanged boundaries

**SUPERSEDED FOR GENERAL PAYMENT MATCHING:** “Amount + Account + Cost Center defines the general Concur matching identity,” allocation-first candidate selection, and requiring every accounting component to share dimensions or an explicit invoice structure before any payment reconstruction can be supported. They are prior design/earlier implementation, potentially useful for narrow allocation-specific relationships and diagnostics, not the current general payment-verification model.

Earlier native-invoice context and controlled Account derivation remain preserved below with their original evidence. This lock adds no third general relationship method and does not silently reinstate old invoice/derivation gates in the new two-method path.

Concur support means **reliable supporting evidence for the IMS payment was found**. It does not independently prove accounting classification, correct Account/Cost Center, final JE readiness, completion of the monthly reconciliation or absence of a need for human judgment. IMS internal controls, including Same Month Void and parent/allocation net-zero checks, remain separate and unchanged. A payment relationship does not repair an internal failure or authorize an accounting/workbook update.

No new source eligibility, entity/bank scope, period, sanitizer, sign, precision or internal-control policy is introduced here. The v6.1 narrow blank-parent eligibility remains the executable baseline; this is distinct from matching identity. Architecture expansion, evidence routing, State Payments, human-review infrastructure, audit-system development and workbook-output work remain paused/outside this feature pin-down.

## 7. Locked feature flow

```mermaid
flowchart TD
    IMS[IMS parent payment] --> V[Exact normalized vendor]
    V --> D{Unique unused direct Amount match?}
    D -->|Yes| DM[DIRECT_VENDOR_AMOUNT]
    D -->|No unique direct| R[Remaining unused exact-vendor Concur rows]
    R --> G[Group by Concur Paid Date]
    G --> S[Sum every Amount in complete residual date group]
    S --> U{Exactly one matching group?}
    U -->|Yes| NM[VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT]
    DM --> A{Unique ownership and no competing interpretation?}
    NM --> A
    A -->|Yes| SUP[Supported by Concur]
    A -->|No| AMB[Ambiguous: human judgment]
    U -->|None and no plausible rivals| NO[Not supported by Concur]
    U -->|Multiple, direct rivals or competing claims| AMB
```

The final safeguard also preserves unresolved direct rivals: passing through Stage 3 cannot erase them. Neither date proximity nor convenient subsets resolve the ambiguity branch.

## 8. Production implementation and acceptance

`verify_ims_sun.verify_transactions` validates canonical parent/allocation linkage and runs vendor-first payment reconstruction over every supplied eligible parent, including non-gold competitors. Candidate claims are scoped to the existing accounting period and exact AIC bank population. The inspected native `ConcurSUNNewJuly.xlsx` / `Sheet1` layout is also accepted with exact Company and Bank Account Name and absent or exact Bank Account Code; the missing code is never synthesized. Other native files/layouts are not silently admitted. The existing source adapter independently validates its unlabeled date column against the canonical Paid Date before use.

`concur_payments.reconstruct` performs simultaneous direct reservations and complete residual vendor/Paid-Date groups, retaining every direct/group rival. Unresolved direct claims also block netted consumption of the same evidence. No iterative release, subset selection or order-based reassignment is introduced. Source signs and existing Decimal tolerance are preserved. Positive parent inflows, invalid/nonfinite/zero parent targets remain unsupported; the inspected gold acceptance population consists of outflows.

`concur_evidence` emits `IMS_PARENT_PAYMENT` relationships with parent amount, all evidence row references and original rows. It emits no derived Account or individual allocation coverage. Full payment support can coexist with a failed internal allocation net control; the existing IMS coordinator keeps such a parent overall unresolved. Allocations are retained for internal controls and explicitly marked not evaluated at allocation evidence grain. The source-attempt shape and existing coordinator architecture are retained; policy version changes to `IMS_CONCUR_ONLY_2.0` identify the changed source semantics.

The source CLI exports payment-level JSONL, summary and provenance, using a fresh output directory. It no longer produces allocation-based backup/JE proposals from payment-only support. This migration adds no workbook automation. The `legacy_results` facade key remains a compatibility name for detailed **current** results, not a promise of v6.2 content.

Run the current acceptance check:

```bash
.venv/bin/python -m data.validation.concur_new_july.accept_vendor_first_production --output-dir data/validation/concur_new_july/processed/production_acceptance_replay
.venv/bin/python -m pytest -q
```

Use a fresh output directory. The acceptance runner reads the two clean workbooks through the inspected adapter/crosswalk, compares every selected relationship and reason against the independent diagnostic, checks input-order independence and 99 unique evidence rows, and asserts 76 / 74 / 60 / 14 / 2 / 0. Gold-only recall is not precision or a guarantee that a full-population run has no additional non-gold competitors. Current production tests cover those competitors explicitly.

Historical tests in `tests/test_verify_ims_sun.py` deliberately execute the frozen v6.2 Git object. Historical shadow variants also load that object, keeping old experiments reproducible. Current acceptance/invariants live in `tests/test_concur_payments.py`, source projection contracts in `tests/test_concur_evidence.py`, and retained internal-control/coordinator checks in `tests/test_verify_ims_transactions.py`. Historical frozen counts are not current production requirements.

---

# Historical approved explicit Concur invoice rules — version 6.2

**SUPERSEDED FOR GENERAL PAYMENT MATCHING.** The following text records the earlier approval and implemented behavior at that stage. Its references to “current” or “now” are historical. It remains the frozen executable baseline, not the current general feature design above; its original rules, results and chronology are preserved.

Two rules are now **APPROVED / CURRENT PRODUCTION DESIGN**, based on (1) Codex empirical inspection, (2) the July positive-label benchmark, and (3) manual human review of the underlying Concur/SUN source followed by explicit production approval. No vendor, account, reference, source-row or July-specific exception is used.

## Explicit native invoice evidence

`Total Amount` is supporting structural evidence, never a replacement for allocation Amount + Account + Cost Center, vendor identity, or source provenance. A native invoice contains **all** same-file/sheet/period/vendor/Trans-Ref rows, across accounting dimensions. Every row must have the same finite Decimal Total Amount, the same valid paid date and nonempty raw payment context, USD/D evidence, and collectively reconcile to that Total Amount within the unchanged 0.00001 precision tolerance. The reference must be nonempty. Different totals, missing totals, incompatible dates or payment contexts invalidate this new inference. Do not partition inconsistent same-reference evidence into convenient subgroups.

**Trans Ref alone is insufficient. Total Amount alone is insufficient.** Shared vendor/date or a coincidental sum is insufficient. No arbitrary subset search, nearest-row selection or payment-day batching is introduced. Native invoices may span multiple Accounts/Cost Centers; each IMS allocation must still match its own dimensions.

The locked SUN sanitizer already normalizes `total_amount` using Decimal, serializes it as decimal text, and preserves original Excel values in `raw_values_json`. No sanitizer/schema change is necessary for the available source. Invoice evidence exports retain the canonical Total Amount text as received, its normalized Decimal text, raw source JSON and exact source file/sheet/row. The separately named `ConcurSUNNewJuly.xlsx` is unavailable in this workspace; no uninspected parser or guessed schema has been introduced.

Missing Total Amount never invents an invoice total or enables these new rules. Exact allocation matching remains available. Legacy complete-reference/accounting-group behavior is retained when totals are absent; when a total is supplied, multirow reference groups require coherent native invoice evidence. Historical regression checks confirm no previously supported parent is lost.

## SIBLING_CONCUR_INVOICE_CONTEXT

A parent with multiple linked allocations can use a unique pre-inference accounting/vendor match as an invoice anchor. An anchor is unique before payment-policy evaluation; a payment conflict is still enforced afterward. For a candidate native invoice containing that anchor, enumerate **all** linked parent allocations with candidates in that invoice. Each must have exactly one candidate within it, satisfy its own Amount/Account/Cost Center/vendor checks, use disjoint SUN rows, and collectively cover the complete invoice and reconcile to its Total Amount. The entire parent must also pass the final internal allocation-net control. No subset of competing IMS claims or SUN rows is chosen to force agreement.

An otherwise ambiguous sibling is resolved only if exactly one complete anchored invoice interpretation survives. Retain original candidates under `candidate_combinations`, active candidates separately under `active_candidate_combinations`, the explicit `candidate_resolution_method`, `invoice_context_status`, complete `invoice_context_evidence`, anchor IDs and allocation-to-SUN mappings. Supported siblings receive matching method `SIBLING_CONCUR_INVOICE_CONTEXT`. Context can resolve identity without passing the separate payment check; Louisiana therefore remains review under Direct Debit versus ACH enforcement.

## CONTROLLED_PARENT_ACCOUNT_INHERITANCE

A genuinely blank Account on an already-linked `supplemental_row` allocation may use its populated parent Account only as a **derived matching attribute**. The allocation must retain matching parent transaction/workbook/sheet provenance. Every populated linked Account must agree with the parent; nonblank Accounts are never overwritten. At least one original uniquely matched allocation must anchor the invoice.

For inheritance, the complete parent allocation population must map uniquely and disjointly to one coherent native invoice. Every relevant SUN Account must equal the parent Account; each allocation Amount, Cost Center and vendor must agree. Blank children's effective-account candidates must themselves be unique, with no competing complete interpretation. The invoice total must equal the normal signed source target, every invoice row must be covered, and source signed amount plus all original linked Amounts must net to zero. Missing dimensions, contradictions, incomplete groups, ambiguity or reuse prohibit inheritance.

`ims_allocation.account` remains the original source value. `matching_account` and `derived_account_from_parent` carry the matching attribute. `account_derivation` preserves original/derived values, parent transaction/source row, method and invoice ID. `account_inheritance_diagnostics` records rejected derivations. The raw workbook and canonical sanitizer outputs are never edited. Supported derived children use matching method `CONTROLLED_PARENT_ACCOUNT_INHERITANCE`; JE exports show both original and matching Accounts.

## Reuse, policy and final completion

Native invoice association does not authorize shared SUN evidence across independent claims. All active vendor-consistent candidates, including payment-conflicting candidates, enter two-pass reuse auditing. If any required invoice row is contested, withdraw every dependent inference, restore original competing candidates, and reserve unresolved inferred claims. Repeat withdrawals to a fixed point so a reused anchor cannot indirectly authorize a sibling or release evidence to a greedy winner. Results preserve contextual reuse conflicts and complete invoice provenance. This is a finite dependency audit, not bounded subset search.

Eligibility remains version 6.1: valid cleared/multiple-cleared-dates OR an explicitly authorized truly blank Date Cleared normal parent with usable linked allocations. Explicit outstanding/returned/Same Month Void/void-reference/other business statuses remain excluded. Same Month Void remains IMS-internal only. Exact IMS/SUN date equality is not required.

**Payment policy is unchanged. Direct Debit → ACH remains PENDING ASCOT CONFIRMATION.** Invoice context is evaluated before, and cannot bypass, that policy. **Category-2 payment-day batching across different invoice references remains DIAGNOSTIC ONLY.** Final full-parent support still requires every linked allocation to be supported and the complete signed-source-plus-Amounts net-zero check to pass. Only fully supported parents authorize Backup proposals and JE evidence exports.

## Rerun and audit locations

Versioned outputs preserve earlier results and the manual review workbook:

- Full historical Jan–Jul: `data/processed/verification/ims_to_sun_v6_2/`.
- July workbook validation: `data/validation/new_july_2026/processed/allocation_v6_2/`.
- Benchmark/before-after/ablations: `data/validation/july_concur_benchmark/processed/approved_invoice_rules_v6_2_final/`.
- Comparison runner: `data/validation/july_concur_benchmark/evaluate_invoice_rules.py`.

The benchmark stays positive-only with 73 complete parent populations and three partial labels; precision is not identifiable. The approved rules do not attempt to force incomplete parents or separate-reference payment buckets through. See the version-6.2 approval/rerun report for exact effects and tests.

---

## Historical version 6.1 specification (eligibility remains current)

# IMS-to-SUN eligibility correction — rules version 6.1

The current SUN eligibility rule is **actual cleared date(s) OR a truly blank Date Cleared field**, provided a blank-date record is otherwise a normal IMS source transaction with usable linked allocations. Date Cleared logic has not been removed. This correction supersedes only the dated-only eligibility statements in the historical version-6 and version-5 specifications retained below. Allocation accounting matching and other controls remain unchanged.

| Canonical status | SUN eligibility |
|---|---|
| `cleared` | Eligible when existing actual-date validation passes |
| `multiple_cleared_dates` | Eligible when existing actual-date validation passes |
| `blank` | Eligible when raw Date Cleared and normalized dates are genuinely empty, the parent is normal, and linked usable allocations exist |
| `outstanding`, `returned`, `same_month_void`, `void_reference`, other explicit non-date text | Ineligible; a blank-looking normalized date field cannot override explicit business status |
| Missing/invalid normalized status or malformed date evidence | Ineligible; do not reinterpret as `blank` |

“Truly blank” requires canonical status `blank` and preserved raw `date_cleared_raw` equal to null/empty/whitespace, with no normalized date tokens. Missing raw provenance, numeric zero, booleans, actual date text or explicit business text cannot enter through the blank path. The locked sanitizer already distinguishes `blank` from explicit status text; it is unchanged.

A normal blank-date parent has canonical row kind `source_transaction` or `source_transaction_inherited_metadata`, a finite nonzero signed source amount, and is not a void source record (`method=V` or explicit `Void` source description). A usable allocation has a finite numeric Amount and populated Account and Cost Center, linked to that parent. At least one such line permits candidate generation; **all** linked lines remain required for final support, including invalid companion lines. Blank-date records without normal source structure or any usable allocation remain excluded with explicit `BLANK_DATE_CLEARED_NOT_NORMAL_TRANSACTION` or `BLANK_DATE_CLEARED_WITHOUT_USABLE_ALLOCATIONS` reasons. Nothing is silently inferred or repaired.

The new `sun_eligibility_basis` records `ACTUAL_CLEARED_DATES` or `TRULY_BLANK_DATE_CLEARED`. For blank dates, the actual-clearing internal control is `NOT_APPLICABLE`, method `BLANK_DATE_CLEARED_NO_ACTUAL_DATE_EVIDENCE`; it neither invents clearing evidence nor fails a transaction solely for lacking a date. Summary and manifest preserve eligibility basis and exclusions separately from final SUN support.

Blank-date parents face the same Amount + Account + Cost Center matching, vendor triangulation, explicit invoice grouping, payment/check enforcement, two-pass reuse audit, all-allocation support requirement and final signed-source-plus-allocations net-zero check. Blank-date claims compete with dated claims in the same reuse pass. Same Month Void remains IMS-internal only. Exact IMS/SUN date equality remains unnecessary.

New outputs use `data/processed/verification/ims_to_sun_v6_1/`; allocation inspection uses `data/processed/verification/ims_sun_allocation_inspection_v6_1/`. The July validation rerun is under `data/validation/new_july_2026/processed/allocation_v6_1_confirmed/`. Existing version-6 outputs and the manual residual-review workbook remain untouched.

Historical Jan–Jul and July validation canonical populations contain **zero** `blank` statuses, so eligible populations and all parent/allocation outcomes remain unchanged: Jan–Jul 171 supported / 731 eligible, 560 residual parents; July 55 supported / 117 eligible, 62 residual parents. Synthetic tests exercise truly blank success, explicit-status exclusions, inconsistent blank evidence, source normality, missing allocations, partial support, net failure, payment conflicts, export gating and competition with dated claims. Full suite after this correction: **118 passed**.

---

## Historical version 6 specification — dated-only eligibility superseded by 6.1

# IMS-to-SUN supporting evidence: rules version 6

SUN JNL (“Paid Invoices for SUN JNL”) is a Concur-derived supporting source with known extraction errors outside this project's remediation scope. SUN is not absolute accounting truth. `SUPPORTED` means reliable SUN supporting evidence was found; it does not independently prove accounting correctness. Missing support does not establish an IMS error. All unresolved eligible parents join one residual human-review population, retaining detailed reasons.

## Canonical inputs and unchanged eligibility

Use the locked sanitizer's `aic_ims_transactions` and `aic_ims_allocations`, joined by `transaction_id`. No sanitizer change or inferred reconstruction from parent Credit is needed. Allocation records retain allocation/parent IDs, source workbook/sheet/row, accounting period, Amount, Account, Cost Center, description, Backup, link basis, and other canonical provenance.

`clearing_dates()` and `ims_preverification()` are unchanged. Only `cleared` and `multiple_cleared_dates` with genuine valid actual normalized dates enter SUN matching. Outstanding, returned, Same Month Void, blank/invalid/non-date statuses never generate candidates or evidence claims. Same Month Void stays IMS-internal, retaining exact pair/group net-zero controls. Date Cleared determines eligibility; date equality does not determine matching. There is no date-distance exclusion.

## Allocation matching

1. Filter SUN to the exact company/bank tuple `AIC / AIC Disbursements (2693) / 13012085`, sheet `Page1_1`, and the parent's accounting period.
2. Find all allocation candidates by Amount (Decimal tolerance `0.00001`, only Excel precision noise), exact populated Account and Cost Center. Blank accounting dimensions are unresolved; do not inherit or silently repair them. The matching amount comes from canonical `allocation_amount_numeric`, never parent Credit. Supplemental rows with blank Credit remain meaningful linked allocation rows.
3. Enumerate individual exact rows and complete explicit invoice groups. A group contains **all** rows with the same nonempty exact invoice reference, normalized vendor, Account, Cost Center, period, source file and sheet. Its total must equal the allocation Amount. No subsets, contiguous spans, one-gap search, source-Credit target, or arbitrary sum search remain. Exact rows and invoice groups remain rivals; neither takes precedence. Negative SUN rows are allowed in a complete invoice group, subject to the existing USD/D/valid-paid-date checks. Empirical witnesses justify this narrowly scoped one-to-many rule; see [inspection](ims_sun_allocation_inspection.md).
4. Triangulate vendor after accounting candidate generation. Case/punctuation/whitespace normalization only. Use populated allocation description as the specific invoice/vendor identity, falling back to parent payee when blank, against SUN description. Preserve parent, allocation, SUN description, SUN line description and invoice reference for audit. No arbitrary fuzzy threshold, aliases, substring matching, or free-text override of inconsistent populated vendor identity. Line descriptions explain the observed invoice splits; no general semantic classifier is introduced. Vendor-inconsistent candidates are retained for audit but do not claim that invoice's evidence. If no candidate has consistent identity, review.
5. Require exactly one vendor-consistent candidate and valid SUN USD/D/paid-date fields. Production `payment_agrees()` stays enforced: ACH/Wire/Direct Debit must agree, Check requires exact reference against raw SUN Payment Type. It remains a separable function and **DIAGNOSTIC / PENDING ASCOT CONFIRMATION** policy question. A conflicting payment candidate is not discarded to manufacture uniqueness.
6. Perform two-pass reuse auditing across every vendor-consistent candidate, including ambiguous, invalid-SUN-field, and payment-conflicting candidates. Two allocations claiming a row both require review, even under the same parent. No greedy assignment or “first match wins.” Multiple-to-one is not enabled: no inspected whole-allocation bucket established a legitimate consolidation. Ordering/proximity never decides identity or resolves ambiguity.

All candidate enumeration is exhaustive within this explicit scope; there is no bounded search or partial-success acceptance. The scope intentionally does not search other possible invoice splits. Unsupported structures stay in review. `search_complete=true` refers to this scope, not every conceivable economic relationship.

## Final parent validation and exports

After allocation support, require `source_signed_amount + sum(ALL linked allocation_amount_numeric) = 0` within `0.00001`. The signed canonical source amount is authoritative for this internal control. Normal outgoing Credit is negative and allocations positive. Do not net each allocation against Credit, use visual Excel formatting, or skip supplemental allocations. Missing or invalid allocation Amounts fail completeness.

A parent is `SUPPORTED` only if every linked allocation is supported and the complete linked population passes final net-zero. Otherwise an eligible parent is `HUMAN_REVIEW_REQUIRED`; excluded parents have `sun_support_status=NOT_APPLICABLE`. Allocation support remains visible under a partially supported parent but cannot authorize completion or exports. Legacy `status=VERIFIED` is retained only for supported parents; legacy excluded routing remains REVIEW. Use `sun_support_status` for business semantics.

Only fully supported parents authorize proposed `Backup = "Concur report"` for all corresponding linked allocation workpaper rows. Export every SUN row used by those parents for later JE backup, preserving original SUN fields and exact file/sheet/row plus IMS parent/allocation IDs and allocation source row. Raw workbooks are not edited. Automatic insertion into `AIC_A JE#3784 WF Disb Cash Expense Activity July 2026.xlsx` remains pending/manual until the storage/workflow is established.

Run:

```bash
python -m src.ascot.inspect_ims_sun_allocations
python -m src.ascot.verify_ims_sun
python -m pytest -q
```

The verifier requires canonical allocations (`--allocations`); callers of `verify_transactions` must supply its third argument. Old two-argument callers must migrate rather than silently getting parent-Credit matching. Default output directory is versioned to preserve earlier results: `data/processed/verification/ims_to_sun_v6/`.

| Output | Meaning |
|---|---|
| `allocation_sun_support.jsonl` | Every canonical allocation, eligibility status, candidates, identity evidence, reuse conflicts, complete original allocation provenance |
| `verification_results.jsonl` | Parent results with internal controls, full linked allocation evidence and net-zero validation |
| `human_review_required.jsonl` | One consolidated residual population of eligible parents only |
| `aic_ims_backup_updates.csv` | Deterministic proposals: period, parent/allocation IDs, workbook/sheet/row, current/proposed Backup, support status |
| `matched_sun_je_backup.csv` | Used SUN rows for fully supported parents, all original fields, exact provenance, matched allocation Amount/dimensions and matching evidence |
| `verification_summary.json` | Monthly counts, supported allocations separately from allocations in fully supported parents, primary and overlapping review reasons |
| `verification_manifest.json` | Rules version, canonical input hashes, output hashes, source population/provenance, tolerance and policy |

Detailed review reasons include missing SUN support, accounting conflict, missing accounting fields, vendor inconsistency, payment conflict, multiple plausible matches, reuse, invalid SUN evidence, missing allocations, partial support, and internal allocation-net failure. Primary reason is deterministic lexical order; all reasons must be used to assess overlapping issues. Absence of a SUN witness does not imply accounting error. Generated historical outputs remain ignored by repository policy.

[Empirical findings and July/Jan–Jul results](ims_sun_allocation_inspection.md).

---

## Historical specification — SUPERSEDED parent-Credit matching

The following rules-v5 text is retained verbatim for history. Its parent-source-Credit-to-SUN matching, vendor-first candidate scope and bounded contiguous/one-gap search are **SUPERSEDED** by version 6. Historical counts and artifacts below are not current results. Eligibility, exact AIC population, internal void controls, precision tolerance and payment enforcement remain current as specified above.

# IMS-to-SUN verification: rules version 5

## SUN-verification eligibility

SUN verification asks whether an IMS transaction with genuine actual cleared dates is supported by SUN. Eligibility requires normalized status `cleared` or `multiple_cleared_dates` plus valid normalized `cleared_dates` tokens. Status `cleared` must identify one distinct date. Date-like text on an outstanding/returned/void status does not override normalized status.

Only eligible rows participate in vendor-order ranking, candidate generation, SUN evidence claims, and the reuse audit. Non-date statuses are excluded without performing SUN matching: same-month void, outstanding, returned, blank, void-reference-only, other text statuses, and invalid normalized dates. Excluded rows do not reserve SUN evidence. There is no special void reuse exception; voids are outside the population entirely.

## IMS-internal pre-verification controls

`ims_preverification()` is unchanged from version 4, including its exact signed-amount grouping, unique pairs, repeated-amount group handling, and complete member provenance.

For each accounting period, normalized same-month-void rows group by absolute canonical `source_signed_amount`. Exact nonzero Decimal netting determines PASSED/FAILED. Unique two-member groups netting to zero record `SAME_MONTH_VOID_NET_ZERO`; larger balanced groups record `SAME_MONTH_VOID_NET_ZERO_GROUP` with all member IDs and no forced pair assignment. Invalid/unbalanced groups retain `VOID_NOT_NETTED_TO_ZERO`. No shared reference, date equality, adjacency, vendor equality, or identical Account/Cost Center is required.

**Same Month Void ends at this internal control.** A passed or failed void group is never sent to SUN; neither its positive members nor negative identity-context members claim SUN rows. It has no SUN amount target or obligation to obtain SUN support. The internal result remains separately available under `ims_internal_control`.

Normal clearing validation also remains recorded separately. Invalid clearing stops before SUN.

## SUN supporting-evidence verification for eligible dated rows

Existing matching behavior is retained:

- Exact SUN entity tuple: company `AIC`, bank name `AIC Disbursements (2693)`, bank code `13012085`, canonical sheet `Page1_1`. AICRE and AAIC remain separate.
- Same accounting period and exact vendor identity after case/punctuation/whitespace normalization. No fuzzy vendors or undocumented aliases.
- Vendor/date/source-row ordering and temporal/relative-order ranking. No fixed calendar-day cutoff or exact date equality rule. All same-period vendor evidence remains eligible for bounded local spans.
- Contiguous spans up to 18 positions, or one internal gap when selected rows share a nonempty exact invoice reference. No arbitrary combinations across unrelated monthly rows.
- One-to-one and one-to-many amount reconciliation using Decimal, negative allocations, and the existing $0.00001 Excel precision tolerance. Only allocation `amount` is summed; normal SUN target sign convention is unchanged.
- ACH/Wire/Direct Debit identity agreement, or exact IMS Check reference against SUN raw Payment Type. No unapproved method equivalences.
- Multiple plausible combinations, conflicting identity/accounting evidence, or absent support require HUMAN_REVIEW_REQUIRED. Proximity rank never resolves ambiguity.
- Existing 64-row vendor-pool and 256-reconciled-candidate safeguards remain; incomplete searches require review.
- Two-pass reuse audit among eligible transactions, including their unresolved candidates. Shared evidence routes affected eligible cases to review. No greedy allocation and no reuse among final verified results.

## Result and summary fields

Every IMS source record retains original provenance, canonical signed amount, internal-control record, final routing status, and relevant candidate/evidence detail. New explicit scope fields avoid treating exclusions as failed SUN checks:

- `sun_eligible`: actual-date eligibility.
- `sun_verification_status`: VERIFIED / HUMAN_REVIEW_REQUIRED for eligible rows; NOT_APPLICABLE for excluded rows.
- `sun_exclusion_reason`: exclusion explanation.
- `sun_evidence_attempted`: false for all excluded rows.

For compatibility, excluded records retain the legacy whole-record routing `status=HUMAN_REVIEW_REQUIRED`. This is not a SUN-review outcome. Passed void rows have routing reason `SAME_MONTH_VOID_INTERNAL_CONTROL_ONLY`, and their independent internal status is PASSED. Failed void rows preserve the internal failure reason. No passed void is labeled NOT_SUPPORTED_BY_SUN or required to obtain SUN support. Consumers reporting SUN performance should use the explicit SUN eligibility/status fields.

The summary exposes `sun_eligible_count`, `sun_excluded_count`, `sun_verified`, `sun_human_review_required`, and `sun_review_reason_code_counts`. Older overall routing fields include exclusions and must not be mistaken for SUN-only counts. Void `human_review_rows`/`reason_code_counts` are legacy routing fields; `internal_passed_rows`, `internal_failure_rows`, and `internal_reason_code_counts` describe actual void-control results. Void SUN searches/support/review-group metrics are all zero.

## January–July 2026 rerun

HUMAN REVIEW in the following table means **eligible SUN transactions only**. Excluded rows are separate.

| Month | IMS total | Dated eligible | Excluded | SUN VERIFIED | ONE_TO_ONE | ONE_TO_MANY | SUN HUMAN REVIEW | Reuse cases / rows |
|---|---|---|---|---|---|---|---|---|
| 2026-01 | 355 | 110 | 245 | 45 | 42 | 3 | 65 | 2 / 2 |
| 2026-02 | 116 | 104 | 12 | 40 | 36 | 4 | 64 | 0 / 0 |
| 2026-03 | 133 | 100 | 33 | 37 | 31 | 6 | 63 | 3 / 2 |
| 2026-04 | 159 | 123 | 36 | 43 | 30 | 13 | 80 | 0 / 0 |
| 2026-05 | 83 | 75 | 8 | 26 | 22 | 4 | 49 | 2 / 1 |
| 2026-06 | 116 | 102 | 14 | 60 | 46 | 14 | 42 | 6 / 3 |
| 2026-07 | 137 | 117 | 20 | 73 | 60 | 13 | 44 | 4 / 5 |

Totals: **1,099 IMS transactions; 731 eligible; 368 excluded; 324 SUN VERIFIED; 407 SUN HUMAN_REVIEW_REQUIRED**. Eligible verification rate: **44.32%**; eligible human-review rate: **55.68%**. Verified methods: **267 ONE_TO_ONE and 57 ONE_TO_MANY**.

The 368 exclusions comprise 330 invalid/missing/non-date normal clearing records and 38 same-month-void rows. Legacy whole-record routing totals are 324 VERIFIED / 775 HUMAN_REVIEW_REQUIRED, including exclusions; these differ deliberately from the SUN-only review count of 407.

### Eligible SUN review reasons

| Month | NOT_SUPPORTED_BY_SUN | SUN_EVIDENCE_CONFLICT | SUN_ROW_REUSE_CONFLICT |
|---|---|---|---|
| 2026-01 | 61 | 2 | 2 |
| 2026-02 | 60 | 4 | 0 |
| 2026-03 | 60 | 0 | 3 |
| 2026-04 | 77 | 3 | 0 |
| 2026-05 | 45 | 2 | 2 |
| 2026-06 | 6 | 30 | 6 |
| 2026-07 | 4 | 36 | 4 |

Totals: **313 NOT_SUPPORTED_BY_SUN, 77 SUN_EVIDENCE_CONFLICT, 17 SUN_ROW_REUSE_CONFLICT**. No other primary review reasons occur among eligible historical rows. Reuse conflicts affect 17 eligible IMS cases and 13 distinct SUN rows. No excluded IMS identifier appears as an evidence owner or competing claimant.

### Same Month Void: internal results only

| Month | Void rows | Zero-net unique pairs | Zero-net repeated-amount groups | Internal failures | SUN searches / claims |
|---|---|---|---|---|---|
| 2026-01 | 0 | 0 | 0 | 0 | 0 / 0 |
| 2026-02 | 0 | 0 | 0 | 0 | 0 / 0 |
| 2026-03 | 0 | 0 | 0 | 0 | 0 / 0 |
| 2026-04 | 26 | 11 | 1 | 0 | 0 / 0 |
| 2026-05 | 2 | 1 | 0 | 0 | 0 / 0 |
| 2026-06 | 4 | 2 | 0 | 0 | 0 / 0 |
| 2026-07 | 6 | 3 | 0 | 0 | 0 / 0 |

All **38 rows pass the same internal controls as before: 17 unique pairs and one four-member balanced group**, zero internal failures. There are 18 internal groups representing 19 cancellation slots. April's four-member 87,822 group retains all four IDs without artificial pairing. No void enters SUN matching or evidence reuse.

## Validation and execution

The full suite passes **77 tests**. Tests cover eligible single/multiple dates; invalid dates and non-date statuses stopping before SUN; void pair/group preservation; exact internal failure behavior; exclusion despite date-like tokens on non-date statuses; no void search/claims; eligible-only reuse; and the existing matching/ambiguity/ordering controls.

A before/after check confirms the entire `ims_preverification()` function is byte-for-byte unchanged and every historical internal-control record is identical. Historical checks confirm all 38 void records have empty SUN candidate/claim fields and no reuse conflicts. **447 distinct SUN rows support 324 finally verified eligible transactions, with no SUN row reused.**

```bash
.venv/bin/python -m src.ascot.verify_ims_sun
```

Canonical inputs: `data/processed/aic_ims_all_months_transactions.csv` and monthly `data/processed/sun_jnl/sun_jnl_YYYY-MM.csv`. Both sanitizers and unrelated controls remain unchanged. Output directory: `data/processed/verification/ims_to_sun/`, containing `verification_results.jsonl`, `verification_summary.json`, and `verification_manifest.json` with input hashes and rules version. Optional CLI arguments remain `--ims`, `--sun-dir`, `--output-dir`.
