# State Payments → IMS verification — current production design

**CURRENT LOCKED STATE PAYMENTS DESIGN — `STATE_PAYMENTS_1.1`, implemented and accepted.** The hierarchy is single-line first, known-state complete residual State + Date groups second, and globally unique unknown/ambiguous-state complete residual groups third. Stage 3 is the only addition to the prior production design. The previous **always sum the complete State + Date group first** diagnostic is **SUPERSEDED**. Filing/payment-event hypotheses remain exploratory and are **not implemented**.

This is a standalone source verifier. Concur, the IMS sanitizer, existing coordinator and routing pipeline are unchanged. No automatic IMS → Concur → State Payments orchestration or workbook writes are added.

## Locked hierarchy

```text
Eligible IMS (not Concur-owned; Direct Debit; admissible lifecycle)
    ↓
Stage 1A: known state → unique single State Payments row, Total = IMS amount
Stage 1B: unknown/ambiguous state → globally unique single row, Total = IMS amount
    ↓ adjudicate population-wide; consume uncontested Stage 1 evidence
Stage 2: known state → complete residual State + State Payments Date group
    ↓ exact group total = IMS amount; consume uncontested Stage 2 evidence
Stage 3: unknown/ambiguous state → globally unique complete residual State + Date group
    ↓ exact group total = IMS amount; adjudicate population-wide
Otherwise unresolved / ambiguous
```

This accepted hierarchy is frozen for this feature. Exact Decimal/cents matching and signed source totals are preserved. No arbitrary subset sum, tolerance, Filing-based production rule, date-proximity tie-breaker, evidence reuse or first-match-wins is permitted. Source jurisdiction supplied by an amount/group match never rewrites the Description-derived state-extraction status.

## Production inputs and API

```python
from src.ascot.sanitize_state_payments import sanitize_workbook
from src.ascot.verify_state_payments import verify_state_payments

state_rows, qa = sanitize_workbook(source_path, accounting_period='2026-07')
results = verify_state_payments(
    canonical_ims_parents,
    state_rows,
    concur_owned_ims_ids,  # Explicit completed upstream ownership decisions.
)
```

Supply one aligned company/accounting-period snapshot per call; the default company is AIC. Mixed companies or periods fail input validation rather than being silently filtered. “Globally unique” means all available rows in the supplied snapshot, across every state, source date, Filing, channel and accounting classification. Empty evidence is an available empty source; `None` is unavailable and raises. Missing Concur ownership decisions (`None`) also raise; an explicit empty set is permitted when genuinely appropriate.

The manually separated `ims_supported_by_statepayment_july2026.xlsx` is a positive-label benchmark fixture only. Production accepts canonical IMS parents with stable transaction IDs, source Description, signed source amount, payment type and lifecycle metadata. It never parses the gold workbook as a production IMS feed.

## Eligibility and exclusive ownership

1. Remove Concur-owned IMS IDs before state extraction, candidate generation or evidence claims. These parents cannot compete for or receive State Payments evidence, even if independent IMS internal controls prevent overall VERIFIED.
2. Require Payment Type `Direct Debit` and a normal canonical source parent. Same Month Void, Outstanding, returned, void-reference and all other explicit non-admissible statuses remain excluded. Void method/description/row kinds are not normal candidates.
3. Canonical `cleared` and `multiple_cleared_dates` require valid canonical clearing dates. A genuine canonical `blank` remains distinct from missing/invalid status and explicit status text: both preserved clearing fields must exist and actually be empty. This parent-only source feature does not assert allocation/internal-control correctness or add an allocation prerequisite to matching.
4. Require a finite exact-cent negative canonical `source_signed_amount`. Its negative is the positive cash-outflow target. Do not use displayed allocation Amount. Positive inflows, zero, malformed money or sub-cent parent targets are not silently rounded into payments.

The verifier returns one record per supplied parent, including explicit ineligible records with `NOT_APPLICABLE`. It never calls Concur or performs overall IMS accounting verification.

## Deterministic state extraction


No amount, source Filing, programme alias, fuzzy geography or match outcome participates in extraction. An amount-only match never changes the extracted-state fields; the source jurisdiction is stored separately.

## Stage 1: all direct claims before consumption

- **State identified:** search every available row for that state whose signed `Total` equals the target. One valid uncontested row supports `STATE_SINGLE_LINE_AMOUNT`.
- **State unavailable or ambiguous:** search every available row across all states. Exactly one valid uncontested row supports `UNIQUE_SINGLE_LINE_AMOUNT_NO_STATE`; the row supplies `state_payment_state` after matching.
- Multiple equal rows remain ambiguous. No date, Filing, Pay Type, GL, Cost Center, source order or other tie-breaker chooses a row.
- An undated source row can support a direct payment. Other unrelated undated records cannot block single-row support.

