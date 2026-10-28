# ascot-reconciliation-prototype
Prototype for accounting reconciliation automation

Current production AIC workflow (manually reviewed and accepted): run a monthly AIC workpaper with the three real source workbooks:

```bash
.venv/bin/python -m src.ascot.run_aic_workpaper \
  --resource-pro "data/raw/July 2026 Resource Pro Cash.xlsx" \
  --concur data/raw/ConcurSUNNewJuly.xlsx \
  --state-payments data/raw/statepayments_backup_forIMS_july2026.xlsx \
  --output-dir data/processed/integrated_aic_july \
  --outstanding-review defer
```

Gold workbooks are not production inputs. A run with Outstanding parents requires an explicit business display decision: `--outstanding-review flag` marks them `unverified`; `--outstanding-review defer` leaves them blank. Without that decision the run retains internal routing results but does not publish a workbook. Passing Same Month Void controls remain blank; unresolved non-deferred parents and failed applicable internal controls require review.

The accepted July policy defers all 14 Outstanding parents with blank flags, as shown above.

The router runs Concur first, removes its supported IMS parents, then runs the unchanged State Payments verifier on the residual population. A parent has at most one source owner. Duplicate accepted evidence and double ownership fail validation. The accountant workbook keeps every original IMS transaction and adds exactly one far-right `unverified` column: human-review rows contain `unverified`, all other rows are blank. No highlight is required. Accepted evidence tabs immediately follow IMS in Concur / State Payments order, followed by the remaining original sheets. No diagnostic or exception tabs are added.

See the [current rules memo](docs/ASCOT_AIC_CURRENT_RULES_AND_DECISIONS.md) for authority and historical boundaries. Earlier diagnostic reports are historical evidence, not the production workflow. July's current Concur input also contains the State Payments validation evidence, as confirmed by the project owner; upstream Concur ownership therefore includes all 28 State Payments gold parents. That source overlap does not change matching rules or make gold fixtures production inputs.

The output is `<Month> <Year> Resource Pro Cash_concur_state.xlsx`. The original is never overwritten. Reserved current-month backup tabs are replaced deterministically and an existing far-right `unverified` column is reused. Existing output files require `--overwrite-output`; case-conflicting reserved names or duplicate/misplaced flag headers fail rather than silently altering the workbook. Evidence tabs preserve all original columns and accepted source values; cached formula values are frozen only in backup tabs. Original workpaper formulas/caches, unrelated sheets and links are preserved. Diagnostics stay under `internal/`, never workbook tabs.
