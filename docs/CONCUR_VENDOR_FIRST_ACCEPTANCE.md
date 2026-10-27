# Concur vendor-first feature acceptance

Accepted on 27 October 2026 on `feature/ims-verification-architecture`. **CURRENT LOCKED DESIGN: implemented in production, rules 7.0.** The allocation-first general matcher is **SUPERSEDED v6.2 DESIGN**, retained at `b1e40b61013a061adbd55c09933080409d132465` and exercised by historical tests. Current production is not required to reproduce v6.2 decisions.

## Implementation

`verify_ims_sun.verify_transactions` delegates to `concur_payments.verify_payments`: canonical IMS parent payment targets, exact normalized vendor, simultaneous unique direct reservations, then complete residual vendor/Concur-Paid-Date groups. IMS dates and accounting dimensions do not veto payment identity. No subsets, nearest-date choices, fuzzy names, greedy assignment or evidence reuse. Direct/group rivals, including unresolved direct claims overlapping a netted candidate, remain ambiguous.

The existing source eligibility, lifecycle and parent/allocation net-zero checks are retained. The Concur facade reports parent-level payment evidence independently of those internal controls; a supported payment with failed internal controls remains overall unresolved in the existing coordinator. Allocations are preserved without fabricated allocation support. Source exports now describe parent relationships and no longer generate allocation-level accounting proposals from payment-only evidence. The architecture introduced before this feature freeze remains Concur-only.

The inspected native July source layout has no bank code; production accepts its exact workbook/sheet/company/bank-name boundary without inventing the code. Canonical Page1_1 still requires the exact existing bank code. The native adapter validates the unlabeled date column against independently identified canonical Paid Dates.

## Clean July acceptance

Inputs: `data/raw/AIC IMS Concur Payments July 2026.xlsx` and `data/raw/ConcurSUNNewJuly.xlsx`. The gold crosswalk supplies original parent IDs and all original linked allocations; the adapter supplies 190 AIC detail rows from 198 nonempty source rows. All 76 finalized parents are positive gold labels, including parents whose filtered workbook omits original allocation components.

| Metric | Required | Production |
| --- | ---: | ---: |
| Gold parents | 76 | 76 |
| Supported payments | 74 | 74 |
| DIRECT_VENDOR_AMOUNT | 60 | 60 |
| VENDOR_SAME_CONCUR_DATE_NETTED_PAYMENT | 14 | 14 |
| Ambiguous | 2 | 2 |
| Other unresolved | 0 | 0 |
| Distinct accepted evidence rows | 99 | 99 |


The production acceptance runner compares every selected relationship and ambiguity reason against the independent locked diagnostic. It verifies no accepted evidence reuse and equal results with reversed input ordering. Acceptance is scoped to the finalized 76-parent gold population; it does not estimate precision or label other IMS parents as negatives. Production includes all supplied eligible non-gold competitors in its claim audit, tested separately.

Reproduce with local input workbooks and the previously inspected canonical/crosswalk artifacts, using a fresh output directory:

```bash
.venv/bin/python -m data.validation.concur_new_july.accept_vendor_first_production --output-dir data/validation/concur_new_july/processed/production_acceptance_replay
.venv/bin/python -m pytest -q
```

Acceptance outputs (`summary.json`, `production_results.jsonl`, `manifest.json`) remain ignored local artifacts under `data/validation/concur_new_july/processed/production_vendor_first_final/`. The manifest hashes the raw/canonical inputs and production source. No raw workbooks or generated row-level outputs are committed. Existing historical diagnostic reports remain intact.

## Regression validation

Full command: `.venv/bin/python -m pytest -q` — **256 passed**. Tests cover production vendor normalization, unique direct relationships, complete netted groups spanning accounting dimensions and references, non-equal IMS/Concur dates, no subset selection, direct/group ambiguity, unresolved competing claims, evidence non-reuse, input-order determinism, lifecycle exclusion, separate internal controls, full-population conservation, provenance and safe payment-level exports.

Historical allocation-first witnesses remain in `tests/test_verify_ims_sun.py`, deliberately bound to the frozen v6.2 Git object. Historical shadow experiments use that object as well. Current source/facade/coordinator contracts and the independent July comparison exercise production rules 7.0. To reproduce an older full report runner, check out the historical revision in a separate checkout; it is not current acceptance.

No State Payments code or artifacts, workbook automation, additional source, merge or raw/generated data are included in this feature freeze.