Candidates are generated for **all supplied eligible parents** before reserving evidence, including non-gold competitors in a production batch. Every plausible direct claim participates in ownership auditing. Shared evidence produces `EVIDENCE_REUSE_CONFLICT`. Only a parent with one candidate and no rival claim consumes that row. An unknown-state amount with multiple source occurrences is not made globally unique by greedily assigning one occurrence to another parent. No first-match assignment or speculative graph allocation is performed.

Direct support has precedence. Once a unique uncontested Stage 1 payment consumes its row, fallback aggregation does not revisit that payment or treat an alternative aggregate as an equal-priority rival.

## Stage 2: complete residual State + Date fallback

Only known-state parents not supported in Stage 1 are considered. Remove **only uncontested supported Stage 1 rows**, then build complete remaining State + source Date groups, across all Filings, channels, GLs and accounting dimensions. Sum signed `Total` once. No IMS transaction/clearing-date equality or proximity is required.

One uniquely claimed exact group can support `STATE_DATE_GROUP_AMOUNT`. Multiple equal date groups produce `MULTIPLE_STATE_DATE_MATCHES`. Zero equal groups remain unresolved. Existing single-row ambiguity/conflict is sticky: a fallback group cannot erase competing direct interpretations.

Disputed direct evidence remains visible in complete residual totals; it cannot be dropped to create a sum, and a group cannot consume it on behalf of a different claimant. Group claims are adjudicated simultaneously, including unresolved rivals. All group components are consumed together only after uniqueness and ownership are established. No iterative release or order-based reassignment occurs.

Undated residual components for the same state make Stage 2 completeness uncertain (`UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN`). Do not fill down dates or group `None` as if it were a business date. An undated row already legitimately consumed by a direct payment is no longer unassigned evidence. Unknown/ambiguous-state parents do not enter Stage 2; they may enter Stage 3 after known-state group adjudication and consumption.

## Stage 3: globally unique residual State + Date group without an extracted state

After Stage 2 has adjudicated and consumed uncontested known-state group evidence, take only the still-unconsumed rows and reconstruct complete State + source Date groups. For each eligible unknown/ambiguous-state parent not already supported, compare its cash-outflow target to every complete residual group across the source snapshot. Do not use a Description-derived jurisdiction, Filing, channel, GL, IMS date or row-order tie-breaker.

One globally unique, complete, uncontested exact group supports `UNIQUE_STATE_DATE_GROUP_AMOUNT_NO_STATE`. Store the source jurisdiction/date in `state_payment_state`/`state_payment_date`; keep `state_extraction_status`, `extracted_state` and `state_mapping_basis` unchanged. Zero equal groups produces `NO_GLOBAL_STATE_DATE_AMOUNT_MATCH`; multiple equal groups produce `MULTIPLE_GLOBAL_STATE_DATE_MATCHES` and ambiguity.

All Stage 3 candidate claims are generated before any assignment. Shared group evidence produces `EVIDENCE_REUSE_CONFLICT`; no processing-order assignment occurs. Existing unresolved direct and known-state group claims remain protected. Disputed rows are not conveniently removed from a total or reassigned through this fallback. Earlier true ambiguity/conflicts stay unresolved; a failed earlier zero-match search alone is not a blocker.

A candidate group's state must have no unassigned undated evidence that could change its completeness. An equal group in a state with undated residual rows is held with `UNDATED_STATE_EVIDENCE_COMPLETENESS_UNCERTAIN`; unrelated states' undated records do not block an otherwise complete candidate. Undated rows are retained but are not themselves date groups. All accepted components are consumed together. No arbitrary subsets, cross-date totals or tolerance are added.

## Amounts and prohibited alternatives

`Total` is the source component. Do not sum `Owed Amount + Bank Fee + Total`; the first two already compose Total. Preserve negative rows and duplicate-looking physical occurrences. Exact decimal cents are required; there is no cent tolerance, nearest value or absolute-value conversion of source components.

No arbitrary subsets, Filing groups/families, programme mappings, GL/channel subsets, adjacency groups, cross-date sums or fuzzy descriptions are production matching criteria. Filing and related fields survive as evidence metadata only. Arizona 5266.07 vs 5266.28 and Melrose 172.15 vs 172.14 remain unresolved.

## Sanitizer and provenance

`sanitize_state_payments` implements the actual inspected Sheet1 header/column layout. It streams every XML row, decodes only populated rows using the workbook's Excel-native numeric/date styles, and discards only formatting-only rows. This handles the updated workbook's range through row 1,045,932 without a hard-coded row cutoff. All 121 populated rows, including four undated and two negative records, remain canonical evidence.

