# Production input boundaries and bank-control snapshots

The locked matchers, ownership order, tolerances and workbook presentation rules are unchanged.

## Monthly Concur/State workpaper

Native `Sheet1` Concur input now requires an explicit source snapshot period assertion:

```bash
.venv/bin/python -m ascot.reconcile_aic \
  --resource-pro "temp_test/July 2026 Resource Pro Cash.xlsx" \
  --concur "temp_test/NewConcurBackupJuly.xlsx" \
  --state-payments "temp_test/statepayments_backup_forIMS_july2026.xlsx" \
  --period 2026-07 \
  --output-dir /tmp/july-hardened
```

`--period` asserts the Concur **source snapshot** period. The Resource Pro target accounting period is still determined by the existing Resource Pro contract. These periods must agree. The adapter API accepts `source_snapshot_period=` separately from `accounting_period=`; the development runner accepts the same keyword and CLI flag. Canonical `Page1_1` Concur retains its existing period validation and does not require the new flag.

The assertion is recorded in `internal/source_qa.json` and `internal/run_receipt.json`, alongside source paths and hashes. Native nonblank `Period` metadata must be ISO `YYYY-MM`, `YYYYMM`, or an Excel date with an explicit year/month, and must agree with the assertion. Unrecognized nonblank metadata fails closed. Blank metadata requires the caller's truthful source assertion; software cannot independently detect a mislabeled export without source metadata. Paid Date is not a snapshot-period authority, and cross-month payments remain valid. Native filenames are provenance only.

IMS serial dates use the workbook's Excel epoch (1900 or 1904), never a filename/date heuristic. WF sanitizer headers remain discoverable and reordered; the six mandatory fields are `As-Of Date`, `Acct No`, `Acct Name`, `Tran Desc`, `Debit Amt`, `Credit Amt`. All recognized fields must be unique. Other mapped fields remain optional annotations under the existing layout contract.

## Separate bank controls

Generate fresh canonical files from the intended current sources in an isolated run directory. Keep a producer receipt with their hashes and the hashes of those exact raw sources. Do not generate a new receipt around an old canonical CSV after changing its source. A receipt attests producer lineage; the controls verify its hashes, not how the producer generated it.

Both controls accept explicit input paths, `--snapshot-manifest`, and `--output-dir`:

```bash
.venv/bin/python -m src.ascot.reconcile_previous_day_to_wf \
  --previous-day-canonical /path/run/previous_day.csv \
  --wf-canonical /path/run/wf.csv \
  --snapshot-manifest /path/run/snapshot.json \
  --output-dir /path/run/previous_day_control

.venv/bin/python -m src.ascot.reconcile_current_month_ims_to_wf \
  --ims-canonical /path/run/ims.csv \
  --wf-canonical /path/run/wf_categories.csv \
  --snapshot-manifest /path/run/snapshot.json \
  --period 2026-08 \
  --output-dir /path/run/ims_wf_control
```

Each explicit pair requires a manifest. Use roles `previous_day` and `wf` for the first control, `ims` and `wf` for the second. The WF canonical contracts differ between controls; use the appropriate sanitizer/category-extractor output and receipt for each. A minimal receipt is:

```json
{
  "run_id": "august-current-run",
  "accounting_period": "2026-08",
  "inputs": {
    "ims": {
      "source_path": "August 2026 Resource Pro Cash.xlsx",
      "source_sha256": "<SHA-256 of raw workbook>",
      "canonical_path": "ims.csv",
      "canonical_sha256": "<SHA-256 of canonical CSV>"
    },
    "wf": {
      "source_path": "August 2026 Resource Pro Cash.xlsx",
      "source_sha256": "<SHA-256 of raw workbook>",
      "canonical_path": "wf_categories.csv",
      "canonical_sha256": "<SHA-256 of canonical CSV>"
    }
  }
}
```

Paths resolve relative to the receipt, or may be absolute. A receipt and its relative-path artifacts can move together. Each canonical path must match its explicit CLI path; all hashes must match current bytes. All canonical rows must belong to the receipt period. Optional per-input `run_id` and `accounting_period` must match the receipt. Verified receipt contents and location are retained in the control's JSON report. Changes to source bytes, canonical bytes, or conflicting periods/run identities are rejected before reconciliation.

No-argument fixed repository paths remain **historical convenience defaults**, without a freshness guarantee. They are not the current-run production interface. The existing all-month historical controls remain available unchanged.

Root `ims_verify.py` is historical reference code. Direct execution is disabled and points to `python -m ascot.reconcile_aic`.

Actual August exports still need schema and accounting review. This change does not qualify unseen native Concur/State formats, WF category/fill layouts, or new jurisdiction vocabulary, and does not change the separate historical QA gates.
