# ascot-reconciliation-prototype
Prototype for accounting reconciliation automation

Current production AIC workflow (manually reviewed and accepted): run a monthly AIC workpaper with the three real source workbooks:

```bash
.venv/bin/python -m ascot.reconcile_aic \
  --resource-pro "data/raw/July 2026 Resource Pro Cash.xlsx" \
  --concur data/raw/ConcurSUNNewJuly.xlsx \
  --period 2026-07 \
  --state-payments data/raw/statepayments_backup_forIMS_july2026.xlsx \
  --output-dir data/processed/monthly_aic_july
```

See [Run monthly AIC reconciliation](docs/RUN_MONTHLY_AIC_RECONCILIATION.md). The optional output directory defaults to the Resource Pro workbook's directory. The stable command refuses existing outputs and prints a short summary. Gold workbooks are not production inputs. Passing Same Month Void controls remain blank; unresolved non-deferred parents and failed applicable internal controls require review.

The stable command applies the accepted Outstanding policy: deferred with blank flags (14 parents in July). The underlying development runner retains its explicit display-policy configuration.

The router runs Concur first, removes its supported IMS parents, then runs the unchanged State Payments verifier on the residual population. A parent has at most one source owner. Duplicate accepted evidence and double ownership fail validation. The accountant workbook keeps every original IMS transaction and adds exactly one far-right `unverified` column: human-review rows contain `unverified`, all other rows are blank. No highlight is required. Accepted evidence tabs immediately follow IMS in Concur / State Payments order, followed by the remaining original sheets. No diagnostic or exception tabs are added.

See the [current rules memo](docs/ASCOT_AIC_CURRENT_RULES_AND_DECISIONS.md) for authority and historical boundaries. Earlier diagnostic reports are historical evidence, not the production workflow. July's current Concur input also contains the State Payments validation evidence, as confirmed by the project owner; upstream Concur ownership therefore includes all 28 State Payments gold parents. That source overlap does not change matching rules or make gold fixtures production inputs.

The output is `<Month> <Year> Resource Pro Cash_concur_state.xlsx`. The original is never overwritten. Reserved current-month backup tabs are replaced deterministically and an existing far-right `unverified` column is reused. Existing output files require `--overwrite-output`; case-conflicting reserved names or duplicate/misplaced flag headers fail rather than silently altering the workbook. Evidence tabs preserve all original columns and accepted source values; cached formula values are frozen only in backup tabs. Original workpaper formulas/caches, unrelated sheets and links are preserved. Diagnostics stay under `internal/`, never workbook tabs.

Native Concur requires `--period YYYY-MM` to assert its source snapshot period. See [production input boundaries and bank-control snapshots](docs/PRODUCTION_INPUT_HARDENING.md).