Canonical money is decimal text in cents. Excel numeric values are decoded to their normal native numeric values first (the same convention used in the empirical diagnostic); the raw XML numeric text is also retained. This is not tolerance matching or cent rounding of discrepancies. Malformed populated records, formulas/Excel errors, inconsistent Total arithmetic, unexpected headers and invalid dates fail the batch. Notes, raw values/cell tokens, original source rows, source SHA-256, Filing, channel, GL and cost center are retained. Duplicate physical rows are reported and preserved, not deduplicated. Evidence IDs include workbook SHA, sheet and physical row.

CLI (fresh output directory):

```bash
.venv/bin/python -m src.ascot.sanitize_state_payments \
  data/raw/statepayments_backup_forIMS_july2026.xlsx \
  --accounting-period 2026-07 \
  --output-dir data/validation/state_payments_july/processed/source_replay
```

## Result contract

Each result retains `ims_transaction_id`, `eligibility`, `eligibility_reason`, `raw_description`, `state_extraction_status`, `extracted_state`, `state_mapping_basis`, `ims_payment_amount`, `support_status`, `match_method`, `state_payment_state`, `state_payment_date`, `state_payment_group_sum`, `evidence_source_rows` and `reason_codes`. Supported records also carry full sanitized `evidence_rows`; unresolved/ambiguous records retain direct candidates, residual date groups, matching group candidates and undated-state references. Stage 3 also records `stage_3_attempted`, `global_state_date_candidates`, `residual_global_state_date_groups` and `undated_global_evidence`.

Support statuses are `SUPPORTED_BY_STATE_PAYMENTS`, `AMBIGUOUS`, `UNRESOLVED`, and `NOT_APPLICABLE`. No overall VERIFIED/accounting-ready claim is inferred from payment support.

## Locked July acceptance benchmark and regression

[July production validation](STATE_PAYMENTS_JULY_PRODUCTION_VALIDATION.md): **28 gold / 28 eligible / 20 supported (71.43%)**, comprising **11 known-state single rows + 1 globally unique no-state row + 7 known-state residual date groups + 1 globally unique no-state residual date group**; **0 ambiguous, 8 unresolved, 0 reuse conflicts**, using 30 distinct source rows. Office of Commissioner is the sole newly recovered parent (GA / July 27, 728321.70 + 5.00); no special case was added. Positive-only recall does not establish precision. No rule was changed to force full recovery.

## Locked unresolved gold boundary

These **eight positive-gold cases are intentionally unresolved under STATE_PAYMENTS_1.1**. They define the current human-review boundary, not permission to invent a source relationship. No special cases are authorized. This documents business review needs; it does not implement a review queue or routing change.

All IDs below are prefixed `IMS-2026-07-`.

| IMS ID | Description | IMS payment | Current evidence boundary |
| --- | --- | ---: | --- |
| R67 | The Bank of Nova Scotia | 50811.05 | No exact single row or complete residual State/Date group |
| R135 | State Comptroller | 575225.01 | No exact complete date group; apparent arithmetic spans source dates; displayed allocation is not the payment |
| R143 | Division of Workers' Compensation | 15905.15 | Would require taking only WC components from complete CO/date total 77573.65 |
| R144 | Melrose Park Fire Department | 172.15 | Source Melrose component/residual group is 172.14; no 0.01 tolerance |
| R146 | Industrial Commission of Arizona | 5266.07 | Source obligation is 5266.28; no 0.21 tolerance |
| R150 | Colorado Divison of Insurance | 61668.50 | Would require taking only estimated-payment components from the same complete CO/date total 77573.65 |

Historical reports are retained: the [original State/Date group-first diagnostic](STATE_PAYMENTS_IMS_JULY_DESIGN_DIAGNOSTIC.md) is **SUPERSEDED**, while the [Filing/payment-event-grain exploration](STATE_PAYMENTS_PAYMENT_EVENT_GRAIN_DIAGNOSTIC.md) is **DIAGNOSTIC ONLY**, not a production rule. Generated row-level artifacts remain local and can be regenerated with the included runners; raw/generated files are not part of the feature commit.

```bash
.venv/bin/python -m data.validation.state_payments_july.validate_production \
  --output-dir docs/state_payments_production_july_replay
.venv/bin/python -m pytest -q
```

Tests cover the hierarchy, lifecycle/ownership exclusion, signed amounts, direct/group ambiguity, disputed-claim conservation, complete residual groups, missing dates, no subsets, unknown-state restrictions, order independence, raw workbook normalization and all July gold results. A preservation test checks the finalized Concur matcher/facade/coordinator and IMS sanitizer bytes against the finalized Concur commit. The existing Concur acceptance and historical tests remain unchanged. Full regression: **322 passed in 37.11s** (`.venv/bin/python -m pytest -q`).
